"""
仲間への登録モデルの配布（models_sync.py）で、取り込み済みのモデルにもカテゴリーを補う動きの確認（ネットにはつながない）。2026-12-04 追加。
  a) 取り込み済みで仲間のモデルにカテゴリーが無い → 配布側のカテゴリーが入る
  b) 仲間が自分で設定したカテゴリーは上書きしない
  c) 仲間が削除したモデルは復活しない
  d) 2回目（仲間が後でカテゴリーを消した場合も）入れ直さない
  e) カテゴリー以外の項目（検索ワード・名前・オン/オフ・写真・updated_at）は変わらない
  f) 前の版の控え（SHA-256 だけ）でも、中身が同じまま1回は確認し直す
  2026-12-09 追加（取り込み済みのモデルの検索ワードの更新）:
  g) 仲間が検索ワードを変えていない（控えと同じ・控えが無くて空・前に配った検索ワードと同じ）→ 配布の検索ワードに入れ替わる
  h) 仲間が変えた検索ワードはそのまま（控えも更新しない＝次の配布でも上書きしない）
  i) 仲間が削除したモデルは復活しない・オン/オフ・写真・名前・相場・updated_at は変わらない
  j) 新しい ID は今までどおり「探さない」で足され、控え（shared_words）が記録される
  k) 昔の形（numbers / exclude）のデータも読める
  2026-12-17 追加（見分けるポイント look_point）:
  l) 新しく取り込むモデルにも、取り込み済みで空のモデルにも入る（updated_at は変えない）
  m) 仲間が書いた値は上書きしない・削除したモデルは復活しない・配布が空なら消さない
  n) 後で配布の値が変わったら、仲間が変えていないモデルだけ新しい値になる

  ./venv/bin/python tests/test_models_sync.py      # 成功なら "OK" と出る
"""

import copy
import hashlib
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import model_match as mm  # noqa: E402
import models_sync as ms  # noqa: E402

IDS = ["aaaaaaaaa1", "aaaaaaaaa2", "aaaaaaaaa3", "aaaaaaaaa4"]


def _photo(i):
    return f"{IDS[i]}_0000000{i}.jpg"


def _setup():
    tmp = tempfile.mkdtemp(prefix="models_sync_test_")
    shared = os.path.join(tmp, "shared_models")
    os.makedirs(os.path.join(shared, "photos"))
    src = {"format": "rieki-models", "v": 1, "entries": []}
    for i, mid in enumerate(IDS):
        with open(os.path.join(shared, "photos", _photo(i)), "wb") as f:
            f.write(b"\xff\xd8dummy")
        src["entries"].append({"id": mid, "brand": "タトラス", "name": f"モデル{i}", "query": "ダウン", "price": 30000,
                               "category": {"id": "318"},
                               "photos": [{"file": _photo(i), "fp": "", "fp_version": ""}]})
    with open(os.path.join(shared, "models.json"), "w", encoding="utf-8") as f:
        json.dump(src, f, ensure_ascii=False)
    ms.SHARED_DIR = shared
    ms.SHARED_JSON = os.path.join(shared, "models.json")
    ms.SHARED_PHOTOS = os.path.join(shared, "photos")
    ms.STAMP_PATH = os.path.join(tmp, ".shared_models.sha256")
    mm.REG_PATH = os.path.join(tmp, "model_registry.json")
    mm.PHOTO_DIR = os.path.join(tmp, "model_photos")
    mm.available = lambda: False          # 特徴量の計算はしない
    # 仲間の Mac: 0〜2 は前に取り込み済み（カテゴリーなし）、1 は仲間が自分でカテゴリーを設定、3 は仲間が削除
    def local(i, **kw):
        e = {"id": IDS[i], "brand": "タトラス", "name": f"仲間が変えた名前{i}", "query": "ダウン", "price": 25000,
             "words": [f"自分の言葉{i}"], "enabled": i == 0, "photos": [{"file": _photo(i), "fp": "x", "fp_version": "2"}],
             "created_at": "2026-12-01T10:00:00", "updated_at": "2026-12-02T10:00:00", "origin": "shared_models"}
        e.update(kw)
        return e
    reg = {"version": 1, "entries": [local(0), local(1, category={"id": "334"}), local(2, category={})],
           "shared_imported": list(IDS)}
    with open(mm.REG_PATH, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False)
    return tmp, reg


