"""
見分けるポイント（look_point）の確認（ネットにも Ollama にも Claude API にもつながない）。2026-12-16 追加。
  a) 登録・編集: 1行に整える・空なら項目ごと消す・画面に返す・みんなで共有（model_share）には送らない／受け取りで消さない
  b) プロンプト: 見分けるポイントを差し込む・袖の長さ・色・撮り方は問わない（長袖の取りこぼし対策）
  c) 当てはめ: 上限内の C だけ AI に見せる（C → 今まで捨てていた候補の順）。yes は残す・no は除外（by look）・unsure は今までどおり
     A（型番一致）・B（モデル名一致）は AI に見せず、AI が「合わない」と言っても除外しない（2026-12-17）
  d) キャッシュ（2回目は AI を呼ばない・見分けるポイントが変われば聞き直す）・件数の上限
  e) 精度優先は Claude、失敗したら Mac内AI。無料は Claude を呼ばない
  f) 見分けるポイントで判定した候補には「画像で種類・形の確認」を重ねない
  g) 今まで捨てていた候補（look_only）: yes だけ C に入れ、それ以外は出さない
  h) 見分けるポイントが空のモデルは何もしない

  ./venv/bin/python tests/test_look_point.py      # 成功なら "OK" と出る
"""

import io
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import database  # noqa: E402
import image_judge  # noqa: E402
import local_inspector  # noqa: E402
import look_judge as lj  # noqa: E402
import model_learn as ml  # noqa: E402
import model_match as mm  # noqa: E402
import model_share  # noqa: E402
import photo_reader  # noqa: E402
from models import Deal, Item  # noqa: E402

POINT = "ボルデュック（リボンの帯が交差する）柄のTシャツ。色違い可"
E = {"id": "look-test01", "brand": "エルメス", "name": "Tシャツ(リボン柄)", "price": 30000,
     "photos": [{"file": "ref.jpg"}], "look_point": POINT, "words": ["エルメス Tシャツ"]}


def _jpeg() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 60), (120, 80, 40)).save(buf, format="JPEG")
    return buf.getvalue()


def _deal(n, tier, over=False, sim=0.5, look_only=False, img=True):
    url = f"https://x/{n}"
    it = Item(title=f"エルメス Tシャツ {n}", price=5000, url=url, source="yahoo_auctions",
              image_url=f"https://img/{n}.jpg" if img else "")
    d = Deal(item=it, keyword="k", mercari_avg_price=0, net_revenue=0, estimated_profit=0, roi_percent=0.0)
    d.free_info = {"registered": {"id": E["id"], "tier": tier, "over_cap": over, "similarity": sim}}
    if look_only:
        d.free_info["registered"]["look_only"] = True
    return d


class Env:
    """DB・写真・AI の呼び出しを差し替える。answers: 写真URL → AI の答え（None = 失敗）"""

    def __init__(self, answers, claude=None, ai_ok=True, precise_ok=False):
        self.answers, self.claude, self.ai_ok, self.precise_ok = answers, claude, ai_ok, precise_ok
        self.calls = {"local": [], "claude": []}
        self.tmp = tempfile.mkdtemp()
        self.systems = []

    def __enter__(self):
        ref = os.path.join(self.tmp, "ref.jpg")
        with open(ref, "wb") as f:
            f.write(_jpeg())
        self.saved = (database.DB_PATH, mm.photo_path, ml.ai_ok, photo_reader.download_bytes, image_judge.ask_compare,
                      local_inspector.chat, local_inspector.prepare_image, image_judge.encode, photo_reader.status, ml.image_check)
        database.DB_PATH = os.path.join(self.tmp, "t.db")
        mm.photo_path = lambda f: ref
        ml.ai_ok = lambda: self.ai_ok
        photo_reader.download_bytes = lambda url: url.encode()          # 写真の中身 = URL（どの候補か分かるように）
        local_inspector.prepare_image = lambda raw, edge: raw.decode() if raw and raw.startswith(b"https://") else "REF"
        image_judge.encode = lambda raw: (raw.decode() if raw and raw.startswith(b"https://") else "REF", 100) if raw else None
        photo_reader.status = lambda: (self.precise_ok, "")

        def fake_local(prompt, images, schema, model=None, system="", **kw):
            assert images[0] == "REF" and model == lj.free_model()
            self.systems.append(system)
            self.calls["local"].append(images[1])
            return self.answers.get(images[1])

        def fake_claude(ref_img, cand, system, schema, prompt):
            assert ref_img[0] == "REF" and schema is lj.SCHEMA
            self.calls["claude"].append(cand[0])
            return self.claude(cand[0]) if self.claude else None

        self.image_calls = []

        def fake_image_check(e, sh, cands, points, should_stop=None, on_step=None, mode="free"):
            self.image_calls.append([u for u, _ in cands])
            return {}
        local_inspector.chat = fake_local
        image_judge.ask_compare = fake_claude
        ml.image_check = fake_image_check
        image_judge.reset()
        lj.reset_stats()
        ml.reset_stats()
        return self

    def __exit__(self, *a):
        (database.DB_PATH, mm.photo_path, ml.ai_ok, photo_reader.download_bytes, image_judge.ask_compare,
         local_inspector.chat, local_inspector.prepare_image, image_judge.encode, photo_reader.status, ml.image_check) = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)


