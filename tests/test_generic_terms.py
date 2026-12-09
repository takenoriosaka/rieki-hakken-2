"""
2026-12-09: 一般的な言葉（種類・色・柄・素材・別ライン）を決め手の言葉（B）にしない・短い言葉の境目・
キッズ／付属品だけ／小物の出品の除外・決め手が無いモデルは登録相場、の確認（ネットにはつながない）。

  ./venv/bin/python tests/test_generic_terms.py      # 成功なら "OK" と出る
"""

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import model_match as mm  # noqa: E402


def terms(brand, words, name=""):
    return [mm.term_display(t) for t in mm.name_terms({"brand": brand, "name": name, "words": words}, brand)]


def test_generic_item_words_not_decisive():
    assert terms("ブルックスブラザーズ", ["ブルックスブラザーズ スーツ", "Brooks Brothers セットアップ"], "セットアップスーツ") == []
    assert terms("バーバリー", ["バーバリー トレンチコート", "バーバリーズ トレンチコート", "バーバリーロンドン トレンチコート"],
                 "トレンチコート(春ライトベージュ)") == []
    assert terms("アルマーニ", ["ジョルジオアルマーニ スーツ"], "セットアップスーツ(紺ストライプ)") == []
    assert terms("ディオール", ["クリスチャンディオール スーツ", "ディオール ムッシュ"], "セットアップスーツ(銀ボタン)") == []
    assert terms("ルネ", ["ルネ ツイード ワンピース"], "ワンピース(シルク混ツイード)") == []
    assert terms("ポールスミス", ["ポールスミス ブラックレーベル セットアップ", "ポールスミスコレクション レザー"]) == []
    assert terms("ヘルノ", ["ヘルノ フード ダウン"], "ダウンジャケット") == []
    assert terms("シャネル", ["シャネル ロングブーツ", "シャネル スエード ブーツ"], "ブーツ(スエードロング)") == []


def test_distinctive_words_kept():
    assert terms("タトラス", ["タトラス アゴルド", "TATRAS AGORDO", "MTK20A4148"], "アゴルド") == ["アゴルド", "AGORDO"]
    assert terms("タトラス", ["タトラス ポリテアマ"], "ダウンコート(ポリテアマ)") == ["ポリテアマ"]
    assert terms("モンクレール", ["モンクレール ブルガリ"], "ダウンジャケット(ブルガリ)") == ["ブルガリ"]
    assert terms("グッチ", ["グッチ グッチシマ ブーツ", "グッチ ロングブーツ"], "ブーツ") == ["グッチシマ"]
    assert terms("グッチ", ["グッチ カシミヤ ジャケット"], "テーラードジャケット(カシミヤ100%)") == ["カシミヤ100%", "カシミヤ"]
    assert terms("バラクータ", ["バラクータ G9"], "ブルゾン(G9)") == ["G9"]
    assert terms("ポールスミス", ["ポールスミス Pコート", "ポールスミス ミニクーパー"]) == ["ミニクーパー"]


def test_short_words_boundary():
    t = mm.name_terms({"brand": "バラクータ", "name": "", "words": ["バラクータ G9"]}, "バラクータ")
    assert mm.match_name("BARACUTA G9 ブルゾン", t) == "G9"
    assert mm.match_name("BARACUTA G-9", t) == "G9"
    assert mm.match_name("BARACUTA G90 XG9X", t) == ""
    t = mm.name_terms({"brand": "タトラス", "name": "CIMA", "words": ["タトラス チマ", "TATRAS CIMA"]}, "タトラス")
    assert [mm.term_display(x) for x in t] == ["CIMA", "チマ"]
    assert mm.match_name("タトラス チマ ダウン", t) == "チマ"
    assert mm.match_name("タトラス チマダウンコート", t) == "チマ"
    assert mm.match_name("チマチマ 刺繍 チマチョゴリ", t) == ""
    t = mm.name_terms({"brand": "ボッテガヴェネタ", "name": "ラグソール", "words": ["ボッテガ ラグ ブーツ"]}, "ボッテガヴェネタ")
    assert mm.match_name("ボッテガ ラグブーツ", t) == "ラグ"
    assert mm.match_name("ボッテガ ラグチェルシーアンクルブーツ", t) == "ラグ"
    assert mm.match_name("ボッテガ ラグジュアリー パンプス", t) == ""


def test_junk_reason():
    e = {"name": "ブーツ(スエードロング)", "words": ["シャネル ロングブーツ"]}
    j = lambda t: mm.junk_reason(t, e)[1]  # noqa: E731
    assert j("シャネル ロングブーツ購入時の保存袋2枚") == "accessory"
    assert j("CHANEL 保存袋 ロングブーツ用") == "accessory"
    assert j("グッチ ハンガー 2本") == "accessory"
    assert j("タトラス アゴルド ファーのみ") == "accessory"
    assert j("シャネル ロングブーツ 保存袋付き") == ""
    assert j("シャネル ロングブーツ 37 保存袋 箱") == ""
    assert j("ジャケット ハンガー付き") == ""
    assert j("バーバリー トレンチ キッズ") == "kids"
    assert j("バーバリー チルドレン トレンチ") == "kids"
    assert j("ダウン サイズ120") == "kids"
    assert j("バーバリー トレンチコート 着丈100cm") == ""
    assert j("バーバリー トレンチコート ベルト付 身丈約120cm 中古品") == ""
    assert j("ベビーピンク コート") == ""
    assert j("ネクタイ GIORGIO ARMANI") == "goods"
    assert j("アルマーニ スーツ ネクタイ付き") == ""
    # バッグのモデルなら財布・バッグの言葉では外さない
    assert mm.junk_reason("グッチ バッグ", {"name": "バッグ", "words": []}, {"kind": "bag"})[1] == ""


def test_no_terms_uses_registered_price():
    e = {"id": "x", "brand": "ブルックスブラザーズ", "name": "セットアップスーツ", "words": ["ブルックスブラザーズ スーツ"], "price": 8500}
    t = mm.name_terms(e, e["brand"])
    assert t == []
    mk = mm.sold_market(None, e, e["brand"], {}, [], t)       # page を使わずに登録相場を返す
    assert mk["source"] == "registered" and mk["median"] == 8500 and mk["n"] == 0 and mk.get("no_terms")
    assert mm.classify("ブルックスブラザーズ スーツ 紺", "スーツ セットアップ", [], t) == ("", "", "")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"  ok {name}")
    print("OK")
