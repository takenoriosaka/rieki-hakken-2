"""
Yahoo!フリマ（旧PayPayフリマ, paypayfleamarket.yahoo.co.jp）スクレイパー

- 相場算出には使えない設計に統一（?sold=1 で売却済みデータも取得可能だが、
  今回は既存設計に合わせ仕入れ候補ソースとしてのみ実装し、相場算出への活用はスコープ外）
- ページ内の __NEXT_DATA__ (Next.js の初期stateを含むJSON) から検索結果を抽出する
"""

import json
import re
import time
import urllib.parse

import requests

from models import Item

_SEARCH_URL_BASE = "https://paypayfleamarket.yahoo.co.jp/search/"
# 検索結果は1ページ100件。?page=2 で次の100件（2026-11 ログインなしで確認）。取得件数の上限 300件ぶん
_PER_PAGE = 100
_MAX_PAGES = 3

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

_ITEM_URL = "https://paypayfleamarket.yahoo.co.jp/item/{}"


def item_url(item_id: str) -> str:
    """商品ID（z＋数字9桁、例: z703369578）から商品ページのURLを作る。
    ヤフオクの検索結果に混ざる Yahoo!フリマ出品（yahoo_auctions）も同じURLにして重複除去を効かせる。"""
    return _ITEM_URL.format(item_id)


def is_item_url(url: str) -> bool:
    return (url or "").startswith(_ITEM_URL.format(""))


# 直前の検索の結果（0 = 正常、429 等 = HTTP のエラー番号、-1 = その他のエラー）。呼び出し側が混雑（429）で間を空けるのに使う
last_status = 0

_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S
)


def get_cheap_listings(
    keyword: str,
    max_price: int,
    min_price: int = 0,
    count: int = 40,
    exclude_words: list[str] | None = None,
    immediate_only: bool = False,
) -> list[Item]:
    """
    Yahoo!フリマ（旧PayPayフリマ）で keyword を検索し、仕入れ候補を返す。

    Args:
        min_price: 最低価格（0 の場合は下限なし）
        exclude_words: 除外キーワードリスト（タイトル部分一致でクライアント側フィルタ）
        immediate_only: 全品固定価格のため未使用（受け取るだけで無視する）
        count: 1ページ100件。足りないときは ?page=2, 3 … を読み（最大 _MAX_PAGES ページ）、先頭 count 件に切り詰める
    """
    global last_status
    last_status = 0
    ex_lower = [w.lower() for w in exclude_words] if exclude_words else []

    items: list[Item] = []
    try:
        url = _SEARCH_URL_BASE + urllib.parse.quote(keyword, safe="")
        seen: set[str] = set()
        for page in range(1, _MAX_PAGES + 1):
            resp = requests.get(url, headers=_HEADERS, params={"page": page} if page > 1 else None, timeout=15)
            resp.raise_for_status()

            raw_items = _extract_items(resp.text)
            if not raw_items:
                break
            new = 0
            for raw in raw_items:
                item = _parse_item(raw, min_price, max_price, ex_lower)
                if item and item.url not in seen:
                    seen.add(item.url)
                    items.append(item)
                    new += 1
            # 必要数に達した・最後のページ（100件未満）・新しい出品が無い → 打ち切り
            if len(items) >= count or len(raw_items) < _PER_PAGE or not new:
                break
            time.sleep(1)   # ページの間は1秒空ける（他の仕入れ先と同じ）

        return items[:count]
    except Exception as e:
        resp_ = getattr(e, "response", None)
        last_status = getattr(resp_, "status_code", None) or -1
        print(f"[Yahoo!フリマ] 取得エラー ({keyword}): {e}")
        return []


# 商品ページ（説明文・写真URL）を続けて取るときの間隔（秒）。本来の Yahoo!フリマ（yahoo_flea）も、ヤフオクの検索結果に混ざる
# フリマ出品（URL が paypayfleamarket.yahoo.co.jp）も、説明文も写真URLもこの1か所の値を使う（main.DESCRIPTION_FETCHERS /
# IMAGE_FETCHERS の yahoo_flea → main._wait_turn）。2026-12-16: 1秒でも 429 が 2,473件中286件出たので 1 → 2秒に。
ITEM_INTERVAL = 2

# 説明文の取得で 429（混雑）が返ったら _RETRY_WAIT 秒待って1回だけ再試行する（2026-12-16）。
# 再試行しても 429 の失敗が連続 _GIVE_UP_AFTER 回続いたら、以降は再試行しない（毎回10秒待ち続けないように）。
# 1回でも取得できたらリセット。スキャン開始時にも reset_retry_state() でリセットする（yahoo_auctions._get と同じ考え方）。
_RETRY_WAIT = 10
_GIVE_UP_AFTER = 3
_consecutive_429 = 0


def reset_retry_state() -> None:
    """スキャン開始時に呼ぶ（前回スキャンで再試行を打ち切った状態を持ち越さない）。"""
    global _consecutive_429
    _consecutive_429 = 0


