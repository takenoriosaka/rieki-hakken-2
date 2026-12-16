"""
画像の判定モード（無料 = Mac内AI / 精度優先 = Claude API）の確認（ネットにも Ollama にも Claude API にもつながない）。2026-12-16 追加。
  a) image_judge.resolve: 精度優先が選ばれていて、この Mac で使える（オーナー・API キーあり）ときだけ "precise"
  b) 精度優先: Claude の答え（Mac内AI と同じ形）で同じように除外する。キャッシュは無料版と別のキー
  c) Claude が失敗した件は無料版（Mac内AI）で判定し直す。API キーが無効なら残りは無料版
  d) 無料: 今までどおり Mac内AI だけ（Claude は呼ばない）
  e) 料金の数え方（usage_yen）と、Claude に送るスキーマに additionalProperties: false

  ./venv/bin/python tests/test_image_mode.py      # 成功なら "OK" と出る
"""

import io
import os
import shutil
import sys
import tempfile
from types import SimpleNamespace

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import database  # noqa: E402
import image_judge  # noqa: E402
import local_inspector  # noqa: E402
import model_learn as ml  # noqa: E402
import model_match as mm  # noqa: E402
import photo_reader  # noqa: E402


def _jpeg() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 60), (120, 80, 40)).save(buf, format="JPEG")
    return buf.getvalue()


VEST = {"ref_type": "jacket", "cand_type": "vest", "ref_length": "short", "cand_length": "short",
        "cand_sleeves": "no", "verdict": "clearly_different"}
SAME = {"ref_type": "jacket", "cand_type": "jacket", "ref_length": "short", "cand_length": "short",
        "cand_sleeves": "yes", "verdict": "same_kind"}


class Env:
    """DB・写真・AI の呼び出しを差し替える"""

    def __init__(self, claude, local, ai_ok=True):
        self.calls = {"claude": 0, "local": 0}
        self.claude, self.local = claude, local
        self.tmp = tempfile.mkdtemp()
        self.ai_ok = ai_ok

    def __enter__(self):
        ref = os.path.join(self.tmp, "ref.jpg")
        with open(ref, "wb") as f:
            f.write(_jpeg())
        self.saved = (database.DB_PATH, mm.photo_path, ml.ai_ok, photo_reader.download_bytes,
                      image_judge.ask_compare, local_inspector.chat)
        database.DB_PATH = os.path.join(self.tmp, "t.db")
        mm.photo_path = lambda f: ref
        ml.ai_ok = lambda: self.ai_ok
        photo_reader.download_bytes = lambda url: _jpeg()

        def fake_claude(ref_img, cand, system, schema, prompt):
            self.calls["claude"] += 1
            assert ref_img and cand and "clearly_different" in system and prompt.startswith("Image 1 = reference")
            r = self.claude(cand)
            if r is None:
                image_judge.stats["calls"] += 0
            else:
                image_judge.stats["calls"] += 1
                image_judge.stats["yen"] += 3.0
            return r

        def fake_local(prompt, images, schema, **kw):
            self.calls["local"] += 1
            return self.local

        image_judge.ask_compare = fake_claude
        local_inspector.chat = fake_local
        image_judge.reset()
        ml.reset_stats()
        return self

    def __exit__(self, *a):
        (database.DB_PATH, mm.photo_path, ml.ai_ok, photo_reader.download_bytes,
         image_judge.ask_compare, local_inspector.chat) = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)


E = {"id": "imgmode-test", "brand": "タトラス", "name": "テスト", "photos": [{"file": "ref.jpg"}]}
SH = {"item": "jacket", "sleeve": "yes"}
CANDS = [("https://x/1", "https://img/1.jpg"), ("https://x/2", "https://img/2.jpg")]


def test_resolve():
    saved = photo_reader.status
    try:
        photo_reader.status = lambda: (True, "")
        assert image_judge.resolve({"image_mode": "precise"}) == "precise"
        assert image_judge.resolve({"image_mode": "free"}) == "free"
        assert image_judge.resolve({}) == "free"                     # 既定は無料
        photo_reader.status = lambda: (False, "このMacでは使いません")   # 仲間の Mac・API キーなし
        assert image_judge.resolve({"image_mode": "precise"}) == "free"
        assert not image_judge.precise_available()
    finally:
        photo_reader.status = saved


