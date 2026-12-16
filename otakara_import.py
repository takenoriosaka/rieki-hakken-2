"""
お宝図鑑（アパレルお宝図鑑・rieki-shohin-share）の投稿からモデル登録を作る（2026-12-12 追加。オーナー専用）。

- 投稿は Upstash Redis のハッシュ `rieki:posts`（id -> 投稿の JSON）。**読み取り専用トークン**で HGETALL だけ送る
  （書き込み系のコマンドは送らない。送れるコマンドは _READ_COMMANDS だけ）。
- 設定は `.env.otakara`（git 管理外。.gitignore の `.env.*`）に
    KV_REST_API_URL="https://…upstash.io"
    KV_REST_API_READ_ONLY_TOKEN="…"
  が無ければ何もしない（画面にボタンも出ない＝仲間の Mac では出ない）。`.rieki_friend_mode` がある Mac でも出さない。
- 対象は 投稿日（postedAt。JST の日付）が SINCE 以降で、まだ取り込んでいない投稿。取り込んだ投稿 ID は
  model_registry.json の `otakara_imported`（投稿ID -> {model_id, at}）に記録し、二重に登録しない（後でモデルを消しても入れ直さない）。
- 投稿1件 → モデル1件（「探す」オフ）。ブランド = 投稿のブランド、相場 = 販売価格、写真 = 売れた商品の写真（無ければ仕入れの写真）。
  モデル名・検索ワードは Mac 内 AI（Ollama。local_inspector と同じモデル。無料）で作り、検索ワードのルール（clean_words）で整える。
  AI が使えないときは ジャンルから簡単に作る。
- 書き込む前に model_registry.json の控え（model_registry.json.bak-<日時>-otakara）を作る。

  ./venv/bin/python otakara_import.py --dry-run   # 対象の投稿を表示するだけ（登録しない）
  ./venv/bin/python otakara_import.py             # 取り込む（画面の「お宝図鑑から取り込む」と同じ）
"""

import json
import os
import re
import shutil
import threading
import unicodedata
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, ".env.otakara")
FRIEND_MARKER = os.path.join(BASE_DIR, ".rieki_friend_mode")
POSTS_KEY = "rieki:posts"
SINCE = "2026-12-06"            # この日（JST）以降の投稿だけ取り込む（それより前はシートから登録済み）
STATE_KEY = "otakara_imported"  # model_registry.json の中の取り込み済みの記録
_READ_COMMANDS = {"HGETALL"}    # 送ってよいコマンド（読み取りだけ）
_PHOTO_MAX = 15 * 1024 * 1024
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
_JST = timezone(timedelta(hours=9))
_run_lock = threading.Lock()


# ── 設定 ─────────────────────────────────────────

