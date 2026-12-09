"""
モデル名の照合に使う言葉（model_match.name_terms）から、空白入りのブランド名を除くことの確認（ネットにはつながない）。2026-12-08 追加。
  「RALPH LAUREN スーツ」の RALPH・LAUREN のように、空白で分けたブランド名の切れ端が「決め手の言葉」になり、
  タイトルにブランド名があるだけの出品が B（モデル名一致）になっていた。分ける前にブランド名（全部のつづり）を文から除く。

  ./venv/bin/python tests/test_brand_phrase.py      # 成功なら "OK" と出る
"""

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import model_match as mm  # noqa: E402


def terms(brand, words, name=""):
    return mm.name_terms({"brand": brand, "name": name, "words": words}, brand)


def test_ralph_lauren_ascii_with_space():
    t = terms("ラルフローレン", ["RALPH LAUREN ポロベア"])
    assert "RALPH" not in t and "LAUREN" not in t and "RALPHLAUREN" not in t, t
    assert t == terms("ラルフローレン", ["ラルフローレン ポロベア"]) == ["ポロベア"], t


def test_paul_smith():
    assert terms("ポールスミス", ["Paul Smith ミニクーパー"]) == ["ミニクパ"]
    assert terms("ポールスミス", ["PAUL-SMITH ミニクーパー"]) == ["ミニクパ"]


def test_brooks_harris_wang():
    assert terms("ブルックスブラザーズ", ["Brooks Brothers ゴールデンフリース"]) == ["ゴルデンフリス"]
    assert terms("ハリスツイード", ["Harris Tweed オーブマーク"]) == ["オブマク"]
    assert terms("アレキサンダーワン", ["ALEXANDER WANG ロッコ"]) == ["ロッコ"]


def test_katakana_brand_with_space_or_dot():
    assert terms("ポールスミス", ["ポール スミス ミニクーパー"]) == ["ミニクパ"]
    assert terms("ポールスミス", ["ポール・スミス ミニクーパー"]) == ["ミニクパ"]
    assert terms("ラルフローレン", ["ラルフ ローレン ポロベア"]) == ["ポロベア"]


def test_ascii_boundary_keeps_other_word():
    # 「DIOR」は 別の英字の言葉の一部（DIORISSIMO）なら消さない
    assert terms("クリスチャンディオール", ["DIOR DIORISSIMO"]) == ["DIORISSIMO"]
    # 英字のブランド名は英数字との境目だけ見る（後ろのカタカナとつながっていても除く）
    assert terms("タトラス", ["TATRASアゴルド"]) == ["アゴルド"]


def test_katakana_compound_unchanged():
    # カタカナのブランド名が別の言葉とつながっているときは今までどおり（消さない）
    # 2026-12-09 から ブランド名＋別ライン（コレクション・ズ）だけの言葉は決め手にしない
    assert terms("ポールスミス", ["ポールスミスコレクション レザー"]) == []
    assert terms("バーバリー", ["バーバリーズ トレンチコート"]) == []
    assert terms("ポールスミス", ["ポールスミスミニクーパー"]) == ["ポルスミスミニクパ"]


def test_existing_behaviour():
    assert terms("モンクレール", ["モンクレール ブルガリ", "MONCLER BULGARIE"]) == ["ブルガリ", "BULGARIE"]
    t = terms("タトラス", ["タトラス アゴルド", "TATRAS AGORDO", "MTKE21A4148-D"], name="アゴルド")
    assert t == ["アゴルド", "AGORDO"], t


def main() -> int:
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"  ok {name}")
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
