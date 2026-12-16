"""
ヤフオクの検索結果に混ざる Yahoo!フリマ出品の取得間隔と、フリマの 429 の再試行の確認（ネットにはつながない）。2026-12-16 追加。
  a) 説明文の取得: source が yahoo_auctions でも URL が paypayfleamarket.yahoo.co.jp ならフリマとして2秒空ける（同日 1秒 → 2秒）。
     ヤフオク本体の URL は0秒のまま。フリマとヤフオクの間隔は別々に数える
  b) 写真URLの取得（_get_image_urls）も同じ
  c) yahoo_flea_market.get_description は 429 なら10秒待って1回だけ再試行。連続3回失敗したら以降は再試行しない。成功でリセット

  ./venv/bin/python tests/test_flea_interval.py      # 成功なら "OK" と出る
"""

import os
import sys
from types import SimpleNamespace

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import main  # noqa: E402
from scrapers import yahoo_flea_market as yfm  # noqa: E402

FLEA1 = "https://paypayfleamarket.yahoo.co.jp/item/z100000001"
FLEA2 = "https://paypayfleamarket.yahoo.co.jp/item/z100000002"
AUC1 = "https://auctions.yahoo.co.jp/jp/auction/x100000001"
AUC2 = "https://auctions.yahoo.co.jp/jp/auction/x100000002"


class FakeClock:
    """time.time / time.sleep の代わり（実際には待たない）"""
    def __init__(self):
        self.now = 1000.0
        self.sleeps: list[float] = []

    def time(self):
        return self.now

    def sleep(self, sec):
        self.sleeps.append(sec)
        self.now += sec


def _item(source, url):
    return SimpleNamespace(source=source, url=url)


def _run_with_fake(table_name, fake_fetch, run):
    """main の取得関数の表（DESCRIPTION_FETCHERS / IMAGE_FETCHERS）と時計・DB を差し替えて run() を実行"""
    clock = FakeClock()
    table = getattr(main, table_name)
    saved = (dict(table), main.time, main.database.get_cached_descriptions, main.database.cache_descriptions)
    try:
        for src in ("yahoo_auctions", "yahoo_flea"):
            table[src] = (fake_fetch(clock), table[src][1])
        main.time = clock
        main.database.get_cached_descriptions = lambda urls, max_age_hours=0: {}
        main.database.cache_descriptions = lambda d: None
        run()
    finally:
        table.clear()
        table.update(saved[0])
        main.time, main.database.get_cached_descriptions, main.database.cache_descriptions = saved[1:]
    return clock


def _recorder(calls):
    def make(clock):
        def fetch(url):
            calls.append((url, clock.now))
            return "説明文"
        return fetch
    return make


def _check_times(calls):
    t = dict(calls)
    # ヤフオク本体は待たない（フリマを取った直後でも0秒）
    assert t[AUC1] == t[FLEA1], calls
    assert t[AUC2] == t[FLEA2], calls
    # 2件目のフリマ（source は yahoo_auctions）は前回のフリマから2秒空く
    assert t[FLEA2] - t[FLEA1] >= 2.0, calls


ITEMS = [_item("yahoo_auctions", FLEA1), _item("yahoo_auctions", AUC1),
         _item("yahoo_auctions", FLEA2), _item("yahoo_auctions", AUC2)]


def test_interval_is_2s():
    # フリマの間隔は yahoo_flea_market.ITEM_INTERVAL の1か所で、説明文も写真URLも2秒
    assert yfm.ITEM_INTERVAL == 2
    assert main.DESCRIPTION_FETCHERS["yahoo_flea"][1] == 2
    assert main.IMAGE_FETCHERS["yahoo_flea"][1] == 2
    # ヤフオク本体は0秒のまま
    assert main.DESCRIPTION_FETCHERS["yahoo_auctions"][1] == 0
    assert main.IMAGE_FETCHERS["yahoo_auctions"][1] == 0