def load_config(path: str | None = None) -> dict:
    """.env.otakara（KEY=VALUE。値の前後の " ' は外す）→ {"url", "token"}。無い・足りなければ {}"""
    vals = {}
    try:
        with open(path or CONFIG_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                if k.startswith("export "):
                    k = k[7:].strip()
                vals[k] = v.strip().strip('"').strip("'")
    except OSError:
        return {}
    url = vals.get("KV_REST_API_URL") or vals.get("UPSTASH_REDIS_REST_URL") or ""
    token = vals.get("KV_REST_API_READ_ONLY_TOKEN") or ""
    if not url.startswith("https://") or not token:
        return {}
    return {"url": url.rstrip("/"), "token": token}


def enabled() -> bool:
    """この Mac で「お宝図鑑から取り込む」を出すか（設定があり、仲間の Mac でない）"""
    return not os.path.exists(FRIEND_MARKER) and bool(load_config())


# ── お宝図鑑の投稿を読む（読み取りだけ） ─────────────────────────

def _redis_read(cfg: dict, command: str, key: str):
    cmd = command.upper()
    if cmd not in _READ_COMMANDS:
        raise ValueError(f"読み取り以外のコマンドは送りません（{command}）")
    if not key.startswith("rieki:"):
        raise ValueError("お宝図鑑のキー（rieki:）以外は読みません")
    import requests
    from urllib.parse import quote
    r = requests.get(f"{cfg['url']}/{cmd.lower()}/{quote(key, safe='')}",
                     headers={"Authorization": f"Bearer {cfg['token']}"}, timeout=20)
    if r.status_code in (401, 403):
        raise RuntimeError("お宝図鑑のデータを読めませんでした（読み取り用のトークンが違うか、期限切れです）")
    r.raise_for_status()
    data = r.json()
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(f"お宝図鑑のデータを読めませんでした（{data['error']}）")
    return data.get("result") if isinstance(data, dict) else None


def hash_to_map(raw) -> dict:
    """HGETALL の結果（[field, value, ...] の平らな配列、または dict）→ {field: value}"""
    if not raw:
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    out = {}
    for i in range(0, len(raw) - 1, 2):
        out[str(raw[i])] = raw[i + 1]
    return out


def parse_posts(raw) -> list[dict]:
    out = []
    for pid, v in hash_to_map(raw).items():
        try:
            p = json.loads(v) if isinstance(v, str) else v
        except ValueError:
            continue
        if isinstance(p, dict):
            p.setdefault("id", pid)
            out.append(p)
    return out


def fetch_posts(cfg: dict | None = None) -> list[dict]:
    cfg = cfg or load_config()
    if not cfg:
        raise RuntimeError("お宝図鑑の読み取り設定（.env.otakara）がありません")
    return parse_posts(_redis_read(cfg, "HGETALL", POSTS_KEY))


# ── 対象の投稿 ─────────────────────────────────────

def posted_date(p: dict) -> str:
    """投稿日（JST の YYYY-MM-DD）。読めなければ ''。時刻つき（ISO）なら JST に直す"""
    s = str(p.get("postedAt") or "").strip()
    if "T" in s:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if d.tzinfo:
                d = d.astimezone(_JST)
            return d.strftime("%Y-%m-%d")
        except ValueError:
            pass
    m = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    return f"{int(m[1]):04d}-{int(m[2]):02d}-{int(m[3]):02d}" if m else ""


def select_targets(posts: list[dict], imported: dict, since: str = SINCE) -> tuple[list[dict], list[dict]]:
    """(取り込む投稿, 飛ばした投稿 [{post, reason}])。SINCE より前の投稿は飛ばした方にも入れない"""
    targets, skipped = [], []
    for p in sorted(posts, key=lambda x: (posted_date(x), str(x.get("id")))):
        d = posted_date(p)
        if not d or d < since:
            continue
        pid = str(p.get("id") or "")
        if not pid:
            continue
        if pid in imported:
            skipped.append({"post": p, "reason": "取り込み済み"})
        elif p.get("duplicateOf"):
            skipped.append({"post": p, "reason": "ほかの投稿と同じ（重複）"})
        elif not str(p.get("brand") or "").strip():
            skipped.append({"post": p, "reason": "ブランドが空"})
        elif not isinstance(p.get("salePrice"), (int, float)) or p["salePrice"] < 500:
            skipped.append({"post": p, "reason": "販売価格がない（500円未満）"})
        else:
            targets.append(p)
    return targets, skipped


# ── 写真 ─────────────────────────────────────────

def _urls(v) -> list[str]:
    if isinstance(v, str):
        return [u for u in re.split(r"[\s,、]+", v) if u]
    if isinstance(v, list):
        return [u.strip() for u in v if isinstance(u, str) and u.strip()]
    return []


def photo_candidates(p: dict) -> list[tuple[str, str]]:
    """[(種類, URL)]。売れた商品（販売時）→ 仕入れ → その他 の順"""
    im = p.get("images") or {}
    out = []
    for label, key in (("売れた商品", "sale"), ("仕入れ", "purchase"), ("その他", "other")):
        out += [(label, u) for u in _urls(im.get(key)) if u.startswith("https://")]
    return out


_GYAZO_RE = re.compile(r"^https?://(?:i\.|www\.)?gyazo\.com/(?:thumb/[^/]+/)?([0-9a-f]{32})(?=[^0-9a-f]|$)", re.I)


def _download(url: str) -> bytes | None:
    import requests
    try:
        r = requests.get(url, headers={"User-Agent": _UA}, timeout=20)
        if r.status_code != 200 or not (r.headers.get("content-type") or "").startswith("image/"):
            return None
        return r.content if 0 < len(r.content) <= _PHOTO_MAX else None
    except Exception:
        return None


def download_photo(url: str) -> bytes | None:
    """投稿の写真URL（Gyazo のページURL、またはお宝図鑑にアップロードした写真の直接URL）→ 画像のバイト列"""
    m = _GYAZO_RE.match(url.strip())
    if not m:
        return _download(url)
    gid = m[1].lower()
    import requests
    try:
        j = requests.get("https://api.gyazo.com/api/oembed", params={"url": f"https://gyazo.com/{gid}"},
                         headers={"User-Agent": _UA}, timeout=10).json()
        ext = re.search(gid + r"(?:\.|-)(png|jpe?g|gif|webp)", str(j.get("url") or ""), re.I)
    except Exception:
        ext = None
    for e in ([ext[1].lower()] if ext else []) + ["jpg", "png"]:
        raw = _download(f"https://i.gyazo.com/{gid}.{e}")
        if raw:
            return raw
    return None


# ── 検索ワードのルール（ユーザー確定 2026-12-12） ─────────────────────
# ブランド名必須 / 色は入れない / 「ムッシュ」「デカ」は入れない / ライン名（ブラックレーベル等）は入れる / 柄・細部は無理に入れない / 「ファー」不可
# 追加（ユーザー確定 2026-12-12）: 性別（メンズ・レディース）と「ラインストーン」は入れない（性別はモデル名のカッコには入れてよい）
# 追加（ユーザー確定 2026-12-16）: 型番・モデル名が無ければ「ブランド ジャンル」の2語（カタカナ版・英字版）だけ（brand_genre_words）

_COLOR_WORDS = {
    "黒", "白", "赤", "青", "紺", "茶", "緑", "黄", "灰", "紫", "金", "銀", "桃", "橙",
    "ブラック", "ホワイト", "レッド", "ブルー", "ネイビー", "ブラウン", "グリーン", "イエロー", "グレー", "グレイ", "パープル",
    "ピンク", "オレンジ", "ベージュ", "キャメル", "カーキ", "アイボリー", "オフホワイト", "チャコール", "チャコールグレー",
    "ダークグレー", "ライトグレー", "ダークブラウン", "ワインレッド", "ボルドー", "ゴールド", "シルバー", "クリーム", "モカ",
    "ブラウン系", "ネイビー系", "オリーブ", "マスタード", "ミント", "ラベンダー", "サックス", "ターコイズ", "エンジ", "テラコッタ",
    "BLACK", "WHITE", "RED", "BLUE", "NAVY", "BROWN", "GREEN", "YELLOW", "GRAY", "GREY", "PINK", "BEIGE", "CAMEL", "KHAKI",
    "黒色", "白色", "赤色", "青色", "紺色", "茶色", "緑色", "黄色", "灰色", "紫色", "金色", "銀色",
}
_COLOR_RE = re.compile(r"^(?:" + "|".join(sorted((re.escape(w) for w in _COLOR_WORDS), key=len, reverse=True)) + r")(?:系|色)?$", re.I)
_LINE_JOIN = [(re.compile(r"ブラック\s+レーベル"), "ブラックレーベル"), (re.compile(r"ブルー\s+レーベル"), "ブルーレーベル"),
              (re.compile(r"ホワイト\s+レーベル"), "ホワイトレーベル"), (re.compile(r"BLACK\s+LABEL", re.I), "BLACK LABEL"),
              (re.compile(r"BLUE\s+LABEL", re.I), "BLUE LABEL")]
_FUR_RE = re.compile(r"(?<!ロー)(?<!ソ)(?<!ゴル)ファー")
_GENDER = r"(?:メンズ|レディース|レディス)"
_GENDER_RE = re.compile(r"^(?:" + _GENDER + r"|MEN['’]?S|LADIES|LADY['’]?S|WOMEN['’]?S)(?:用|向け|物|もの)?$", re.I)
_GENDER_AFFIX_RE = re.compile(r"^" + _GENDER + r"(?:用|向け|物)?(?=\S{2,})|(?<=\S{2})(?:用|向け)?" + _GENDER + r"$")
_DECOR_RE = re.compile(r"ラインストーン(?:付き|付|入り|入)?")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(s or ""))).strip()


