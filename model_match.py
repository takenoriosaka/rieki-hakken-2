"""
モデル登録（写真と相場を自分で登録しておき、写真の見た目が同じ出品だけを探す）

「ブランド × ジャンル」の全体相場では、同じブランドのバッグでもモデルごとに値段が大きく違い、現実に合わない。
ここでは自分で モデルごとに「写真（1〜数枚）」と「相場（円）」を登録しておき、リサーチでは
  1) ブランド名（＋検索する言葉）で仕入れ先を検索
  2) 出品の1枚目の写真と、登録した写真の「似ている度」を計算（Mac 内蔵の画像認識 = Apple Vision。
     VNGenerateForegroundInstanceMaskRequest で背景を消して商品だけにしてから、
     VNGenerateImageFeaturePrintRequest で特徴量を出す。無料・ログインなし・外部の API は使わない）
  3) 似ている出品だけ、登録した相場で利益を計算（似ていない出品は結果に出さない）
を行う。

・保存先: model_registry.json（登録内容）と model_photos/（登録した写真。JPEG に直して保存）。どちらも共有しない。
・似ている度（0〜1）: settings.model_match_strong（既定 0.80）以上 = 一致（確かさ 高）、
  settings.model_match_weak（既定 0.74）以上 = 似ている・要確認（確かさ 中）、それ未満は出さない。
  2026-11-26 にサンローランのバッグ（クラッチ・トート）の出品17件で確認: 背景を消さないと、同じ出品者の
  「白背景＋ロゴ文字」の撮り方が似ているだけで別モデル（リボン付きトート）が 0.85 になった。背景を消すと
  別モデルは 0.56〜0.77 に下がり、同じモデルは 0.76〜0.97（10件中8件が 0.80 以上）。
  それでも同じ柄・同じ色の形違いは 0.80 を超えることがあるので、結果のカードに登録写真を並べて目で確認できるようにしている。
・出品の写真の特徴量は DB の model_fp_cache に写真URLごとに保存する（同じ写真は取り直さない）。
・使えるのは macOS で pyobjc-framework-Vision が入っているときだけ（ocr_reader と同じ条件）。
"""

import base64
import io
import json
import math
import os
import re
import struct
import sys
import threading
import time
import unicodedata
import uuid
from datetime import datetime

import database
from models import Deal, MarketPrice

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REG_PATH = os.path.join(BASE_DIR, "model_registry.json")
PHOTO_DIR = os.path.join(BASE_DIR, "model_photos")

# 特徴量の出し方（前処理・Vision の版）を変えたら上げる（登録写真は計算し直し、出品写真のキャッシュは別になる）
FP_VERSION = "2"
_FP_EDGE = 512            # 特徴量を出す前に長辺をこの大きさまで縮める
_MASK_EDGE = 768          # 背景を消すときの長辺
_SAVE_EDGE = 1024         # 登録写真を保存するときの長辺
MAX_PHOTOS = 8            # 1モデルに登録できる写真の枚数
_DOWNLOAD_INTERVAL = 0.2  # 出品写真のダウンロード間隔（秒）
_CACHE_TABLE = "model_fp_cache"

DEFAULTS = {"model_match_strong": 0.80, "model_match_weak": 0.74}

# 写真が同じでも仕入れてはいけない出品（偽物・箱だけ・まとめ売り等）。ノベルティは登録するモデルのことがあるので除かない
_BAD_RE = re.compile(r"偽物|偽造|レプリカ|コピー品|スーパーコピー|空箱|箱のみ|袋のみ|保存袋のみ|タグのみ|パーツのみ|"
                     r"まとめ売り|\d+\s*点セット|\d+\s*点まとめ|写真のみ|画像のみ|ジャンク")

_lock = threading.RLock()
_vision = {"checked": False, "ok": False}
stats = {"searched": 0, "titled": 0, "compared": 0, "cached": 0, "downloaded": 0, "noimg": 0,
         "strong": 0, "weak": 0, "seconds": 0.0, "tier_A": 0, "tier_B": 0, "tier_C": 0,
         "cand_A": 0, "cand_B": 0, "cand_C": 0, "desc_read": 0, "excluded": 0}


# ──────────────────────────────────────────────────────────────────────────────
# 写真の特徴量（Apple Vision）
# ──────────────────────────────────────────────────────────────────────────────

def available() -> bool:
    """この Mac で写真の照合を使えるか"""
    if not _vision["checked"]:
        _vision["checked"] = True
        if sys.platform == "darwin":
            try:
                import Vision      # noqa: F401
                import Foundation  # noqa: F401
                _vision["ok"] = True
            except Exception:
                pass
    return _vision["ok"]


def _to_jpeg(data: bytes, edge: int) -> bytes | None:
    """写真を RGB の JPEG（長辺 edge 以下・向きは EXIF どおり）に直す。読めなければ None"""
    from PIL import Image, ImageOps
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "P"):
            # 透過は白地に（商品写真の切り抜き画像）
            img = img.convert("RGBA")
            bg = Image.new("RGB", img.size, "white")
            bg.paste(img, mask=img.split()[-1])
            img = bg
        else:
            img = img.convert("RGB")
        img.thumbnail((edge, edge), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        return buf.getvalue()
    except Exception:
        return None


def _foreground(jpeg: bytes) -> bytes | None:
    """背景を消して商品だけにした写真（白地・商品の範囲で切り抜き）の JPEG。
    商品を見つけられない・ほぼ全面が商品（接写）・小さすぎるときは None（元の写真のまま比べる）"""
    import objc
    import Foundation
    import Quartz
    import Vision
    from PIL import Image
    if not hasattr(Vision, "VNGenerateForegroundInstanceMaskRequest"):   # macOS 14 より前
        return None
    try:
        with objc.autorelease_pool():
            ns = Foundation.NSData.dataWithBytes_length_(jpeg, len(jpeg))
            handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(ns, None)
            rq = Vision.VNGenerateForegroundInstanceMaskRequest.alloc().init()
            ok, _err = handler.performRequests_error_([rq], None)
            if not ok or not rq.results():
                return None
            obs = rq.results()[0]
            buf, _err = obs.generateScaledMaskForImageForInstances_fromRequestHandler_error_(
                obs.allInstances(), handler, None)
            if buf is None or Quartz.CVPixelBufferGetPixelFormatType(buf) != 0x4C303066:   # 'L00f' = 32bit float 1ch
                return None
            Quartz.CVPixelBufferLockBaseAddress(buf, 1)
            try:
                w, h = Quartz.CVPixelBufferGetWidth(buf), Quartz.CVPixelBufferGetHeight(buf)
                bpr = Quartz.CVPixelBufferGetBytesPerRow(buf)
                raw = bytes(Quartz.CVPixelBufferGetBaseAddress(buf).as_buffer(bpr * h))
            finally:
                Quartz.CVPixelBufferUnlockBaseAddress(buf, 1)
        mask = Image.frombuffer("F", (w, h), raw, "raw", "F", bpr, 1)
        mask = mask.point(lambda x: x * 255).convert("L").point(lambda x: 255 if x > 127 else 0)
        img = Image.open(io.BytesIO(jpeg)).convert("RGB")
        if mask.size != img.size:
            mask = mask.resize(img.size)
        box = mask.getbbox()
        if not box:
            return None
        area = mask.histogram()[255] / (img.size[0] * img.size[1])
        if area < 0.03 or area > 0.97:
            return None
        out = Image.new("RGB", img.size, "white")
        out.paste(img, mask=mask)
        pad = int(0.04 * max(box[2] - box[0], box[3] - box[1]))
        out = out.crop((max(0, box[0] - pad), max(0, box[1] - pad),
                        min(img.size[0], box[2] + pad), min(img.size[1], box[3] + pad)))
        out.thumbnail((_FP_EDGE, _FP_EDGE), Image.LANCZOS)
        b = io.BytesIO()
        out.save(b, format="JPEG", quality=90)
        return b.getvalue()
    except Exception:
        return None


def fingerprint(data: bytes) -> list[float] | None:
    """写真のバイト列 → 特徴量（長さ1に正規化したベクトル）。失敗したら None。
    背景（床・壁・出品者ごとの白背景やロゴ文字）で似てしまわないよう、商品だけにしてから特徴量を出す"""
    if not available():
        return None
    jpeg = _to_jpeg(data, _MASK_EDGE)
    if jpeg is None:
        return None
    jpeg = _foreground(jpeg) or _to_jpeg(jpeg, _FP_EDGE)
    if jpeg is None:
        return None
    import objc
    import Foundation
    import Vision
    try:
        with objc.autorelease_pool():
            ns = Foundation.NSData.dataWithBytes_length_(jpeg, len(jpeg))
            handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(ns, None)
            rq = Vision.VNGenerateImageFeaturePrintRequest.alloc().init()
            ok, _err = handler.performRequests_error_([rq], None)
            if not ok or not rq.results():
                return None
            obs = rq.results()[0]
            n = int(obs.elementCount())
            raw = bytes(obs.data())
            if n <= 0 or len(raw) < 4 * n:
                return None
            v = struct.unpack(f"{n}f", raw[:4 * n])
    except Exception:
        return None
    norm = math.sqrt(sum(x * x for x in v))
    if not norm:
        return None
    return [x / norm for x in v]


def _pack(v: list[float]) -> bytes:
    return struct.pack(f"{len(v)}f", *v)


def _unpack(b: bytes) -> list[float]:
    return list(struct.unpack(f"{len(b) // 4}f", b))


def similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


# ──────────────────────────────────────────────────────────────────────────────
# 登録（model_registry.json / model_photos/）
# ──────────────────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def load() -> dict:
    with _lock:
        try:
            with open(REG_PATH, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            data = {}
        except Exception:
            # 壊れていたら上書きせず別名で残す
            try:
                os.replace(REG_PATH, REG_PATH + ".broken-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
            except OSError:
                pass
            data = {}
        data.setdefault("version", 1)
        data.setdefault("entries", [])
        for e in data["entries"]:
            migrate_entry(e)
        return data


def merge_words(words, numbers) -> list[str]:
    """検索ワードの後ろに型番を足す（同じ言葉は1つ。順番は保つ）"""
    out, seen = [], set()
    for w in list(words or []) + list(numbers or []):
        s = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(w or ""))).strip()
        k = s.lower()
        if s and k not in seen:
            seen.add(k)
            out.append(s)
    return out


def migrate_entry(e: dict) -> bool:
    """昔の登録の 型番（numbers）は検索ワード（words）の後ろに足し、除外ワード（exclude）は捨てる（2026-12-08。
    画面の欄は検索ワードだけになった。型番は検索ワードに入れてもらい、型番の形の言葉は自動で型番として照合する）。変えたら True"""
    changed = False
    if "numbers" in e:
        merged = merge_words(e.get("words"), e.get("numbers"))
        if merged:
            e["words"] = merged
        e.pop("numbers", None)
        changed = True
    if "exclude" in e:
        e.pop("exclude", None)
        changed = True
    if "words" in e and not e["words"]:
        e.pop("words", None)
        changed = True
    return changed


def save(data: dict) -> None:
    with _lock:
        tmp = REG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, REG_PATH)


def _find(data: dict, entry_id: str) -> dict:
    for e in data["entries"]:
        if e["id"] == entry_id:
            return e
    raise KeyError("そのモデルは見つかりません（一覧を読み込み直してください）")


def _price(v) -> int:
    try:
        n = int(float(str(v).replace(",", "").replace("円", "").replace("¥", "").strip()))
    except (TypeError, ValueError):
        raise ValueError("相場は数字（円）で入れてください")
    if n < 500:
        raise ValueError("相場は500円以上で入れてください")
    if n > 10_000_000:
        raise ValueError("相場が大きすぎます（1,000万円まで）")
    return n


def _text(v, label: str, required: bool, limit: int = 60) -> str:
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    if required and not s:
        raise ValueError(f"{label}を入れてください")
    if len(s) > limit:
        raise ValueError(f"{label}は{limit}文字までにしてください")
    return s


_LIST_MAX = 30   # 検索ワードは30個まで


def _list(v, label: str, upper: bool = False, limit: int = 40) -> list[str]:
    """「、」「,」・改行区切りの文字（またはリスト）→ 重複なしのリスト。型番は大文字・全角を半角に"""
    if v is None:
        return []
    parts = v if isinstance(v, list) else re.split(r"[,、，\n\r]+", str(v))
    out, seen = [], set()
    for p in parts:
        s = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(p or ""))).strip()
        if upper:
            s = s.upper()
        if not s:
            continue
        if len(s) > limit:
            raise ValueError(f"{label}は1つ{limit}文字までにしてください（「{s[:20]}…」）")
        k = s.lower()
        if k not in seen:
            seen.add(k)
            out.append(s)
    if len(out) > _LIST_MAX:
        raise ValueError(f"{label}は{_LIST_MAX}個までにしてください")
    return out


def _set_lists(e: dict, fields: dict) -> None:
    """検索ワード（words）。空なら項目ごと消す（昔の登録と同じ形に戻る）。
    型番（numbers）・除外ワード（exclude）の欄は 2026-12-08 に無くした。古い画面から numbers が来たら検索ワードの後ろに足し、exclude は使わない"""
    if "words" in fields or "numbers" in fields:
        words = _list(fields.get("words"), "検索ワード") if "words" in fields else list(e.get("words") or [])
        v = merge_words(words, _list(fields.get("numbers"), "型番", True)) if fields.get("numbers") else words
        if len(v) > _LIST_MAX:
            raise ValueError(f"検索ワードは{_LIST_MAX}個までにしてください")
        if v:
            e["words"] = v
        else:
            e.pop("words", None)
    e.pop("numbers", None)
    e.pop("exclude", None)


def _add_photo(entry: dict, raw: bytes) -> None:
    if len(entry["photos"]) >= MAX_PHOTOS:
        raise ValueError(f"写真は1モデル{MAX_PHOTOS}枚までです")
    jpeg = _to_jpeg(raw, _SAVE_EDGE)
    if jpeg is None:
        raise ValueError("写真を読み込めませんでした（JPEG・PNG・WebP などの画像ファイルを選んでください）")
    fp = fingerprint(jpeg)
    if fp is None:
        raise ValueError("写真の特徴を読み取れませんでした" if available()
                         else "この Mac では写真の照合が使えません（macOS と Vision の部品が必要です）")
    os.makedirs(PHOTO_DIR, exist_ok=True)
    name = f"{entry['id']}_{uuid.uuid4().hex[:8]}.jpg"
    with open(os.path.join(PHOTO_DIR, name), "wb") as f:
        f.write(jpeg)
    entry["photos"].append({"file": name, "fp": base64.b64encode(_pack(fp)).decode("ascii"), "fp_version": FP_VERSION})


