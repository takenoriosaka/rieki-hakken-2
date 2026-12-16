"""
お宝図鑑の投稿からモデル登録を作る（otakara_import.py）の確認（ネットにはつながない・Redis にも Ollama にもつながない）。2026-12-12 追加。
  a) HGETALL の平らな配列を {id: 投稿} に直す
  b) 2026-12-06（JST）以降の投稿だけ・取り込み済み/重複/販売価格なしは飛ばす（時刻つきは JST の日付で見る）
  c) 検索ワードのルール: ブランド名必須・色なし・ムッシュ/デカ/ファーなし（ローファーは可）・ライン名（ブラックレーベル）は残す
     ・性別（メンズ/レディース）とラインストーンは入れない（モデル名のカッコの性別は残す。2026-12-12）
     ・型番・モデル名が無ければ「ブランド ジャンル」の2語（カタカナ版・英字版）だけ。ライン名はブランド名として1語（2026-12-16）
  d) 取り込み: 探すオフ・相場＝販売価格・写真は売れた商品→仕入れの順・取り込み済みを記録して二重に作らない・控えを作る・写真なしでも登録
  e) 読み取り以外のコマンド・rieki: 以外のキーは送らない／設定ファイルの読み方・仲間の Mac では出さない

  ./venv/bin/python tests/test_otakara_import.py      # 成功なら "OK" と出る
"""

import io
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import model_match as mm  # noqa: E402
import otakara_import as oi  # noqa: E402


def _jpeg(color=(200, 30, 30)) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="JPEG")
    return buf.getvalue()


def _post(pid, posted, brand="バーバリー", price=20000, **kw):
    p = {"id": pid, "postedAt": posted, "brand": brand, "genreMajor": "コート", "genre": "トレンチコート", "gender": "レディース",
         "salePrice": price, "purchasePrice": 3000, "title": None, "features": [], "tips": None, "duplicateOf": None,
         "images": {"purchase": "https://example.com/purchase.jpg", "sale": "https://gyazo.com/" + "a" * 32, "other": []}}
    p.update(kw)
    return p


def test_hash_to_map():
    flat = ["u1", json.dumps({"id": "u1", "brand": "A"}), "u2", json.dumps({"brand": "B"}), "u3", "{壊れた"]
    posts = {p["id"]: p for p in oi.parse_posts(flat)}
    assert set(posts) == {"u1", "u2"}, posts
    assert posts["u2"]["brand"] == "B"
    assert oi.hash_to_map({"x": "1"}) == {"x": "1"}
    assert oi.hash_to_map(None) == {}
    print("  ok test_hash_to_map")


def test_select_targets():
    posts = [
        _post("old", "2026-12-05"),
        _post("new1", "2026-12-06"),
        _post("new2", "2026/12/10"),
        _post("iso", "2026-12-05T15:30:00Z"),        # JST では 12/6 0:30 → 対象
        _post("iso_old", "2026-12-05T14:59:00Z"),    # JST では 12/5 23:59 → 対象外
        _post("done", "2026-12-07"),
        _post("dup", "2026-12-07", duplicateOf="new1"),
        _post("noprice", "2026-12-07", price=None),
    ]
    t, s = oi.select_targets(posts, {"done": {"model_id": "x"}})
    assert [p["id"] for p in t] == ["iso", "new1", "new2"], [p["id"] for p in t]
    reasons = {x["post"]["id"]: x["reason"] for x in s}
    assert reasons == {"done": "取り込み済み", "dup": "ほかの投稿と同じ（重複）", "noprice": "販売価格がない（500円未満）"}, reasons
    print("  ok test_select_targets")