def _squash(s: str) -> str:
    return re.sub(r"[\s\-_.・･ー〜~&＆'’]", "", unicodedata.normalize("NFKC", str(s or "")).upper())


def _drop_token(tok: str, keep: set[str] | None = None) -> str:
    """ルールで外す言葉なら ''、「デカロゴ」「ラインストーンロゴ」のような言葉は デカ・ラインストーン を外した形。
    keep（ブランドのつづりを _squash した形）に当たる言葉はそのまま（メンズビギ のようなブランド名を守る）"""
    t = tok.strip("()（）[]［］「」")
    if not t:
        return ""
    if keep and _squash(t) in keep:
        return tok
    if "BLACK LABEL" in t.upper() or "レーベル" in t:
        return tok
    if _COLOR_RE.match(t) or "ムッシュ" in t or _FUR_RE.search(t) or _GENDER_RE.match(t):
        return ""
    if _DECOR_RE.search(t) or _GENDER_AFFIX_RE.search(t):
        t = _GENDER_AFFIX_RE.sub("", _DECOR_RE.sub("", t)).strip("・ ")
        if len(t) < 2 or _GENDER_RE.match(t):
            return ""
        tok = t
    if t.startswith("デカ"):
        rest = t[2:]
        return rest if len(rest) >= 2 else ""
    return tok


