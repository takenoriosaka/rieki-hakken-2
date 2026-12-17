"""
配布されたモデル（shared_models/。本人の Mac の export_models.py が作る）を、モデル登録（model_registry.json）に取り込む

・仲間の Mac（.rieki_friend_mode がある）だけ。app.py の起動時に呼ぶ（更新直後の1回目の起動から効くように start.command ではなく app.py）。
・取り込むのは「まだ取り込んだことのない ID のモデルだけ」。取り込んだ ID は model_registry.json の `shared_imported` に記録し、
  記録済み・同じ ID が既にあるものは足さない（仲間が編集・削除・オン/オフしたモデルは上書きも復活もしない）。
・例外（2026-12-04）: 取り込み済みの ID でも、仲間のモデルにカテゴリー（category）が無く配布側にあるときだけ、カテゴリーを入れる。
  入れた（または配布で足した・仲間が既に設定していた）ID は `shared_category_filled` に記録し、1回だけにする
  （仲間が自分で設定したカテゴリーは上書きしない・後で消したものは入れ直さない・削除したモデルは復活させない・ほかの項目は変えない）。
・例外（2026-12-09）: 取り込み済みの ID でも、仲間が検索ワード（words）を自分で変えていなければ、配布側の検索ワードに入れ替える。
  取り込んだときの配布の検索ワードを `shared_words`（ID → 言葉のリスト）に控え、仲間の今の検索ワードがその控えと同じなら「変えていない」。
  控えが無い（この仕組みより前に取り込んだ）ときは、仲間の検索ワードが空か、前に配った検索ワード（配布の `words_old`）のどれかと同じなら「変えていない」。
  変えていたら仲間の検索ワードのまま（控えも更新しない）。オン/オフ・写真・名前・相場・カテゴリー・updated_at は変えない・削除したモデルは復活させない。
・例外（2026-12-17）: 見分けるポイント（look_point）も検索ワードと同じ考え方。配った値を `shared_look`（ID → 文字）に控え、
  仲間の今の値が控えと同じ（控えが無いときは空）なら「変えていない」→ 配布の値を入れる。配布が空のときは何もしない（消さない）。
  仲間が書いた・変えた値はそのまま。削除したモデルは復活させない。
・配布から外したモデル（2026-12-17。配布の `removed`＝export_models が git の履歴から作る）: 配布から取り込んだモデル
  （`shared_imported` にあり origin が shared_models）で、仲間が変えていない（ブランド・モデル名・検索する言葉・相場・写真・検索ワード・
  見分けるポイント・カテゴリーがどれかの配った形のまま／空、shape を設定していない）ものだけ消す。オン/オフは「変えた」に数えない。
  仲間が変えたものは残す（件数だけ表示）。仲間が自分で足したモデルには触らない。1つの ID につき1回だけ判断（`shared_removed` に記録）。
  消す前に model_registry.json.bak-<日時>-sync-remove と model_photos.bak-<日時>-sync-remove/（消す写真）を作る。作れなければ消さない。
  消し方は画面の削除（model_match.delete_entry）と同じ（一覧から外して写真を消す）。ただし「みんなで共有」（model_share）には送らない。
  配布が読めない・取り込めるモデルが0件のときは何も消さない。
・並び順（2026-12-17）: 配布にあるモデルを配布の順に一覧の上へ、それ以外（仲間が足したモデル・残したモデル）はその後ろに元の順のまま。オン/オフは変えない。
・足したモデルは「探さない」（enabled = false）から始まる。写真は model_photos/ にコピーする。
・写真の特徴量: 版（fp_version）が違う、またはこの Mac の Vision と長さが違うときは、この Mac で計算し直す。
  計算できなければ配られた特徴量をそのまま使う。
・shared_models/models.json の SHA-256（＋取り込み方の版 SYNC_VERSION）を .shared_models.sha256（git 管理外）に控え、変わったときだけ取り込む。
  取り込み方を変えたら SYNC_VERSION を上げる（中身が同じでも次の起動で1回確認し直す）。
・どんなときもエラーで止めない（ツールの起動を止めない）。

使い方:
  ./venv/bin/python models_sync.py --auto    # 変わっていれば取り込む（仲間の Mac だけ）
  ./venv/bin/python models_sync.py --force   # 変わっていなくても確認する（仲間の Mac だけ）
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SHARED_DIR = os.path.join(BASE_DIR, "shared_models")
SHARED_JSON = os.path.join(SHARED_DIR, "models.json")
SHARED_PHOTOS = os.path.join(SHARED_DIR, "photos")
STAMP_PATH = os.path.join(BASE_DIR, ".shared_models.sha256")
FRIEND_MARK = os.path.join(BASE_DIR, ".rieki_friend_mode")
# 取り込み方の版。上げると models.json が同じでも次の起動で1回確認し直す（2 = 取り込み済みのモデルにもカテゴリーを補う）
SYNC_VERSION = "6"   # 3: 型番を検索ワードに入れる・除外ワードを使わない（2026-12-08） / 4: 取り込み済みのモデルの検索ワードも更新（2026-12-09）
# 5: 取り込み済みのモデルにも見分けるポイントを入れる（2026-12-17） / 6: 配布から外したモデルを消す・配布の順に並べる（2026-12-17）
_ID_RE = re.compile(r"[0-9a-f]{10}")
_FILE_RE = re.compile(r"[0-9a-f]{10}_[0-9a-f]{8}\.jpg")


def _str(v, limit: int = 80) -> str:
    return str(v or "").strip()[:limit]


def _merge(words: list[str], numbers: list[str]) -> list[str]:
    """検索ワードの後ろに型番を足す（同じ言葉は1つ。順番は保つ）"""
    out, seen = [], set()
    for w in words + numbers:
        if w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
    return out


def _clean(se: dict) -> dict | None:
    """配られた1件の形を確かめる。おかしければ None"""
    if not isinstance(se, dict) or not _ID_RE.fullmatch(str(se.get("id") or "")):
        return None
    brand, name = _str(se.get("brand")), _str(se.get("name"))
    try:
        price = int(se.get("price"))
    except (TypeError, ValueError):
        return None
    if not brand or not name or price <= 0:
        return None
    photos = []
    for p in se.get("photos") or []:
        f = os.path.basename(str((p or {}).get("file") or ""))
        if _FILE_RE.fullmatch(f) and os.path.isfile(os.path.join(SHARED_PHOTOS, f)):
            photos.append({"file": f, "fp": str(p.get("fp") or ""), "fp_version": str(p.get("fp_version") or "")})
    if not photos:
        return None
    e = {"id": se["id"], "brand": brand, "name": name, "query": _str(se.get("query")), "price": price}
    # 検索ワード。古い配布の 型番（numbers）は検索ワードの後ろに足し、除外ワード（exclude）は使わない（2026-12-08）
    words = [_str(x, 40) for x in (se.get("words") or []) if _str(x, 40)]
    numbers = [_str(x, 40) for x in (se.get("numbers") or []) if _str(x, 40)]
    v = _merge(words, numbers)[:30]
    if v:
        e["words"] = v
    old = []
    for ws in (se.get("words_old") or [])[:20]:
        if isinstance(ws, list):
            old.append([_str(x, 40) for x in ws if _str(x, 40)][:30])
    e["words_old"] = old
    try:
        import categories
        c = categories.clean(se.get("category"))
        if c:
            e["category"] = c
    except Exception:
        pass
    lp = _str(se.get("look_point"), 120)       # 見分けるポイント（2026-12-16。取り込み済みは 2026-12-17 から）
    if lp:
        e["look_point"] = lp
    e["photos"] = photos
    return e


def _wkey(words) -> tuple:
    """検索ワードを比べる形（NFKC・空白をまとめる・大文字小文字を無視・空は除く。順番は見る）"""
    import unicodedata
    out = []
    for w in words or []:
        k = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(w or ""))).strip().lower()
        if k:
            out.append(k)
    return tuple(out)


def _has_category(v) -> bool:
    """仲間のモデルにカテゴリーが設定されているか（空・未設定・知らない ID は「無い」）"""
    if not isinstance(v, dict) or not str(v.get("id") or "").strip():
        return False
    try:
        import categories
        return bool(categories.clean(v))
    except Exception:
        return True   # 確かめられないときは「ある」とみなして触らない


def _edited(local: dict, r: dict, snap_words, snap_look) -> bool:
    """配布から外したモデルを仲間が変えたか（どれかの配った形のまま・空なら「変えていない」）。オン/オフは見ない"""
    past = [v for v in r.get("past") or [] if isinstance(v, dict)]
    if not past:
        return True                                   # 比べられない → 変えたとみなして残す
    for key, lim in (("brand", 80), ("name", 80), ("query", 80)):
        if _str(local.get(key), lim) not in {_str(v.get(key), lim) for v in past}:
            return True
    try:
        price = int(local.get("price") or 0)
    except (TypeError, ValueError):
        return True
    if price not in {v.get("price") for v in past}:
        return True
    files = sorted(os.path.basename(str((p or {}).get("file") or "")) for p in local.get("photos") or [])
    if files not in [sorted(v.get("files") or []) for v in past]:
        return True
    cur = _wkey(local.get("words"))
    words_ok = [_wkey(ws) for ws in r.get("words") or [] if isinstance(ws, list)]
    if isinstance(snap_words, list):
        words_ok.append(_wkey(snap_words))
    if cur and cur not in words_ok:
        return True
    lp = str(local.get("look_point") or "").strip()
    if lp and lp not in [str(x) for x in r.get("look_point") or []] + [str(snap_look or "")]:
        return True
    cid = str((local.get("category") or {}).get("id") or "") if isinstance(local.get("category"), dict) else ""
    if cid and cid not in [str(x) for x in r.get("category") or []]:
        return True
    return bool(local.get("shape"))


def _backup(model_match, gone: list[dict]) -> bool:
    """消す前の控え（registry 全体と消す写真）。作れなければ False"""
    import shutil
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    try:
        shutil.copy2(model_match.REG_PATH, f"{model_match.REG_PATH}.bak-{ts}-sync-remove")
        pdir = f"{model_match.PHOTO_DIR.rstrip(os.sep)}.bak-{ts}-sync-remove"
        os.makedirs(pdir, exist_ok=True)
        for e in gone:
            for p in e.get("photos") or []:
                src = os.path.join(model_match.PHOTO_DIR, os.path.basename(str(p.get("file") or "")))
                if os.path.isfile(src):
                    shutil.copy2(src, pdir)
        return True
    except Exception as ex:
        print(f"[注意] 控えを作れなかったので、配布から外したモデルは消しませんでした（{type(ex).__name__}: {ex}）。")
        return False


def _fp_len(fp: str) -> int:
    try:
        return len(base64.b64decode(fp)) // 4
    except Exception:
        return 0


def _fix_fingerprints(entries: list[dict], model_match) -> int:
    """版が違う・この Mac の Vision と長さが違う特徴量を計算し直す。計算し直した枚数を返す"""
    if not entries or not model_match.available():
        return 0
    local_len = None
    first = entries[0]["photos"][0]
    with open(os.path.join(SHARED_PHOTOS, first["file"]), "rb") as f:
        v = model_match.fingerprint(f.read())
    if v is not None:
        local_len = len(v)
    else:
        return 0   # この Mac では計算できない → 配られた特徴量のまま
    n = 0
    for e in entries:
        for p in e["photos"]:
            if p["fp"] and p["fp_version"] == model_match.FP_VERSION and _fp_len(p["fp"]) == local_len:
                continue
            with open(os.path.join(SHARED_PHOTOS, p["file"]), "rb") as f:
                v = model_match.fingerprint(f.read())
            if v is not None:
                p["fp"] = base64.b64encode(model_match._pack(v)).decode("ascii")
                p["fp_version"] = model_match.FP_VERSION
                n += 1
    return n


def import_shared(force: bool = False) -> dict | None:
    """取り込む。前回と同じ中身なら None（force なら必ず確認）"""
    if not os.path.isfile(SHARED_JSON):
        return None
    with open(SHARED_JSON, "rb") as f:
        blob = f.read()
    h = hashlib.sha256(blob).hexdigest() + " v" + SYNC_VERSION
    try:
        with open(STAMP_PATH, encoding="utf-8") as f:
            old = f.read().strip()
    except OSError:
        old = ""
    if h == old and not force:
        return None
    src = json.loads(blob.decode("utf-8"))
    sys.path.insert(0, BASE_DIR)
    import model_match

    with model_match._lock:
        data = model_match.load()
        imported = list(data.get("shared_imported") or [])
        seen = set(imported)
        existing = {e.get("id"): e for e in data["entries"] if isinstance(e, dict)}
        filled = list(data.get("shared_category_filled") or [])
        filled_set = set(filled)
        cat_filled = 0
        snap = data.get("shared_words")
        snap = dict(snap) if isinstance(snap, dict) else {}
        words_updated = 0
        look = data.get("shared_look")
        look = dict(look) if isinstance(look, dict) else {}
        look_updated = 0
        new = []
        for raw in src.get("entries") or []:
            e = _clean(raw)
            if e is None:
                continue
            if e["id"] in seen:
                # 取り込み済み: カテゴリーが無いときだけ1回補う（削除済み＝一覧に無いものは何もしない）
                local = existing.get(e["id"])
                if local is not None and e.get("category") and e["id"] not in filled_set:
                    if not _has_category(local.get("category")):
                        local["category"] = dict(e["category"])
                        cat_filled += 1
                    filled_set.add(e["id"])
                    filled.append(e["id"])
                # 検索ワード: 仲間が変えていなければ配布の検索ワードに入れ替える（2026-12-09）
                if local is not None:
                    new_words = list(e.get("words") or [])
                    cur = _wkey(local.get("words"))
                    if isinstance(snap.get(e["id"]), list):
                        unedited = cur == _wkey(snap[e["id"]])
                    else:
                        unedited = not cur or any(cur == _wkey(ws) for ws in e["words_old"])
                    if cur == _wkey(new_words):
                        snap[e["id"]] = new_words          # 既に同じ → 控えだけ合わせる
                    elif unedited:
                        if new_words:
                            local["words"] = new_words
                        else:
                            local.pop("words", None)
                        snap[e["id"]] = new_words
                        words_updated += 1
                # 見分けるポイント: 仲間が書いていない・変えていなければ配布の値を入れる（2026-12-17。空の配布では消さない）
                new_lp = e.get("look_point") or ""
                if local is not None and new_lp:
                    cur_lp = str(local.get("look_point") or "").strip()
                    if cur_lp == new_lp:
                        look[e["id"]] = new_lp
                    elif cur_lp == str(look.get(e["id"]) or ""):
                        local["look_point"] = new_lp
                        look[e["id"]] = new_lp
                        look_updated += 1
                continue
            seen.add(e["id"])
            imported.append(e["id"])
            if e["id"] in existing:      # 同じ ID が既にある（本人の Mac など）→ 足さない
                continue
            new.append(e)
            snap[e["id"]] = list(e.get("words") or [])
            if e.get("look_point"):
                look[e["id"]] = e["look_point"]
            if e.get("category") and e["id"] not in filled_set:
                filled_set.add(e["id"])
                filled.append(e["id"])
        refit = _fix_fingerprints(new, model_match)
        os.makedirs(model_match.PHOTO_DIR, exist_ok=True)
        now = datetime.now().isoformat(timespec="seconds")
        for e in new:
            for p in e["photos"]:
                with open(os.path.join(SHARED_PHOTOS, p["file"]), "rb") as f:
                    b = f.read()
                with open(os.path.join(model_match.PHOTO_DIR, p["file"]), "wb") as f:
                    f.write(b)
            entry = {k: e[k] for k in ("id", "brand", "name", "query", "price")}
            entry["enabled"] = False
            for key in ("words", "category", "look_point"):
                if key in e:
                    entry[key] = e[key]
            entry["photos"] = e["photos"]
            entry["created_at"] = entry["updated_at"] = now
            entry["origin"] = "shared_models"
            data["entries"].append(entry)
        # 配布から外したモデルを消す（2026-12-17。仲間が変えたもの・仲間が足したものは残す。1つの ID につき1回）
        order = [e["id"] for e in (_clean(x) for x in src.get("entries") or []) if e is not None]
        dist_ids = {str((x or {}).get("id") or "") for x in src.get("entries") or [] if isinstance(x, dict)}
        done = list(data.get("shared_removed") or [])
        done_set = set(done)
        gone, kept_edited = [], 0
        if order:                                       # 取り込めるモデルが0件の配布では何も消さない
            cur = {e.get("id"): e for e in data["entries"] if isinstance(e, dict)}
            for r in src.get("removed") or []:
                mid = str((r or {}).get("id") or "") if isinstance(r, dict) else ""
                if not _ID_RE.fullmatch(mid) or mid in dist_ids or mid in done_set:
                    continue
                done_set.add(mid)
                done.append(mid)
                local = cur.get(mid)
                if local is None or mid not in seen or local.get("origin") != "shared_models":
                    continue                            # もう無い・仲間が自分で足した（配布から取り込んでいない）
                if _edited(local, r, snap.get(mid), look.get(mid)):
                    kept_edited += 1
                else:
                    gone.append(local)
            if gone and not _backup(model_match, gone):
                gone = []
                done = list(data.get("shared_removed") or [])    # 次の起動でもう一度判断する
        gone_ids = {e["id"] for e in gone}
        if gone_ids:
            data["entries"] = [x for x in data["entries"] if not (isinstance(x, dict) and x.get("id") in gone_ids)]
        if done:
            data["shared_removed"] = done
        # 並び順: 配布にあるモデルを配布の順に上へ・それ以外は後ろに元の順のまま（2026-12-17）
        if order:
            rank = {mid: i for i, mid in enumerate(order)}
            top = sorted((x for x in data["entries"] if isinstance(x, dict) and x.get("id") in rank),
                         key=lambda x: rank[x["id"]])
            data["entries"] = top + [x for x in data["entries"] if not (isinstance(x, dict) and x.get("id") in rank)]
        own = sum(1 for x in data["entries"] if isinstance(x, dict) and x.get("id") not in seen)
        data["shared_imported"] = imported
        if filled:
            data["shared_category_filled"] = filled
        if snap:
            data["shared_words"] = snap
        if look:
            data["shared_look"] = look
        model_match.save(data)
        for e in gone:
            model_match._remove_files(e)                # 画面の削除（delete_entry）と同じく写真も消す
    with open(STAMP_PATH, "w", encoding="utf-8") as f:
        f.write(h + "\n")
    return {"added": len(new), "refit": refit, "total": len(data["entries"]), "category_filled": cat_filled,
            "words_updated": words_updated, "look_updated": look_updated,
            "removed": len(gone), "kept_edited": kept_edited, "own": own}


def run_auto(force: bool = False) -> None:
    """起動時に呼ぶ。仲間の Mac だけ・失敗しても止めない"""
    if not os.path.exists(FRIEND_MARK):
        return
    try:
        r = import_shared(force)
    except Exception as ex:  # 取り込みの失敗でツールの起動を止めない
        print(f"[注意] 登録モデルの取り込みに失敗しました（{type(ex).__name__}: {ex}）。ツールはそのまま使えます。")
        return
    if r is None:
        return
    if r.get("category_filled"):
        print(f"登録モデル {r['category_filled']} 件にカテゴリーを入れました（カテゴリーが未設定だったもの）。")
    if r.get("words_updated"):
        print(f"登録モデル {r['words_updated']} 件の検索ワードを最新の配布に合わせました（自分で検索ワードを変えたモデルはそのままです）。")
    if r.get("look_updated"):
        print(f"登録モデル {r['look_updated']} 件に見分けるポイントを入れました（自分で書いたモデルはそのままです）。")
    if r.get("removed") or r.get("kept_edited"):
        print(f"配布から外れた登録モデルを {r.get('removed', 0)} 件消しました"
              f"（自分で変えたので残したもの {r.get('kept_edited', 0)} 件・自分で足したモデル {r.get('own', 0)} 件はそのままです。"
              f"消す前の控え: model_registry.json.bak-…-sync-remove）。")
    if r["added"]:
        print(f"登録モデルを {r['added']} 件追加しました（モデル登録 全{r['total']}件）。")
        print("  追加した分は「探さない」になっています。画面の「モデル登録」で探したいモデルをオンにしてください。")
    elif not any(r.get(k) for k in ("category_filled", "words_updated", "look_updated", "removed", "kept_edited")):
        print("登録モデルを確認しました（新しいモデルはありませんでした）。")


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg in ("--auto", "--force"):
        run_auto(force=(arg == "--force"))
        sys.exit(0)
    print(__doc__)
    sys.exit(1)