def _entries():
    return {e["id"]: e for e in mm.load()["entries"]}


def test_fill_once():
    tmp, before = _setup()
    try:
        r = ms.import_shared()
        assert r is not None and r["added"] == 0 and r["category_filled"] == 2, r
        es = _entries()
        assert es[IDS[0]]["category"] == {"id": "318"}                # a) 無い → 入る
        assert es[IDS[2]]["category"] == {"id": "318"}                # a) 空 → 入る
        assert es[IDS[1]]["category"] == {"id": "334"}                # b) 仲間の設定は上書きしない
        assert IDS[3] not in es                                        # c) 削除済みは復活しない
        # e) カテゴリー以外は変わらない
        for old in before["entries"]:
            new = copy.deepcopy(es[old["id"]])
            o = copy.deepcopy(old)
            new.pop("category", None)
            o.pop("category", None)
            assert new == o, (new, o)
        data = mm.load()
        assert data["shared_imported"] == IDS
        assert set(data["shared_category_filled"]) == set(IDS[:3])
        # d) 2回目は何もしない（中身が同じ → None、force でも入れ直さない）
        assert ms.import_shared() is None
        reg = mm.load()
        reg["entries"][0].pop("category")                              # 仲間が後でカテゴリーを消した
        mm.save(reg)
        r2 = ms.import_shared(force=True)
        assert r2["category_filled"] == 0 and r2["added"] == 0, r2
        assert "category" not in _entries()[IDS[0]]
        assert IDS[3] not in _entries()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_old_stamp_rechecks():
    tmp, _ = _setup()
    try:
        # 前の版は models.json の SHA-256 だけを控えていた → 中身が同じでも1回は確認し直す
        with open(ms.SHARED_JSON, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        with open(ms.STAMP_PATH, "w") as f:
            f.write(h + "\n")
        r = ms.import_shared()
        assert r is not None and r["category_filled"] == 2, r
        assert ms.import_shared() is None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_new_entry_recorded():
    tmp, _ = _setup()
    try:
        reg = mm.load()
        reg["shared_imported"] = IDS[:3]                               # 3 はまだ取り込んでいない
        mm.save(reg)
        r = ms.import_shared()
        assert r["added"] == 1 and r["category_filled"] == 2, r
        es = _entries()
        assert es[IDS[3]]["category"] == {"id": "318"} and es[IDS[3]]["enabled"] is False
        assert IDS[3] in mm.load()["shared_category_filled"]
        reg = mm.load()
        for e in reg["entries"]:
            if e["id"] == IDS[3]:
                e.pop("category")                                      # 仲間が消した → 入れ直さない
        mm.save(reg)
        assert ms.import_shared(force=True)["category_filled"] == 0
        assert "category" not in _entries()[IDS[3]]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _look_src(points):
    with open(ms.SHARED_JSON, encoding="utf-8") as f:
        src = json.load(f)
    for se, lp in zip(src["entries"], points):
        if lp is None:
            se.pop("look_point", None)
        else:
            se["look_point"] = lp
    with open(ms.SHARED_JSON, "w", encoding="utf-8") as f:
        json.dump(src, f, ensure_ascii=False)


def test_look_point_new_and_existing():
    """2026-12-17: 見分けるポイント（look_point）は新しく取り込むモデルにも、取り込み済みで空のモデルにも入る"""
    tmp, _ = _setup()
    try:
        _look_src(["リボン柄"] * 4)
        reg = mm.load()
        reg["shared_imported"] = IDS[:3]                               # 3 はまだ取り込んでいない
        mm.save(reg)
        r = ms.import_shared()
        assert r["added"] == 1 and r["look_updated"] == 3, r
        es = _entries()
        assert es[IDS[3]]["look_point"] == "リボン柄" and es[IDS[3]]["enabled"] is False
        for i in range(3):
            assert es[IDS[i]]["look_point"] == "リボン柄"
            assert es[IDS[i]]["updated_at"] == "2026-12-02T10:00:00"
        assert mm.load()["shared_look"] == {mid: "リボン柄" for mid in IDS}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_look_point_edited_kept_deleted_not_revived():
    """仲間が書いた見分けるポイントは上書きしない・削除したモデル（3）は復活しない・配布が空なら何もしない"""
    tmp, _ = _setup()
    try:
        reg = mm.load()
        reg["entries"][1]["look_point"] = "自分で書いたポイント"
        reg["entries"][2]["look_point"] = "仲間のポイント2"
        mm.save(reg)
        _look_src(["リボン柄", "リボン柄", None, "リボン柄"])     # 2 は配布に無い → 仲間の値は消さない
        r = ms.import_shared()
        assert r["added"] == 0 and r["look_updated"] == 1, r
        es = _entries()
        assert es[IDS[0]]["look_point"] == "リボン柄"
        assert es[IDS[1]]["look_point"] == "自分で書いたポイント"
        assert es[IDS[2]]["look_point"] == "仲間のポイント2"
        assert IDS[3] not in es and len(es) == 3
        assert IDS[1] not in mm.load().get("shared_look", {})       # 控えも更新しない
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_look_point_later_update():
    """後で配布の見分けるポイントが変わったら、仲間が変えていないモデルだけ新しい値になる"""
    tmp, _ = _setup()
    try:
        _look_src(["旧ポイント"] * 4)
        ms.import_shared()
        reg = mm.load()
        reg["entries"][1]["look_point"] = "仲間が直した"              # 1 は仲間が編集
        mm.save(reg)
        _look_src(["新ポイント"] * 4)
        r = ms.import_shared()
        assert r["look_updated"] == 2, r                              # 0 と 2
        es = _entries()
        assert es[IDS[0]]["look_point"] == "新ポイント" and es[IDS[2]]["look_point"] == "新ポイント"
        assert es[IDS[1]]["look_point"] == "仲間が直した"
        assert IDS[3] not in es
        r = ms.import_shared(force=True)                              # 同じ配布でもう一度 → 何も変わらない
        assert r["look_updated"] == 0, r
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _words_setup():
    """配布: 0〜4 に新しい検索ワード。仲間: 0 = 控えと同じ（変えていない）、1 = 控えと違う（変えた）、
    2 = 控え無し・空、3 = 控え無し・前に配った検索ワード（昔の形 numbers/exclude）、4 = 控え無し・自分の言葉、5 = 削除済み、6 = 未取り込み"""
    tmp, _ = _setup()
    ids = [f"bbbbbbbbb{i}" for i in range(7)]
    shared = ms.SHARED_DIR
    src = {"format": "rieki-models", "v": 1, "entries": []}
    for i, mid in enumerate(ids):
        f = f"{mid}_0000000{i}.jpg"
        with open(os.path.join(shared, "photos", f), "wb") as fh:
            fh.write(b"\xff\xd8dummy")
        se = {"id": mid, "brand": "タトラス", "name": f"モデル{i}", "query": "ダウン", "price": 30000,
              "words": [f"タトラス 新ワード{i}", "LTA20A4581"], "photos": [{"file": f, "fp": "", "fp_version": ""}]}
        if i == 3:
            se["words_old"] = [["タトラス 旧ワード3", "LTA20A4581"]]
        src["entries"].append(se)
    with open(ms.SHARED_JSON, "w", encoding="utf-8") as fh:
        json.dump(src, fh, ensure_ascii=False)

    def local(i, **kw):
        e = {"id": ids[i], "brand": "タトラス", "name": f"仲間の名前{i}", "query": "ダウン", "price": 25000,
             "enabled": i % 2 == 0, "photos": [{"file": f"{ids[i]}_0000000{i}.jpg", "fp": "x", "fp_version": "2"}],
             "created_at": "2026-12-01T10:00:00", "updated_at": "2026-12-02T10:00:00", "origin": "shared_models"}
        e.update(kw)
        return e
    reg = {"version": 1,
           "entries": [local(0, words=["タトラス 旧"]), local(1, words=["自分で変えた"]), local(2),
                       local(3, words=["タトラス 旧ワード3"], numbers=["LTA20A4581"], exclude=["キッズ"]),
                       local(4, words=["自分の言葉"])],
           "shared_imported": ids[:6],
           "shared_words": {ids[0]: ["タトラス 旧"], ids[1]: ["タトラス 旧"]}}
    with open(mm.REG_PATH, "w", encoding="utf-8") as fh:
        json.dump(reg, fh, ensure_ascii=False)
    return tmp, ids, reg


def test_words_update():
    tmp, ids, before = _words_setup()
    try:
        r = ms.import_shared()
        assert r["words_updated"] == 3 and r["added"] == 1, r
        es = _entries()
        new = lambda i: [f"タトラス 新ワード{i}", "LTA20A4581"]
        assert es[ids[0]]["words"] == new(0)                          # g) 控えと同じ → 入れ替わる
        assert es[ids[1]]["words"] == ["自分で変えた"]                 # h) 変えた → そのまま
        assert es[ids[2]]["words"] == new(2)                          # g) 控え無し・空 → 入る
        assert es[ids[3]]["words"] == new(3)                          # g)+k) 前に配った言葉（昔の形）→ 入れ替わる
        assert "numbers" not in es[ids[3]] and "exclude" not in es[ids[3]]
        assert es[ids[4]]["words"] == ["自分の言葉"]                   # h) 控え無し・自分の言葉 → そのまま
        assert ids[5] not in es                                        # i) 削除済みは復活しない
        assert es[ids[6]]["enabled"] is False and es[ids[6]]["words"] == new(6)   # j) 新しい ID はオフで足す
        # i) 検索ワード以外は変わらない
        for old in before["entries"]:
            n, o = copy.deepcopy(es[old["id"]]), copy.deepcopy(old)
            for k in ("words", "numbers", "exclude"):
                n.pop(k, None)
                o.pop(k, None)
            assert n == o, (n, o)
        sw = mm.load()["shared_words"]
        assert sw[ids[0]] == new(0) and sw[ids[2]] == new(2) and sw[ids[6]] == new(6)
        assert sw[ids[1]] == ["タトラス 旧"]                            # h) 変えたモデルの控えは更新しない
        assert ids[4] not in sw and ids[5] not in sw
        # 2回目: 中身が同じ → None。配布がまた変わったら、控えと同じものだけ入れ替わる
        assert ms.import_shared() is None
        reg = mm.load()
        for e in reg["entries"]:
            if e["id"] == ids[2]:
                e["words"] = ["仲間があとで変えた"]
        mm.save(reg)
        src = json.load(open(ms.SHARED_JSON, encoding="utf-8"))
        for se in src["entries"]:
            se["words"] = ["さらに新しい"]
        json.dump(src, open(ms.SHARED_JSON, "w", encoding="utf-8"), ensure_ascii=False)
        r2 = ms.import_shared()
        es = _entries()
        assert es[ids[0]]["words"] == ["さらに新しい"] and es[ids[6]]["words"] == ["さらに新しい"]
        assert es[ids[2]]["words"] == ["仲間があとで変えた"] and es[ids[1]]["words"] == ["自分で変えた"]
        assert r2["words_updated"] == 3 and r2["added"] == 0, r2      # 0・3・6
        assert ids[5] not in es
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_enabled_untouched():
    tmp, ids, before = _words_setup()
    try:
        ms.import_shared()
        es = _entries()
        for old in before["entries"]:
            assert es[old["id"]]["enabled"] == old["enabled"]
            assert es[old["id"]]["photos"] == old["photos"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("  ok", name)
    print("OK")