def _get_item_page(url: str) -> requests.Response:
    """商品ページを GET する。429 なら（打ち切り中でなければ）_RETRY_WAIT 秒待って1回だけ再試行。失敗は例外"""
    global _consecutive_429
    resp = requests.get(url, headers=_HEADERS, timeout=15)
    if resp.status_code == 429 and _consecutive_429 < _GIVE_UP_AFTER:
        print(f"[Yahoo!フリマ] 混雑（429）→ {_RETRY_WAIT}秒後に1回だけ再試行 ({url})")
        time.sleep(_RETRY_WAIT)
        resp = requests.get(url, headers=_HEADERS, timeout=15)
    if resp.status_code == 429:
        _consecutive_429 += 1
    resp.raise_for_status()
    _consecutive_429 = 0
    return resp


def get_description(url: str) -> str | None:
    """商品詳細ページから説明文を取得する（タイトルに型番がない場合のフォールバック用）。
    説明文が空なら ''、取得エラー・ページ構造が想定外なら None（次回再取得）を返す。

    検索ページと同じく __NEXT_DATA__ の JSON にあり、パスは
    props.initialState.itemsState.items.item.description（2026-10時点で確認）。
    """
    try:
        resp = _get_item_page(url)
        item = _item_json(resp.text)
        if item is None:
            return None
        # 同じページの商品写真のURLも控えておく（get_image_urls で再取得せずに使う）
        imgs = _parse_images(item)
        if imgs:
            _image_urls[url] = imgs
        desc = item.get("description")
        return desc.strip() if isinstance(desc, str) else None
    except Exception as e:
        print(f"[Yahoo!フリマ] 説明文取得エラー ({url}): {e}")
        return None


def is_ended(url: str) -> bool:
    """商品ページを取得し、もう買えない（売り切れ・公開停止・削除済み）か判定する。取得失敗時は False（表示は継続）。

    商品の状態は __NEXT_DATA__ の item.status（出品中は "OPEN"。2026-10時点で確認）。
    404（ページが無い）は削除済みとして終了扱い。
    """
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=15)
        if resp.status_code == 404:
            return True
        resp.raise_for_status()
        item = _item_json(resp.text)
        status = (item or {}).get("status")
        if not status:
            return False   # 構造が想定外なら判定しない（表示は継続）
        return status != "OPEN"
    except Exception as e:
        print(f"[Yahoo!フリマ] 終了判定エラー ({url}): {e}")
        return False


# 説明文の取得時に同じページから取った商品写真のURL（商品URL → 写真URLの一覧）。
# 写真から型番を読む機能（photo_reader）用
_image_urls: dict[str, list[str]] = {}


def get_image_urls(url: str) -> list[str] | None:
    """商品写真のURL一覧（掲載順）を返す。説明文の取得で同じページを読んでいればそれを使う。
    取得エラー・ページ構造が想定外なら None。

    写真は説明文と同じ __NEXT_DATA__ の item.images[].url（原寸。i-img1200x1200-… 等）にある
    （2026-10時点で確認）。
    """
    if url in _image_urls:
        return _image_urls.pop(url)
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=15)
        resp.raise_for_status()
        item = _item_json(resp.text)
        return _parse_images(item) if item is not None else None
    except Exception as e:
        print(f"[Yahoo!フリマ] 写真URL取得エラー ({url}): {e}")
        return None


def _item_json(html: str) -> dict | None:
    """商品ページの __NEXT_DATA__ から商品の JSON（props.initialState.itemsState.items.item）を取り出す。"""
    match = _NEXT_DATA_RE.search(html)
    if not match:
        return None
    return (
        json.loads(match.group(1))
        .get("props", {})
        .get("initialState", {})
        .get("itemsState", {})
        .get("items", {})
        .get("item", {})
    )


def _parse_images(item: dict) -> list[str] | None:
    imgs = item.get("images")
    if not isinstance(imgs, list):
        return None
    urls = [d.get("url") for d in imgs if isinstance(d, dict) and d.get("url")]
    return list(dict.fromkeys(urls)) or None


def _extract_items(html: str):
    """__NEXT_DATA__ の JSON から検索結果アイテム一覧を取り出す。構造が想定外なら None を返す。"""
    match = _NEXT_DATA_RE.search(html)
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
        return (
            data.get("props", {})
            .get("initialState", {})
            .get("searchState", {})
            .get("search", {})
            .get("result", {})
            .get("items", [])
        )
    except Exception:
        return None


def _parse_item(raw: dict, min_price: int, max_price: int, ex_lower: list[str]):
    if raw.get("itemStatus") != "OPEN":
        return None

    title = raw.get("title")
    if not title:
        return None

    price = raw.get("price")
    if not isinstance(price, int) or price <= 0:
        return None
    if price > max_price:
        return None
    if min_price > 0 and price < min_price:
        return None

    if ex_lower and any(w in title.lower() for w in ex_lower):
        return None

    item_id = raw.get("id")
    if not item_id:
        return None
    url = item_url(item_id)

    return Item(
        title=title,
        price=price,
        url=url,
        source="yahoo_flea",
        image_url=raw.get("thumbnailImageUrl"),
        category=_category_names(raw),
    )


def _category_names(raw: dict) -> list | None:
    """検索結果の category.path（例: shopping > ファッション > メンズファッション > ジャケット > ダウンベスト）の名前の並び"""
    cat = raw.get("category")
    path = cat.get("path") if isinstance(cat, dict) else None
    if not isinstance(path, list):
        return None
    names = [str(p.get("name") or "") for p in path if isinstance(p, dict) and p.get("name")]
    names = [n for n in names if n != "shopping"]
    return names or None
