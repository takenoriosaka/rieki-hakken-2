"""
決め手の言葉（model_match.name_terms）: ブランドの表に無いブランドのつづり・シートで足したモデルの一般的な言葉の確認（ネットにはつながない）。2026-12-09 追加。
  「GREEDY RACING レザージャケット」の GREEDY・RACING（brands.json に無いブランドの英字名の切れ端）が決め手の言葉になり、
  タイトルにブランド名があるだけの出品が B になっていた（RALPH LAUREN と同じ種類の不具合）。
  ブランドのつづりを モデル自身の検索ワード（カタカナのブランド名で始まる言葉と並ぶ「英字の並び＋アイテムの言葉」）と小さな別名表からも取る。

  ./venv/bin/python tests/test_brand_own_spelling.py      # 成功なら "OK" と出る
"""

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import model_match as mm  # noqa: E402


def terms(brand, words, name=""):
    return [mm.term_display(t) for t in mm.name_terms({"brand": brand, "name": name, "words": words}, brand)]


def test_greedy_racing():
    t = terms("グリーディレーシング", ["グリーディレーシング ライダース", "GREEDY RACING レザージャケット"],
              "ライダースジャケット(牛革・パンチングメッシュ)")
    assert t == [], t
    t = terms("グリーディレーシング", ["グリーディレーシング ライダース", "GREEDY RACING レザージャケット", "グリーディレーシング ボアライナー"],
              "ライダースジャケット(牛革・ボアライナー付き)")
    assert t == [], t


def test_latin_brand_from_own_words():
    # 表に無いブランドでも、カタカナのブランド名の言葉と並ぶ「英字＋アイテムの言葉」の英字はブランドのつづり
    assert terms("テストブランド", ["テストブランド ライダース", "TEST BRAND レザージャケット"]) == []
    assert terms("テストブランド", ["テストブランド ミニクーパー", "Test Brand ミニクーパー"]) == ["ミニクーパー"]
    # 後ろの言葉が違い、カタカナの側にモデルの名前があるときは英字をブランドとみなさない（AGORDO はモデル名）
    assert terms("テストブランド", ["テストブランド アゴルド", "AGORDO ダウン"]) == ["アゴルド", "AGORDO"]
    # カタカナのブランド名で始まる言葉が無ければ取らない
    assert terms("テストブランド", ["FOO BAR ジャケット"]) == ["FOO", "BAR"]
    # 英字だけの言葉（ブランド＋モデル名）は今までどおり
    assert terms("タトラス", ["タトラス アゴルド", "TATRAS AGORDO"]) == ["アゴルド", "AGORDO"]


def test_extra_brand_spellings():
    assert terms("エデュケーションフロムヤングマシーン", ["エデュケーションフロムヤングマシーン ミリタリージャケット",
                 "Education from Young Machines ジャケット"]) == []
    assert terms("ヘレンカミンスキー", ["ヘレンカミンスキー ラフィア ハット", "HELEN KAMINSKI ハット"], "麦わら帽子(ラフィア・つば広)") == []
    assert terms("イヴ・サンローラン", ["サンローラン スニーカー 赤", "SAINT LAURENT スニーカー", "サンローランパリ スニーカー"]) == []
    assert terms("ヴェルサーチェ", ["ジャンニヴェルサーチ スーツ", "GIANNI VERSACE スーツ"], "セットアップスーツ(ジャンニ・ダブル)") == []
    assert terms("コーチ", ["コーチ シグネチャー トートバッグ", "COACH トートバッグ"]) == ["シグネチャー"]
    assert terms("ロベルタディカメリーノ", ["Roberta di Camerino バゴンギ", "ロベルタ バゴンギ"], "ハンドバッグ(バゴンギ)") == ["バゴンギ"]
    # 空白・中黒入りのカタカナも除く
    assert terms("グリーディレーシング", ["グリーディ・レーシング ライダース"]) == []


def test_new_generic_words():
    assert terms("ヴィヴィアンウエストウッド", ["Vivienne Westwood 傘"], "長傘(チェック・オーブボタン)") == []
    assert terms("ヴィヴィアンウエストウッド", ["Vivienne Westwood 傘"], "折りたたみ日傘(黒・オーブ刺繍)") == []
    assert terms("エルメス", ["エルメス パンプス", "エルメス プレーントゥ パンプス"], "パンプス(ローヒール・茶)") == []
    assert terms("ドルチェ&ガッバーナ", ["ドルチェ&ガッバーナ スリーピース", "ドルチェ&ガッバーナ 3ピース スーツ"]) == []
    assert terms("ドルチェ&ガッバーナ", ["ドルガバ レザージャケット レオパード"], "レザージャケット(赤・裏地レオパード)") == []
    assert terms("ディオール", ["クリスチャンディオール ベロア スーツ", "クリスチャンディオール ベルベット スーツ"]) == []
    assert terms("アルマーニ", ["ジョルジオアルマーニ スーツ 黒タグ"], "セットアップスーツ(黒・現行黒タグ)") == []
    assert terms("ピンクハウス", ["ピンクハウス MA-1"]) == []                      # 短い英数字も一般的な言葉なら除く
    assert terms("バラクータ", ["バラクータ G9", "バラクータ スイングトップ"]) == ["G9"]
    assert terms("グッチ", ["グッチ テディベア", "グッチ ぬいぐるみ"]) == []
    # 一般的な言葉に「ゴールド」を入れない（アゴルド＝アゴールド が消えるため）
    assert terms("タトラス", ["タトラス アゴールド"]) == ["アゴールド"]


def test_keeps_model_words():
    assert terms("エルメス", ["エルメス ビニールバッグ", "エルメス ケリー ビニール", "エルメス 不思議の国"]) == ["ケリー", "不思議の国"]
    assert terms("タトラス", ["タトラス バビラ", "TATRAS BABILA"]) == ["バビラ", "BABILA"]
    assert terms("ピレネックス", ["ピレネックス アヌシー", "PYRENEX ANNECY"]) == ["アヌシー", "ANNECY"]


def test_cashmere():
    # 2026-12-15: カシミヤ/カシミア（CASHMERE・カシミヤ100%）はどのモデルでも決め手の言葉にしない（モデル名ではない）
    assert terms("グッチ", ["グッチ カシミヤ ジャケット"], "テーラードジャケット(カシミヤ100%)") == []
    assert terms("アルマーニ", ["ジョルジオアルマーニ カシミア ジャケット"], "テーラードジャケット(カシミヤ100%・茶)") == []
    assert terms("グッチ", ["グッチ カシミヤ スーツ"], "セットアップスーツ(ベージュ・カシミヤ混)") == []
    assert terms("ディオール", ["クリスチャンディオール カシミヤ ジャケット"], "テーラードジャケット(ムッシュ・カシミヤ混・ダブル)") == []
    assert terms("アルマーニ", ["アルマーニ CASHMERE コート", "アルマーニ カシミア100% コート", "アルマーニ カシミヤ100%"], "チェスターコート(カシミア100%)") == []
    # カシミヤ以外の決め手の言葉は残る
    assert terms("グッチ", ["グッチ グッチシマ カシミヤ コート"], "コート(カシミヤ100%)") == ["グッチシマ"]
    for w in ("カシミヤ", "カシミア", "カシミヤ100%", "カシミア100%", "CASHMERE", "Cashmere"):
        assert terms("グッチ", ["グッチ " + w + " ジャケット"], "テーラードジャケット(" + w + ")") == [], w

if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_") and callable(f):
            f()
    print("OK")