def add_entry(fields: dict, photos: list[bytes], allow_no_photo: bool = False) -> dict:
    """モデルを登録する。fields: brand / name / query / price（任意で words = 検索ワード。型番も検索ワードに入れる・enabled）。
    photos: 写真のバイト列（1枚以上。allow_no_photo=True＝お宝図鑑の取り込みで写真が取れなかったときだけ 0枚でも可）"""
    if not photos and not allow_no_photo:
        raise ValueError("写真を1枚以上選んでください")
    entry = {
        "id": uuid.uuid4().hex[:10],
        "brand": _text(fields.get("brand"), "ブランド", True),
        "name": _text(fields.get("name"), "モデル名", True),
        "query": _text(fields.get("query"), "検索する言葉", False),
        "price": _price(fields.get("price")),
        "enabled": bool(fields.get("enabled", True)),
        "photos": [],
        "created_at": _now(),
        "updated_at": _now(),
    }
    _set_lists(entry, fields)
    if fields.get("look_point"):
        _set_look_point(entry, fields.get("look_point"))
    import categories
    cat = categories.clean(fields.get("category")) if fields.get("category") else categories.guess(entry)
    if cat:
        entry["category"] = cat      # 名前からはっきり分かるときだけ（性別は両方）。編集画面で直せる
    try:
        for raw in photos:
            _add_photo(entry, raw)
    except Exception:
        _remove_files(entry)
        raise
    with _lock:
        data = load()
        data["entries"].append(entry)
        save(data)
    return _public(entry)


def update_entry(entry_id: str, fields: dict) -> dict:
    with _lock:
        data = load()
        e = _find(data, entry_id)
        if "brand" in fields:
            e["brand"] = _text(fields["brand"], "ブランド", True)
        if "name" in fields:
            e["name"] = _text(fields["name"], "モデル名", True)
        if "query" in fields:
            e["query"] = _text(fields["query"], "検索する言葉", False)
        if "price" in fields:
            e["price"] = _price(fields["price"])
        if "enabled" in fields:
            e["enabled"] = bool(fields["enabled"])
        if "category" in fields:
            import categories
            c = categories.clean(fields.get("category"))
            if c:
                e["category"] = c
            else:
                e.pop("category", None)
        if "look_point" in fields:
            _set_look_point(e, fields.get("look_point"))
        if "shape" in fields:
            import model_learn
            sh = model_learn.clean_shape(fields.get("shape"))
            if sh:
                e["shape"] = sh
            else:
                e.pop("shape", None)
        _set_lists(e, fields)
        e["updated_at"] = _now()
        save(data)
        return _public(e)


def _set_look_point(e: dict, v) -> None:
    """見分けるポイント（写真で見える特徴を1行。2026-12-16）。空なら項目ごと消す"""
    import look_judge
    s = look_judge.clean_point(v)
    if s:
        e["look_point"] = s
    else:
        e.pop("look_point", None)


def add_photos(entry_id: str, photos: list[bytes]) -> dict:
    if not photos:
        raise ValueError("写真を選んでください")
    with _lock:
        data = load()
        e = _find(data, entry_id)
        before = list(e["photos"])
        try:
            for raw in photos:
                _add_photo(e, raw)
        except Exception:
            for p in e["photos"][len(before):]:
                _unlink(p["file"])
            raise
        e["updated_at"] = _now()
        save(data)
        return _public(e)


def delete_photo(entry_id: str, file: str) -> dict:
    with _lock:
        data = load()
        e = _find(data, entry_id)
        if len(e["photos"]) <= 1:
            raise ValueError("写真は1枚以上必要です（モデルごと消すときは「削除」を使ってください）")
        keep = [p for p in e["photos"] if p["file"] != file]
        if len(keep) == len(e["photos"]):
            raise KeyError("その写真は見つかりません")
        e["photos"] = keep
        e["updated_at"] = _now()
        save(data)
        _unlink(file)
        return _public(e)


def delete_entry(entry_id: str) -> None:
    with _lock:
        data = load()
        e = _find(data, entry_id)
        data["entries"] = [x for x in data["entries"] if x["id"] != entry_id]
        save(data)
        _remove_files(e)


def set_all_enabled(on: bool) -> None:
    with _lock:
        data = load()
        for e in data["entries"]:
            e["enabled"] = bool(on)
        save(data)


def _unlink(file: str) -> None:
    try:
        os.remove(os.path.join(PHOTO_DIR, os.path.basename(file)))
    except OSError:
        pass


def _remove_files(entry: dict) -> None:
    for p in entry.get("photos", []):
        _unlink(p["file"])


def _public(e: dict) -> dict:
    """画面に返す形（特徴量は返さない）"""
    return {"id": e["id"], "brand": e["brand"], "name": e["name"], "query": e.get("query", ""),
            "price": e["price"], "enabled": bool(e.get("enabled", True)),
            "words": list(e.get("words") or []),
            "look_point": str(e.get("look_point") or ""),
            "category": _category_public(e),
            "photos": [p["file"] for p in e.get("photos", [])]}


def _category_public(e: dict) -> dict:
    """モデルのカテゴリー（メルカリの 性別 > 大分類 > 小分類）。未設定なら {}"""
    import categories
    c = categories.of_entry(e)
    if not c:
        return {}
    return {"id": c["id"], "both": c["both"], "text": c["text"], "path": c["path"]}


def _shape_public(e: dict) -> dict:
    import model_learn
    sh = model_learn.shape_of(e)
    return {"user": dict(e.get("shape") or {}), "use": {k: sh[k] for k in model_learn.SHAPE_FIELDS},
            "src": sh["src"], "text": model_learn.shape_text(sh)}


def view() -> dict:
    import local_inspector
    import model_learn
    data = load()
    fb = model_learn.load()
    return {"available": available(), "max_photos": MAX_PHOTOS,
            "strong": DEFAULTS["model_match_strong"], "weak": DEFAULTS["model_match_weak"],
            "ai_installed": local_inspector.installed(),
            "shape_labels": {k: v for k, v in model_learn.SHAPE_FIELDS.items()},
            "categories": _category_tree(),
            "entries": [_with_feedback(_public(e), e, fb) for e in data["entries"]]}


_CAT_TREE = None


def _category_tree() -> dict:
    global _CAT_TREE
    if _CAT_TREE is None:
        import categories
        _CAT_TREE = categories.ui_tree()
    return _CAT_TREE


def _with_feedback(pub: dict, e: dict, fb: dict) -> dict:
    import model_learn
    items = [x for x in fb["items"] if x["model_id"] == e["id"] and x.get("kind", "wrong") == "wrong"]
    pub["rejected"] = len(items)
    pub["exclude_suggest"] = exclude_suggestions(e, items)
    pub["learn"] = model_learn.public(e, fb)
    pub["shape"] = _shape_public(e)
    return pub


def photo_path(file: str) -> str | None:
    name = os.path.basename(file or "")
    if name.startswith("L"):
        # 「正しい」「違う」で覚えた例の写真（model_learn_photos/。結果カードの比べる写真にも使う）
        import model_learn
        return model_learn.learn_photo_path(name)
    if not re.fullmatch(r"[0-9a-f]{10}_[0-9a-f]{8}\.jpg", name):
        return None
    path = os.path.join(PHOTO_DIR, name)
    return path if os.path.isfile(path) else None


def select_entries(ids: list[str] | None = None) -> list[dict]:
    """リサーチするモデル: ids があればそのモデル（オフでも）、無ければオンのモデル"""
    entries = load()["entries"]
    if ids:
        want = set(ids)
        return [e for e in entries if e["id"] in want and e.get("photos")]
    return [e for e in entries if e.get("enabled", True) and e.get("photos")]


# ── メルカリの商品ページから写真を取り込む（登録画面の「メルカリのURLから」） ─────────────────
_MERCARI_ITEM_RE = re.compile(r"^https://jp\.mercari\.com/(?:[a-z]{2}(?:-[A-Za-z]{2})?/)?item/(m\d{6,})")
_MERCARI_PHOTO_RE = re.compile(r"^https://static\.mercdn\.net/item/detail/[\w/.\-]+\.(?:jpe?g|png|webp)(?:\?[\w=&.\-]*)?$")


def fetch_mercari(url: str) -> dict:
    """メルカリの商品ページ（出品中・売り切れ）の写真URL・商品名・値段。ログインなし。
    戻り値 {url, title, price, sold, images}"""
    m = _MERCARI_ITEM_RE.match(str(url or "").strip())
    if not m:
        raise ValueError("メルカリの商品ページのURL（https://jp.mercari.com/item/m… ）を貼ってください")
    item_url = f"https://jp.mercari.com/item/{m.group(1)}"
    from playwright.sync_api import sync_playwright
    from scrapers import mercari as mercari_scraper
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = mercari_scraper.new_page(browser)
            images = mercari_scraper.get_image_urls(page, [item_url]).get(item_url) or []
            info = page.evaluate("""() => {
                const t = s => { const e = document.querySelector(s); return e ? e.textContent.trim() : ''; };
                return { title: t('h1'), price: t('[data-testid="price"]'),
                         sold: !!document.querySelector('[data-testid="thumbnail-sticker"], [aria-label="売り切れ"]')
                               || /売り切れました/.test(document.body.innerText.slice(0, 4000)) };
            }""") if images else {}
        finally:
            browser.close()
    images = [u for u in images if _MERCARI_PHOTO_RE.match(u)][:20]
    if not images:
        raise ValueError("写真を取れませんでした（削除された商品か、URLが違います）")
    digits = re.sub(r"[^\d]", "", info.get("price") or "")
    return {"url": item_url, "title": (info.get("title") or "")[:120],
            "price": int(digits) if digits and len(digits) <= 8 else None,
            "sold": bool(info.get("sold")), "images": images}


def download_mercari_photos(urls: list[str]) -> list[bytes]:
    """fetch_mercari で出した写真URL（メルカリの画像サーバーだけ）をダウンロードする"""
    import photo_reader
    out = []
    for u in urls[:MAX_PHOTOS]:
        if not _MERCARI_PHOTO_RE.match(u or ""):
            raise ValueError("メルカリの写真以外のURLは取り込めません")
        raw = photo_reader.download_bytes(u)
        if raw is None:
            raise ValueError("メルカリの写真を取れませんでした。もう一度試してください")
        out.append(raw)
    return out


def _entry_vectors(e: dict) -> list[tuple[str, list[float]]]:
    """登録写真の特徴量 [(ファイル名, ベクトル)]。版が古い・無いものは写真から計算し直す（保存はしない）"""
    out = []
    for p in e.get("photos", []):
        v = None
        if p.get("fp") and p.get("fp_version") == FP_VERSION:
            try:
                v = _unpack(base64.b64decode(p["fp"]))
            except Exception:
                v = None
        if v is None:
            path = photo_path(p["file"])
            if path:
                with open(path, "rb") as f:
                    v = fingerprint(f.read())
                if v is not None:
                    _store_vector(e["id"], p["file"], v)
        if v is not None:
            out.append((p["file"], v))
    return out


def _store_vector(entry_id: str, file: str, v: list[float]) -> None:
    """計算し直した登録写真の特徴量を保存する（次からは計算しない）"""
    with _lock:
        data = load()
        for e in data["entries"]:
            if e["id"] != entry_id:
                continue
            for p in e.get("photos", []):
                if p["file"] == file:
                    p["fp"] = base64.b64encode(_pack(v)).decode("ascii")
                    p["fp_version"] = FP_VERSION
                    save(data)
                    return


# ──────────────────────────────────────────────────────────────────────────────
# 出品写真の特徴量（DB に保存）
# ──────────────────────────────────────────────────────────────────────────────