def test_clean_words():
    sp = ["バーバリー", "BURBERRY", "バーバリーズ", "BURBERRYS"]
    # モデル名（ノバチェック）があれば今までのルール: 色・ムッシュを外す・ライン名（ブラックレーベル）は残す
    w = oi.clean_words(["バーバリー ノバチェック トレンチコート ベージュ", "ブラック レーベル ブルゾン 黒", "BURBERRY ムッシュ コート"], "バーバリー", sp)
    assert w == ["バーバリー ノバチェック トレンチコート", "バーバリー ブラックレーベル ブルゾン", "BURBERRY コート"], w
    # ブランド名が無ければ頭に足す・ブランド名だけ/空は捨てる・3個まで
    w = oi.clean_words(["バーバリー シマ", "バーバリー", "グレー", "バーバリー a", "バーバリー b", "バーバリー c"], "バーバリー", sp)
    assert w == ["バーバリー シマ", "バーバリー a", "バーバリー b"], w
    # 型番も今までどおり
    w = oi.clean_words(["カナダグース ジャスパー", "CANADA GOOSE JASPER", "3438JM"], "カナダグース", ["カナダグース", "CANADA GOOSE"])
    assert w == ["カナダグース ジャスパー", "CANADA GOOSE JASPER", "カナダグース 3438JM"], w
    print("  ok test_clean_words")


def test_brand_genre_words():
    """型番・モデル名が無ければ「ブランド ジャンル」の2語（カタカナ版・英字版。ジャンルは同じカタカナ）だけ（2026-12-16）"""
    sp = ["バーバリー", "BURBERRY", "バーバリーズ", "BURBERRYS"]
    w = oi.clean_words(["バーバリー トレンチコート ベージュ", "BURBERRY ムッシュ コート"], "バーバリー", sp)
    assert w == ["バーバリー トレンチコート", "BURBERRY トレンチコート"], w
    # デカ・ファー・色を外したあと一般的な言葉だけ → 2語
    w = oi.clean_words(["モンクレール デカロゴ ニット", "モンクレール ファー付き ダウン", "モンクレール ローファー"], "モンクレール", ["モンクレール", "MONCLER"])
    assert w == ["モンクレール ニット", "MONCLER ニット"], w
    # ブランド名が無ければ頭に足す
    w = oi.clean_words(["ステンカラーコート", "バーバリー", "グレー"], "バーバリー", sp)
    assert w == ["バーバリー ステンカラーコート", "BURBERRY ステンカラーコート"], w
    # ライン名はブランド名として空白なしの1語（英字は空白入り）。英字だけでもカタカナ版を作る
    assert oi.clean_words(["バーバリー ブラック レーベル ブルゾン"], "バーバリー", sp) == ["バーバリーブラックレーベル ブルゾン", "BURBERRY BLACK LABEL ブルゾン"]
    assert oi.clean_words(["BURBERRY BLACK LABEL ジャケット"], "バーバリー", sp) == ["バーバリーブラックレーベル ジャケット", "BURBERRY BLACK LABEL ジャケット"]
    assert oi.clean_words(["バーバリーズ ステンカラーコート", "バーバリー ステンカラーコート"], "バーバリー", sp) == ["バーバリーズ ステンカラーコート", "Burberrys ステンカラーコート"]
    w = oi.clean_words(["ジョルジオアルマーニ セットアップスーツ"], "アルマーニ", ["アルマーニ", "ARMANI"])
    assert w == ["ジョルジオアルマーニ スーツ", "GIORGIO ARMANI スーツ"], w
    # ジャンルは一般的な言い方（テーラードジャケット→ジャケット）・アイテムの言葉を選ぶ（銀ボタンではなくスーツ）
    w = oi.clean_words(["クリスチャンディオール スーツ 銀ボタン"], "ディオール", ["ディオール", "クリスチャンディオール", "DIOR"])
    assert w == ["クリスチャンディオール スーツ", "Christian Dior スーツ"], w
    w = oi.clean_words(["グッチ テーラードジャケット"], "グッチ", ["グッチ", "GUCCI"], genre=None)
    assert w == ["グッチ ジャケット", "GUCCI ジャケット"], w
    # ジャンルを渡せばそれを使う
    assert oi.clean_words(["グッチ ロング ブーツ"], "グッチ", ["グッチ", "GUCCI"], genre="ロングブーツ") == ["グッチ ブーツ", "GUCCI ブーツ"]
    # 英字が分からないブランドはカタカナ版だけ
    assert oi.clean_words(["ワイズ ロングパーカー"], "ワイズ", ["ワイズ"], genre="パーカー") == ["ワイズ パーカー"]
    assert oi.clean_words(["ブラックレーベルクレストブリッジ ブルゾン"], "バーバリー", sp) == ["ブラックレーベルクレストブリッジ ブルゾン"]
    print("  ok test_brand_genre_words")


