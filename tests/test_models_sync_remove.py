"""
配布から外したモデルを仲間の Mac から消す・配布の順に並べる（models_sync.py）の確認（ネットにはつながない）。2026-12-17 追加。
  a) 配布から取り込んで仲間が変えていないモデルは消える（写真も消える・オン/オフは「変えた」に数えない）
  b) 仲間が変えたモデル（名前・検索ワード・見分けるポイント・写真）は残す（件数を数える）
  c) 仲間が自分で足したモデルには触らない（同じ ID が removed にあっても origin が違えば消さない）
  d) 消す前に registry と消す写真の控えを作る
  e) 取り込めるモデルが0件の配布では何も消さない（控えも作らない）
  f) 1つの ID につき1回だけ判断（もう一度確認しても消さない・控えも作らない）
  g) 並び順: 配布にあるモデルが配布の順に上、それ以外は後ろに元の順のまま。オン/オフは変わらない

  ./venv/bin/python tests/test_models_sync_remove.py      # 成功なら "OK" と出る
"""

import glob
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import model_match as mm  # noqa: E402
import models_sync as ms  # noqa: E402

C = ["ccccccccc0", "ccccccccc1"]                          # 今も配っている
R = [f"ddddddddd{i}" for i in range(6)]                   # 配布から外した
O = ["eeeeeeeee1", "eeeeeeeee2"]                          # 仲間が自分で足した


def _f(mid):
    return f"{mid}_00000000.jpg"


def _past(mid, i):
    return {"id": mid, "brand": "タトラス", "name": f"外したモデル{i}", "query": "ダウン", "price": 30000,
            "files": [_f(mid)]}


def _setup(entries_ok=True):
    tmp = tempfile.mkdtemp(prefix="models_sync_remove_")
    shared = os.path.join(tmp, "shared_models")
    os.makedirs(os.path.join(shared, "photos"))
    os.makedirs(os.path.join(tmp, "model_photos"))
    src = {"format": "rieki-hakken-2 models", "v": 1, "entries": [], "removed": []}
    for i, mid in enumerate(C):
        if entries_ok:
            with open(os.path.join(shared, "photos", _f(mid)), "wb") as fh:
                fh.write(b"\xff\xd8dummy")
        src["entries"].append({"id": mid, "brand": "タトラス", "name": f"配布モデル{i}", "query": "ダウン", "price": 30000,
                               "photos": [{"file": _f(mid), "fp": "", "fp_version": ""}]})
    for i, mid in enumerate(R):
        p = _past(mid, i)
        src["removed"].append({"id": mid, "brand": p["brand"], "name": p["name"],
                               "past": [{k: v for k, v in p.items() if k != "id"}],
                               "words": [["タトラス 旧ワード"], ["タトラス 新ワード"]], "look_point": ["リボン柄"],
                               "category": ["318"]})
    with open(os.path.join(shared, "models.json"), "w", encoding="utf-8") as fh:
        json.dump(src, fh, ensure_ascii=False)
    ms.SHARED_DIR = shared
    ms.SHARED_JSON = os.path.join(shared, "models.json")
    ms.SHARED_PHOTOS = os.path.join(shared, "photos")
    ms.STAMP_PATH = os.path.join(tmp, ".shared_models.sha256")
    mm.REG_PATH = os.path.join(tmp, "model_registry.json")
    mm.PHOTO_DIR = os.path.join(tmp, "model_photos")
    mm.available = lambda: False

    def shared_local(mid, i, **kw):
        p = _past(mid, i)
        e = {"id": mid, "brand": p["brand"], "name": p["name"], "query": p["query"], "price": p["price"],
             "words": ["タトラス 新ワード"], "look_point": "リボン柄", "category": {"id": "318"},
             "enabled": True, "photos": [{"file": _f(mid), "fp": "x", "fp_version": "2"}],
             "created_at": "2026-12-01T10:00:00", "updated_at": "2026-12-05T10:00:00", "origin": "shared_models"}
        e.update(kw)
        return e

    def own(mid, **kw):
        e = {"id": mid, "brand": "モンクレール", "name": "自分のモデル", "query": "", "price": 50000, "enabled": False,
             "photos": [{"file": _f(mid), "fp": "x", "fp_version": "2"}], "origin": "user"}
        e.update(kw)
        return e

    entries = [
        own(O[0], enabled=True),
        shared_local(R[0], 0),                                           # 変えていない → 消える
        shared_local(C[1], 1, name="配布モデル1", enabled=True),
        shared_local(R[1], 1, name="自分で変えた名前"),                     # 変えた → 残す
        shared_local(R[2], 2, words=["自分の言葉"], enabled=False),         # 変えた → 残す
        own(O[1]),
        shared_local(R[3], 3, look_point="自分で書いたポイント"),           # 変えた → 残す
        own(R[4]),                                                       # 同じ ID でも自分で足した → 触らない
        shared_local(C[0], 0, name="配布モデル0", enabled=False),
        shared_local("ddddddddd6", 6, enabled=False),                    # removed に無い → 触らない
    ]
    for e in entries:
        with open(os.path.join(mm.PHOTO_DIR, _f(e["id"])), "wb") as fh:
            fh.write(b"\xff\xd8local")
    reg = {"version": 1, "entries": entries,
           "shared_imported": C + R[:4] + ["ddddddddd5", "ddddddddd6"],   # 5 は仲間が既に削除済み
           "shared_words": {R[0]: ["タトラス 新ワード"]}}
    with open(mm.REG_PATH, "w", encoding="utf-8") as fh:
        json.dump(reg, fh, ensure_ascii=False)
    return tmp, reg


