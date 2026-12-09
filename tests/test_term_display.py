"""
モデル名の一致の表示を書いたままの形にすることの確認（ネットにはつながない）。2026-12-08 追加。
  照合は今までどおり長音・空白・ハイフン等を無視（name_terms の値は _squash 済み）だが、
  画面・ログに出す言葉（match_name / classify の戻り値）は「ロングブーツ」のように書いたままの形にする。
  前の版で保存した結果の「ロングブツ」は app._fix_matched / model_match.display_matched で直す。

  ./venv/bin/python tests/test_term_display.py      # 成功なら "OK" と出る
"""

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import model_match as mm  # noqa: E402


def terms(brand, words, name=""):
    return mm.name_terms({"brand": brand, "name": name, "words": words}, brand)


def test_keys_unchanged_and_display_kept():
    t = terms("ポールスミス", ["Paul Smith ミニクーパー", "ポールスミス ワゴンカー"], name="【ブティック柄】")
    assert t == ["ブティック柄", "ミニクパ", "ワゴンカ"], t      # 照合の形（モデル名はカッコでも分ける。2026-12-09）
    assert [mm.term_display(x) for x in t] == ["ブティック柄", "ミニクーパー", "ワゴンカー"]


def test_inner_brackets_kept():
    t = terms("バーバリー", ["バーバリー ノバチェック(ライナー付き)", "バーバリー （ホースフェリー"])
    assert [mm.term_display(x) for x in t] == ["ノバチェック(ライナー付き)", "ホースフェリー"], [mm.term_display(x) for x in t]


def test_match_name_returns_display_and_stays_tolerant():
    t = terms("ポールスミス", ["ポールスミス ミニクーパー"])
    assert mm.match_name("ポールスミス ミニ クーパー 黒", t) == "ミニクーパー"
    assert mm.match_name("ポールスミス ミニクパー", t) == "ミニクーパー"
    assert mm.match_name("ポールスミス ﾐﾆｸｰﾊﾟｰ", t) == "ミニクーパー"
    assert mm.match_name("ポールスミス コート", t) == ""


def test_classify_b_display():
    t = terms("タトラス", ["タトラス ポリテアマ"])
    assert mm.classify("タトラス ポリ・テアマ 黒", "", [], t) == ("B", "ポリテアマ", "タイトル")


def test_ascii_display_keeps_case():
    t = terms("タトラス", ["タトラス Politeama"])
    assert t == ["POLITEAMA"] and mm.term_display(t[0]) == "Politeama"
    assert mm.match_name("TATRAS POLITEAMA ダウン", t) == "Politeama"


def test_display_matched_for_old_results():
    t = terms("ボッテガヴェネタ", ["ボッテガ ラグソール"])
    assert mm.display_matched("ラグソル", t) == "ラグソール"
    assert mm.display_matched("ラグソール", t) == "ラグソール"
    assert mm.display_matched("ほかの言葉", t) == "ほかの言葉"
    assert mm.display_matched("", t) == ""


def test_app_fix_matched():
    import app
    e = next((x for x in mm.load()["entries"] if any("ー" in mm.term_display(t) for t in mm.name_terms(x, x["brand"]))), None)
    if e is None:
        return
    t = next(t for t in mm.name_terms(e, e["brand"]) if "ー" in mm.term_display(t))
    rows = [{"free_info": {"registered": {"id": e["id"], "tier": "B", "matched": str(t)}}},
            {"free_info": {"registered": {"id": e["id"], "tier": "A", "matched": "MTK20A4148"}}}]
    app._fix_matched(rows)
    assert rows[0]["free_info"]["registered"]["matched"] == mm.term_display(t)
    assert rows[1]["free_info"]["registered"]["matched"] == "MTK20A4148"


def test_app_fix_logs():
    import app
    e = next((x for x in mm.load()["entries"] if any("ー" in mm.term_display(t) for t in mm.name_terms(x, x["brand"]))), None)
    if e is None:
        return
    t = next(t for t in mm.name_terms(e, e["brand"]) if "ー" in mm.term_display(t))
    logs = ["■ [x]", f"  モデル名として見る言葉: {t}、知らない言葉 / 型番 0個（年式違いも一致）"]
    out = app._fix_logs(logs)
    assert out[0] == logs[0]
    assert out[1] == f"  モデル名として見る言葉: {mm.term_display(t)}、知らない言葉 / 型番 0個（年式違いも一致）", out


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("OK")