def test_pattern_series_words():
    """柄・シリーズ名（ボルデュック・シマ・ケリー・ミニクーパー・シグネチャー等）も型番・モデル名と同じ例外＝今までのルール（3個まで）で残す（2026-12-16）"""
    cases = [
        (["エルメス ボルデュック", "エルメス リボン柄"], "エルメス", ["エルメス", "HERMES"], "Tシャツ"),
        (["グッチ シマ ブーツ", "グッチ ロングブーツ", "グッチ ブーツ"], "グッチ", ["グッチ", "GUCCI"], "ロングブーツ"),
        (["エルメス ビニールバッグ", "エルメス ケリー ビニール", "エルメス 不思議の国"], "エルメス", ["エルメス", "HERMES"], "ビニールバッグ"),
        (["ポールスミス Pコート", "ポールスミス ピーコート", "ポールスミス ミニクーパー"], "ポールスミス", ["ポールスミス", "PAUL SMITH"], "コート"),
        (["コーチ シグネチャー トートバッグ", "COACH トートバッグ"], "コーチ", ["コーチ", "COACH"], "トートバッグ"),
    ]
    for words, brand, sp, genre in cases:
        assert oi.clean_words(words, brand, sp, genre=genre) == words, (words, oi.clean_words(words, brand, sp, genre=genre))
    # 柄・シリーズ名が無ければ今までどおり「ブランド ジャンル」の2語
    assert oi.clean_words(["エルメス Tシャツ"], "エルメス", ["エルメス", "HERMES"], genre="Tシャツ") == ["エルメス Tシャツ", "HERMES Tシャツ"]
    # AI のプロンプトも柄・シリーズ名を入れてよいことになっている
    assert "シリーズ名" in oi._AI_SYSTEM and "名前の無い柄" in oi._AI_SYSTEM
    print("  ok test_pattern_series_words")


def test_clean_words_gender_decor():
    """性別（メンズ/レディース）と「ラインストーン」は検索ワードに入れない（2026-12-12）。外して同じになったら1つにまとめる"""
    mc = ["モンクレール", "MONCLER"]
    w = oi.clean_words(["モンクレール ニット帽", "MONCLER ニット帽 レディース", "モンクレール ラインストーン ニット帽"], "モンクレール", mc)
    assert w == ["モンクレール ニット帽", "MONCLER ニット帽"], w
    w = oi.clean_words(["モンクレール エドワード", "MONCLER エドワード", "モンクレール ダウンジャケット メンズ"], "モンクレール", mc)
    assert w == ["モンクレール エドワード", "MONCLER エドワード", "モンクレール ダウンジャケット"], w
    # 重複はまとめる・くっついた形（ラインストーンロゴ・メンズダウン）・英字（MEN'S / LADIES）も外す
    w = oi.clean_words(["モンクレール エドワード レディース", "モンクレール ラインストーン エドワード", "モンクレール ラインストーンロゴ キャップ"], "モンクレール", mc)
    assert w == ["モンクレール エドワード", "モンクレール ロゴ キャップ"], w
    w = oi.clean_words(["モンクレール メンズダウン", "MONCLER MEN'S ダウン", "MONCLER LADIES ベスト", "モンクレール ラインストーン付き"], "モンクレール", mc)
    assert w == ["モンクレール ダウン", "MONCLER ダウン"], w
    # 性別の言葉だけになったら捨てる
    assert oi.clean_words(["モンクレール メンズ", "モンクレール レディース"], "モンクレール", mc) == []
    # ブランド名そのもの（メンズビギ）は守る
    assert oi.clean_words(["メンズビギ ジャケット"], "メンズビギ", ["メンズビギ", "MEN'S BIGI"]) == ["メンズビギ ジャケット", "MEN'S BIGI ジャケット"]
    # 性別はモデル名のカッコには入れてよい（build_fields）
    f = oi.build_fields({"brand": "モンクレール", "genre": "ダウンジャケット", "gender": "メンズ", "salePrice": 61500},
                        {"name": "ダウンジャケット(エドワード)", "words": ["モンクレール ダウンジャケット メンズ", "MONCLER エドワード"]})
    assert f["name"] == "ダウンジャケット(エドワード・メンズ)", f["name"]
    assert f["words"] == ["モンクレール ダウンジャケット", "MONCLER エドワード"], f["words"]
    print("  ok test_clean_words_gender_decor")