def test_remove_and_order():
    tmp, before = _setup()
    try:
        r = ms.import_shared()
        assert r["removed"] == 1 and r["kept_edited"] == 3 and r["added"] == 0, r
        es = mm.load()["entries"]
        ids = [e["id"] for e in es]
        assert R[0] not in ids
        assert not os.path.exists(os.path.join(mm.PHOTO_DIR, _f(R[0])))     # 写真も消える
        for mid in (R[1], R[2], R[3], R[4], O[0], O[1], "ddddddddd6"):
            assert mid in ids, mid
            assert os.path.exists(os.path.join(mm.PHOTO_DIR, _f(mid)))
        assert "ddddddddd5" not in ids                                     # 削除済みは復活しない
        # 並び順: 配布の順（C0, C1）が上、それ以外は元の順
        assert ids == [C[0], C[1], O[0], R[1], R[2], O[1], R[3], R[4], "ddddddddd6"], ids
        old_on = {e["id"]: e["enabled"] for e in before["entries"]}
        for e in es:
            assert e["enabled"] == old_on[e["id"]], e["id"]
        # 控え
        baks = glob.glob(mm.REG_PATH + ".bak-*-sync-remove")
        assert len(baks) == 1
        with open(baks[0], encoding="utf-8") as fh:
            assert len(json.load(fh)["entries"]) == len(before["entries"])
        pb = glob.glob(mm.PHOTO_DIR + ".bak-*-sync-remove")
        assert len(pb) == 1 and os.listdir(pb[0]) == [_f(R[0])]
        assert set(mm.load()["shared_removed"]) == set(R)
        # もう一度（強制）確認しても消さない・控えも増えない
        reg = mm.load()
        reg["entries"].append(dict(before["entries"][1]))                  # 仮に同じモデルが戻っていても
        mm.save(reg)
        r = ms.import_shared(force=True)
        assert r["removed"] == 0 and r["kept_edited"] == 0, r
        assert R[0] in [e["id"] for e in mm.load()["entries"]]
        assert len(glob.glob(mm.REG_PATH + ".bak-*-sync-remove")) == 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_empty_distribution_no_delete():
    tmp, before = _setup(entries_ok=False)       # 写真が無い → 取り込めるモデル0件
    try:
        r = ms.import_shared()
        assert r["removed"] == 0 and r["kept_edited"] == 0, r
        ids = [e["id"] for e in mm.load()["entries"]]
        assert ids == [e["id"] for e in before["entries"]]                # 消さない・並べ替えない
        assert not glob.glob(mm.REG_PATH + ".bak-*")
        assert not mm.load().get("shared_removed")                          # 次の正しい配布で判断できるように
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_broken_json_no_delete():
    tmp, before = _setup()
    try:
        with open(ms.SHARED_JSON, "w", encoding="utf-8") as fh:
            fh.write('{"entries": [')
        try:
            ms.import_shared()
        except Exception:
            pass
        assert [e["id"] for e in mm.load()["entries"]] == [e["id"] for e in before["entries"]]
        ms.FRIEND_MARK = os.path.join(tmp, "mark")
        open(ms.FRIEND_MARK, "w").close()
        ms.run_auto()                                                       # 起動は止めない
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("  ok", name)
    print("OK")