YES = {"verdict": "yes", "reason": "水色地に茶色のボルデュック柄"}
NO = {"verdict": "no", "reason": "無地のTシャツ"}
UNSURE = {"verdict": "unsure", "reason": "写真が小さい"}


def _reg(d):
    return d.free_info["registered"]


def test_entry_field_and_share():
    tmp = tempfile.mkdtemp()
    saved = mm.REG_PATH
    try:
        mm.REG_PATH = os.path.join(tmp, "model_registry.json")
        with open(mm.REG_PATH, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "entries": [{k: v for k, v in E.items() if k != "look_point"}]}, f, ensure_ascii=False)
        pub = mm.update_entry(E["id"], {"look_point": "  赤い\nバケットハット "})
        assert pub["look_point"] == "赤い バケットハット", pub
        assert mm.load()["entries"][0]["look_point"] == "赤い バケットハット"
        pub = mm.update_entry(E["id"], {"name": "Tシャツ"})                 # 欄が来なければ変えない
        assert pub["look_point"] == "赤い バケットハット"
        pub = mm.update_entry(E["id"], {"look_point": ""})                  # 空なら消す
        assert pub["look_point"] == "" and "look_point" not in mm.load()["entries"][0]
        try:
            mm.update_entry(E["id"], {"look_point": "あ" * 121})
            raise AssertionError("長すぎても通った")
        except ValueError as ex:
            assert "120文字" in str(ex)
    finally:
        mm.REG_PATH = saved
        shutil.rmtree(tmp, ignore_errors=True)
    # みんなで共有には送らない
    doc = json.loads(model_share._remote_doc(dict(E, created_at="", updated_at="")))
    assert "look_point" not in doc and doc["words"] == E["words"]


def test_share_merge_keeps_local_point():
    saved = mm.photo_path
    try:
        mm.photo_path = lambda f: "/x"
        local = dict(E, photos=[{"file": "ref.jpg", "fp": "x", "fp_version": mm.FP_VERSION}], created_at="")
        r = {"id": E["id"], "brand": "エルメス", "name": "Tシャツ", "query": "", "price": 30000, "photos": ["ref.jpg"],
             "created_at": "", "updated_at": "2099-01-01"}
        out = model_share._apply_remote(None, local, r)
        assert out["look_point"] == POINT
    finally:
        mm.photo_path = saved


def test_prompt_has_point_and_sleeve_rule():
    s = lj.build_system(E)
    assert POINT in s and "エルメス Tシャツ(リボン柄)" in s
    assert "sleeve length (short or long sleeves)" in s and "long-sleeve" in s and "colour" in s and "worn by a person" in s and "laid flat" in s
    assert "unless the feature above explicitly mentions them" in s and "different angles" in s