def brand_spellings(brand: str) -> list[str]:
    """ブランドのつづり（ツールの表から。取れなければ投稿のブランドだけ）"""
    try:
        import model_match
        return model_match.brand_spellings({"brand": brand}, brand) or [brand]
    except Exception:
        return [brand]


# ── 2026-12-16（ユーザー確定）: 型番・モデル名（愛称）が無いモデルの検索ワードは「ブランド ジャンル」の2語だけ ──
# カタカナのブランド名の版と英字のブランド名の版の2つ（ジャンルはどちらも同じカタカナ。例「グッチ ブーツ」「GUCCI ブーツ」）。
# ライン名はブランド名として空白なしの1語で使う（英字は空白入りでよい）。英字が分からないブランドはカタカナ版だけ。
# 型番・モデル名がある検索ワードは今までどおり（下の clean_words の前半のルールだけ）。
LINE_BRANDS = {_squash(k): (k, v) for k, v in {
    "ジョルジオアルマーニ": "GIORGIO ARMANI", "エンポリオアルマーニ": "EMPORIO ARMANI",
    "バーバリーブラックレーベル": "BURBERRY BLACK LABEL", "バーバリーズ": "Burberrys", "バーバリーロンドン": "BURBERRY LONDON",
    "マッキントッシュフィロソフィー": "MACKINTOSH PHILOSOPHY", "ジャンニヴェルサーチ": "GIANNI VERSACE",
    "イヴサンローラン": "Yves Saint Laurent", "サンローラン": "SAINT LAURENT", "クリスチャンディオール": "Christian Dior",
    "ブラックレーベルクレストブリッジ": "", "ヴィヴィアンウエストウッドレッドレーベル": "", "ポールスミスブラックレーベル": "",
    "ポールスミスブリティッシュコレクション": "",
}.items()}
# ジャンルは一般的な言い方にする
_GENRE_SIMPLE = {_squash(k): v for k, v in {
    "セットアップスーツ": "スーツ", "スカートスーツ": "スーツ", "スリーピース": "スーツ", "スリーピーススーツ": "スーツ",
    "3ピーススーツ": "スーツ", "テーラードジャケット": "ジャケット", "ロングブーツ": "ブーツ", "ニットセーター": "ニット",
    "セーター": "ニット", "ロングコート": "コート",
}.items()}
_ITEM_RE = re.compile(r"(コート|ジャケット|スーツ|セットアップ|ブルゾン|ダウン|ベスト|ニット|カーディガン|ワンピース|スカート|パンツ|"
                      r"ブーツ|スニーカー|パンプス|シャツ|ブラウス|パーカー|バッグ|ハット|帽|ライダース|ジャンパー|スカジャン|"
                      r"ローファー|シューズ|サンダル|マフラー|ストール|傘|ベア|ぬいぐるみ|財布)$")