def test_precise_same_handling_and_cache():
    with Env(claude=lambda cand: VEST, local=SAME) as env:
        out = ml.image_check(dict(E), SH, CANDS, [], mode="precise")
        assert env.calls == {"claude": 2, "local": 0}, env.calls
        assert out["https://x/1"]["exclude"] == "ベスト（袖なし）のため（画像判定）"   # 無料版と同じ image_verdict
        assert image_judge.stats["calls"] == 2 and image_judge.stats["yen"] == 6.0
        assert "精度優先（Claude API）2件・約¥6" in image_judge.summary_line()
        # 2回目は保存済み（Claude を呼ばない）
        out2 = ml.image_check(dict(E), SH, CANDS, [], mode="precise")
        assert env.calls["claude"] == 2 and out2["https://x/2"]["exclude"]
        # 無料版は別のキー → 精度優先の保存済みは使わず Mac内AI に聞く（答えは SAME＝外さない）
        out3 = ml.image_check(dict(E), SH, CANDS, [], mode="free")
        assert env.calls["local"] == 2 and not out3["https://x/1"]["exclude"], out3


def test_fallback_to_free():
    def claude(cand):
        return None    # API エラー

    with Env(claude=claude, local=VEST) as env:
        out = ml.image_check(dict(E), SH, CANDS, [], mode="precise")
        assert env.calls == {"claude": 2, "local": 2}, env.calls
        assert out["https://x/1"]["exclude"] and image_judge.stats["fallback"] == 2
        assert "無料版で判定し直した 2件" in image_judge.summary_line()
    # Mac内AI も無いときは、その件は確認しない（外さない）
    with Env(claude=claude, local=VEST, ai_ok=False) as env:
        out = ml.image_check(dict(E), SH, CANDS, [], mode="precise")
        assert out == {} and env.calls["local"] == 0


def test_auth_error_stops_precise():
    saved = (photo_reader._call_api, photo_reader.status)
    calls = {"n": 0}

    def bad_call(*a, **kw):
        calls["n"] += 1
        photo_reader._session["last_error"] = "auth"
        return None
    try:
        photo_reader._call_api = bad_call
        image_judge.reset()
        assert image_judge.ask_compare(("a", 1), ("b", 1), "s", {"type": "object"}, "p") is None
        assert not image_judge.usable()
        assert image_judge.ask_compare(("a", 1), ("b", 1), "s", {"type": "object"}, "p") is None
        assert calls["n"] == 1          # 2回目は呼ばない
    finally:
        photo_reader._call_api, photo_reader.status = saved
        image_judge.reset()


def test_ask_compare_parses_same_shape():
    saved = photo_reader._call_api
    seen = {}

    def ok_call(model, content, system=None, schema=None, effort=None, track=True):
        seen.update(model=model, schema=schema, track=track, n_img=sum(1 for c in content if c["type"] == "image"))
        usage = SimpleNamespace(input_tokens=1_000_000, output_tokens=0, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(stop_reason="end_turn", usage=usage,
                               content=[SimpleNamespace(type="text", text='{"verdict": "unsure", "cand_type": "jacket"}')])
    try:
        photo_reader._call_api = ok_call
        image_judge.reset()
        photo_reader.reset_session({})
        r = image_judge.ask_compare(("a", 1), ("b", 1), "s", ml._img_schema(False), "p")
        assert r == {"verdict": "unsure", "cand_type": "jacket"}
        assert seen["model"] == "claude-opus-5-5" and seen["track"] is False and seen["n_img"] == 2
        assert seen["schema"]["additionalProperties"] is False and "verdict" in seen["schema"]["properties"]
        # 料金: Opus 5.5 は入力 $4 / 100万トークン × 155円
        assert abs(image_judge.stats["yen"] - 4 * 155) < 0.01, image_judge.stats
        assert photo_reader.stats["cost_yen"] == 0      # 写真AI確認の料金には数えない
    finally:
        photo_reader._call_api = saved
        image_judge.reset()


def test_free_mode_never_calls_claude():
    with Env(claude=lambda cand: VEST, local=SAME) as env:
        ml.image_check(dict(E), SH, CANDS, [], mode="free")
        assert env.calls == {"claude": 0, "local": 2}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("  ok", name)
    print("OK")