def _cache_init() -> None:
    with database._conn() as conn:
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {_CACHE_TABLE} (
            image_url TEXT NOT NULL, version TEXT NOT NULL, fp BLOB NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY (image_url, version))""")


def _cache_get(urls: list[str]) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    with database._conn() as conn:
        for i in range(0, len(urls), 400):
            chunk = urls[i:i + 400]
            rows = conn.execute(
                f"SELECT image_url, fp FROM {_CACHE_TABLE} WHERE version = ? AND image_url IN ({','.join('?' * len(chunk))})",
                [FP_VERSION] + chunk).fetchall()
            for r in rows:
                out[r["image_url"]] = _unpack(r["fp"])
    return out


def _cache_put(url: str, v: list[float]) -> None:
    with database._conn() as conn:
        conn.execute(f"INSERT OR REPLACE INTO {_CACHE_TABLE} (image_url, version, fp, created_at) VALUES (?, ?, ?, ?)",
                     (url, FP_VERSION, _pack(v), _now()))


def _item_vectors(items: list, should_stop=None, on_step=None) -> dict[str, list[float]]:
    """出品の1枚目の写真の特徴量 {出品URL: ベクトル}（写真が無い・取れない出品は含まない）"""
    import photo_reader
    with_img = [it for it in items if it.image_url]
    stats["noimg"] += len(items) - len(with_img)
    cached = _cache_get(list({it.image_url for it in with_img}))
    out: dict[str, list[float]] = {}
    done = 0
    for it in with_img:
        if should_stop and should_stop():
            break
        done += 1
        v = cached.get(it.image_url)
        if v is not None:
            stats["cached"] += 1
        else:
            if on_step:
                on_step(done, len(with_img))
            raw = photo_reader.download_bytes(it.image_url)
            time.sleep(_DOWNLOAD_INTERVAL)
            v = fingerprint(raw) if raw else None
            if v is None:
                stats["noimg"] += 1
                continue
            stats["downloaded"] += 1
            cached[it.image_url] = v
            _cache_put(it.image_url, v)
        out[it.url] = v
    return out


# ──────────────────────────────────────────────────────────────────────────────
# 検索ワード・型番で探すときの「同じモデルか」の文字の判定（2026-11-30 追加）
#   A = 型番一致（年式違い・色違いも同じモデル）/ B = モデル名一致 / C = 文字は合わないが写真が似ている
# ──────────────────────────────────────────────────────────────────────────────

TIER_LABELS = {"A": "型番一致", "B": "モデル名一致", "C": "写真だけ似ている"}
_TIER_CONF = {"A": "高", "B": "中", "C": "低"}
_DESC_MAX = 200   # 説明文を読む出品の上限（1モデルあたり。タイトルで型番一致のものは読まない）

# 「年2桁＋季節1文字＋番号」の型番（タトラス: MTK20A4148 / MTKE21A4148-D / MTAT21A4754 / LTA13A4301）。
# 頭の文字（M=メンズ/L=レディース）は同じ、系統の英字（TK・TKE・TA・TAT・TLA…）と年は違ってもよい
_YEAR_NUMBER_RE = re.compile(r"([A-Z])([A-Z]{1,4})(\d{2})([AS])(\d{3,5})")
# 検索ワードからモデル名を取り出すときに除く、ジャンル・性別などの一般的な言葉。
# 2026-12-09: アイテムの種類（スーツ・トレンチコート・ワンピース…）・色・柄・素材・付属の言葉も「決め手の言葉」（B）にしない
#   （ヤフオク53件のリサーチで B 1,470件のほとんどが「スーツ」「ステンカラーコート」などの一般的な言葉だけで B になっていた）。
#   決め手になるのはモデル・ライン固有の名前だけ（AGORDO・ポリテアマ・ディオニシオ・ブルガリ・ラグソール・G9・グッチシマ・ボルデュック…）。
#   2026-12-15: カシミヤ/カシミア（CASHMERE）はどのモデルでも一般的な言葉（モデル名ではない。カシミヤ100%のモデルでも決め手にしない）。
_GENERIC_WORDS = {
    # 種類（アウター）
    "ダウン", "ダウンジャケット", "ダウンコート", "ダウンベスト", "ダウンパーカー", "ジャケット", "コート", "アウター", "ブルゾン",
    "ジャンパー", "パーカー", "パーカ", "ロングパーカー", "ベスト", "ジレ", "トレンチコート", "トレンチ", "ステンカラーコート", "ステンカラー",
    "バルマカーンコート", "チェスターコート", "チェスターフィールドコート", "チェスター", "ロングコート", "ハーフコート", "ショートコート",
    "ノーカラーコート", "ノーカラー", "ノーカラージャケット", "ピーコート", "Pコート", "ダッフルコート", "モッズコート", "ガウンコート",
    "テーラードジャケット", "テーラード", "ブレザー", "紺ブレ", "ナイロンジャケット", "ナイロン", "レザージャケット", "レザーコート",
    "ライダース", "ライダースジャケット", "シングルライダース", "ダブルライダース", "スカジャン", "スーベニアジャケット", "スーベニア",
    "フライトジャケット", "フライト", "ボンバージャケット", "ボンバー", "MA1", "N3B", "N2B", "B3", "A2", "M65", "CWU",
    "ムートン", "ムートンコート", "ムートンジャケット", "シープスキン", "ボア", "キルティング", "キルティングジャケット",
    "キルティングブルゾン", "サファリジャケット", "サファリ", "マウンテンパーカー", "ミリタリージャケット", "カバーオール",
    "スイングトップジャケット", "デニムジャケット", "Gジャン", "ポンチョ", "ケープ", "ライナー",
    # 種類（服・靴・小物）
    "スーツ", "セットアップ", "セットアップスーツ", "パンツスーツ", "スカートスーツ", "ワンピーススーツ", "アンサンブル", "タキシード",
    "ワンピース", "ニットワンピース", "シャツワンピース", "ドレス", "カーディガン", "ニット", "セーター", "スカート", "パンツ", "スラックス",
    "Tシャツ", "カットソー", "シャツ", "ブラウス", "スウェット", "トレーナー", "ノースリーブ",
    "バッグ", "ショルダーバッグ", "トートバッグ", "クラッチバッグ", "財布", "長財布",
    "ブーツ", "ロングブーツ", "ショートブーツ", "ミドルブーツ", "ニーハイブーツ", "アンクルブーツ", "ブーティ", "チェルシーブーツ",
    "チェルシー", "サイドゴアブーツ", "サイドゴア", "スニーカー", "靴", "シューズ",
    "喪服", "ブラックフォーマル", "フォーマル", "礼服",
    # 付属・形・丈
    "ワッペン", "フード", "フード付き", "ファー", "ファー付き", "ライナー付き", "ベルト付き", "金ボタン", "銀ボタン", "ボタン", "オーブボタン",
    "オーブ", "切替", "切り替え", "バックプリーツ", "プリーツ", "ダブル", "シングル", "リバーシブル", "ロング", "ショート", "ミドル", "ショート丈",
    "ロング丈", "ミニ", "裏地", "スエードロング",
    # 色・柄
    "赤", "黒", "紺", "白", "青", "茶", "ボルドー", "ワインレッド", "レッド", "ブラック", "ネイビー", "ベージュ", "ライトベージュ", "キャメル",
    "グレー", "ブラウン", "シルバー", "ホワイト", "花柄", "ストライプ", "チェック", "千鳥", "千鳥柄", "ヘリンボーン", "ペイズリー", "春",
    # 素材
    "レザー", "ラムレザー", "スエード", "ツイード", "モヘア", "モヘヤ", "シルク", "ウール", "コットン",
    # 性別・状態
    "メンズ", "レディース", "中古", "美品", "新品",
    # ブランドの別ライン・つづりの続き（「ジョルジオアルマーニ」→ ジョルジオ、「バーバリーロンドン」→ ロンドン など。検索語には残してよい）
    "ジョルジオ", "エンポリオ", "クリスチャン", "ロンドン", "ブラックレーベル", "ブルーレーベル", "レッドレーベル",
    "ホワイトレーベル", "レーベル", "コレクション", "フィロソフィー", "ムッシュ", "スポーツ", "オム", "ジーンズ", "GIORGIO", "EMPORIO",
    "CHRISTIAN", "LONDON", "COLLECTION", "PHILOSOPHY", "LABEL",
    "DOWN", "JACKET", "COAT", "BAG", "BOOTS", "MENS", "LADIES", "WOOL", "SUIT", "SETUP",
    # 2026-12-09 追加（シートから足した49件で出た一般的な言葉）
    # 種類
    "スリーピース", "スリーピーススーツ", "3ピース", "ツーピース", "ニットセーター", "スイングトップ", "ミリタリー",
    "ハンドバッグ", "ビニールバッグ", "ビニール", "ボストンバッグ", "リュック", "ポーチ",
    "パンプス", "ローヒール", "ハイヒール", "プレーントゥ", "ローファー", "サンダル", "レザースニーカー",
    "ハット", "バケットハット", "麦わら帽子", "ストローハット", "帽子", "キャップ", "つば広",
    "長傘", "日傘", "雨傘", "折りたたみ傘", "折りたたみ日傘", "折り畳み傘", "折り畳み日傘",
    "ぬいぐるみ", "テディベア",
    # 付属・飾り
    "パンチングメッシュ", "パンチング", "メッシュ", "ボアライナー", "ベルト", "ロゴ", "デカロゴ", "ロゴボタン", "銀ロゴボタン",
    "装飾", "刺繍", "黒タグ", "現行",
    # 色・柄
    "カーキ", "ダークグレー", "チャコールグレー", "グリーン", "ピンク", "イエロー", "オレンジ", "パープル",
    "無地", "黒無地", "ドット", "ドット柄", "水玉", "レオパード", "ヒョウ柄", "豹柄", "ゼブラ", "ボーダー", "迷彩",
    # 素材
    "牛革", "羊革", "豚革", "馬革", "本革", "ラムスキン", "カウレザー", "ゴートレザー", "ベロア", "ベルベット", "ラフィア",
    "リネン", "デニム", "キャンバス", "アルパカ", "アンゴラ",
    "カシミヤ", "カシミア", "CASHMERE",   # 2026-12-15: どのモデルでも決め手にしない（モデル名ではない）
    # 別ライン
    "ジャンニ", "GIANNI", "ウーマン", "WOMAN", "クレストブリッジ", "CRESTBRIDGE",
}
# 一般的な言葉を除いたあとに残っても意味のない字（「モヘヤ混」の混、「花柄切替」の柄 等）
_FILLER_RE = re.compile(r"[混柄製系付用丈ズ]|つき|入り|\d+%|%|\d+")


def _norm_text(s: str) -> str:
    """照合用: 全角→半角（NFKC）・大文字"""
    return unicodedata.normalize("NFKC", s or "").upper()


def _squash(s: str) -> str:
    """モデル名の照合用: 空白・ハイフン・中黒・長音・ドットを除く（アゴールド = アゴルド、TATRAS-AGORDO = TATRASAGORDO）"""
    return re.sub(r"[\s\-_.・･ー〜~]", "", _norm_text(s))


def _number_core(num: str) -> str:
    """登録した型番 → 照合に使う形（末尾の -D 等の種別コードと空白・ハイフンを除く）"""
    s = _norm_text(num).strip()
    s = re.sub(r"[\s\-][A-Z]{1,2}$", "", s)    # MTKE21A4148-D → MTKE21A4148
    return re.sub(r"[\s\-]", "", s)


def is_number_word(w: str) -> bool:
    """検索ワードが型番の形か（空白なし・英字と数字を両方含む・英数字とハイフンだけ・型番部分が5文字以上。例 MTK20A4148・MTKE21A4148-D）"""
    s = _norm_text(w).strip()
    if not s or not re.fullmatch(r"[A-Z0-9][A-Z0-9\-]*", s):
        return False
    if not (re.search(r"\d", s) and re.search(r"[A-Z]", s)):
        return False
    return len(_number_core(s)) >= 5


def entry_numbers(e: dict) -> list[str]:
    """モデルの型番 = 検索ワードのうち型番の形のもの（2026-12-08 から型番の欄は無く、検索ワードに入れる）"""
    return [w for w in (e.get("words") or []) if is_number_word(w)]


def plain_words(e: dict) -> list[str]:
    """検索ワードのうち型番の形でないもの"""
    return [w for w in (e.get("words") or []) if not is_number_word(w)]


def number_patterns(numbers: list[str]) -> list[tuple[str, re.Pattern]]:
    """登録した型番 → [(型番, 正規表現)]。年式違いを同じモデルとして拾い、前後の英数字の切れ目を必ず見る
    （LTA-4148 が A4148 に一致してしまった誤りの対策: 年2桁＋季節＋番号の形全体が並んでいるときだけ一致）"""
    out, seen = [], set()
    sep = r"[\s\-]?"
    for num in numbers:
        core = _number_core(num)
        if len(core) < 4:
            continue
        m = _YEAR_NUMBER_RE.fullmatch(core)
        if m:
            # 年・系統の英字を問わない形（店のコード TR が頭に付く TRMTK19A4148、年と続けた 2020MTK20A4148 も可）。
            # 前に英字が続くもの・番号の後ろに数字が続くものは別物
            pat = (rf"(?<![A-Z])(?:TR)?{m.group(1)}[A-Z]{{1,4}}{sep}\d{{2}}{sep}{m.group(4)}{sep}{m.group(5)}(?!\d)")
            key = (m.group(1), m.group(4), m.group(5))
        else:
            body = sep.join(re.escape(c) for c in core)
            tail = r"(?!\d)" if core[-1].isdigit() else r"(?![A-Z0-9])"
            pat = rf"(?<![A-Z0-9]){body}{tail}"
            key = core
        if key in seen:
            continue
        seen.add(key)
        out.append((core, re.compile(pat)))
    return out


def match_number(text: str, pats: list[tuple[str, re.Pattern]]) -> str:
    """文の中の、登録型番と同じモデルの型番（見つかった文字列）。無ければ ''"""
    t = _norm_text(text)
    for _core, rx in pats:
        m = rx.search(t)
        if m:
            return re.sub(r"\s+", "", m.group(0))
    return ""


_BRAND_SEP = r"[\s\-_.・･ー〜~]*"


def brand_spellings(e: dict, brand: str, free_research=None, model_extractor=None) -> list[str]:
    """そのモデルのブランド名のつづり（カタカナ・英字・空白入り。ツールの表から）"""
    import my_list
    if free_research is None:
        import free_research
    if model_extractor is None:
        import model_extractor
    names = [brand, e.get("brand", "")] + free_research.brand_queries(brand) + list(model_extractor.brand_aliases(brand))
    try:
        names += list(my_list._all_alias_table().get(brand) or [])
        names.append(my_list.auto_name_en({"name": brand, "name_en": "", "aliases": []}))
    except Exception:
        pass
    for b in (brand, e.get("brand", "")):                 # ツールの表に無いブランドのつづり（2026-12-09）
        names += _EXTRA_BRAND_SPELLINGS.get(_squash(b), [])
    names += _own_latin_brand(e, names)
    return [n for n in dict.fromkeys(names) if n]


# ブランドの表（brands.json・別名表）に無い、または足りないブランドのつづり。決め手の言葉から除くためだけに使う（検索語は変えない）。2026-12-09
_EXTRA_BRAND_SPELLINGS = {_squash(k): v for k, v in {
    "グリーディレーシング": ["GREEDY RACING", "グリーディーレーシング"],
    "エデュケーションフロムヤングマシーン": ["EDUCATION FROM YOUNG MACHINES", "エデュケーションフロムヤングマシーンズ"],
    "ヘレンカミンスキー": ["HELEN KAMINSKI", "HELEN KAMINSKY"],
    "ロベルタディカメリーノ": ["ロベルタ", "ROBERTA DI CAMERINO"],
    "イヴ・サンローラン": ["イヴサンローラン", "イブサンローラン", "サンローラン", "サンローランパリ", "SAINT LAURENT",
                           "SAINT LAURENT PARIS", "YVES SAINT LAURENT", "YSL"],
    "ヴェルサーチェ": ["ヴェルサーチ", "ベルサーチ", "ベルサーチェ", "VERSACE"],
    "コーチ": ["COACH"],
    "ヴィヴィアンウエストウッド": ["ヴィヴィアン", "VIVIENNE WESTWOOD", "VIVIENNE"],
    # 2026-12-16: 検索ワードを「ブランド ジャンル」の2語（英字版つき）にしたとき、ライン名の英字（GIORGIO ARMANI の ARMANI・
    # BURBERRY BLACK LABEL の BLACK）が決め手の言葉にならないように
    "アルマーニ": ["ARMANI", "GIORGIO ARMANI", "EMPORIO ARMANI"],
    "バーバリー": ["BURBERRY BLACK LABEL", "BURBERRY LONDON", "BURBERRYS"],
}.items()}

# 検索ワードの頭の英字の並び（「GREEDY RACING レザージャケット」の GREEDY RACING）。後ろに空白と英字以外の言葉が続くときだけ
_LEAD_LATIN_RE = re.compile(r"^([A-Z][A-Z0-9&'.\- ]*[A-Z.])\s+(?=[^\x00-\x7F])")


def _own_latin_brand(e: dict, known: list[str]) -> list[str]:
    """モデル自身の検索ワードから、ブランドの英字のつづりを取る（2026-12-09）。
    「グリーディレーシング ライダース」「GREEDY RACING レザージャケット」のように、ほかの検索ワードがカタカナのブランド名で始まり、
    この言葉が「英字の並び＋アイテムの言葉」なら、頭の英字の並びをブランドのつづりとみなす。使うのは
    後ろの言葉が カタカナのブランド名で始まる検索ワードの後ろの言葉と同じとき（Roberta di Camerino バゴンギ ↔ ロベルタ バゴンギ）か、
    どちらの後ろの言葉も一般的な言葉だけのとき。「タトラス アゴルド」と「AGORDO ダウン」なら AGORDO はブランドとみなさない"""
    words = [unicodedata.normalize("NFKC", w or "").strip() for w in plain_words(e)]
    known_sq = {_squash(k) for k in known if k and len(_squash(k)) >= 2}
    kata_sq = {k for k in known_sq if not k.isascii()}

    def rest_of(w: str) -> str:
        return " ".join(w.split()[1:])

    def all_generic(text: str) -> bool:
        return all(_is_generic_part(_squash(t), known_sq) for t in text.split() if _squash(t))

    led = [rest_of(w) for w in words if w.split() and _squash(w.split()[0]) in kata_sq]
    if not led:
        return []
    led_sq = {_squash(r) for r in led}
    led_generic = all(all_generic(r) for r in led)
    out = []
    for w in words:
        m = _LEAD_LATIN_RE.match(w.upper())
        if not m:
            continue
        run = m.group(1).strip()
        if len(_squash(run)) < 3 or is_number_word(run) or _squash(run) in _GENERIC_SQ or _squash(run) in known_sq:
            continue
        rest = w[m.end():]
        if _squash(rest) in led_sq or (led_generic and all_generic(rest)):
            out.append(run)
    return out


def _brand_phrase_res(names: list[str]) -> list:
    """ブランド名を文から除く正規表現（長いつづりから順。空白・ハイフン・中黒・長音があっても合う。
    前後が文字・数字につながっているときは除かない＝別の言葉の一部は消さない。英字のつづりは英数字との境目だけ見る）"""
    out, seen = [], set()
    for n in sorted(names, key=lambda x: -len(_squash(x))):
        sq = _squash(n)
        if len(sq) < 2 or sq in seen:
            continue
        seen.add(sq)
        body = _BRAND_SEP.join(re.escape(c) for c in sq) + _BRAND_SEP
        if sq.isascii():
            pat = r"(?<![A-Z0-9])" + body + r"(?![A-Z0-9])"
        else:
            pat = r"(?<!\w)" + body + r"(?!\w)"
        out.append(re.compile(pat))
    return out


class Term(str):
    """モデル名の照合に使う言葉。値（str）は照合用の形（_squash 済み: 長音・空白・ハイフン等なし）、
    .display は画面・ログに出す書いたままの形（NFKC・長音などはそのまま。前後のカッコ・記号は除く）。2026-12-08"""
    display: str

    def __new__(cls, key: str, display: str = ""):
        obj = super().__new__(cls, key)
        obj.display = display or key
        obj.rx = None
        obj.rx_bare = None          # ブランド名の直後に書いた短い言葉の照合用（前の境目を見ない。2026-12-15）
        obj.brand_prefixes = ()     # そのモデルのブランド名のつづり（_squash 済み）
        return obj


_TERM_TRIM = " \t\"'“”‘’、。,:：;；!！?？/／"
_TERM_PAIRS = {"「": "」", "『": "』", "【": "】", "［": "］", "(": ")", "（": "）", "[": "]", "〈": "〉", "《": "》"}


def _term_disp(part: str) -> str:
    """表示用の形: 前後の記号と、対になっていない／全体を囲むカッコだけ除く（トレンチコート(ライナー付き) はそのまま）"""
    t = part.strip(_TERM_TRIM)
    for _ in range(4):
        before = t
        if t[:1] in _TERM_PAIRS and t.endswith(_TERM_PAIRS[t[:1]]) and len(t) > 2:
            t = t[1:-1]                                       # 【ロングブーツ】 → ロングブーツ
        elif t[:1] in _TERM_PAIRS and _TERM_PAIRS[t[:1]] not in t:
            t = t[1:]                                         # 対になっていない開きカッコ
        elif t[-1:] in _TERM_PAIRS.values():
            op = next(k for k, v in _TERM_PAIRS.items() if v == t[-1])
            if op not in t:
                t = t[:-1]                                    # 対になっていない閉じカッコ
        t = t.strip(_TERM_TRIM)
        if t == before:
            break
    return t or part


def term_display(t) -> str:
    """照合の言葉 → 画面に出す形（Term でなければそのまま）"""
    return getattr(t, "display", t) or ""


_GENERIC_SQ = {_squash(w) for w in _GENERIC_WORDS}


def _generic_sorted() -> list[str]:
    return sorted(_GENERIC_SQ, key=len, reverse=True)


def _is_generic_part(sq: str, brand_words, generic_sorted=None) -> bool:
    """決め手にならない言葉か: ブランド名（つづりの全部）・一般的な言葉（種類・色・柄・素材・別ライン）・意味のない字を
    文字の中から全部除いて、2文字以上が残らなければ一般的な言葉（「ステンカラーコート」「ジョルジオアルマーニ」「シルク混ツイード」
    「バーバリーズ」「レザーテーラード」は一般的、「グッチシマ」「ポリテアマ」「ミニクーパー」は決め手）。2026-12-09"""
    rest = sq
    for b in sorted((x for x in brand_words if x and len(x) >= 2), key=len, reverse=True):
        rest = rest.replace(b, " ")
    for g in (generic_sorted or _generic_sorted()):
        rest = rest.replace(g, " ")
    rest = _FILLER_RE.sub(" ", rest)
    return max((len(x) for x in rest.split()), default=0) < 2


# 短い言葉は前後の境目を見る（G9 が G90 に、チマ が チマチマ・チマチョゴリ に当たらないように。2026-12-09）
_KATA = r"\u30A0-\u30FF\uFF66-\uFF9F"


def _short_rx(sq: str) -> re.Pattern | None:
    """短い決め手の言葉の照合用の正規表現（_norm_text した文に使う）。普通の長さなら None（部分一致で照合）"""
    if sq.isascii() and len(sq) <= 4 and re.search(r"\d", sq) and re.search(r"[A-Z]", sq):
        body = r"[\s\-]?".join(re.escape(c) for c in sq)
        return re.compile(rf"(?<![A-Z0-9]){body}(?![A-Z0-9])")
    if len(sq) == 2 and re.fullmatch(rf"[{_KATA}]+", sq):
        # カタカナ2文字（ラグ・チマ）: 前がカタカナでない・後ろがカタカナでないか、一般的な言葉（ブーツ・ダウン 等）が続く（_short_ok）
        body = "ー?".join(re.escape(c) for c in sq)
        return re.compile(rf"(?<![{_KATA}]){body}ー?")
    return None


def _short_bare_rx(sq: str) -> re.Pattern | None:
    """カタカナ2文字の短い言葉の、前の境目を見ない正規表現（ブランド名の直後に続けて書いたとき用: グッチシマ。2026-12-15）"""
    if len(sq) == 2 and re.fullmatch(rf"[{_KATA}]+", sq):
        return re.compile("ー?".join(re.escape(c) for c in sq) + "ー?")
    return None


def _after_brand(n: str, start: int, prefixes) -> bool:
    """n[start:] の直前がブランド名のつづりか（空白をはさまず続けて書いたとき: グッチシマ・GUCCIシマ・タトラスチマ。
    中黒・ハイフン・長音は無視＝グッチ・シマ も可）"""
    if not prefixes or start <= 0 or n[start - 1].isspace():
        return False
    before = _squash(n[max(0, start - 40):start])
    return any(before.endswith(b) for b in prefixes)


def _short_ok(n: str, end: int) -> bool:
    """短い言葉の後ろ: カタカナが続かない（チマチマ・ラグジュアリーは不可）か、一般的な言葉が続く（ラグブーツ・チマダウン は可）"""
    if end >= len(n) or not re.match(rf"[{_KATA}]", n[end]):
        return True
    rest = _squash(n[end:end + 16])
    return any(rest.startswith(g) for g in _generic_sorted() if not g.isascii() and len(g) >= 2)


def name_terms(e: dict, brand: str) -> list[str]:
    """モデル名の照合に使う言葉（決め手の言葉＝B）: 登録のモデル名＋検索ワードからブランド名・型番・一般的な言葉を除いた残り。
    モデル名は カッコ・中黒でも分ける（「ダウンコート(ポリテアマ)」→ ポリテアマ、「セットアップスーツ(紺ストライプ)」→ なし）。
    要素は Term（値は照合用の _squash 済みの形、.display は書いたままの形）"""
    import free_research
    import model_extractor
    names = brand_spellings(e, brand, free_research, model_extractor)
    brand_words = {_squash(b) for b in names}
    brand_res = _brand_phrase_res(names)
    gsorted = _generic_sorted()
    generic_set = _GENERIC_SQ
    num_pats = number_patterns(entry_numbers(e))
    out = []
    for i, w in enumerate([e.get("name", "")] + list(e.get("words") or [])):
        text = unicodedata.normalize("NFKC", w or "")     # 表示用に大文字にしない（照合の形は _squash で大文字になる）
        for rx in brand_res:       # 「RALPH LAUREN」「Paul Smith」のような空白入りのブランド名を先に除く（2026-12-08）
            text = re.sub(rx.pattern, " ", text, flags=re.IGNORECASE)
        if i == 0:                 # 登録のモデル名はカッコ・中黒・読点・スラッシュでも分ける（2026-12-09）
            text = re.sub(r"[()（）\[\]［］【】「」『』・/／、,]", " ", text)
        for part in re.split(r"\s+", text):
            sq = _squash(part)
            if not sq or match_number(part, num_pats):
                continue
            short = _short_rx(sq)
            if short is None and (len(sq) < 2 or (sq.isascii() and len(sq) < 3) or re.fullmatch(r"[A-Z0-9]*\d[A-Z0-9]*", sq)):
                continue
            if sq in brand_words or sq in generic_set or (not (short is not None and sq.isascii()) and _is_generic_part(sq, brand_words, gsorted)):
                continue
            if sq not in out:
                t = Term(sq, _term_disp(part))
                t.rx = short
                bare = _short_bare_rx(sq) if short is not None else None
                if bare is not None:   # ブランド名の直後に続けて書いた短い言葉は前後の境目を見ない（グッチシマダークブラウン。2026-12-15）
                    t.rx_bare = bare
                    t.brand_prefixes = tuple(sorted({b for b in brand_words if len(b) >= 2}, key=len, reverse=True))
                out.append(t)
    return out


def match_name(text: str, terms: list[str]) -> str:
    """文の中にあるモデル名の言葉（画面に出す書いたままの形）。無ければ ''。照合は長音・空白・ハイフン等を無視
    （短い言葉は境目を見る: _short_rx）"""
    t = _squash(text)
    n = None
    for w in terms:
        rx = getattr(w, "rx", None)
        if rx is not None:
            if n is None:
                n = _norm_text(text)
            for m in rx.finditer(n):
                if _short_ok(n, m.end()):
                    return term_display(w)
            bare = getattr(w, "rx_bare", None)
            prefixes = getattr(w, "brand_prefixes", ())
            if bare is not None and prefixes:
                for m in bare.finditer(n):
                    if _after_brand(n, m.start(), prefixes):
                        return term_display(w)
        elif w in t:
            return term_display(w)
    return ""


def display_matched(matched: str, terms: list) -> str:
    """前の版で保存した照合用の形（ロングブツ）→ 書いたままの形（ロングブーツ）。合う言葉が無ければそのまま"""
    if not matched:
        return matched
    for t in terms:
        if str(t) == matched or (_squash(matched) == str(t)):
            return term_display(t)
    return matched


def has_excluded(text: str, words: list[str]) -> str:
    t = _squash(text)
    for w in words:
        sq = _squash(w)
        if sq and sq in t:
            return w
    return ""


def classify(title: str, desc: str, num_pats, terms: list[str]) -> tuple[str, str, str]:
    """(段階 A/B/'' , 一致した文字, どこで 'タイトル'/'説明文')"""
    for text, where in ((title, "タイトル"), (desc, "説明文")):
        if text and num_pats:
            hit = match_number(text, num_pats)
            if hit:
                return "A", hit, where
    for text, where in ((title, "タイトル"), (desc, "説明文")):
        if text and terms:
            hit = match_name(text, terms)
            if hit:
                return "B", hit, where
    return "", "", ""


# 「年2桁＋季節＋番号」の形の型番なら何でも（登録した型番と違う型番が書かれた出品 = 別のモデル、を見分ける）
_ANY_YEAR_NUMBER_RE = re.compile(r"(?<![A-Z])(?:TR)?[A-Z]{2,5}[\s\-]?\d{2}[\s\-]?[AS][\s\-]?\d{3,5}(?!\d)")


def other_number(text: str, e: dict, num_pats) -> str:
    """登録した型番が「年2桁＋季節＋番号」の形のとき、文の中の 同じ形の別の型番（登録した型番と合わないもの）。無ければ ''"""
    if not any(_YEAR_NUMBER_RE.fullmatch(_number_core(n)) for n in entry_numbers(e)):
        return ""
    for m in _ANY_YEAR_NUMBER_RE.finditer(_norm_text(text)):
        if not match_number(m.group(0), num_pats):
            return re.sub(r"[\s\-]", "", m.group(0))
    return ""


# ── キッズ・付属品だけ・小物の出品（タイトルで判定。2026-12-09） ─────────────────────────────
# 「保存袋付き」「ハンガー付き」のような本体に付いてくるものは外さない。付属品の言葉が 本体の言葉より前にある・本体の言葉が無い・
# 「のみ」「だけ」「〜枚」「購入時の」があるときだけ「付属品だけの出品」とみなす
_KIDS_TITLE_RE = re.compile(r"キッズ|KIDS|子供|子ども|こども|ジュニア|JUNIOR|チルドレン|CHILDREN|ベビー(?!ピンク|ブルー|カシミ|アルパカ|ドール|フェイス)|"
                            r"(?<![丈幅肩袖長裄股下囲約全\d])(?<!丈約)(?<!丈\s)(?:80|90|100|110|120|130|140)\s*(?:cm|CM|センチ)(?!\s*(?:丈|幅))|"
                            r"(?:サイズ|SIZE)\s*(?:80|90|100|110|120|130|140)(?![\d.])")
_ACC_WORDS = r"保存袋|布袋|袋|空箱|箱|付属品|ハンガー|ガーメントケース|ガーメントバッグ|ガーメント|ショッパー|ショップ袋|紙袋|ノベルティ|非売品|替えボタン|予備ボタン|カタログ"
_ACC_RE = re.compile(_ACC_WORDS)
_ACC_ONLY_RE = re.compile(rf"(?:{_ACC_WORDS}|ライナー|フード|ファー|ベルト|タグ|ボタン)\s*(?:のみ|だけ)|購入時の|\d+\s*枚(?:セット)?")
_ATTACHED_AFTER_RE = re.compile(r"\s*(?:・|、|/|&|＆|\+|＋)?\s*(?:付き|付|つき|あり|有り|有|入り|込み|同梱|完備)")
_GOODS_RE = re.compile(r"財布|長財布|キーケース|カードケース|コインケース|名刺入れ|パスケース|ポーチ|バッグ|リュック|ネクタイ|マフラー|ストール|"
                       r"スカーフ|ハンカチ|キーホルダー|キーリング|チャーム|香水|傘|手袋|グローブ|ブローチ|ネックレス|ピアス|ブレスレット|サングラス|帽子|キャップ")
_MAIN_ITEM_RE = re.compile(r"コート|ジャケット|ブルゾン|ダウン|ベスト|ジレ|パーカ|スーツ|セットアップ|ワンピース|カーディガン|ニット|セーター|スカート|"
                           r"パンツ|シャツ|ブラウス|ブーツ|ブーティ|スカジャン|ライダース|ブレザー|アンサンブル|喪服|ムートン|JACKET|COAT|BOOTS|SUIT")


def _first_free(rx: re.Pattern, t: str) -> re.Match | None:
    """付属の言い方（〜付き・〜あり）でない最初の一致"""
    for m in rx.finditer(t):
        if _ATTACHED_AFTER_RE.match(t, m.end()):
            continue
        if re.search(r"(?:付属品?|付属物|付き)\s*[:：]?\s*$", t[max(0, m.start() - 6):m.start()]):
            continue
        return m
    return None


def junk_reason(title: str, e: dict, cls: dict | None = None) -> tuple[str, str, str]:
    """検索ワードで探したモデルの出品が キッズ・付属品だけ・小物 なら (理由, by, 当たった言葉)。違えば ("", "", "")。
    モデルの名前・検索ワード自体にその言葉があれば外さない"""
    t = _norm_text(title)
    own = _norm_text(" ".join([e.get("name", "")] + list(e.get("words") or [])))
    m = _KIDS_TITLE_RE.search(t)
    if m and not _KIDS_TITLE_RE.search(own):
        return "キッズ・子供用のため（タイトル）", "kids", m.group(0)
    main = _MAIN_ITEM_RE.search(t)
    # 本体の言葉の直後に「用」（「ブーツ用 保存袋」）は本体ではない
    while main and t[main.end():main.end() + 1] == "用":
        main = _MAIN_ITEM_RE.search(t, main.end())
    acc = _first_free(_ACC_RE, t)
    if acc and not _ACC_RE.search(own):
        only = _ACC_ONLY_RE.search(t)
        if only or not main or acc.start() < main.start():
            return "付属品だけの出品のため（タイトル）", "accessory", (only.group(0) if only else acc.group(0))
    else:
        only = re.search(r"(?:ライナー|フード|ファー|ベルト|タグ|ボタン)\s*(?:のみ|だけ)", t)
        if only:
            return "付属品だけの出品のため（タイトル）", "accessory", only.group(0)
    kind = (cls or {}).get("kind", "")
    if kind not in ("bag", "goods"):
        g = _first_free(_GOODS_RE, t)
        if g and not _GOODS_RE.search(own) and (not main or g.start() < main.start()):
            return "財布・バッグ・小物のため（タイトル）", "goods", g.group(0)
    return "", "", ""


def _uses_words(e: dict) -> bool:
    """検索ワードがあるモデル（検索ワードで直接探し、仕入れ上限だけで判定する）"""
    return bool(e.get("words"))


def search_queries(e: dict) -> list[str]:
    """検索ワード（型番の形の言葉は末尾の -D 等を除いた形。重複なし。型番以外の言葉を先に）"""
    out, seen = [], set()
    for q in plain_words(e) + [_number_core(n) for n in entry_numbers(e)]:
        k = _squash(q)
        if k and k not in seen:
            seen.add(k)
            out.append(q.strip())
    return out


# ──────────────────────────────────────────────────────────────────────────────
# リサーチ本体
# ──────────────────────────────────────────────────────────────────────────────

def _groups(entries: list[dict]) -> list[dict]:
    """同じ ブランド × 検索する言葉 のモデルは1回の検索でまとめて照合する。
    検索ワード・型番があるモデルは1モデル1組で、その言葉で検索する（words=True）"""
    import my_list
    out: dict[tuple[str, str], dict] = {}
    for e in entries:
        src = {"name": e["brand"], "name_en": "", "aliases": []}
        brand = my_list.canonical_brand(src) or e["brand"]
        if _uses_words(e):
            out[("#words", e["id"])] = {"brand": brand, "query": " / ".join(search_queries(e)[:3]), "entries": [e],
                                        "words": True,
                                        "alias": {"_brand": brand, "name": e["brand"],
                                                  "name_en": my_list.auto_name_en(src), "aliases": []}}
            continue
        key = (brand, my_list.normalize_name(e.get("query") or ""))
        g = out.setdefault(key, {"brand": brand, "query": e.get("query") or "", "entries": [],
                                 "alias": {"_brand": brand, "name": e["brand"],
                                           "name_en": my_list.auto_name_en(src), "aliases": []}})
        g["entries"].append(e)
    return list(out.values())


def plan_size(ids: list[str] | None = None) -> int:
    return len(_groups(select_entries(ids)))


def scan(req: dict, settings: dict, sources=None, progress=None, should_stop=None, live=None) -> list[Deal]:
    """登録したモデルを探す（Playwright のブラウザを1つ起動して使い回す。free_research.scan と同じ作り）"""
    from playwright.sync_api import sync_playwright

    import analyzer
    import free_research
    import local_inspector
    import main as scan_main
    import my_list
    import ocr_reader
    import photo_reader
    from scrapers import mercari as mercari_scraper
    from scrapers import yahoo_auctions, vector_park, trefac_fashion, rakuma, yahoo_flea_market, yahoo_shopping, rakuten

    if not available():
        raise ValueError("この Mac では写真の照合が使えません（macOS と Vision の部品が必要です）")
    entries = select_entries(req.get("model_ids") or None)
    if not entries:
        raise ValueError("調べるモデルがありません（モデルを登録して「探す」にしてください）")
    groups = _groups(entries)
    started = time.time()
    for k in stats:
        stats[k] = 0
    analyzer.reset_session()
    photo_reader.reset_session(settings)
    ocr_reader.reset_session(settings)
    local_inspector.reset_session(settings)
    analyzer.set_photo_check(photo_reader.condition_enabled() or local_inspector.enabled())
    yahoo_auctions.reset_retry_state()
    yahoo_flea_market.reset_retry_state()
    for mod in (yahoo_auctions, mercari_scraper, vector_park, trefac_fashion, rakuma, yahoo_flea_market, yahoo_shopping, rakuten):
        mod._image_urls.clear()
    yahoo_shopping._descriptions.clear()
    database.init_db()
    _cache_init()
    my_list.register_aliases([g["alias"] for g in groups])
    for g in groups:
        free_research.ensure_aliases(g["brand"])
    # 種類・形が名前から分からないモデルは、登録写真から1回だけ推定しておく（Mac内AI がある Mac だけ・保存して使い回す）
    import model_learn
    import image_judge
    model_learn.reset_stats()
    image_judge.reset()
    import look_judge
    look_judge.reset_stats()
    _img_mode = image_judge.resolve(settings)
    if settings.get("model_shape_image_check", True):
        print(f"[画像の判定] {image_judge.label(_img_mode)}"
              + (f"・モデル {image_judge.PRECISE_MODEL}（料金がかかります）" if _img_mode == "precise" else ""))
    if settings.get("model_shape_image_check", True):
        try:
            model_learn.ensure_photo_shapes(entries)
            entries = select_entries(req.get("model_ids") or None)
            groups = _groups(entries)
        except Exception as ex:
            print(f"  [種類・形] 写真からの推定を飛ばしました（{type(ex).__name__}）")

    print("=" * 50)
    print(f"登録モデルでリサーチ開始: モデル {len(entries)}件（{'・'.join(e['name'] for e in entries[:6])}"
          f"{' ほか' if len(entries) > 6 else ''}）/ 検索 {len(groups)}組 / 仕入れ先 {','.join(sorted(sources or []))}")
    print("=" * 50)

    playwright = sync_playwright().start()
    try:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = mercari_scraper.new_page(browser)
            deals: list[Deal] = []
            for i, g in enumerate(groups):
                if should_stop and should_stop():
                    print("\n[中断] ユーザー操作によりリサーチを中断しました")
                    break
                if progress:
                    progress(i, len(groups), f"{g['brand']} {g['query']}".strip())
                try:
                    fn = _scan_words if g.get("words") else _scan_group
                    deals += fn(page, g, settings, sources, i, len(groups), progress, should_stop, scan_main, live)
                except Exception as e:
                    print(f"  [エラー] {g['brand']} {g['query']} を飛ばしました: {e}")
            # 検索ワード・型番で探した結果は、写真の傷・汚れ確認（利益額で落とす）を通さない（足切りは仕入れ上限で済ませている）
            by_words = [d for d in deals if is_words_deal(d)]
            rest = [d for d in deals if not is_words_deal(d)]
            deals = scan_main._check_photo_conditions(rest, settings, page, len(groups),
                                                      progress=progress, should_stop=should_stop, live=live) + by_words
            uniq: dict[str, Deal] = {}
            for d in deals:
                if d.item.url not in uniq or d.estimated_profit > uniq[d.item.url].estimated_profit:
                    uniq[d.item.url] = d
            final = free_research._merge_cross_listed(list(uniq.values()))
            # 件数は、同じ出品・他の仕入れ先の同じ商品をまとめたあとの最終結果で数え直す（画面の見出しの件数と同じ）
            tc = tier_counts(final)
            if any(tc.values()):
                stats["tier_A"], stats["tier_B"], stats["tier_C"], stats["over_cap"] = tc["A"], tc["B"], tc["C"], tc["over"]
                stats["final_counted"] = 1
            return final
        finally:
            browser.close()
    finally:
        playwright.stop()
        stats["seconds"] = time.time() - started
        print(f"\n[登録モデル統計] 所要 {stats['seconds'] / 60:.1f}分 / 取得 {stats['searched']}件 → タイトルの条件に合う {stats['titled']}件 → "
              f"写真を照合 {stats['compared']}件（新しく取得 {stats['downloaded']}枚・保存済み {stats['cached']}枚・写真なし {stats['noimg']}件）→ "
              f"一致 {stats['strong']}件・似ている（要確認） {stats['weak']}件")
        try:
            import model_learn
            print(model_learn.summary_line())
            stats["learn"] = dict(model_learn.stats)
            import look_judge
            ls = look_judge.stats
            if ls["checked"] or ls["failed"]:
                print(f"[見分けるポイント] AIで確認 {ls['checked']}件（新しく {ls['new']}件・保存済み {ls['cached']}件）→ 合う {ls['yes']}件・"
                      f"合わない {ls['no']}件・わからない {ls['unsure']}件"
                      + (f"・答えなし {ls['failed']}件" if ls["failed"] else "")
                      + (f" / 上限の件数を超えて見なかった {ls['skipped_over_max']}件" if ls["skipped_over_max"] else ""))
                stats["look"] = dict(ls)
            import image_judge
            if image_judge.resolve(settings) == "precise":
                print(image_judge.summary_line())
        except Exception:
            pass
        qh = stats.get("query_hits") if isinstance(stats.get("query_hits"), list) else []
        if qh:
            zero = [f"{x['model']}「{x['query']}」" for x in qh if not x["n"]]
            print(f"[検索ワードの件数] 検索 {len(qh)}回・0件の検索ワード {len(zero)}個{'： ' + '、'.join(zero) if zero else ''}")
        if stats.get("desc_read"):
            print(f"[説明文] 読んだ {stats['desc_read']}件・取れなかった {stats.get('desc_failed', 0)}件")
        if stats.get("junk_kids") or stats.get("junk_accessory") or stats.get("junk_goods"):
            print(f"[タイトルで除外] キッズ {stats.get('junk_kids', 0)}件・付属品だけ {stats.get('junk_accessory', 0)}件・"
                  f"財布・バッグ・小物 {stats.get('junk_goods', 0)}件")
        if stats.get("tier_A") or stats.get("tier_B") or stats.get("tier_C"):
            print(f"[検索ワード・型番で探した結果（画面と同じ数）] 上限内: A 型番一致 {stats.get('tier_A', 0)}件・B モデル名一致 {stats.get('tier_B', 0)}件・"
                  f"C 写真だけ似ている {stats.get('tier_C', 0)}件 / 上限を超えている {stats.get('over_cap', 0)}件")


def _scan_group(page, g: dict, settings: dict, sources, index: int, total: int, progress, should_stop,
                scan_main, live=None) -> list[Deal]:
    import analyzer
    import free_research
    import model_extractor

    brand, query, entries = g["brand"], g["query"], g["entries"]
    strong = float(settings.get("model_match_strong", DEFAULTS["model_match_strong"]))
    weak = min(strong, float(settings.get("model_match_weak", DEFAULTS["model_match_weak"])))
    commission = settings["mercari_commission_rate"]
    ship = settings["assumed_shipping_cost"]
    min_profit = settings["min_profit_yen"]
    per_source = settings["search_items_per_source"]

    # 登録写真の特徴量（＋「正しい」にした出品の写真。「違う」の写真は順位を下げるのに使う）
    import model_learn
    refs = []   # (モデル, 写真ファイル, ベクトル)
    wrong_refs = []   # (モデル, 写真ファイル, ベクトル)
    for e in entries:
        for file, v in _entry_vectors(e):
            refs.append((e, file, v))
        rr, wr = model_learn.example_vectors(e["id"])
        refs += [(e, file, v) for file, v in rr]
        wrong_refs += [(e, file, v) for file, v, _r in wr]
    label = f"{brand} {query}".strip()
    print(f"\n■ [{label}] 登録モデル {len(entries)}件（{'・'.join(e['name'] + ' ¥' + format(e['price'], ',') for e in entries)}）")
    if not refs:
        print("  登録写真を読み込めませんでした（写真を登録し直してください）")
        return []

    # 1) 仕入れ先を検索。仕入れ値の上限 = いちばん高い相場で、新品同様（係数1.30）でも利益が出なくなる値段
    top = max(e["price"] for e in entries)
    max_buy = int(top * 1.30 * (1 - commission)) - ship - min_profit
    if max_buy <= 0:
        print("  相場が低く、最低利益額に届く仕入れ値がありません")
        return []
    queries = [f"{bq} {query}".strip() for bq in free_research.brand_queries(brand)]
    fetchers = scan_main.source_fetchers(page, settings, max_buy, 0, per_source, [], False)
    fetchers = [(k, f) for k, f in fetchers if sources is None or k in sources]
    n_search = len(fetchers) * len(queries)
    items, seen = [], set()
    no = 0
    for key, fetch in fetchers:
        for q in queries:
            if should_stop and should_stop():
                return []
            no += 1
            if progress:
                progress(index, total, f"{q}（{scan_main.SOURCE_LABELS[key]}）", no - 1, n_search)
            got = fetch(q)
            new = [it for it in got if it.url and it.url not in seen]
            seen.update(it.url for it in new)
            print(f"  [{scan_main.SOURCE_LABELS[key]}] 「{q}」 {len(got)}件（新規 {len(new)}件）")
            if not isinstance(stats.get("query_hits"), list):
                stats["query_hits"] = []
            stats["query_hits"].append({"model": label, "id": e["id"], "source": key, "query": q, "n": len(got), "new": len(new)})
            items += new
            time.sleep(1)
    stats["searched"] += len(items)

    # 2) タイトル（ブランド名あり・「〜風」でない・偽物や箱だけでない）
    like_re = free_research._brand_like_re(brand)
    kept = []
    for it in items:
        t = free_research._norm(it.title)
        if not model_extractor.has_brand(it.title, brand) or like_re.search(t) or _BAD_RE.search(t):
            continue
        kept.append(it)
    print(f"  タイトルの条件に合う出品 {len(kept)}件 / 取得 {len(items)}件")
    stats["titled"] += len(kept)
    if not kept:
        return []

    # 3) Yahoo!ショッピングの送料を足して、仕入れ値の上限を確認し直す
    kept = scan_main.fill_shopping_postage(kept, settings, should_stop)
    kept = [it for it in kept if it.price <= max_buy]

    # 4) 写真の照合（出品の1枚目の写真 × 登録写真。いちばん似ている登録モデルを採用）
    def on_step(done, n):
        if progress:
            progress(index, total, f"{label}：写真を照合中（{done}/{n}）", n_search, n_search)
    vectors = _item_vectors(kept, should_stop, on_step)
    stats["compared"] += len(vectors)
    deals: list[Deal] = []
    n_strong = n_weak = 0
    rejected_by: dict[str, set] = {}
    for it in kept:
        v = vectors.get(it.url)
        if v is None:
            continue
        best_sim, best_e, best_file = -1.0, None, ""
        for e, file, rv in refs:
            s = similarity(v, rv)
            if s > best_sim:
                best_sim, best_e, best_file = s, e, file
        if best_e is None or best_sim < weak:
            continue
        if it.url in rejected_by.setdefault(best_e["id"], model_learn.rejected_urls(best_e["id"])):
            continue      # 「違う」を押した出品は出さない
        sim_wrong = max((similarity(v, rv) for e2, _f, rv in wrong_refs if e2["id"] == best_e["id"]), default=-1.0)
        level = "strong" if best_sim >= strong else "weak"
        market = MarketPrice(keyword=f"{brand} {best_e['name']}", avg_price=best_e["price"],
                             median_price=best_e["price"], min_price=best_e["price"], max_price=best_e["price"],
                             sample_count=0)
        deal = analyzer.calculate_deal(it, market.keyword, market, commission_rate=commission,
                                       shipping_cost=ship, min_profit=min_profit)
        if deal is None:
            continue
        if level == "strong":
            n_strong += 1
        else:
            n_weak += 1
        deal.brand = brand
        deal.model = ""
        deal.category = best_e["name"]
        deal.search_keyword = label
        deal.free_info = {
            "mode": "model", "basis": "registered",
            "confidence": "高" if level == "strong" else "中",
            "gender": "", "genre_market": None, "model_market": None, "features": [],
            "registered": {"id": best_e["id"], "name": best_e["name"], "price": best_e["price"],
                           "similarity": round(best_sim, 3), "level": level, "photo": best_file},
        }
        if sim_wrong >= weak and sim_wrong > best_sim:
            deal.free_info["registered"]["learn"] = {
                "demoted": True, "note": f"「違う」にした商品の写真のほうに似ています（似ている度 {sim_wrong:.2f}）"}
            model_learn.stats["demoted"] += 1
        deals.append(deal)
        if live:
            live.deal(deal)
    # 覚えた除外ワード・種類・形（文章 → 画像）。外したものは消さずに excluded の印
    for e in entries:
        mine = [d for d in deals if d.free_info["registered"]["id"] == e["id"]]
        if not mine:
            continue
        try:
            model_learn.apply(e, mine, {}, settings,
                              step=(lambda text: progress(index, total, text, n_search, n_search)) if progress else None,
                              should_stop=should_stop)
        except Exception as ex:
            print(f"  [種類・形と学習] 当てはめでエラー（飛ばして続けます）: {type(ex).__name__}: {ex}")
    _touch_live(live)
    stats["strong"] += n_strong
    stats["weak"] += n_weak
    deals.sort(key=lambda d: (bool(d.free_info["registered"].get("excluded")),
                              bool((d.free_info["registered"].get("learn") or {}).get("demoted")), -d.estimated_profit))
    print(f"  写真が一致 {n_strong}件・似ている（要確認） {n_weak}件（利益の条件に合うもの）")
    print(f"  --> {len(deals)} 件の案件 [登録モデル]")
    return deals


# 仕入れ上限（2026-11-30）: メルカリの売れ値 × 割合。上限は「本体＋送料」の合計
# 2026-12-16: 売れ値は中央値 → 平均（上下10%を除いた分）に、既定の割合は 60% → 50% に変更
DEFAULT_BUY_RATIO = 0.50
_MIN_SOLD = 3                 # 売り切れがこれ未満なら「相場データ不足」（登録した相場で計算）
_ASSUMED_SHIP = 1000          # 送料が分からないときの仮の送料
_SHIP_NEAR = 1.20             # 送料を調べるために商品ページを読むのは、本体が上限の 1.2倍以下の出品だけ
_SHIP_TABLE = "model_ship_cache"
_SHIP_CACHE_DAYS = 14


def sold_market(page, e: dict, brand: str, settings: dict, num_pats, terms: list[str]) -> dict:
    """そのモデルのメルカリ売り切れ（ログインなし）。検索ワード（型番の形の言葉を除く。それしか無ければ型番）で取り、
    型番かモデル名が合う売り切れだけで平均・中央値を出す（色違い・年式違いも同じモデル）。
    戻り値 {base, mean, median, max, min, used, n, queries, enough, source: "sold"/"registered"}。
    base = 仕入れ上限のもとにする売れ値（売り切れ3件以上なら平均〔上下10%を除いた分〕、足りなければ登録した相場）"""
    import free_research
    count = int(settings.get("free_sold_sample_count", 120))
    hours = float(settings.get("price_cache_hours", 80))
    import categories
    queries = plain_words(e) or [_number_core(n) for n in entry_numbers(e)]
    mcls = categories.of_entry(e)
    seen, prices = set(), []
    n_junk = 0
    try:
        import model_learn
        learned = [w["word"] for w in model_learn.rules_of(e["id"])["words"]]
    except Exception:
        learned = []
    if not (terms or num_pats):
        # 決め手の言葉も型番も無いモデル（2026-12-09）: 一般的な言葉で取った売り切れは別のモデルが混ざるので、登録した相場を使う
        print("  [相場] 決め手の言葉・型番が無いモデルなので、メルカリの売り切れは使わず登録した相場で計算します")
        return {"base": int(e["price"]), "median": int(e["price"]), "n": 0, "queries": queries, "enough": False,
                "source": "registered", "cat_out": 0, "no_terms": True}
    cat_out = []     # カテゴリーが違うので相場から外した売り切れ（ベスト混入で相場がずれるのを防ぐ。型番一致は外さない）
    for q in queries:
        try:
            got = free_research._sold_items(page, q, count, hours)
        except Exception as ex:
            print(f"  [相場] 「{q}」の売り切れを取れませんでした: {ex}")
            continue
        for r in got:
            url, title = r.get("url", ""), r.get("title", "")
            if not url or url in seen or not r.get("price"):
                continue
            t = free_research._norm(title)
            if _BAD_RE.search(t):
                continue
            by_number = match_number(title, num_pats)
            if not (by_number or match_name(title, terms)):
                continue
            if junk_reason(title, e, mcls)[0] or (learned and has_excluded(title, learned)):
                n_junk += 1          # キッズ・付属品だけ・小物・覚えた除外ワード（タイトル）は相場に入れない
                continue
            seen.add(url)
            if mcls and not by_number and r.get("cat"):
                power, why = categories.check(e, r["cat"], mcls, title)
                if power == "strong":
                    cat_out.append({"price": int(r["price"]), "title": title, "url": url, "reason": why})
                    continue
            prices.append(int(r["price"]))
    if cat_out:
        print(f"  [相場] カテゴリーが違う売り切れ {len(cat_out)}件を相場から外しました"
              f"（例: {cat_out[0]['reason']}「{cat_out[0]['title'][:30]}」¥{cat_out[0]['price']:,}）")
    if n_junk:
        print(f"  [相場] キッズ・付属品だけ・小物・覚えた除外ワードの売り切れ {n_junk}件を相場から外しました")
    summ = free_research.summarize(prices) if len(prices) >= _MIN_SOLD else None
    if summ:
        return {"base": summ["mean"], "mean": summ["mean"], "median": summ["median"], "max": max(prices), "min": min(prices),
                "used": summ["used"], "n": summ["n"], "q1": summ["q1"], "q3": summ["q3"],
                "queries": queries, "enough": True, "source": "sold", "cat_out": len(cat_out)}
    return {"base": int(e["price"]), "median": int(e["price"]), "n": len(prices), "queries": queries, "enough": False,
            "source": "registered", "cat_out": len(cat_out)}


def buy_cap(mk: dict, ratio: float) -> tuple[int, str]:
    """sold_market の結果 → (仕入れ上限, ログに出す根拠の1行)。仕入れ上限 = 平均（足りなければ登録した相場）× 割合（送料込み）"""
    cap = int(mk["base"] * ratio)
    pct = int(round(ratio * 100))
    cat_note = f"・カテゴリー違い {mk['cat_out']}件は除く" if mk.get("cat_out") else ""
    if mk["enough"]:
        used = mk.get("used", mk["n"])
        cut = f"・上下10%の {mk['n'] - used}件を除いた {used}件で計算" if used < mk["n"] else ""
        return cap, (f"メルカリ売り切れ {mk['n']}件{cut}{cat_note}: 最高 ¥{mk['max']:,}・最低 ¥{mk['min']:,}・"
                     f"平均 ¥{mk['mean']:,}・中央値 ¥{mk['median']:,} → 平均 ¥{mk['mean']:,} × {pct}% → 仕入れ上限 ¥{cap:,}（送料込み）")
    return cap, (f"相場データ不足（合う売り切れ {mk['n']}件{cat_note}）のため登録した相場 ¥{mk['base']:,} × {pct}% → "
                 f"仕入れ上限 ¥{cap:,}（送料込み）")


def _ship_cache_init() -> None:
    with database._conn() as conn:
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {_SHIP_TABLE} (
            url TEXT PRIMARY KEY, fee INTEGER, payer TEXT NOT NULL, created_at TEXT NOT NULL)""")


