"""
画像の判定モード（2026-12-16 追加。まずオーナー専用）

・settings["image_mode"] = "free"（既定。Mac内AI = Ollama qwen3-vl）| "precise"（精度優先。Claude API・有料）。
  画面のモデル登録「② リサーチ開始」の「画像の判定」で選び、ブラウザに覚える（research.js の保存）。
・精度優先を選べるのは photo_reader.status() が使えると言う Mac だけ（.env に ANTHROPIC_API_KEY があり、
  .rieki_friend_mode が無い＝オーナーの Mac）。それ以外は画面に出さず、届いても無料にする（resolve）。
・どちらで判定するかの分岐は resolve() の1か所。今は model_learn.image_check（候補写真と登録写真を見比べて
  種類・形が明らかに違うものを外す）だけが使う。将来（DINOv2・19項目の詳細比較など）もここで分ける。
・精度優先の API 呼び出し・料金は photo_reader の作り（_call_api / usage_yen / encode_image）を流用する。
  写真AI確認（photo_check_enabled）の統計・料金上限とは別に数える（track=False）。
・API が失敗したらその件は無料版（Mac内AI）で判定する（model_learn 側）。APIキーが無効・権限なしなら、
  このリサーチの残りは精度優先を使わない。
"""

import photo_reader

MODES = ("free", "precise")
PRECISE_MODEL = "claude-opus-5-5"
PRECISE_EFFORT = "medium"
PRECISE_EDGE = 768            # Claude に送る写真の長辺（px）。Mac内AI は 448

stats = {"calls": 0, "yen": 0.0, "fallback": 0, "cached": 0}
_state = {"disabled": ""}


def precise_available() -> bool:
    """この Mac で精度優先（Claude API）を選べるか（オーナーの Mac で .env に API キーがある）"""
    try:
        return bool(photo_reader.status()[0])
    except Exception:
        return False


def resolve(settings: dict) -> str:
    """このリサーチの画像の判定モード。精度優先が選ばれていて、この Mac で使えるときだけ "precise"。それ以外は "free" """
    if (settings or {}).get("image_mode") == "precise" and precise_available():
        return "precise"
    return "free"


def label(mode: str) -> str:
    return "精度優先（Claude API）" if mode == "precise" else "無料（Mac内AI）"


def reset() -> None:
    """リサーチ開始時に呼ぶ"""
    stats.update({"calls": 0, "yen": 0.0, "fallback": 0, "cached": 0})
    _state["disabled"] = ""


def usable() -> bool:
    """このリサーチでまだ精度優先を使えるか（APIキーが無効と分かったら止める）"""
    return not _state["disabled"]


def encode(data: bytes | None) -> tuple[str, int] | None:
    """写真のバイト列 → Claude に送る形（base64 の JPEG, 推定トークン数）"""
    if not data:
        return None
    return photo_reader.encode_image(data, PRECISE_EDGE)


def claude_schema(schema: dict) -> dict:
    """Mac内AI と同じ出力の形の JSON スキーマに、Claude の構造化出力が求める additionalProperties: false を足す"""
    return {**schema, "additionalProperties": False}


def ask_compare(ref: tuple[str, int], cand: tuple[str, int], system: str, schema: dict, prompt: str) -> dict | None:
    """登録写真（Image 1）と候補写真（Image 2）を Claude に見比べさせ、Mac内AI と同じ形の dict を返す。失敗したら None"""
    if not usable():
        return None
    content = []
    for i, (data, _tokens) in enumerate((ref, cand), 1):
        content.append({"type": "text", "text": f"Image {i}:"})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}})
    content.append({"type": "text", "text": prompt})
    resp = photo_reader._call_api(PRECISE_MODEL, content, system=system, schema=claude_schema(schema),
                                  effort=PRECISE_EFFORT, track=False)
    if resp is None:
        if photo_reader._session.get("last_error") in ("auth", "permission"):
            _state["disabled"] = "APIキーが使えないため"
        return None
    stats["calls"] += 1
    stats["yen"] += photo_reader.usage_yen(PRECISE_MODEL, resp)
    if getattr(resp, "stop_reason", "") in ("refusal", "max_tokens"):
        print(f"      [画像の判定] Claude の答えが得られませんでした（{resp.stop_reason}）")
        return None
    text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
    data = photo_reader._parse_json(text)
    if not isinstance(data, dict) or "verdict" not in data:
        print("      [画像の判定] Claude の答えの形が想定外でした")
        return None
    return data


def summary_line() -> str:
    """ログの1行（精度優先で使った件数と概算料金）"""
    s = stats
    extra = []
    if s["cached"]:
        extra.append(f"保存済み {s['cached']}件")
    if s["fallback"]:
        extra.append(f"無料版で判定し直した {s['fallback']}件")
    if _state["disabled"]:
        extra.append(f"途中から無料版（{_state['disabled']}）")
    return (f"[画像の判定] 精度優先（Claude API）{s['calls']}件・約¥{s['yen']:,.0f}"
            + (f"（{'・'.join(extra)}）" if extra else ""))
