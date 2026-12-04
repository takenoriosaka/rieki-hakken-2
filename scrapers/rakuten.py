"""
楽天市場（search.rakuten.co.jp）スクレイパー（2026-12-03 追加）

- 仕入れ候補ソース専用（相場はこれまでどおりメルカリの売り切れで出す）
- ログインなし・Cookie なし・API キーなしの普通の GET で、公開の検索結果ページ
  https://search.rakuten.co.jp/search/mall/<検索語>/?p=<ページ> を読む。
  ページの window.__INITIAL_STATE__（JSON）の state.data.ichibaSearch.items に1ページ45件の商品が入っている。
- robots.txt（2026-12-03 に確認）: 並び順（s）・価格の範囲（min / max）・件数（nitem）・絞り込み（filter）などのパラメータは禁止。
  使うのはページ番号（p）だけ。並びは楽天の標準（おすすめ順）なので、価格はこちらで絞る（上限より高い出品は捨てる）。
- 新品と中古が混ざる（中古は itemOptions.used=True / used_condition「中古品-良い」等）。全部取る。
  楽天の画面には「中古」の絞り込み（URL の used=1）があるが、使っていない（新品も仕入れ候補にするため）。
- 送料: shipping.price が 0 なら送料無料（送料無料ライン〔3,980円以上〕の店 shop39 で 3,980円未満の商品は分からない扱い）、
  正の数ならその送料（本州あて）。無い・分からないときは送料を入れず、呼び出し側の「分からない = ¥1,000（仮）」になる。
  送料が分かった出品は Item.price に送料を含め、shipping / base_price に分けて持つ（Yahoo!ショッピングと同じ形）。
- 売り切れ（isSoldOut）は除く。
- 混雑（429）やエラーのときは、その検索をやめてそこまでの結果を返す（他の仕入れ先は止めない）。
"""

import json
import re
import time
import urllib.parse

import requests

from models import Item

SOURCE = "rakuten"

_SEARCH_URL = "https://search.rakuten.co.jp/search/mall/{q}/"
_PER_PAGE = 45
_MAX_PAGES_CAP = 8          # 取得件数 300件でも 8ページ（360件）まで
_PAGE_INTERVAL = 2.0        # ページの間は2秒あける
_FREE_LINE = 3980           # 送料無料ライン（39ショップ）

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

_STATE_RE = re.compile(r"window\.__INITIAL_STATE__\s*=\s*")

# 直近の検索の HTTP ステータス（429 = 混雑）。呼び出し側のログ用
last_status = 0

# 検索結果から控えた写真のURL（商品URL → 写真URL一覧）。写真から型番を読む機能用
_image_urls: dict[str, list[str]] = {}


def _max_pages(count: int) -> int:
    return min(_MAX_PAGES_CAP, max(2, -(-count // _PER_PAGE) + 1))


def get_cheap_listings(
    keyword: str,
    max_price: int,
    min_price: int = 0,
    count: int = 40,
    exclude_words: list[str] | None = None,
    immediate_only: bool = False,
) -> list[Item]:
    """楽天市場で keyword を検索し、本体価格が min_price〜max_price の在庫ありの出品を返す（最大 count 件）"""
    global last_status
    last_status = 0
    ex_lower = [w.lower() for w in exclude_words] if exclude_words else []
    items: list[Item] = []
    seen: set[str] = set()
    max_pages = _max_pages(count)
    q = urllib.parse.quote(keyword.replace("/", " "), safe="")
    for page in range(1, max_pages + 1):
        url = _SEARCH_URL.format(q=q) + (f"?p={page}" if page > 1 else "")
        try:
            resp = requests.get(url, headers=_HEADERS, timeout=20)
            last_status = resp.status_code
            if resp.status_code == 429:
                print(f"[楽天市場] 混雑しています（429）。「{keyword}」の検索をここでやめます")
                break
            resp.raise_for_status()
            raw, total = _parse_state(resp.text)
        except Exception as e:
            print(f"[楽天市場] 取得エラー ({keyword} p{page}): {e}")
            break
        if not raw:
            break
        for it in raw:
            item = _to_item(it, min_price, max_price, ex_lower)
            if item and item.url not in seen:
                seen.add(item.url)
                items.append(item)
        if len(items) >= count or page * _PER_PAGE >= total:
            break
        time.sleep(_PAGE_INTERVAL)
    return items[:count]


def _parse_state(html: str) -> tuple[list[dict], int]:
    """検索結果ページ → (商品の一覧, 全件数)。形が違えば ValueError"""
    m = _STATE_RE.search(html)
    if not m:
        raise ValueError("検索結果のデータが見つかりません（ページの形が変わった可能性）")
    obj, _ = json.JSONDecoder().raw_decode(html[m.end():])
    search = ((obj.get("state") or {}).get("data") or {}).get("ichibaSearch") or {}
    items = search.get("items") or []
    total = int(((search.get("pagination") or {}).get("numFound")) or 0)
    return [x for x in items if isinstance(x, dict)], total


def _clean_url(url: str) -> str:
    # ?variantId=… などは同じ商品なので外す（重複を URL でまとめるため）
    return url.split("?", 1)[0] if url else url


def shipping_of(it: dict) -> int | None:
    """検索結果の1件 → 送料（円）。0 = 送料無料。分からなければ None"""
    sh = it.get("shipping") or {}
    fee = sh.get("price")
    if not isinstance(fee, (int, float)):
        return None
    fee = int(fee)
    if fee == 0:
        opts = it.get("itemOptions") or {}
        if opts.get("shop39") and int(it.get("price") or 0) < _FREE_LINE:
            return None      # 送料無料ラインに届かない（送料はかかるが金額は分からない）
        return 0
    return fee if fee > 0 else None


def _to_item(it: dict, min_price: int, max_price: int, ex_lower: list[str]) -> Item | None:
    if it.get("isSoldOut"):
        return None
    title = (it.get("name") or "").strip()
    url = _clean_url(it.get("url") or it.get("originalItemUrl") or "")
    try:
        price = int(it.get("price") or 0)
    except (TypeError, ValueError):
        return None
    if not title or not url.startswith("https://") or price <= 0:
        return None
    if price > max_price or (min_price > 0 and price < min_price):
        return None
    if ex_lower and any(w in title.lower() for w in ex_lower):
        return None
    imgs = []
    for im in it.get("images") or []:
        u = (im or {}).get("resizable_url") or ""
        u = u.replace("${width}x${height}", "500x500") if u else (im or {}).get("url") or ""
        if u:
            imgs.append(u)
    if imgs:
        _image_urls[url] = imgs
    ship = shipping_of(it)
    # ジャンル（検索結果は「メンズファッション > コート・ジャケット」程度の粗さ。ダウンジャケットとダウンベストは同じジャンルに入ることが多い）
    genres = [str((g or {}).get("name") or "") for g in (it.get("genres") or []) if isinstance(g, dict)]
    genres = [g for g in genres if g] or None
    item = Item(title=title, price=price, url=url, source=SOURCE, image_url=imgs[0] if imgs else None, category=genres)
    if ship is not None:
        item.base_price = price
        item.shipping = ship
        item.price = price + ship
    return item


def get_image_urls(url: str) -> list[str] | None:
    """検索結果で控えた写真のURL（商品ページは読まない）"""
    return _image_urls.get(url)