def test_build_fields():
    p = _post("p", "2026-12-07")
    f = oi.build_fields(p, {"name": "バーバリー トレンチコート（ロング）", "words": ["バーバリー トレンチコート 赤"]})
    assert f["brand"] == "バーバリー" and f["price"] == 20000 and f["enabled"] is False
    assert f["name"] == "トレンチコート(ロング・レディース)", f["name"]
    assert f["words"] == ["バーバリー トレンチコート", "BURBERRY トレンチコート"], f["words"]
    # AI が使えないとき = ジャンルから
    f = oi.build_fields(p, None)
    assert f["name"] == "トレンチコート(レディース)" and f["words"] == ["バーバリー トレンチコート", "BURBERRY トレンチコート"], f
    # 投稿のアイテム名をジャンルにする（一般的な言い方に）
    f = oi.build_fields(_post("q", "2026-12-07", brand="グッチ", genre="テーラードジャケット"), {"name": "テーラードジャケット(金ボタン)", "words": ["グッチ 金ボタン ジャケット"]})
    assert f["words"] == ["グッチ ジャケット", "GUCCI ジャケット"], f["words"]
    print("  ok test_build_fields")


def test_run(tmp):
    mm.REG_PATH = os.path.join(tmp, "model_registry.json")
    mm.PHOTO_DIR = os.path.join(tmp, "model_photos")
    mm.fingerprint = lambda data: [0.5] * 8          # Vision を使わない
    with open(mm.REG_PATH, "w", encoding="utf-8") as fh:
        json.dump({"version": 1, "entries": [{"id": "keep", "brand": "X", "name": "Y", "query": "", "price": 1000,
                                               "enabled": True, "photos": []}]}, fh)
    posts = [_post("old", "2026-12-01"), _post("a", "2026-12-06"),
             _post("b", "2026-12-08", brand="タトラス", price=30000, genreMajor="ダウン・中綿", genre=None, gender=None,
                   images={"purchase": "https://example.com/p.jpg", "sale": None, "other": []}),
             _post("c", "2026-12-09", brand="グッチ", images={"purchase": None, "sale": None, "other": []})]
    asked = []

    def dl(url):
        asked.append(url)
        return _jpeg()
    gen = lambda p: {"name": "トレンチコート(ロング)", "words": ["バーバリー トレンチコート"]} if p["id"] == "a" else None
    pushed = []
    res = oi.run(posts=posts, generate=gen, download=dl, push=pushed.append)
    assert [c["post_id"] for c in res["created"]] == ["a", "b", "c"], res
    assert not res["failed"], res["failed"]
    assert res["backup"].endswith("-otakara") and os.path.exists(os.path.join(tmp, res["backup"]))
    # 写真: a は売れた商品（Gyazo）、b は仕入れ、c はなし
    assert asked == ["https://gyazo.com/" + "a" * 32, "https://example.com/p.jpg"], asked
    by = {c["post_id"]: c for c in res["created"]}
    assert by["a"]["photo"] == "売れた商品" and by["b"]["photo"] == "仕入れ" and by["c"]["photo"] == ""
    assert by["b"]["name"] == "ダウン" and by["b"]["words"] == ["タトラス ダウン", "TATRAS ダウン"], by["b"]
    data = mm.load()
    es = {e["id"]: e for e in data["entries"]}
    assert len(es) == 4 and es["keep"]["enabled"] is True
    for c in res["created"]:
        e = es[c["model_id"]]
        assert e["enabled"] is False
    assert es[by["a"]["model_id"]]["price"] == 20000 and len(es[by["a"]["model_id"]]["photos"]) == 1
    assert es[by["c"]["model_id"]]["photos"] == []
    assert set(data[oi.STATE_KEY]) == {"a", "b", "c"}
    assert pushed == [c["model_id"] for c in res["created"]]
    # 2回目は何も作らない（取り込み済み）・控えも作らない
    res2 = oi.run(posts=posts, generate=gen, download=dl)
    assert res2["created"] == [] and res2["backup"] == "" and len(res2["skipped"]) == 3, res2
    # モデルを消しても入れ直さない
    mm.delete_entry(by["a"]["model_id"])
    assert oi.run(posts=posts, generate=gen, download=dl)["created"] == []
    # dry_run は登録しない
    posts.append(_post("d", "2026-12-11"))
    r = oi.run(posts=posts, generate=gen, download=dl, dry_run=True)
    assert [t["post_id"] for t in r["targets"]] == ["d"] and r["created"] == []
    assert "d" not in mm.load()[oi.STATE_KEY]
    print("  ok test_run")