def simple_genre(g: str) -> str:
    """ジャンルを一般的な言い方に（テーラードジャケット → ジャケット）。空白は詰める"""
    g = _norm(g).replace(" ", "")
    return _GENRE_SIMPLE.get(_squash(g), g)


def _is_ascii(s: str) -> bool:
    return all(ord(c) < 128 for c in s)


def _brand_prefix(toks: list[str], kata: set[str], latin: dict[str, str]) -> tuple[str, int]:
    """言葉の頭のブランド名（ライン名を含む。空白で分かれていてもよい）→ (カタカナのブランド名、使った語の数)。
    英字のつづりはカタカナに直す（BURBERRY BLACK LABEL → バーバリーブラックレーベル）"""
    for i in range(min(4, len(toks)), 0, -1):
        sq = _squash("".join(toks[:i]))
        if sq in LINE_BRANDS:
            return LINE_BRANDS[sq][0], i
        if sq in kata:
            return "".join(toks[:i]), i
        if sq in latin:
            return latin[sq], i
    return "", 0


def _brand_en(kata_brand: str, brand: str, spell: list[str]) -> str:
    """カタカナのブランド名（ライン名）の英字のつづり。分からなければ ''"""
    sq = _squash(kata_brand)
    if sq in LINE_BRANDS:
        return LINE_BRANDS[sq][1]
    if sq != _squash(brand):
        return ""
    try:
        import free_research
        en = free_research.EN_QUERY.get(brand) or ""
    except Exception:
        en = ""
    if not en:
        en = next((x for x in spell if _is_ascii(x) and len(_squash(x)) >= 3), "")
    if not en:
        try:
            import my_list
            en = my_list.auto_name_en({"name": brand, "name_en": "", "aliases": []}) or ""
        except Exception:
            en = ""
    return en


def _generic_checker(spell: list[str]):
    """言葉が一般的（種類・色・素材・ライン名など。決め手にならない）か を見る関数。model_match の表を使う"""
    try:
        import model_match as mm
    except Exception:
        return lambda t: False, lambda t: False
    bw = {mm._squash(x) for x in spell if x}
    gs = mm._generic_sorted()
    return (lambda t: mm._squash(t) in mm._GENERIC_SQ or mm._is_generic_part(mm._squash(t), bw, gs)), mm.is_number_word


def brand_genre_words(cleaned: list[str], brand: str, spell: list[str], genre: str | None = None) -> list[str] | None:
    """型番・モデル名（一般的でない言葉）が無ければ「ブランド ジャンル」の2語（カタカナ版・英字版）を返す。あれば None（今のルールのまま）"""
    kata = {_squash(x) for x in spell if x and not _is_ascii(x) and len(_squash(x)) >= 2}
    latin = {_squash(x): brand for x in spell if x and _is_ascii(x) and len(_squash(x)) >= 2}
    latin.update({_squash(v): k for k, v in LINE_BRANDS.values() if v})
    is_generic, is_number = _generic_checker(spell)
    kata_brand, rest_kata = "", []
    for w in cleaned:
        toks = w.replace("\u00a0", " ").split(" ")
        kb, n = _brand_prefix(toks, kata, latin)
        rest = toks[n:]
        for t in rest:
            if not t or _squash(t) in kata or _squash(t) in latin:
                continue
            if is_number(t) or not is_generic(t):
                return None
        if kb and not kata_brand and rest:
            kata_brand, rest_kata = kb, rest
    if not kata_brand:
        kata_brand = brand
    g = simple_genre(genre or "")
    if not g:
        items = [t for t in rest_kata if _ITEM_RE.search(t)]
        g = simple_genre(items[-1] if items else (rest_kata[-1] if rest_kata else ""))
    if not g:
        return None
    out = [f"{kata_brand} {g}"]
    en = _brand_en(kata_brand, brand, spell)
    if en and _squash(en) != _squash(kata_brand):
        out.append(f"{en} {g}")
    return out