def _ship_cache_get(urls: list[str]) -> dict[str, tuple]:
    out = {}
    if not urls:
        return out
    since = datetime.fromtimestamp(time.time() - _SHIP_CACHE_DAYS * 86400).isoformat(timespec="seconds")
    with database._conn() as conn:
        for i in range(0, len(urls), 400):
            chunk = urls[i:i + 400]
            for r in conn.execute(f"SELECT url, fee, payer FROM {_SHIP_TABLE} WHERE created_at >= ? AND url IN "
                                  f"({','.join('?' * len(chunk))})", [since] + chunk).fetchall():
                out[r["url"]] = (r["fee"], r["payer"])
    return out


def _ship_cache_put(url: str, fee, payer: str) -> None:
    with database._conn() as conn:
        conn.execute(f"INSERT OR REPLACE INTO {_SHIP_TABLE} (url, fee, payer, created_at) VALUES (?, ?, ?, ?)",
                     (url, fee, payer, _now()))


def _page_shipping(it):
    """商品ページを読んだときに控えた送料 → (円 or None, 負担 "込み"/"着払い"/"金額") 。分からなければ None"""
    from scrapers import mercari as mercari_scraper, rakuma, trefac_fashion
    if it.source == "mercari_cheap" and it.url in mercari_scraper._shipping:
        p = mercari_scraper._shipping[it.url]
        return (0, "込み") if p == "込み" else (None, "着払い")
    if it.source == "rakuma" and it.url in rakuma._shipping:
        p = rakuma._shipping[it.url]
        return (0, "込み") if p == "込み" else (None, "着払い")
    if it.source == "trefac" and it.url in trefac_fashion._shipping:
        return (int(trefac_fashion._shipping[it.url]), "金額")
    return None


