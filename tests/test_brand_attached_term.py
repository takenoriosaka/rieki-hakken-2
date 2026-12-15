"""
2026-12-15: ブランド名の直後に続けて書いた短い決め手の言葉（グッチシマ・GUCCIシマ・タトラスチマ）は、
前後の境目（_short_rx の前のカタカナ・_short_ok の後ろのカタカナ）を見ずに B にする、の確認（ネットにはつながない）。

  ./venv/bin/python tests/test_brand_attached_term.py      # 成功なら "OK" と出る
"""

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import model_match as mm  # noqa: E402


def gucci_terms():
    return mm.name_terms({"brand": "グッチ", "name": "ブーツ", "words": ["グッチ シマ ブーツ"]}, "グッチ")


def test_terms():
    assert [mm.term_display(t) for t in gucci_terms()] == ["シマ"]


def test_brand_attached_matches():
    t = gucci_terms()
    assert mm.classify("グッチ グッチシマ ブーツ", "", [], t) == ("B", "シマ", "タイトル")
    assert mm.classify("グッチ 靴長靴、レインシューズロング丈ブーツGG柄、グッチシマダークブラウンラバー 38GUCCI", "", [], t)[0] == "B"
    assert mm.match_name("GUCCIシマ レインブーツ", t) == "シマ"
    assert mm.match_name("ＧＵＣＣＩシマ", t) == "シマ"          # 全角も NFKC で同じ
    assert mm.match_name("グッチ・シマ ブーツ", t) == "シマ"      # 中黒は無視


def test_standalone_unchanged():
    t = gucci_terms()
    assert mm.classify("GUCCI シマ ロングブーツ", "", [], t) == ("B", "シマ", "タイトル")
    assert mm.match_name("シマウマ柄 ブーツ", t) == ""
    assert mm.match_name("グッチ シマウマ ブーツ", t) == ""       # 空白をはさむとブランドの直後ではない
    assert mm.match_name("ヨコシマ ブーツ", t) == ""


def test_existing_short_rules():
    t = mm.name_terms({"brand": "タトラス", "name": "CIMA", "words": ["タトラス チマ", "TATRAS CIMA"]}, "タトラス")
    assert mm.match_name("タトラス チマ ダウン", t) == "チマ"
    assert mm.match_name("タトラスチマ ダウン", t) == "チマ"
    assert mm.match_name("チマチマ 刺繍 チマチョゴリ", t) == ""
    t = mm.name_terms({"brand": "ボッテガヴェネタ", "name": "ラグソール", "words": ["ボッテガ ラグ ブーツ"]}, "ボッテガヴェネタ")
    assert mm.match_name("ボッテガ ラグブーツ", t) == "ラグ"
    assert mm.match_name("ボッテガ ラグジュアリー パンプス", t) == ""
    t = mm.name_terms({"brand": "バラクータ", "name": "", "words": ["バラクータ G9"]}, "バラクータ")
    assert mm.match_name("BARACUTA G90 XG9X", t) == ""
    assert mm.match_name("BARACUTA G9 ブルゾン", t) == "G9"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"  ok {name}")
    print("OK")