def clean_words(words, brand: str, spellings: list[str] | None = None, limit: int = 3, genre: str | None = None) -> list[str]:
    """AI が作った検索ワードをルールどおりに整える（色・ムッシュ・デカ・ファー・性別（メンズ/レディース）・ラインストーンを外し、
    ブランド名が無ければ頭に足す。外した結果同じになった言葉は1つにまとめる）。
    2026-12-16: 型番・モデル名・柄やシリーズの名前（一般的でない言葉）が1つも無ければ「ブランド ジャンル」の2語（カタカナ版・英字版）だけにする（brand_genre_words）"""
    spell = [s for s in (spellings or brand_spellings(brand)) if s]
    sq_spell = [_squash(s) for s in spell if len(_squash(s)) >= 2]
    keep = set(sq_spell)
    out, seen = [], set()
    for w in (words or []):
        s = _norm(w)
        for rx, rep in _LINE_JOIN:
            s = rx.sub(rep, s)
        s = re.sub(r"\b(BLACK|BLUE|WHITE) (LABEL)\b", "\\1\u00a0\\2", s, flags=re.I)   # 英字のライン名は1語のまま見る
        toks = [x for x in (_drop_token(t, keep) for t in s.split(" ")) if x]
        s = " ".join(toks).replace("\u00a0", " ")
        if not s:
            continue
        sq = _squash(s)
        if not any(b in sq for b in sq_spell) and not any(sq.startswith(k) for k in LINE_BRANDS):   # ライン名で始まればそのまま
            s = f"{brand} {s}"
        if _squash(s) in {_squash(b) for b in spell}:   # ブランド名だけの言葉は広すぎるので使わない
            continue
        if len(s) > 40:
            s = s[:40].rstrip()
        k = _squash(s)
        if k not in seen:
            seen.add(k)
            out.append(s)
    if out:          # 型番・モデル名の有無は全部の言葉で見る（3個までに切る前）
        bg = brand_genre_words(out, brand, spell, genre)
        if bg:
            return bg
    return out[:limit]


# ── モデル名・検索ワードを作る（Mac 内 AI） ─────────────────────────

_AI_SCHEMA = {
    "type": "object",
    "properties": {"name": {"type": "string"}, "words": {"type": "array", "items": {"type": "string"}}},
    "required": ["name", "words"],
}
_AI_SYSTEM = """あなたは古着転売の仕入れリサーチの補助です。売れた商品の情報から、登録用の「モデル名」と、メルカリ等で同じ商品を探す「検索ワード」を作ります。
モデル名: 「アイテム名(特徴・特徴)」の形。アイテム名は具体的な種類（ダウンコート、ステンカラーコート、テーラードジャケット、セットアップスーツ など）。カッコの中にライン名・素材・形・色など見分ける特徴を2〜3個。30文字以内。
検索ワード: モデルの愛称（ポリテアマ等）・型番・柄やシリーズの名前（ボルデュック・シマ・ケリー・ミニクーパー・シグネチャー等）が分からないときは「ブランド名 ジャンル」の2語だけを2つ（カタカナのブランド名の版と英字のブランド名の版。ジャンルはどちらも同じカタカナの一般的な言い方: スーツ・ジャケット・コート・トレンチコート・ブーツ・ニット 等）。
ライン名（ブラックレーベル、ジョルジオ、エンポリオ、バーバリーズ等）はブランド名として空白なしの1語にする（バーバリーブラックレーベル、ジョルジオアルマーニ）。名前の無い柄・素材・細部は入れない。
愛称・型番・柄やシリーズの名前が分かるときは「ブランド名 愛称」「英字のブランド名 愛称」「型番」「ブランド名 シリーズ名」など2〜3個。
検索ワードのルール: 必ずブランド名を入れる。色は入れない。性別（メンズ・レディース）は入れない（性別はモデル名のカッコに入れる）。「ムッシュ」「デカ」「ファー」は入れない。名前の無い柄や細かい装飾（ラインストーン等）は入れない。1つ20文字くらいまで。
JSON で答える。"""
_AI_EXAMPLES = """例:
入力: ブランド=バーバリー / ジャンル=コート / アイテム=ステンカラーコート / 性別=レディース / 商品名=バーバリーズ ステンカラーコート ベルト付き ベージュ
出力: {"name": "ステンカラーコート(バーバリーズ・ベルト付き・レディース)", "words": ["バーバリーズ ステンカラーコート", "Burberrys ステンカラーコート"]}
入力: ブランド=タトラス / ジャンル=ダウン・中綿 / アイテム=ダウンコート / 商品名=TATRAS ポリテアマ 黒 ダウンコート
出力: {"name": "ダウンコート(ポリテアマ)", "words": ["タトラス ポリテアマ", "TATRAS POLITEAMA"]}
入力: ブランド=モンクレール / ジャンル=トップス / アイテム=ニット / 商品名=モンクレール デカロゴ ニット 白
出力: {"name": "ニットセーター(デカロゴ・白)", "words": ["モンクレール ニット", "MONCLER ニット"]}"""