def fill_shipping(items: list, cap: int, page, should_stop=None) -> dict[str, tuple]:
    """出品の送料 {url: (円 or None, 負担, 出品ページから分かったか)}。
    ヤフオク・Yahoo!ショッピングは検索結果・既に読んだ商品ページの送料、Yahoo!フリマは全品送料込み。
    メルカリ・ラクマ・トレファクは商品ページの「配送料の負担」「送料」（説明文を読んだときに控えたもの → 保存済み →
    本体が上限の 1.2倍以下の出品だけ 新しく商品ページを読む）。ベクトルパークは商品ページに送料が無いので仮の送料"""
    from scrapers import yahoo_auctions, mercari as mercari_scraper, rakuma, trefac_fashion
    _ship_cache_init()
    out: dict[str, tuple] = {}
    cached = _ship_cache_get([it.url for it in items if it.source in ("mercari_cheap", "rakuma", "trefac")])
    todo = []
    for it in items:
        if it.shipping is not None:                                   # Yahoo!ショッピング（商品ページの送料）
            out[it.url] = (it.shipping, "金額", not it.postage_estimated)
        elif it.source == "yahoo_flea":
            out[it.url] = (0, "込み", True)
        elif it.source == "yahoo_auctions" and it.url in yahoo_auctions._shipping:
            out[it.url] = (yahoo_auctions._shipping[it.url], "金額", True)
        elif it.source in ("mercari_cheap", "rakuma", "trefac"):
            got = _page_shipping(it)
            if got:
                out[it.url] = (got[0], got[1], True)
                _ship_cache_put(it.url, got[0], got[1])
            elif it.url in cached:
                fee, payer = cached[it.url]
                out[it.url] = (fee, payer, True)
            elif it.price <= cap * _SHIP_NEAR:
                todo.append(it)
    # 本体が上限に近い・下回る出品だけ、送料を調べるために商品ページを読む（取得間隔は説明文と同じ）
    if todo:
        t0 = time.time()
        murls = [it.url for it in todo if it.source == "mercari_cheap"]
        if murls and page is not None:
            mercari_scraper.get_descriptions(page, murls)
        for it in todo:
            if should_stop and should_stop():
                break
            if it.source == "rakuma":
                rakuma.get_description(it.url)
                time.sleep(1)
            elif it.source == "trefac":
                trefac_fashion.get_description(it.url)
                time.sleep(1)
            got = _page_shipping(it)
            if got:
                out[it.url] = (got[0], got[1], True)
                _ship_cache_put(it.url, got[0], got[1])
        sec = time.time() - t0
        stats["ship_fetch"] = stats.get("ship_fetch", 0) + len(todo)
        stats["ship_seconds"] = stats.get("ship_seconds", 0.0) + sec
        print(f"  [送料] 上限に近い {len(todo)}件の商品ページで送料を確認（{sec:.0f}秒）")
    return out


