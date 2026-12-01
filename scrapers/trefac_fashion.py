"""
トレファクファッション (trefac.jp/store/tcpsb) スクレイパー

- 相場算出には使えない（売却済みデータの取得手段がないため、仕入れ候補ソースとしてのみ機能）
- 検索URLに step=1（画面の「在庫あり」と同じ条件）を付け、売り切れを検索の段階で除く。
  カード側でも売り切れ（span.p-itemlist_soldout あり）はスキップする（二重の対策）
"""

import re
import time

import requests
from bs4 import BeautifulSoup

from models import Item

_SEARCH_URL = "https://www.trefac.jp/store/tcpsb/"
_MAX_PAGES = 3  # 1ページあたり約90件取得できるため、通常は1ページで count に達する
_PER_PAGE = 90


def _max_pages(count: int) -> int:
    """読むページ数の上限。取得件数が多い（〜300件）ときは足りる分まで増やす"""
    return max(_MAX_PAGES, -(-count // _PER_PAGE))
# 検索画面の「在庫あり」。指定なしは「在庫なし含む」（step=all）と同じ件数になり、在庫ありの後ろに
# 売り切れ（SOLD OUT）が並ぶ。2026-10 にログインなしで確認: 「タトラス」で指定なし 1,286件 → step=1 で 592件、
# 指定なしの 8ページ目は 90件すべて SOLD OUT、step=1 の最終ページ（7ページ目・52件）に SOLD OUT は 0件
_IN_STOCK_ONLY = {"step": 1}

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ja-JP,ja;q=0.9,en-US;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
}


def get_cheap_listings(
    keyword: str,
    max_price: int,
    min_price: int = 0,
    count: int = 40,
    exclude_words: list[str] | None = None,
    immediate_only: bool = False,
) -> list[Item]:
    """
    トレファクファッションで keyword を検索し、仕入れ候補を返す。

    Args:
        min_price: 最低価格（0 の場合は下限なし）
        exclude_words: 除外キーワードリスト（タイトル部分一致でクライアント側フィルタ）
        immediate_only: トレファクは全品固定価格のため未使用（受け取るだけで無視する）
    """
    ex_lower = [w.lower() for w in exclude_words] if exclude_words else []

    try:
        items: list[Item] = []
        max_pages = _max_pages(count)
        for page in range(1, max_pages + 1):
            params = {"srchword": keyword, **_IN_STOCK_ONLY}
            if page > 1:
                params["key"] = page
            resp = requests.get(_SEARCH_URL, params=params, headers=_HEADERS, timeout=15)
            resp.raise_for_status()

            page_items = _parse_page(resp.text, min_price, max_price, ex_lower)
            if not page_items:
                break
            items.extend(page_items)

            if len(items) >= count:
                break
            if page < max_pages:
                time.sleep(1)  # 丁寧なアクセス間隔（robots.txt上はSemrushBot限定の制限のみ）

        return items[:count]
    except Exception as e:
        print(f"[トレファク] 取得エラー ({keyword}): {e}")
        return []


def get_description(url: str) -> str | None:
    """商品詳細ページから説明文を取得する（タイトルに型番がない場合のフォールバック用）。
    説明文が空なら ''、取得エラー・ページ構造が想定外なら None（次回再取得）を返す。

    トレファクは自由記述の説明文がなく、商品詳細表（table.gddescription_detail:
    アイテム名・カラー・型番・素材・状態など）を説明文として扱う。「型番」欄に
    MTK20A4201 のような型番が入っていることが多い（2026-10時点で確認）。
    送料・コンディション等の表（gddescription_attr）は型番と無関係なので含めない。
    """
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")
        # 同じページの商品写真のURLも控えておく（get_image_urls で再取得せずに使う）
        imgs = _parse_images(soup)
        if imgs:
            _image_urls[url] = imgs
        # 送料（登録モデルの仕入れ上限に使う。「送料 ¥650（税込）」。同じページのついでに控える）
        m = re.search(r"送料\s*[¥￥]\s*([\d,]+)", soup.get_text(" ", strip=True))
        if m:
            _shipping[url] = int(m.group(1).replace(",", ""))
        el = soup.select_one(".gddescription_detail")
        return el.get_text("\n", strip=True) if el else None
    except Exception as e:
        print(f"[トレファク] 説明文取得エラー ({url}): {e}")
        return None


# 説明文の取得時に同じページから取った商品写真のURL（商品URL → 写真URLの一覧）。
# 写真から型番を読む機能（photo_reader）用
_image_urls: dict[str, list[str]] = {}
# 商品ページの送料（商品URL → 円）
_shipping: dict[str, int] = {}


def get_image_urls(url: str) -> list[str] | None:
    """商品写真のURL一覧（掲載順）を返す。説明文の取得で同じページを読んでいればそれを使う。
    取得エラー・ページ構造が想定外なら None。

    写真は a.gdimage_btn の img.gdimage_img（…/w500/<商品>_01_….jpeg）。/w500 を外すと原寸になる。
    ログインなしの requests で取得できることを確認済み（2026-10時点）。
    """
    if url in _image_urls:
        return _image_urls.pop(url)
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=15)
        resp.raise_for_status()
        return _parse_images(BeautifulSoup(resp.text, "lxml"))
    except Exception as e:
        print(f"[トレファク] 写真URL取得エラー ({url}): {e}")
        return None


def _parse_images(soup) -> list[str] | None:
    urls = [re.sub(r'/w\d+/', '/', im.get("src") or "") for im in soup.select("img.gdimage_img")]
    urls = [u if u.startswith("http") else "https://www.trefac.jp" + u for u in urls if u]
    return list(dict.fromkeys(urls)) or None


def _parse_page(
    html: str, min_price: int, max_price: int, ex_lower: list[str]
) -> list[Item]:
    soup = BeautifulSoup(html, "lxml")
    items = []
    for li in soup.select("li.p-itemlist_item"):
        item = _parse_card(li, min_price, max_price, ex_lower)
        if item:
            items.append(item)
    return items


def _parse_card(li, min_price: int, max_price: int, ex_lower: list[str]):
    # 売り切れカード（写真に "SOLD OUT" の span.p-itemlist_soldout）はスキップ。
    # 価格は表示されている（2026-10時点で確認）ので、価格の有無ではなくこの印で判定する
    if li.select_one("span.p-itemlist_soldout"):
        return None

    img = li.select_one("img[alt]")
    if not img:
        return None
    title = img.get("alt", "").strip()
    if not title:
        return None

    a = li.select_one("a.p-itemlist_btn[href]")
    if not a:
        return None
    url = a.get("href", "")
    if not url:
        return None

    price_el = li.select_one("p.p-price2_a") or li.select_one("p.p-price2_b")
    price = _parse_price_text(price_el.get_text()) if price_el else None
    if price is None:
        return None

    if price > max_price:
        return None
    if min_price > 0 and price < min_price:
        return None

    if ex_lower and any(w in title.lower() for w in ex_lower):
        return None

    image_url = img.get("src") or None

    return Item(
        title=title,
        price=price,
        url=url,
        source="trefac",
        image_url=image_url,
    )


def _parse_price_text(text: str):
    nums = re.sub(r"[^\d]", "", text)
    return int(nums) if nums else None