def test_description_interval():
    calls: list = []
    _run_with_fake("DESCRIPTION_FETCHERS", _recorder(calls),
                   lambda: main.fetch_descriptions(ITEMS, page=None))
    assert [u for u, _ in calls] == [FLEA1, AUC1, FLEA2, AUC2]
    _check_times(calls)


def test_description_interval_mixed_sources():
    # 本来のフリマ（yahoo_flea）と、ヤフオクに混ざったフリマは同じ「フリマ」の間隔で数える
    calls: list = []
    items = [_item("yahoo_flea", FLEA1), _item("yahoo_auctions", AUC1),
             _item("yahoo_auctions", FLEA2), _item("yahoo_auctions", AUC2)]
    _run_with_fake("DESCRIPTION_FETCHERS", _recorder(calls),
                   lambda: main.fetch_descriptions(items, page=None))
    _check_times(calls)


def test_image_interval():
    calls: list = []

    def make(clock):
        def fetch(url):
            calls.append((url, clock.now))
            return ["https://example.invalid/a.jpg"]
        return fetch
    _run_with_fake("IMAGE_FETCHERS", make, lambda: main._get_image_urls(ITEMS, page=None))
    assert [u for u, _ in calls] == [FLEA1, AUC1, FLEA2, AUC2]
    _check_times(calls)


PAGE_HTML = ('<script id="__NEXT_DATA__" type="application/json">'
             '{"props":{"initialState":{"itemsState":{"items":{"item":{"description":" 品番 ABC123 ","images":[]}}}}}}'
             '</script>')


def _resp(status):
    return SimpleNamespace(status_code=status, text=PAGE_HTML if status == 200 else "",
                           raise_for_status=lambda: _raise(status))


def _raise(status):
    if status >= 400:
        import requests
        raise requests.HTTPError(f"{status} Client Error")


def _with_fake_requests(statuses, run):
    """yahoo_flea_market の requests.get / time.sleep を差し替える。statuses の順に応答を返す"""
    queue = list(statuses)
    gets: list[str] = []
    sleeps: list[float] = []
    saved = (yfm.requests.get, yfm.time)
    try:
        yfm.requests.get = lambda url, headers=None, timeout=None, params=None: (gets.append(url), _resp(queue.pop(0)))[1]
        yfm.time = SimpleNamespace(sleep=sleeps.append)
        yfm.reset_retry_state()
        run()
    finally:
        yfm.requests.get, yfm.time = saved
        yfm.reset_retry_state()
        yfm._image_urls.clear()
    return gets, sleeps


def test_429_retry_once():
    out = {}
    gets, sleeps = _with_fake_requests([429, 200], lambda: out.update(d=yfm.get_description(FLEA1)))
    assert out["d"] == "品番 ABC123"
    assert len(gets) == 2 and sleeps == [10]
    # 再試行しても 429 なら None（再試行は1回だけ）
    gets, sleeps = _with_fake_requests([429, 429], lambda: out.update(d=yfm.get_description(FLEA1)))
    assert out["d"] is None and len(gets) == 2 and sleeps == [10]


def test_429_give_up_and_reset():
    results = []

    def run():
        for _ in range(4):
            results.append(yfm.get_description(FLEA1))
        # 打ち切り中でも成功したらリセット → 次の 429 はまた再試行する
        results.append(yfm.get_description(FLEA1))
        results.append(yfm.get_description(FLEA1))
    # 3回（各2リクエスト）失敗 → 4回目は再試行なし(1) → 成功(1) → 429→再試行で成功(2)
    gets, sleeps = _with_fake_requests([429, 429, 429, 429, 429, 429, 429, 200, 429, 200], run)
    assert results == [None, None, None, None, "品番 ABC123", "品番 ABC123"], results
    assert len(gets) == 10, gets
    assert sleeps == [10, 10, 10, 10], sleeps


def main_() -> int:
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"  ok {name}")
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main_())