def _buy_total(it, ship: dict) -> tuple[int, int, str, bool]:
    """(本体＋送料の合計, 送料, 送料の書き方, 出品ページで分かったか)。
    送料込み = 0。着払いで金額が分からない・送料が分からない = 仮に ¥1,000"""
    if it.shipping is not None:                                   # Yahoo!ショッピング・楽天市場は price に送料を含めている
        known = not it.postage_estimated
        where = "検索結果より" if it.source == "rakuten" else "出品ページより"
        note = (f"送料無料（{where}）" if not it.shipping else
                f"送料 ¥{it.shipping:,}（{where if known else '仮'}）")
        return it.price, it.shipping, note, known
    fee, payer, known = ship.get(it.url, (None, "", False))
    if known and fee is not None:
        note = "送料込み（出品ページより）" if fee == 0 and payer == "込み" else (
            "送料無料（出品ページより）" if fee == 0 else f"送料 ¥{fee:,}（出品ページより）")
        return it.price + fee, fee, note, True
    if known and payer == "着払い":
        return it.price + _ASSUMED_SHIP, _ASSUMED_SHIP, f"着払い・送料 ¥{_ASSUMED_SHIP:,}（仮）", False
    return it.price + _ASSUMED_SHIP, _ASSUMED_SHIP, f"送料 ¥{_ASSUMED_SHIP:,}（仮）", False