def post_summary(p: dict) -> str:
    """AI に渡す投稿の内容（1行ずつ）"""
    feats = p.get("features") or []
    rows = [
        ("ブランド", p.get("brand")),
        ("ジャンル", p.get("genreMajor") if p.get("genreMajor") != "その他" else (p.get("genreOther") or "その他")),
        ("アイテム", p.get("genre")),
        ("性別", p.get("gender")),
        ("商品名", p.get("title")),
        ("特徴", "、".join(str(f) for f in feats) if isinstance(feats, list) else feats),
        ("コツ・メモ", str(p.get("tips") or "")[:300]),
        ("元の文", str(p.get("originalText") or "")[:300]),
    ]
    return "\n".join(f"{k}: {_norm(v) if k not in ('コツ・メモ', '元の文') else str(v).strip()}" for k, v in rows if v)


def item_name(p: dict) -> str:
    """投稿のジャンルからアイテム名（AI が使えないとき用）"""
    g = _norm(p.get("genre"))
    if g:
        return g
    major = _norm(p.get("genreMajor"))
    if major == "その他":
        return _norm(p.get("genreOther")) or "その他"
    return {"ダウン・中綿": "ダウン", "セットアップ・スーツ": "スーツ", "小物・アクセサリー": "小物"}.get(major, major)


def ai_generate(p: dict) -> dict | None:
    """Mac 内 AI（Ollama）でモデル名・検索ワード → {"name", "words"}。使えなければ None"""
    try:
        import local_inspector
        if not (local_inspector.installed() and local_inspector.check_server(start=True)[0]):
            return None
        res = local_inspector.chat(f"{_AI_EXAMPLES}\n\n入力:\n{post_summary(p)}\n出力:", [], _AI_SCHEMA,
                                   system=_AI_SYSTEM, timeout=120, num_predict=300)
    except Exception:
        return None
    if not res or not isinstance(res.get("words"), list):
        return None
    return {"name": _norm(res.get("name")), "words": [str(w) for w in res["words"]]}


def _with_gender(name: str, gender: str) -> str:
    """性別（メンズ・レディース）が名前に無ければカッコの中に足す"""
    if gender not in ("メンズ", "レディース") or gender in name:
        return name
    m = re.match(r"^(.*)\((.*)\)$", name)
    return f"{m[1]}({m[2]}・{gender})" if m and m[2] else f"{name}({gender})"


def build_fields(p: dict, ai: dict | None) -> dict:
    """投稿（＋AI の答え）→ model_match.add_entry に渡す fields（探すオフ）"""
    brand = _norm(p.get("brand"))
    item = item_name(p)
    spell = brand_spellings(brand)
    name = _norm((ai or {}).get("name")).replace("（", "(").replace("）", ")")
    # モデル名にブランド名が入っていたら外す（ブランドは別の欄）
    for b in sorted(spell, key=len, reverse=True):
        if len(b) >= 2:
            name = re.sub(re.escape(b), "", name, flags=re.I).strip(" ・")
    if not name:
        name = item or "モデル"
    name = _with_gender(name, _norm(p.get("gender")))[:60]
    genre = _norm(p.get("genre")) or None          # 投稿のアイテム名（トレンチコート等）があればそれをジャンルに（2026-12-16）
    words = clean_words((ai or {}).get("words") or [], brand, spell, genre=genre)
    if not words:
        words = clean_words([f"{brand} {item}"], brand, spell, genre=genre)
    return {"brand": brand, "name": name, "query": "", "price": int(p["salePrice"]), "words": words, "enabled": False}


# ── 取り込み ─────────────────────────────────────

def imported_map() -> dict:
    import model_match
    return dict(model_match.load().get(STATE_KEY) or {})


