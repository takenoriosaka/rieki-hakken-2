"""
【本人の Mac 用】登録したモデル（model_registry.json・model_photos/。git 管理外）から、仲間に配るファイルを作り直す

  ./venv/bin/python export_models.py
  → shared_models/models.json と shared_models/photos/ を書き出す → git add shared_models → commit → push。
    仲間の Mac では次の起動時に「まだ取り込んだことのないモデルだけ」追加される（models_sync.py。仲間が消したり変えたりした登録はそのまま）。

・配るのは ブランド・モデル名・検索する言葉・相場・検索ワード/型番/除外ワード・写真（長辺 800px の JPEG）・写真の特徴量だけ。
  オン/オフ・登録日時・「違う」の記録（model_feedback.json）・共有の設定（model_share.json）などは入れない。
・前に配った検索ワード（git の履歴の shared_models/models.json と今の shared_models/models.json）を `words_old` に入れる
  （2026-12-09。仲間の Mac の models_sync が「仲間が検索ワードを変えていないか」を見分けるのに使う）。
・登録から消したモデルは shared_models からも消える（既に取り込んだ仲間の Mac からは消さない）。
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import model_match  # noqa: E402

OUT_DIR = os.path.join(BASE_DIR, "shared_models")
OUT_JSON = os.path.join(OUT_DIR, "models.json")
OUT_PHOTOS = os.path.join(OUT_DIR, "photos")
EDGE = 800        # 配る写真の長辺
QUALITY = 82      # 配る写真の JPEG 品質
_ID_RE = re.compile(r"[0-9a-f]{10}")
_FILE_RE = re.compile(r"[0-9a-f]{10}_[0-9a-f]{8}\.jpg")


def _shrink(raw: bytes) -> bytes:
    """長辺 EDGE 以下の JPEG に。もともと小さく軽ければそのまま"""
    from PIL import Image, ImageOps
    img = Image.open(io.BytesIO(raw))
    if max(img.size) <= EDGE and len(raw) <= 200_000 and img.format == "JPEG":
        return raw
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((EDGE, EDGE), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=QUALITY, optimize=True)
    return buf.getvalue()


def _key(words) -> tuple:
    return tuple(str(x).strip().lower() for x in words if str(x).strip())


def _old_words() -> dict[str, list[list[str]]]:
    """前に配った検索ワード（ID → 言葉のリストのリスト。古い配布の型番は検索ワードの後ろに足した形＝仲間の Mac で移行した形）"""
    blobs = []
    try:
        import subprocess
        rel = "shared_models/models.json"
        revs = subprocess.run(["git", "log", "--format=%H", "--", rel], cwd=BASE_DIR, capture_output=True,
                              text=True, timeout=30).stdout.split()
        for r in reversed(revs):
            out = subprocess.run(["git", "show", f"{r}:{rel}"], cwd=BASE_DIR, capture_output=True, timeout=30)
            if out.returncode == 0:
                blobs.append(out.stdout)
    except Exception:
        pass
    if os.path.isfile(OUT_JSON):
        with open(OUT_JSON, "rb") as f:
            blobs.append(f.read())
    hist: dict[str, list[list[str]]] = {}
    for b in blobs:
        try:
            src = json.loads(b.decode("utf-8"))
        except Exception:
            continue
        for se in src.get("entries") or []:
            if not isinstance(se, dict):
                continue
            lst = hist.setdefault(str(se.get("id") or ""), [])
            cands = [ws for ws in (se.get("words_old") or []) if isinstance(ws, list)]
            cands.append(model_match.merge_words(se.get("words"), se.get("numbers")))
            for ws in cands:
                ws = [str(x) for x in ws]
                if ws and _key(ws) not in {_key(x) for x in lst}:
                    lst.append(ws)
    return hist


def main() -> int:
    hist = _old_words()
    data = model_match.load()
    entries, files = [], set()
    os.makedirs(OUT_PHOTOS, exist_ok=True)
    for e in data["entries"]:
        if not _ID_RE.fullmatch(str(e.get("id") or "")):
            print(f"  飛ばしました（ID の形が違う）: {e.get('brand')} {e.get('name')}")
            continue
        photos = []
        for p in e.get("photos") or []:
            name = os.path.basename(str(p.get("file") or ""))
            src = os.path.join(model_match.PHOTO_DIR, name)
            if not _FILE_RE.fullmatch(name) or not os.path.isfile(src):
                print(f"  写真が見つからないので飛ばしました: {e['brand']} {e['name']} / {name}")
                continue
            with open(src, "rb") as f:
                raw = f.read()
            fp, ver = p.get("fp") or "", p.get("fp_version") or ""
            if not fp or ver != model_match.FP_VERSION:
                v = model_match.fingerprint(raw)
                if v is not None:
                    fp, ver = base64.b64encode(model_match._pack(v)).decode("ascii"), model_match.FP_VERSION
            out = _shrink(raw)
            dst = os.path.join(OUT_PHOTOS, name)
            old = None
            if os.path.exists(dst):
                with open(dst, "rb") as f:
                    old = f.read()
            if old != out:
                with open(dst, "wb") as f:
                    f.write(out)
            files.add(name)
            photos.append({"file": name, "fp": fp, "fp_version": ver})
        if not photos:
            print(f"  写真が1枚もないので飛ばしました: {e['brand']} {e['name']}")
            continue
        item = {"id": e["id"], "brand": str(e.get("brand") or ""), "name": str(e.get("name") or ""),
                "query": str(e.get("query") or ""), "price": int(e.get("price") or 0)}
        model_match.migrate_entry(e)     # 型番は検索ワードに入れ、除外ワードは配らない（2026-12-08）
        if e.get("words"):
            item["words"] = [str(x) for x in e["words"]]
        old = [ws for ws in hist.get(e["id"], []) if _key(ws) != _key(item.get("words") or [])]
        if old:
            item["words_old"] = old[-20:]
        if e.get("category"):
            item["category"] = dict(e["category"])     # メルカリのカテゴリー（2026-12-04）
        if e.get("look_point"):
            item["look_point"] = str(e["look_point"])  # 見分けるポイント（2026-12-16）
        item["photos"] = photos
        entries.append(item)

    # 登録から消えた写真は配布からも消す
    for name in os.listdir(OUT_PHOTOS):
        if name not in files:
            os.remove(os.path.join(OUT_PHOTOS, name))

    # 差分が読みやすいようにモデル1件=1行
    lines = ['{"format": "rieki-hakken-2 models", "v": 1, "entries": [']
    for i, item in enumerate(entries):
        lines.append(" " + json.dumps(item, ensure_ascii=False) + ("," if i < len(entries) - 1 else ""))
    lines.append("]}")
    tmp = OUT_JSON + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, OUT_JSON)

    size = sum(os.path.getsize(os.path.join(OUT_PHOTOS, n)) for n in files) + os.path.getsize(OUT_JSON)
    print(f"shared_models に {len(entries)} モデル・写真 {len(files)} 枚を書き出しました（合計 {size / 1024 / 1024:.1f}MB）。")
    print("次: git add shared_models → git commit → git push（仲間の Mac では次の起動時に新しいモデルだけ追加されます）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