def is_over_cap(total_buy: int, cap: int) -> bool:
    """本体＋送料が仕入れ上限を超えているか。定額もオークションも同じ（オークションは今の値段が
    入札上限〔上限 − 送料〕を超えていれば「上限を超えている」。2026-12-03 まではオークションを常に上限内にしていた）"""
    return total_buy > cap


def tier_counts(deals: list) -> dict:
    """検索ワード・型番の結果の件数 {"A","B","C": 上限内の件数, "over": 上限を超えている件数}（画面の見出しと同じ数え方）"""
    out = {"A": 0, "B": 0, "C": 0, "over": 0}
    for d in deals:
        r = ((d.free_info or {}).get("registered") or {}) if not isinstance(d, dict) else \
            (((d.get("free_info") or {}).get("registered")) or {})
        t = r.get("tier")
        if not t:
            continue
        if r.get("excluded"):
            out["excluded"] = out.get("excluded", 0) + 1
            continue
        if r.get("over_cap"):
            out["over"] += 1
        elif t in out:
            out[t] += 1
    return out


def _touch_live(live) -> None:
    """途中経過の案件に印（除外・順位を下げる）を書いたあと、画面の途中経過を作り直させる"""
    if live is not None and hasattr(live, "lock") and hasattr(live, "version"):
        with live.lock:
            live.version += 1


def _settle_look_only(deals: list, counts: dict, live=None) -> list:
    """似ている度が weak 未満で、見分けるポイントの確認のためだけに残した候補（look_only）を片付ける（2026-12-16）:
    AI が「合う」と答えたものだけ C として残し、それ以外（合わない・わからない・答えなし・ほかの理由で除外）は今までどおり出さない"""
    import look_judge
    out = []
    for d in deals:
        r = d.free_info["registered"]
        if not r.get("look_only"):
            out.append(d)
            continue
        if (r.get("look") or {}).get("verdict") == "yes" and not r.get("excluded"):
            r.pop("look_only", None)
            counts["C"] += 1                  # look_only は上限内だけ
            stats["cand_C"] += 1
            stats["look_added"] = stats.get("look_added", 0) + 1
            out.append(d)
            if live:
                live.deal(d)
        else:
            look_judge.stats["dropped"] += 1
    return out


def is_words_deal(d) -> bool:
    """検索ワード・型番で探したモデルの結果か（仕入れ上限だけで判定する。利益額で落とさない）"""
    return bool(((d.free_info or {}).get("registered") or {}).get("tier"))