def test_read_only_and_config(tmp):
    cfg = {"url": "https://example.upstash.io", "token": "t"}
    for cmd, key in (("HSET", "rieki:posts"), ("DEL", "rieki:posts"), ("FLUSHALL", "rieki:posts"), ("HGETALL", "cfg:x")):
        try:
            oi._redis_read(cfg, cmd, key)
        except ValueError:
            pass
        else:
            raise AssertionError(f"{cmd} {key} を送ろうとした")
    path = os.path.join(tmp, ".env.otakara")
    with open(path, "w") as f:
        f.write('# comment\nKV_REST_API_URL="https://abc.upstash.io/"\nKV_REST_API_READ_ONLY_TOKEN="ro-token"\nKV_REST_API_TOKEN="rw"\n')
    assert oi.load_config(path) == {"url": "https://abc.upstash.io", "token": "ro-token"}
    with open(path, "w") as f:
        f.write('KV_REST_API_URL="https://abc.upstash.io"\nKV_REST_API_TOKEN="rw"\n')    # 書き込みできるトークンは使わない
    assert oi.load_config(path) == {}
    assert oi.load_config(os.path.join(tmp, "none")) == {}
    old_cfg, old_marker = oi.CONFIG_PATH, oi.FRIEND_MARKER
    try:
        with open(path, "w") as f:
            f.write('KV_REST_API_URL="https://abc.upstash.io"\nKV_REST_API_READ_ONLY_TOKEN="ro"\n')
        oi.CONFIG_PATH, oi.FRIEND_MARKER = path, os.path.join(tmp, ".rieki_friend_mode")
        assert oi.enabled()
        open(oi.FRIEND_MARKER, "w").close()
        assert not oi.enabled()
    finally:
        oi.CONFIG_PATH, oi.FRIEND_MARKER = old_cfg, old_marker
    print("  ok test_read_only_and_config")


if __name__ == "__main__":
    tmp = tempfile.mkdtemp()
    try:
        test_hash_to_map()
        test_select_targets()
        test_clean_words()
        test_brand_genre_words()
        test_pattern_series_words()
        test_clean_words_gender_decor()
        test_build_fields()
        test_run(tmp)
        test_read_only_and_config(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("OK")