def test_apply_free():
    deals = [_deal("a", "A"), _deal("bb", "B"), _deal("c1", "C", sim=0.8), _deal("c2", "C", sim=0.76),
             _deal("b1", "C", sim=0.9), _deal("b2", "C", sim=0.85),
             _deal("lo1", "C", sim=0.3, look_only=True), _deal("lo2", "C", sim=0.2, look_only=True),
             _deal("over", "C", over=True)]
    ans = {"https://img/b1.jpg": YES, "https://img/b2.jpg": NO, "https://img/c1.jpg": UNSURE, "https://img/c2.jpg": None,
           "https://img/lo1.jpg": YES, "https://img/lo2.jpg": NO, "https://img/a.jpg": NO, "https://img/bb.jpg": NO}
    with Env(ans) as env:
        n = lj.apply(E, deals, {})
        # A・B・上限超えは見ない。順番は C（似ている度の高い順）→ 今まで捨てていた候補
        assert env.calls["local"] == ["https://img/b1.jpg", "https://img/b2.jpg", "https://img/c1.jpg", "https://img/c2.jpg",
                                      "https://img/lo1.jpg", "https://img/lo2.jpg"], env.calls
        assert n == 5 and POINT in env.systems[0]
        by = {d.item.url.rsplit("/", 1)[1]: d for d in deals}
        assert _reg(by["b1"])["look"] == YES and not _reg(by["b1"]).get("excluded")
        ex = _reg(by["b2"])["excluded"]
        assert ex["by"] == "look" and ex["reason"] == "見分けるポイントに合わないため（AI: 無地のTシャツ）", ex
        assert _reg(by["c1"])["look"]["verdict"] == "unsure" and not _reg(by["c1"]).get("excluded")
        assert "look" not in _reg(by["c2"])                                  # 失敗 → 今までのルール
        assert "look" not in _reg(by["a"]) and "look" not in _reg(by["over"]) and "look" not in _reg(by["bb"])
        assert not _reg(by["a"]).get("excluded") and not _reg(by["bb"]).get("excluded")
        assert lj.stats["yes"] == 2 and lj.stats["no"] == 2 and lj.stats["unsure"] == 1 and lj.stats["failed"] == 1
        # 2回目は保存済み（AI を呼ばない）
        deals2 = [_deal("b1", "C"), _deal("b2", "C")]
        lj.apply(E, deals2, {})
        assert len(env.calls["local"]) == 6 and _reg(deals2[1])["excluded"]["by"] == "look"
        # 見分けるポイントが変われば聞き直す
        lj.apply(dict(E, look_point="赤いバケットハット"), [_deal("b1", "C")], {})
        assert len(env.calls["local"]) == 7


def test_max_and_switch():
    with Env({}) as env:
        deals = [_deal(f"c{i}", "C", sim=0.9 - i / 100) for i in range(5)] + [_deal("b", "B")]
        lj.apply(E, deals, {"model_look_max": 2})
        assert env.calls["local"] == ["https://img/c0.jpg", "https://img/c1.jpg"] and lj.stats["skipped_over_max"] == 3
        lj.apply(E, deals, {"model_look_check": False})                    # 止める設定
        assert len(env.calls["local"]) == 2
        lj.apply(dict(E, look_point=""), deals, {})                         # 見分けるポイントが空 → 何もしない
        assert len(env.calls["local"]) == 2
    assert lj.DEFAULT_MAX == 150 and lj.max_of({}) == 150


def test_a_b_never_excluded():
    """A（型番一致）・B（モデル名一致）は AI に見せない。AI が「合わない」と言う写真でも除外せず、その段のまま（2026-12-17）"""
    with Env({"https://img/a.jpg": NO, "https://img/b.jpg": NO, "https://img/c.jpg": NO}) as env:
        deals = [_deal("a", "A"), _deal("b", "B"), _deal("c", "C")]
        n = lj.apply(E, deals, {})
        assert env.calls["local"] == ["https://img/c.jpg"] and n == 1
        a, b, c = (_reg(d) for d in deals)
        assert a["tier"] == "A" and not a.get("excluded") and "look" not in a
        assert b["tier"] == "B" and not b.get("excluded") and "look" not in b
        assert c["excluded"]["by"] == "look"
        # A・B だけなら AI を呼ばない
        assert lj.apply(E, [_deal("a", "A"), _deal("b", "B")], {}) == 0 and len(env.calls["local"]) == 1
    # 念のため: A・B が判定の対象に入ってしまっても「合わない」で除外しない
    saved = lj.targets_of
    try:
        lj.targets_of = lambda deals, rights=None: list(deals)
        with Env({"https://img/a.jpg": NO, "https://img/b.jpg": NO}):
            deals = [_deal("a", "A"), _deal("b", "B")]
            lj.apply(E, deals, {})
            assert all(not _reg(d).get("excluded") for d in deals)
            assert _reg(deals[0])["tier"] == "A" and _reg(deals[1])["tier"] == "B"
    finally:
        lj.targets_of = saved