def _scan_words(page, g: dict, settings: dict, sources, index: int, total: int, progress, should_stop,
                scan_main, live=None) -> list[Deal]:
    """検索ワード・型番があるモデル（2026-11-30）: その言葉で仕入れ先を直接検索し、文字で同じモデルか決める。
    A = 型番一致（タイトル・説明文。年式違い・色違いも同じモデル）/ B = モデル名一致 / C = 文字は合わないが写真が似ている。
    写真の似ている度は 足切りではなく 並べる順（B・C）と C の判定だけに使う。
    仕入れ上限 = メルカリ売れ値の平均 × 割合（本体＋送料）。上限を超える定額の出品は消さずに over_cap の印を付ける。
    オークションは今の値段で落とさず、入札上限（上限 − 送料）を出す"""
    import analyzer
    import free_research
    import model_extractor
    from scrapers import yahoo_flea_market, rakuten

    e = g["entries"][0]
    brand = g["brand"]
    strong = float(settings.get("model_match_strong", DEFAULTS["model_match_strong"]))
    weak = min(strong, float(settings.get("model_match_weak", DEFAULTS["model_match_weak"])))
    commission = settings["mercari_commission_rate"]
    ship = settings["assumed_shipping_cost"]
    per_source = settings["search_items_per_source"]
    ratio = float(settings.get("model_buy_ratio") or DEFAULT_BUY_RATIO)
    num_pats = number_patterns(entry_numbers(e))
    terms = name_terms(e, brand)
    queries = search_queries(e)
    label = f"{brand} {e['name']}"
    print(f"\n■ [{label}] 検索ワード・型番で探す（登録した相場 ¥{e['price']:,}）")
    print(f"  検索する言葉 {len(queries)}個: {'、'.join(queries)}")
    print(f"  モデル名として見る言葉: {'、'.join(term_display(t) for t in terms) or '（なし）'} / 型番 {len(num_pats)}個（年式違いも一致）")

    # 0) 相場（メルカリ売れ値の平均）と仕入れ上限
    if progress:
        progress(index, total, f"{label}：メルカリの売れ値を調べています", 0, 1)
    mk = sold_market(page, e, brand, settings, num_pats, terms)
    cap, basis = buy_cap(mk, ratio)
    print(f"  [仕入れ上限] {basis}")
    market_info = {"base": mk["base"], "mean": mk.get("mean"), "median": mk["median"], "n": mk["n"],
                   "enough": mk["enough"], "source": mk["source"],
                   "cat_out": mk.get("cat_out", 0),
                   "ratio": ratio, "cap": cap, "basis": basis}
    if not isinstance(stats.get("markets"), list):
        stats["markets"] = []
    stats["markets"].append({"name": label, **market_info})
    # 検索は売れ値まで取る（上限を超える出品も「上限を超えている」に残すため）
    search_max = int(mk["base"])

    # 1) 検索（仕入れ先 × 言葉）。同じ出品は URL で1件に。Yahoo!フリマが混雑（429）なら、少し待ってこの回は Yahoo!フリマを休む
    fetchers = scan_main.source_fetchers(page, settings, search_max, 0, per_source, [], False)
    fetchers = [(k, f) for k, f in fetchers if sources is None or k in sources]
    n_search = len(fetchers) * len(queries)
    items, seen, found_by = [], set(), {}
    no = 0
    for key, fetch in fetchers:
        for q in queries:
            if should_stop and should_stop():
                return []
            no += 1
            if progress:
                progress(index, total, f"{q}（{scan_main.SOURCE_LABELS[key]}）", no - 1, n_search)
            got = fetch(q)
            new = [it for it in got if it.url and it.url not in seen]
            seen.update(it.url for it in new)
            for it in new:
                found_by[it.url] = q
            print(f"  [{scan_main.SOURCE_LABELS[key]}] 「{q}」 {len(got)}件（新規 {len(new)}件）")
            if not isinstance(stats.get("query_hits"), list):
                stats["query_hits"] = []
            stats["query_hits"].append({"model": label, "id": e["id"], "source": key, "query": q, "n": len(got), "new": len(new)})
            items += new
            if key == "yahoo_flea" and yahoo_flea_market.last_status == 429:
                print("  [Yahoo!フリマ] 混雑しているため（429）、30秒待って この回の Yahoo!フリマの検索をやめます")
                time.sleep(30)
                break
            if key == "rakuten" and rakuten.last_status == 429:
                print("  [楽天市場] 混雑しているため（429）、30秒待って この回の楽天市場の検索をやめます")
                time.sleep(30)
                break
            time.sleep(2 if key == "rakuten" else 1)
    stats["searched"] += len(items)

    # 2) タイトル（偽物・箱だけ・「〜風」は除く）
    like_re = free_research._brand_like_re(brand)
    kept = []
    for it in items:
        t = free_research._norm(it.title)
        if like_re.search(t) or _BAD_RE.search(t):
            continue
        kept.append(it)
    rejected = rejected_urls(e["id"])
    if rejected:
        n0 = len(kept)
        kept = [it for it in kept if it.url not in rejected]
        stats["rejected_skip"] = stats.get("rejected_skip", 0) + (n0 - len(kept))
        print(f"  「違う」を押した出品 {n0 - len(kept)}件を除きました（記録 {len(rejected)}件）")
    kept = scan_main.fill_shopping_postage(kept, settings, should_stop)
    stats["titled"] += len(kept)
    print(f"  タイトルの条件に合う出品 {len(kept)}件 / 取得 {len(items)}件")
    if not kept:
        return []

    # 3) 文字で判定: タイトル → （型番が無ければ）説明文
    info: dict[str, dict] = {}
    for it in kept:
        tier, hit, where = classify(it.title, "", num_pats, terms)
        info[it.url] = {"tier": tier, "hit": hit, "where": where}
    need_desc = [it for it in kept if info[it.url]["tier"] != "A"]
    need_desc.sort(key=lambda it: info[it.url]["tier"] != "B")   # 上限があるので、タイトルにモデル名がある出品を先に
    need_desc = need_desc[:_DESC_MAX]
    descs = {}
    if need_desc:
        if progress:
            progress(index, total, f"{label}：説明文で型番を確認中（{len(need_desc)}件）", n_search, n_search)
        descs = scan_main.fetch_descriptions(need_desc, page, should_stop)
        stats["desc_read"] += len(need_desc)
        n_fail = sum(1 for it in need_desc if not descs.get(it.url))
        stats["desc_failed"] = stats.get("desc_failed", 0) + n_fail
        if n_fail:
            print(f"  [説明文] 取れなかった出品 {n_fail}件 / {len(need_desc)}件")
    out_items = []
    for it in kept:
        d = descs.get(it.url, "") or ""
        if d and info[it.url]["tier"] != "A":
            tier, hit, where = classify(it.title, d, num_pats, terms)
            if tier and (tier == "A" or not info[it.url]["tier"]):
                info[it.url] = {"tier": tier, "hit": hit, "where": where}
        # 型番が合わない出品は、タイトルか説明文にブランド名があるものだけ（検索の言葉が説明文にあるだけの別ブランドを除く）
        if info[it.url]["tier"] != "A" and not (model_extractor.has_brand(it.title, brand)
                                                or (d and model_extractor.has_brand(d, brand))):
            continue
        out_items.append(it)
    kept = out_items

    # 送料（本体＋送料で上限と比べる）
    ship_map = fill_shipping(kept, cap, page, should_stop)

    # 4) 写真の似ている度（足切りにはしない。B・C の並び順と C の判定に使う）
    #    「正しい」の写真（right_refs）も登録写真と同じように使い、「違う」の写真（wrong_refs）のほうが似ていれば順位を下げる
    import model_learn
    refs = [(file, v) for file, v in _entry_vectors(e)]
    right_refs, wrong_refs = model_learn.example_vectors(e["id"])
    vectors = {}
    if refs or right_refs:
        def on_step(done, n):
            if progress:
                progress(index, total, f"{label}：写真を比べています（{done}/{n}）", n_search, n_search)
        vectors = _item_vectors(kept, should_stop, on_step)
        stats["compared"] += len(vectors)

    deals: list[Deal] = []
    counts = {"A": 0, "B": 0, "C": 0}
    n_over = 0
    # 見分けるポイント（2026-12-16）があるモデルは、似ている度が weak 未満の候補も AI に見せる（look_only の印。合わなければ後で落とす）
    look_wide = bool(e.get("look_point")) and settings.get("model_look_check", True)
    for it in kept:
        inf = info[it.url]
        best_sim, best_file = -1.0, (refs[0][0] if refs else "")
        sim_right = sim_wrong = -1.0
        wrong_file = ""
        v = vectors.get(it.url)
        if v is not None:
            for file, rv in refs:
                s = similarity(v, rv)
                if s > best_sim:
                    best_sim, best_file = s, file
            sim_right, right_file = model_learn.best_of(v, right_refs)
            sim_wrong, wrong_file = model_learn.best_of(v, wrong_refs)
            if sim_right > best_sim:
                # 「正しい」にした出品の写真のほうが似ている → その似ている度で並べる（写真だけで C にも入る）
                best_sim, best_file = sim_right, right_file
                model_learn.stats["right_boost"] += 1
        tier = inf["tier"]
        look_only = False
        if not tier:
            if best_sim < weak:
                if not look_wide:
                    continue
                look_only = True
            # 写真が似ていても、別のモデルの型番（タトラスの MTA17A4289 等）が書かれていれば別物
            if other_number(it.title + "\n" + (descs.get(it.url, "") or ""), e, num_pats):
                if not look_only:
                    stats["c_other_number"] = stats.get("c_other_number", 0) + 1
                continue
            tier, inf = "C", {"tier": "C", "hit": "", "where": ""}
        if not look_only:
            stats[f"cand_{tier}"] += 1
        market = MarketPrice(keyword=label, avg_price=mk["base"], median_price=mk["base"], min_price=mk["base"],
                             max_price=mk["base"], sample_count=mk["n"])
        # 足切りは仕入れ上限だけで行う（利益額・相場の20%未満の確認・写真の傷汚れでは落とさない）
        deal = analyzer.calculate_deal(it, market.keyword, market, commission_rate=commission,
                                       shipping_cost=ship, min_profit=-10**9, sanity=False)
        if deal is None:
            continue
        total_buy, buy_ship, ship_note, ship_known = _buy_total(it, ship_map)
        stats["ship_actual" if ship_known else "ship_assumed"] = stats.get("ship_actual" if ship_known else "ship_assumed", 0) + 1
        auction = bool(it.is_auction)
        bid_cap = cap - buy_ship if auction else None
        over = is_over_cap(total_buy, cap)
        if look_only and (over or not it.image_url):
            continue      # 上限を超えている・写真が無い → AI で見ないので今までどおり出さない
        if not look_only:
            n_over += over
            if not over:
                counts[tier] += 1
        level = "strong" if best_sim >= strong else ("weak" if best_sim >= weak else "none")
        deal.brand = brand
        deal.model = inf["hit"] if tier == "A" else ""
        deal.category = e["name"]
        deal.search_keyword = found_by.get(it.url, label)
        deal.free_info = {
            "mode": "model", "basis": "registered", "confidence": _TIER_CONF[tier],
            "gender": "", "genre_market": None, "model_market": None, "features": [],
            "registered": {"id": e["id"], "name": e["name"], "price": mk["base"],
                           "registered_price": e["price"],
                           "similarity": round(best_sim, 3) if best_sim >= 0 else None, "level": level,
                           "photo": best_file, "tier": tier, "tier_label": TIER_LABELS[tier],
                           "matched": inf["hit"], "matched_in": inf["where"],
                           "found_by": found_by.get(it.url, ""),
                           "market": market_info, "cap": cap, "buy_total": total_buy, "buy_shipping": buy_ship,
                           "shipping_note": ship_note, "shipping_known": ship_known, "auction": auction, "bid_cap": bid_cap, "over_cap": over,
                           "sim_right": round(sim_right, 3) if sim_right >= 0 else None},
        }
        if look_only:
            deal.free_info["registered"]["look_only"] = True
        if sim_wrong >= weak and sim_wrong > best_sim:
            # 「違う」にした出品の写真のほうが、登録写真・「正しい」の写真より似ている → 消さずに順位を下げる
            deal.free_info["registered"]["learn"] = {
                "demoted": True, "note": f"「違う」にした商品の写真のほうに似ています（似ている度 {sim_wrong:.2f}）",
                "wrong_photo": wrong_file}
            model_learn.stats["demoted"] += 1
        deals.append(deal)
        if live and not look_only:
            live.deal(deal)
    # 4.5) キッズ・付属品だけ・小物（タイトル。A も対象: 「AGORDO 保存袋のみ」等）→ 除外した商品へ（2026-12-09）
    import categories
    mcls_e = categories.of_entry(e)
    for deal in deals:
        why, by, word = junk_reason(deal.item.title, e, mcls_e)
        if why:
            deal.free_info["registered"]["excluded"] = {"reason": why, "by": by, "text": word}
            stats[f"junk_{by}"] = stats.get(f"junk_{by}", 0) + 1
            print(f"    [除外・{why}] 「{word}」: {deal.item.title[:60]}")
    # 5) 覚えた除外ワード・種類・形（文章 → 画像）。外したものは消さずに excluded の印（結果の一番下「除外した商品」）
    try:
        model_learn.apply(e, deals, descs, settings,
                          step=(lambda text: progress(index, total, text, n_search, n_search)) if progress else None,
                          should_stop=should_stop)
    except Exception as ex:
        print(f"  [種類・形と学習] 当てはめでエラー（飛ばして続けます）: {type(ex).__name__}: {ex}")
    if look_wide:
        deals = _settle_look_only(deals, counts, live)
    for deal in deals:
        r = deal.free_info["registered"]
        if r.get("excluded"):
            if not r["over_cap"]:
                counts[r["tier"]] -= 1
            else:
                n_over -= 1
    _touch_live(live)
    n_ex = sum(1 for d in deals if d.free_info["registered"].get("excluded"))
    if n_ex:
        print(f"  除外した商品（種類・形・覚えた除外ワード） {n_ex}件（結果の一番下に理由つきで残します）")
    for k in counts:
        stats[f"tier_{k}"] += counts[k]
    stats["over_cap"] = stats.get("over_cap", 0) + n_over

    def order(d):
        r = d.free_info["registered"]
        end = d.item.end_time or 10**12
        lr = r.get("learn") or {}
        # 除外した商品は最後 → 段階 → 前に「正しい」にした出品が先・「違う」に似ているものは後 → 定額（似ている度の高い順・安い順）→ オークション（終わるのが早い順）
        return (bool(r.get("excluded")), "ABC".index(r["tier"]), 0 if lr.get("right_before") else (2 if lr.get("demoted") else 1),
                r["auction"], end if r["auction"] else 0, -(r["similarity"] or 0), r["buy_total"])
    deals.sort(key=order)
    print(f"  上限内: A 型番一致 {counts['A']}件・B モデル名一致 {counts['B']}件・C 写真だけ似ている {counts['C']}件"
          f" / 上限を超えている {n_over}件")
    print(f"  --> {len(deals)} 件 [登録モデル・検索ワード]")
    return deals


# ──────────────────────────────────────────────────────────────────────────────
# 「違う」の記録（model_feedback.json。この Mac だけ・git 管理外）と 除外ワードの候補（2026-11-30）
# 形: {"version": 1, "items": [{model_id, model, url, title, source, date, tier, matched, found_by}]}
# 後で先生に送る・まとめるときにそのまま使えるよう、1件ずつ平らな形で持つ
# ──────────────────────────────────────────────────────────────────────────────

FEEDBACK_PATH = os.path.join(BASE_DIR, "model_feedback.json")
# 除外ワードの候補に出さない言葉（どの出品にもある言葉）。「ベスト」「コート」「キッズ」などの別アイテムの言葉は候補に出す
_FB_STOP = {"ダウン", "ダウンジャケット", "ジャケット", "アウター", "ブルゾン", "メンズ", "レディース", "ウール", "DOWN", "JACKET",
            "MENS", "LADIES", "WOOL", "中古", "美品", "極美品", "超美品", "良品", "正規品", "本物", "送料無料", "即決", "サイズ", "SIZE",
                             "ブラック", "ネイビー", "グレー", "ベージュ", "ホワイト", "カーキ", "ブラウン", "黒", "紺", "白",
                             "大きいサイズ", "人気", "定番", "希少", "国内正規品", "タグ付き", "ITALY", "イタリア"}


def _fb_load() -> dict:
    with _lock:
        try:
            with open(FEEDBACK_PATH, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            data = {}
        except Exception:
            try:
                os.replace(FEEDBACK_PATH, FEEDBACK_PATH + ".broken-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
            except OSError:
                pass
            data = {}
        data.setdefault("version", 1)
        data.setdefault("items", [])
        return data


def _fb_save(data: dict) -> None:
    with _lock:
        tmp = FEEDBACK_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, FEEDBACK_PATH)


def add_feedback(fields: dict) -> dict:
    """「正しい」「違う」を記録する（model_learn.add。2026-12-04 から理由・写真も覚える）"""
    import model_learn
    return model_learn.add(fields)


def remove_feedback(model_id: str, url: str) -> dict:
    import model_learn
    return model_learn.remove(model_id, url)


def rejected_urls(model_id: str) -> set[str]:
    """「違う」を押した出品（「正しい」は含まない）"""
    return {x["url"] for x in _fb_load()["items"] if x["model_id"] == model_id and x.get("kind", "wrong") == "wrong"}


def _fb_tokens(title: str) -> set[str]:
    """タイトル → 言葉（空白・記号で区切る。数字だけ・1文字・サイズ表記は除く）"""
    t = _norm_text(title)
    out = set()
    for w in re.split(r"[\s/／|｜,、。・【】\[\]()（）「」『』!！?？★☆◆◇■□●○♪#＃:：+＋~〜]+", t):
        w = w.strip("-_.")
        if len(w) < 2 or re.fullmatch(r"[\d\-.]+|[SML]{1,3}|X{0,3}[SL]|\d+(?:CM|号)?|SIZE\d*|サイズ\d*", w):
            continue
        out.add(w)
    return out


def exclude_suggestions(e: dict, items: list[dict] | None = None) -> list[dict]:
    """「違う」の出品の2件以上に出てくる言葉のうち、検索ワード・モデル名・型番・ブランド名・覚えた除外ワードに無いもの。
    [{word, count}]（多い順・10個まで）。自動では足さない（画面の［追加］で足す）"""
    import free_research
    import model_extractor
    if items is None:
        items = [x for x in _fb_load()["items"] if x["model_id"] == e["id"] and x.get("kind", "wrong") == "wrong"]
    if len(items) < 2:
        return []
    known = {_squash(w) for w in _FB_STOP}
    import model_learn
    learned = [w["word"] for w in model_learn.rules_of(e["id"])["words"]]
    for w in ([e.get("brand", ""), e.get("name", "")] + list(e.get("words") or []) + learned
              + free_research.brand_queries(e.get("brand", "")) + list(model_extractor.brand_aliases(e.get("brand", "")))):
        known.add(_squash(w))
        known.update(_squash(p) for p in re.split(r"\s+", _norm_text(w)))
    terms = name_terms(e, e.get("brand", ""))
    pats = number_patterns(entry_numbers(e))
    cnt: dict[str, int] = {}
    for x in items:
        for w in _fb_tokens(x.get("title", "")):
            sq = _squash(w)
            if (not sq or sq in known or any(t in sq for t in terms) or match_number(w, pats)
                    or model_extractor.has_brand(w, e.get("brand", ""))):
                continue
            cnt[w] = cnt.get(w, 0) + 1
    return [{"word": w, "count": n} for w, n in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0])) if n >= 2][:10]


def feedback_summary(model_id: str) -> dict:
    import model_learn
    return model_learn.summary(model_id)


# ── メルカリの売り切れ写真から登録写真を足す（売り切れ一覧のサムネイルを並べて選ぶ）──────────────
def sold_photos(entry_id: str, limit: int = 30) -> list[dict]:
    """そのモデルの検索ワード（無ければ ブランド＋モデル名）のメルカリ売り切れのうち、型番かモデル名が合うもの。
    [{url, title, price, image}]（image はメルカリの写真URL。download_mercari_photos で取り込める形）"""
    import free_research
    from playwright.sync_api import sync_playwright
    from scrapers import mercari as mercari_scraper
    e = _find(load(), entry_id)
    brand = e["brand"]
    terms = name_terms(e, brand)
    pats = number_patterns(entry_numbers(e))
    queries = plain_words(e) or [_number_core(n) for n in entry_numbers(e)] or [f"{brand} {e['name']}"]
    database.init_db()
    free_research._cache_init()
    out, seen = [], set()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = mercari_scraper.new_page(browser)
            for q in queries[:3]:
                for r in free_research._sold_items(page, q, 60, 80):
                    m = re.search(r"/item/(m\d{6,})", r.get("url", ""))
                    if not m or m.group(1) in seen:
                        continue
                    title = r.get("title", "")
                    if _BAD_RE.search(title) or not (match_number(title, pats) or match_name(title, terms)):
                        continue
                    seen.add(m.group(1))
                    out.append({"url": f"https://jp.mercari.com/item/{m.group(1)}", "title": title[:120],
                                "price": r.get("price"),
                                "image": f"https://static.mercdn.net/item/detail/orig/photos/{m.group(1)}_1.jpg"})
                    if len(out) >= limit:
                        return out
        finally:
            browser.close()
    return out