def _record(post_id: str, model_id: str) -> None:
    import model_match
    with model_match._lock:
        data = model_match.load()
        data.setdefault(STATE_KEY, {})[post_id] = {"model_id": model_id, "at": datetime.now().isoformat(timespec="seconds")}
        model_match.save(data)


def backup_registry() -> str:
    import model_match
    if not os.path.exists(model_match.REG_PATH):
        return ""
    dst = f"{model_match.REG_PATH}.bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}-otakara"
    shutil.copy2(model_match.REG_PATH, dst)
    return dst


def _post_info(p: dict) -> dict:
    return {"post_id": str(p.get("id")), "posted": posted_date(p), "brand": _norm(p.get("brand")),
            "genre": " / ".join(x for x in (_norm(p.get("genreMajor")), _norm(p.get("genre"))) if x),
            "gender": _norm(p.get("gender")), "title": _norm(p.get("title")), "sale_price": p.get("salePrice")}


def run(dry_run: bool = False, posts: list[dict] | None = None, generate=None, download=None, push=None) -> dict:
    """お宝図鑑の SINCE 以降の投稿を取り込む。返り値は画面に出す結果
    {created: [...], skipped: [...], failed: [...], backup, since, ai}。posts/generate/download/push はテスト用の差し替え"""
    if not _run_lock.acquire(blocking=False):
        raise RuntimeError("いま取り込み中です。終わるまでお待ちください")
    try:
        import model_match
        if posts is None:
            posts = fetch_posts()
        targets, skipped = select_targets(posts, imported_map())
        out = {"since": SINCE, "total_posts": len(posts), "created": [], "failed": [], "backup": "", "ai": None,
               "targets": [_post_info(p) for p in targets],
               "skipped": [dict(_post_info(s["post"]), reason=s["reason"]) for s in skipped]}
        if dry_run or not targets:
            return out
        out["backup"] = os.path.basename(backup_registry())
        generate = generate or ai_generate
        download = download or download_photo
        ai_used = 0
        for p in targets:
            info = _post_info(p)
            try:
                ai = generate(p)
                ai_used += 1 if ai else 0
                fields = build_fields(p, ai)
                raw, photo_kind = None, ""
                for kind, url in photo_candidates(p):
                    raw = download(url)
                    if raw:
                        photo_kind = kind
                        break
                photos = [raw] if raw else []
                try:
                    e = model_match.add_entry(fields, photos, allow_no_photo=True)
                except ValueError:
                    if not photos:
                        raise
                    e = model_match.add_entry(fields, [], allow_no_photo=True)   # 写真が読めない形式なら写真なしで登録
                    photo_kind = ""
                _record(info["post_id"], e["id"])
                if push:
                    push(e["id"])
                out["created"].append(dict(info, model_id=e["id"], name=e["name"], words=e.get("words") or [],
                                           price=e["price"], photo=photo_kind, by_ai=bool(ai),
                                           category=(e.get("category") or {}).get("text", "")))
            except Exception as ex:
                out["failed"].append(dict(info, error=f"{type(ex).__name__}: {ex}"))
        out["ai"] = f"{ai_used}/{len(targets)}"
        return out
    finally:
        _run_lock.release()


def _print(res: dict) -> None:
    print(f"お宝図鑑の投稿 {res['total_posts']}件・{res['since']} 以降の取り込み対象 {len(res['targets'])}件")
    for t in res["targets"]:
        print(f"  対象: {t['posted']} {t['brand']} / {t['genre']} / ¥{t['sale_price']:,} （{t['post_id']}）")
    for s in res["skipped"]:
        print(f"  飛ばした: {s['posted']} {s['brand']} （{s['reason']}）")
    for c in res["created"]:
        print(f"  登録: {c['brand']} {c['name']} ¥{c['price']:,} 検索ワード={c['words']} 写真={c['photo'] or 'なし'} AI={'○' if c['by_ai'] else '×'}")
    for f in res["failed"]:
        print(f"  失敗: {f['brand']} {f['error']}")
    if res.get("backup"):
        print(f"  控え: {res['backup']}")


if __name__ == "__main__":
    import sys
    if not enabled():
        sys.exit("お宝図鑑の読み取り設定（.env.otakara）がありません")
    _print(run(dry_run="--dry-run" in sys.argv))