def test_precise_and_fallback():
    def claude(img):
        return YES if img.endswith("b1.jpg") else None      # b2 は API の失敗
    with Env({"https://img/b2.jpg": NO}, claude=claude, precise_ok=True) as env:
        deals = [_deal("b1", "C", sim=0.9), _deal("b2", "C", sim=0.8)]
        lj.apply(E, deals, {"image_mode": "precise"})
        assert env.calls["claude"] == ["https://img/b1.jpg", "https://img/b2.jpg"]
        assert env.calls["local"] == ["https://img/b2.jpg"]                 # 失敗した件だけ Mac内AI
        assert _reg(deals[0])["look"]["verdict"] == "yes" and _reg(deals[1])["excluded"]["by"] == "look"
        assert image_judge.stats["fallback"] == 1
    # 無料: Claude は呼ばない
    with Env({"https://img/b1.jpg": YES}, claude=lambda i: NO, precise_ok=True) as env:
        lj.apply(E, [_deal("b1", "C")], {"image_mode": "free"})
        assert env.calls["claude"] == [] and env.calls["local"] == ["https://img/b1.jpg"]


def test_model_learn_skips_shape_check_for_judged():
    tmp = tempfile.mkdtemp()
    saved = (mm.REG_PATH, mm.FEEDBACK_PATH, ml.LEARN_DIR)
    try:
        mm.REG_PATH = os.path.join(tmp, "model_registry.json")
        mm.FEEDBACK_PATH = os.path.join(tmp, "model_feedback.json")
        ml.LEARN_DIR = os.path.join(tmp, "learn")
        with open(mm.REG_PATH, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "entries": [E]}, f, ensure_ascii=False)
        with Env({"https://img/b1.jpg": YES, "https://img/c1.jpg": UNSURE}) as env:
            deals = [_deal("b1", "C", sim=0.81), _deal("c1", "C", sim=0.8), _deal("c2", "C", sim=0.79),
                     _deal("lo", "C", sim=0.1, look_only=True)]
            ml.apply(dict(E), deals, {}, {})
            # c2 は AI の答えが無い → 今までどおり画像で種類・形を確認する。判定したもの・look_only は確認しない
            assert env.image_calls == [["https://x/c2"]], env.image_calls
    finally:
        mm.REG_PATH, mm.FEEDBACK_PATH, ml.LEARN_DIR = saved
        shutil.rmtree(tmp, ignore_errors=True)


def test_settle_look_only():
    lj.reset_stats()
    mm.stats["cand_C"] = 0
    yes = _deal("y", "C", sim=0.2, look_only=True)
    _reg(yes)["look"] = YES
    no = _deal("n", "C", sim=0.2, look_only=True)
    _reg(no)["look"] = NO
    _reg(no)["excluded"] = {"reason": "x", "by": "look", "text": ""}
    uns = _deal("u", "C", sim=0.2, look_only=True)
    _reg(uns)["look"] = UNSURE
    none = _deal("z", "C", sim=0.2, look_only=True)
    keep = _deal("b", "B")
    counts = {"A": 0, "B": 1, "C": 0}

    class Live:
        def __init__(self):
            self.got = []

        def deal(self, d):
            self.got.append(d.item.url)
    live = Live()
    out = mm._settle_look_only([keep, yes, no, uns, none], counts, live)
    assert [d.item.url for d in out] == ["https://x/b", "https://x/y"]
    assert counts == {"A": 0, "B": 1, "C": 1} and "look_only" not in _reg(yes) and _reg(yes)["tier"] == "C"
    assert live.got == ["https://x/y"] and lj.stats["dropped"] == 3 and mm.stats["cand_C"] == 1


