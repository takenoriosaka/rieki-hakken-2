"""
モデル登録の 型番・除外ワードの欄を無くし、検索ワードだけにしたことの確認（ネットにはつながない）。2026-12-08 追加。
  a) 昔の登録（numbers / exclude）は 型番を検索ワードの後ろに足し（重複なし・順番どおり）、除外ワードは捨てる
  b) 検索ワードのうち型番の形の言葉は自動で型番として照合する（A 型番一致・年式違いも一致）
  c) 検索ワードがあるモデルだけが「検索ワードで探す」（仕入れ上限だけで判定）。型番だけの昔の登録も同じ扱いのまま
  d) 古い画面・古い配布（models.json）から numbers / exclude が来ても読み込める
  e) 除外ワード候補の［追加］は 覚えた除外ワードに入る

  ./venv/bin/python tests/test_words_only.py      # 成功なら "OK" と出る
"""

import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import model_learn as ml  # noqa: E402
import model_match as mm  # noqa: E402
import models_sync  # noqa: E402

AGORDO_OLD = {"id": "56a06e1645", "brand": "タトラス", "name": "アゴルド", "query": "", "price": 55000,
              "words": ["タトラス アゴルド", "TATRAS AGORDO", "タトラス アゴールド"],
              "numbers": ["MTK19A4148", "MTK20A4148", "MTKE20A4148-D", "MTKE21A4148-D", "MTKE22A4148-D", "MTKE23A4148-D"],
              "photos": []}


def test_migrate():
    e = json.loads(json.dumps(AGORDO_OLD))
    e["exclude"] = ["キッズ"]
    assert mm.migrate_entry(e)
    assert e["words"] == ["タトラス アゴルド", "TATRAS AGORDO", "タトラス アゴールド", "MTK19A4148", "MTK20A4148",
                          "MTKE20A4148-D", "MTKE21A4148-D", "MTKE22A4148-D", "MTKE23A4148-D"], e
    assert "numbers" not in e and "exclude" not in e
    assert not mm.migrate_entry(e)            # 2回目は何もしない
    # 型番だけの登録 → 型番が検索ワードになる。検索ワードと同じ型番は1つに
    e = {"words": ["LTA20A4581"], "numbers": ["lta20a4581", "LTA21A4581"], "exclude": []}
    mm.migrate_entry(e)
    assert e == {"words": ["LTA20A4581", "LTA21A4581"]}, e
    e = {"numbers": [], "exclude": ["x"]}
    mm.migrate_entry(e)
    assert e == {}, e


def test_numbers_from_words():
    for w in ("MTK19A4148", "MTKE21A4148-D", "LTA20A4581", "mtk20a4148"):
        assert mm.is_number_word(w), w
    for w in ("タトラス アゴルド", "TATRAS AGORDO", "AGORDO", "2WAY", "MA-1", "カシミヤ100%", "BV 1000"):
        assert not mm.is_number_word(w), w
    e = json.loads(json.dumps(AGORDO_OLD))
    mm.migrate_entry(e)
    assert mm.entry_numbers(e)[:2] == ["MTK19A4148", "MTK20A4148"]
    assert mm.plain_words(e) == ["タトラス アゴルド", "TATRAS AGORDO", "タトラス アゴールド"]
    # 検索は 型番以外の言葉 → 型番（末尾 -D を除いた形・同じものは1つ）
    q = mm.search_queries(e)
    assert q[:3] == ["タトラス アゴルド", "TATRAS AGORDO", "MTK19A4148"] and "MTKE21A4148" in q and "MTKE21A4148-D" not in q, q
    pats = mm.number_patterns(mm.entry_numbers(e))
    terms = mm.name_terms(e, "タトラス")
    assert mm.classify("TATRAS MTK22A4148 ダウン", "", pats, terms)[0] == "A"     # 年式違いも型番一致
    assert mm.classify("TATRAS LTA-4148 ダウン", "", pats, terms)[0] == ""        # 別物
    assert mm.classify("タトラス アゴルド 黒", "", pats, terms)[0] == "B"
    assert "MTK19A4148" not in terms


def test_uses_words():
    old_numbers_only = {"numbers": ["MTK19A4148"]}
    mm.migrate_entry(old_numbers_only)
    assert mm._uses_words(old_numbers_only)       # 型番だけの昔の登録も「検索ワードで探す」のまま
    assert not mm._uses_words({"query": "ダウン"})


def test_set_lists():
    e = {"words": ["a"], "numbers": ["X"], "exclude": ["y"]}
    mm._set_lists(e, {"words": "タトラス アゴルド、MTK20A4148"})
    assert e == {"words": ["タトラス アゴルド", "MTK20A4148"]}, e
    # 古い画面から numbers / exclude が来た → 型番は検索ワードの後ろへ・除外ワードは使わない
    e = {}
    mm._set_lists(e, {"words": "タトラス アゴルド", "numbers": "mtk20a4148、タトラス アゴルド", "exclude": "キッズ"})
    assert e == {"words": ["タトラス アゴルド", "MTK20A4148"]}, e
    e = {"words": ["x"]}
    mm._set_lists(e, {"words": ""})
    assert e == {}, e


def test_registry_load_and_public():
    tmp = tempfile.mkdtemp()
    saved = mm.REG_PATH
    try:
        mm.REG_PATH = os.path.join(tmp, "model_registry.json")
        old = json.loads(json.dumps(AGORDO_OLD))
        old["exclude"] = ["キッズ"]
        with open(mm.REG_PATH, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "entries": [old]}, f, ensure_ascii=False)
        e = mm.load()["entries"][0]
        assert len(e["words"]) == 9 and "numbers" not in e and "exclude" not in e
        pub = mm._public(e)
        assert "numbers" not in pub and "exclude" not in pub and len(pub["words"]) == 9
    finally:
        mm.REG_PATH = saved
        shutil.rmtree(tmp, ignore_errors=True)


def test_models_sync_old_format():
    photo = next(f for f in sorted(os.listdir(models_sync.SHARED_PHOTOS)) if f.endswith(".jpg"))
    se = {"id": photo[:10], "brand": "タトラス", "name": "アゴルド", "price": 55000,
          "words": ["タトラス アゴルド"], "numbers": ["MTK19A4148", "タトラス アゴルド"], "exclude": ["キッズ"],
          "photos": [{"file": photo, "fp": "", "fp_version": ""}]}
    e = models_sync._clean(se)
    assert e["words"] == ["タトラス アゴルド", "MTK19A4148"] and "numbers" not in e and "exclude" not in e, e


def test_add_suggested_word():
    tmp = tempfile.mkdtemp()
    saved = (mm.REG_PATH, mm.FEEDBACK_PATH)
    try:
        mm.REG_PATH = os.path.join(tmp, "model_registry.json")
        mm.FEEDBACK_PATH = os.path.join(tmp, "model_feedback.json")
        mm.save({"version": 1, "entries": []})
        ml.add_word("abc", "キッズ")
        ml.add_word("abc", "キッズ")
        assert [w["word"] for w in ml.rules_of("abc")["words"]] == ["キッズ"]
    finally:
        mm.REG_PATH, mm.FEEDBACK_PATH = saved
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"  ok {name}")
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