def test_scan_words_flow():
    """_scan_words の中: 似ている度が weak 未満の候補も見分けるポイントで「合う」なら C に入り、件数も合う"""
    import time as _time
    from types import SimpleNamespace
    titles = {"b": "エルメス ボルデュック Tシャツ", "hi": "エルメス Tシャツ 白", "lo_yes": "エルメス 長袖 カットソー",
              "lo_no": "エルメス Tシャツ 無地", "lo_over": "エルメス Tシャツ 高い", "a": "エルメス Tシャツ"}
    sims = {"b": 0.5, "hi": 0.8, "lo_yes": 0.3, "lo_no": 0.3, "lo_over": 0.3, "a": 0.3}
    price = {"lo_over": 99999}
    items = [Item(title=t, price=price.get(k, 3000), url=f"https://x/{k}", source="yahoo_auctions",
                  image_url=f"https://img/{k}.jpg") for k, t in titles.items() if k != "a"]

    def fake_apply(e, deals, descs, settings, step=None, should_stop=None):
        for d in deals:
            k = d.item.url.rsplit("/", 1)[1]
            r = d.free_info["registered"]
            if k in ("b", "lo_yes"):
                r["look"] = YES
            elif k in ("hi", "lo_no"):
                r["look"] = NO
                r["excluded"] = {"reason": "x", "by": "look", "text": ""}
    scan_main = SimpleNamespace(
        source_fetchers=lambda *a: [("yahoo_auctions", lambda q: items)], SOURCE_LABELS={"yahoo_auctions": "ヤフオク"},
        fill_shopping_postage=lambda kept, s, st: kept, fetch_descriptions=lambda its, page, st: {})
    saved = (mm.sold_market, mm.buy_cap, mm.rejected_urls, mm.fill_shipping, mm._entry_vectors, mm._item_vectors,
             ml.example_vectors, ml.apply, _time.sleep, mm.similarity)
    try:
        mm.sold_market = lambda *a: {"base": 30000, "mean": 30000, "median": 30000, "n": 10, "enough": True, "source": "m"}
        mm.buy_cap = lambda mk, ratio: (15000, "test")
        mm.rejected_urls = lambda mid: set()
        mm.fill_shipping = lambda kept, cap, page, st=None: {it.url: (0, "込み", True) for it in kept}
        mm._entry_vectors = lambda e: [("ref.jpg", [1.0, 0.0])]
        mm._item_vectors = lambda its, st=None, cb=None: {it.url: [sims[it.url.rsplit("/", 1)[1]], 1.0] for it in its}
        ml.example_vectors = lambda mid: ([], [])
        ml.apply = fake_apply
        _time.sleep = lambda s: None
        mm.similarity = lambda v, rv: v[0]
        for k in ("tier_A", "tier_B", "tier_C", "cand_A", "cand_B", "cand_C", "searched", "titled", "compared", "desc_read"):
            mm.stats[k] = 0
        settings = {"mercari_commission_rate": 0.1, "assumed_shipping_cost": 800, "search_items_per_source": 50,
                    "model_match_strong": 0.8, "model_match_weak": 0.74}
        e = dict(E, words=["エルメス ボルデュック", "エルメス Tシャツ"])
        g = {"entries": [e], "brand": "エルメス", "words": True}
        lj.reset_stats()
        deals = mm._scan_words(None, g, settings, None, 1, 1, None, None, scan_main)
        got = {d.item.url.rsplit("/", 1)[1]: (_reg(d)["tier"], (_reg(d).get("excluded") or {}).get("by")) for d in deals}
        # b: B で合う / hi: 似ている C だが合わない → 除外に残す / lo_yes: 今まで捨てていた → C / lo_no・lo_over: 出さない
        assert got == {"b": ("B", None), "hi": ("C", "look"), "lo_yes": ("C", None)}, got
        assert mm.stats["tier_B"] == 1 and mm.stats["tier_C"] == 1, mm.stats
        assert all("look_only" not in _reg(d) for d in deals)
        # 見分けるポイントが空なら今までどおり（weak 未満は出さない）
        deals = mm._scan_words(None, {"entries": [dict(e, look_point="")], "brand": "エルメス", "words": True},
                               settings, None, 1, 1, None, None, scan_main)
        assert sorted(d.item.url.rsplit("/", 1)[1] for d in deals) == ["b", "hi"]
    finally:
        (mm.sold_market, mm.buy_cap, mm.rejected_urls, mm.fill_shipping, mm._entry_vectors, mm._item_vectors,
         ml.example_vectors, ml.apply, _time.sleep, mm.similarity) = saved


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("  ok", name)
    print("OK")
