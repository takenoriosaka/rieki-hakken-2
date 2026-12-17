"""
登録モデルの「正しい / 違う」から覚える仕組みと、種類・形が明らかに違う出品を外す仕組み（2026-12-04 追加）

本物の機械学習ではなく「覚えたルールとお手本が増える」方式。どれもモデルごと・この Mac だけ（git 管理外）。

■ 正しい / 違う（結果カードのボタン）
  ・記録は model_feedback.json（2026-11-30 からの「違う」の記録をそのまま引き継ぐ。version 2 で kind / reason / photo を足した）
      items: [{model_id, model, kind: "wrong"|"right", url, title, source, date, tier, matched, found_by,
               reason, image_url, photo, fp, fp_version, learned: {by, words, points}}]
      rules: {model_id: {"words": [{word, from, date, by}], "points": [{text, from, date, by}], "allow": [{text, from, date}]}}
  ・「正しい」: その出品の写真を「正しい例の写真」として model_learn_photos/ に保存（登録写真は置き換えない。1モデル RIGHT_MAX 枚まで）。
    次のリサーチでは 登録写真＋正しい例の写真 のいちばん似ている度を使う（似ている候補が上に来る・写真だけで C に入れる）。
    除外した商品の「正しい」は、外した理由の言葉を「除外しない言葉」（allow）として覚える。
  ・「違う」＋理由（任意）: その出品は次から出さない（従来どおり）。写真は「違う例の写真」（WRONG_MAX 枚まで）。
    理由から Mac 内 AI（Ollama）で「除外ワード」「見分けポイント」を取り出し、次のリサーチから自動で使う。
    Ollama が無い・動かない Mac では、理由とタイトルの両方に出てくる言葉だけを除外ワードにし、理由の文をそのまま見分けポイントにする。
  ・違う例の写真のほうが 登録写真・正しい例の写真 より似ている候補は、消さずに順位を下げる（demoted）。
  ・覚えた除外ワードに当たる候補は、消さずに結果の一番下「除外した商品（理由つき）」に入れる。

■ 種類・形（shape）
  ・モデルごとに item（ジャケット/コート/ベスト/ブーツ/靴）・length（丈）・boot（ブーツの高さ）・sleeve（袖）。
    モデル編集で選べる（"" = おまかせ、"none" = 判定しない）。おまかせは モデル名・検索する言葉・検索ワード から推定し、
    分からなければ 登録写真を Mac 内 AI で見た推定（shape_photo。Ollama がある Mac だけ）を使う。
  ・文章で除外: タイトル（無ければ説明文の頭）に、種類・形と食い違う語がはっきりあれば「除外した商品」へ。
    free_research.accessory_item / garment_item と同じく「語の位置」で本体を見る（自分の種類の語が先にあれば SEO・付属とみなして残す）。
    「〜付き」「ライナー」「2WAY」などは付属の語として数えない。A（型番一致）は外さない。
  ・画像で除外: 文章で残った 上限内の B・C だけ（IMAGE_MAX 件まで）、候補写真と登録写真を Mac 内 AI に見比べさせ、
    種類・丈・袖が「明らかに違う」ときだけ「除外した商品」へ。迷えば残す。結果は DB の model_shape_cache に保存。
"""

import base64
import hashlib
import json
import os
import re
import threading
import time
import unicodedata
import uuid

import database
import model_match as mm

LEARN_DIR = os.path.join(mm.BASE_DIR, "model_learn_photos")
RIGHT_MAX = 12          # 正しい例の写真（1モデル）
WRONG_MAX = 20          # 違う例の写真（1モデル）
WORDS_MAX = 30          # 覚える除外ワード（1モデル）
POINTS_MAX = 12         # 覚える見分けポイント（1モデル）
IMAGE_MAX = 20          # 画像で種類・形を確かめる候補（1モデル・1回のリサーチ。1件 約6.5秒）
_LEARN_EDGE = 800
_SHAPE_TABLE = "model_shape_cache"
_SHAPE_VERSION = "1"

stats = {"text_excluded": 0, "image_excluded": 0, "learned_excluded": 0, "image_checked": 0, "image_cached": 0,
         "image_seconds": 0.0, "image_calls": 0, "demoted": 0, "point_demoted": 0, "right_boost": 0, "image_skipped": "",
         "category_excluded": 0, "category_same": 0}


def reset_stats() -> None:
    for k, v in list(stats.items()):
        stats[k] = "" if isinstance(v, str) else (0.0 if isinstance(v, float) else 0)


# ──────────────────────────────────────────────────────────────────────────────
# 記録（model_feedback.json）
# ──────────────────────────────────────────────────────────────────────────────

def load() -> dict:
    """version 1（「違う」だけ）の記録は kind="wrong" として読む（ファイルは次に保存するとき version 2 になる）"""
    data = mm._fb_load()
    for x in data["items"]:
        x.setdefault("kind", "wrong")
        x.setdefault("reason", "")
    data.setdefault("rules", {})
    return data


def save(data: dict) -> None:
    data["version"] = 2
    mm._fb_save(data)


def _rules(data: dict, model_id: str) -> dict:
    r = data["rules"].setdefault(model_id, {})
    for k in ("words", "points", "allow"):
        r.setdefault(k, [])
    return r


def model_items(model_id: str, kind: str | None = None, data: dict | None = None) -> list[dict]:
    data = data or load()
    return [x for x in data["items"] if x["model_id"] == model_id and (kind is None or x["kind"] == kind)]


def rules_of(model_id: str, data: dict | None = None) -> dict:
    data = data or load()
    r = data["rules"].get(model_id) or {}
    return {k: list(r.get(k) or []) for k in ("words", "points", "allow")}


def rejected_urls(model_id: str) -> set[str]:
    return {x["url"] for x in model_items(model_id, "wrong")}


def right_urls(model_id: str) -> set[str]:
    return {x["url"] for x in model_items(model_id, "right")}


def learn_photo_path(file: str) -> str | None:
    name = os.path.basename(file or "")
    if not re.fullmatch(r"L[0-9a-f]{10}_[0-9a-f]{8}\.jpg", name):
        return None
    path = os.path.join(LEARN_DIR, name)
    return path if os.path.isfile(path) else None


def _unlink(file: str) -> None:
    p = learn_photo_path(file)
    if p:
        try:
            os.remove(p)
        except OSError:
            pass


def _save_photo(model_id: str, image_url: str) -> tuple[str, str]:
    """出品写真を保存して (ファイル名, 特徴量 base64)。取れなければ ("", "")"""
    if not re.match(r"^https?://", image_url or "") or len(image_url) > 1000:
        return "", ""
    import photo_reader
    raw = photo_reader.download_bytes(image_url)
    jpeg = mm._to_jpeg(raw, _LEARN_EDGE) if raw else None
    if not jpeg:
        return "", ""
    fp = None
    try:
        mm._cache_init()
        fp = mm._cache_get([image_url]).get(image_url)
    except Exception:
        fp = None
    if fp is None and mm.available():
        fp = mm.fingerprint(jpeg)
    os.makedirs(LEARN_DIR, exist_ok=True)
    name = f"L{model_id}_{uuid.uuid4().hex[:8]}.jpg"
    with open(os.path.join(LEARN_DIR, name), "wb") as f:
        f.write(jpeg)
    return name, (base64.b64encode(mm._pack(fp)).decode("ascii") if fp else "")


def _trim_photos(data: dict, model_id: str, kind: str, limit: int) -> None:
    """写真の多すぎる分は古い順に写真だけ消す（記録と理由は残す）"""
    with_photo = [x for x in data["items"] if x["model_id"] == model_id and x["kind"] == kind and x.get("photo")]
    for x in with_photo[:max(0, len(with_photo) - limit)]:
        _unlink(x["photo"])
        x["photo"], x["fp"] = "", ""


def add(fields: dict, learn_async: bool = True) -> dict:
    """「正しい」「違う」を記録する（同じモデル・同じURLは1件。押し直すと種類と理由を書き換える）"""
    kind = "right" if fields.get("kind") == "right" else "wrong"
    with mm._lock:
        reg = mm.load()
        e = mm._find(reg, str(fields.get("model_id") or ""))
        url = str(fields.get("url") or "").strip()
        if not re.match(r"^https?://", url) or len(url) > 500:
            raise ValueError("出品のURLが分かりません")
        reason = re.sub(r"\s+", " ", str(fields.get("reason") or "")).strip()[:200]
        data = load()
        old = next((x for x in data["items"] if x["model_id"] == e["id"] and x["url"] == url), None)
        if old:
            _unlink(old.get("photo", ""))
            data["items"].remove(old)
        item = {
            "model_id": e["id"], "model": f"{e['brand']} {e['name']}", "kind": kind,
            "url": url, "title": str(fields.get("title") or "")[:200], "source": str(fields.get("source") or "")[:40],
            "date": mm._now(), "tier": str(fields.get("tier") or "")[:2], "matched": str(fields.get("matched") or "")[:60],
            "found_by": str(fields.get("found_by") or "")[:60], "reason": reason,
            "image_url": str(fields.get("image_url") or "")[:1000], "photo": "", "fp": "", "fp_version": mm.FP_VERSION,
        }
        data["items"].append(item)
        save(data)
    # 写真の保存（ダウンロード・特徴量）はロックの外で
    name, fp = _save_photo(e["id"], item["image_url"])
    with mm._lock:
        data = load()
        cur = next((x for x in data["items"] if x["model_id"] == e["id"] and x["url"] == url), None)
        if cur is not None:
            cur["photo"], cur["fp"] = name, fp
            if kind == "right":
                ex = str(fields.get("excluded_text") or "").strip()
                if ex and str(fields.get("excluded_by") or "") == "text":
                    r = _rules(data, e["id"])
                    if not any(mm._squash(a["text"]) == mm._squash(ex) for a in r["allow"]):
                        r["allow"].append({"text": ex[:30], "from": url, "date": mm._now()})
                if str(fields.get("excluded_by") or "") == "learned" and ex:
                    # 覚えた除外ワードで外した商品が「正しい」→ その言葉は覚えたものから外す
                    r = _rules(data, e["id"])
                    r["words"] = [w for w in r["words"] if mm._squash(w["word"]) != mm._squash(ex)]
            _trim_photos(data, e["id"], kind, RIGHT_MAX if kind == "right" else WRONG_MAX)
            save(data)
        elif name:
            _unlink(name)
    if kind == "wrong" and reason:
        if learn_async:
            threading.Thread(target=learn_reason, args=(e["id"], url), daemon=True).start()
        else:
            learn_reason(e["id"], url)
    return summary(e["id"])


def remove(model_id: str, url: str) -> dict:
    with mm._lock:
        data = load()
        for x in data["items"]:
            if x["model_id"] == model_id and x["url"] == url:
                _unlink(x.get("photo", ""))
        data["items"] = [x for x in data["items"] if not (x["model_id"] == model_id and x["url"] == url)]
        save(data)
    return summary(model_id)


def add_word(model_id: str, word: str) -> dict:
    """除外ワード候補の［追加］: 覚えた除外ワードに足す（2026-12-08 に登録の「除外ワード」の欄を無くしたため、ここに入れる）"""
    w = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(word or ""))).strip()
    if not w or len(w) > 40:
        raise ValueError("足す言葉が分かりません")
    with mm._lock:
        data = load()
        r = _rules(data, model_id)
        if mm._squash(w) not in {mm._squash(x["word"]) for x in r["words"]}:
            r["words"].append({"word": w, "from": "", "date": mm._now(), "by": "user"})
            r["words"] = r["words"][-WORDS_MAX:]
        r["allow"] = [a for a in r["allow"] if mm._squash(a["text"]) != mm._squash(w)]
        save(data)
    return summary(model_id)


def delete_rule(model_id: str, kind: str, value: str) -> dict:
    """覚えた内容を1件消す。kind: word / point / allow / example（value = 出品URL）"""
    if kind == "example":
        return remove(model_id, value)
    key, field = {"word": ("words", "word"), "point": ("points", "text"), "allow": ("allow", "text")}.get(kind, (None, None))
    if not key:
        raise ValueError("消すものが分かりません")
    with mm._lock:
        data = load()
        r = _rules(data, model_id)
        r[key] = [x for x in r[key] if x[field] != value]
        save(data)
    return summary(model_id)


def summary(model_id: str) -> dict:
    data = load()
    items = model_items(model_id, data=data)
    wrong = [x for x in items if x["kind"] == "wrong"]
    e = next((x for x in mm.load()["entries"] if x["id"] == model_id), None)
    return {"model_id": model_id, "count": len(wrong), "right": len(items) - len(wrong),
            "suggest": mm.exclude_suggestions(e, wrong) if e else []}


def public(e: dict, data: dict) -> dict:
    """モデル一覧（編集画面）に出す 学んだ内容"""
    items = [x for x in data["items"] if x["model_id"] == e["id"]]
    r = data["rules"].get(e["id"]) or {}
    return {
        "right": sum(1 for x in items if x["kind"] == "right"),
        "wrong": sum(1 for x in items if x["kind"] == "wrong"),
        "words": [{"word": w["word"], "by": w.get("by", "")} for w in r.get("words") or []],
        "points": [{"text": p["text"], "by": p.get("by", "")} for p in r.get("points") or []],
        "allow": [{"text": a["text"]} for a in r.get("allow") or []],
        "examples": [{"kind": x["kind"], "url": x["url"], "title": x.get("title", ""), "reason": x.get("reason", ""),
                      "photo": x.get("photo", ""), "date": x.get("date", ""), "source": x.get("source", ""),
                      "learning": bool(x["kind"] == "wrong" and x.get("reason") and not x.get("learned"))}
                     for x in reversed(items)],
    }


# ──────────────────────────────────────────────────────────────────────────────
# 理由から覚える（Mac 内 AI。無ければ簡単な取り出し）
# ──────────────────────────────────────────────────────────────────────────────

_REASON_SCHEMA = {
    "type": "object",
    "properties": {
        "exclude_words": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "points": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
    },
    "required": ["exclude_words", "points"],
}
_REASON_PROMPT = """中古品の仕入れ調査で、登録したモデル「{model}」を探しています。
次の出品は「違う商品」でした。
出品のタイトル: {title}
違った理由（利用者のメモ）: {reason}

1) exclude_words: 今後、タイトルにこの言葉があれば別の商品だと分かる言葉（タイトルか理由にそのまま出てくる短い言葉。0〜3個）。
   例: 理由「ベストだった」→ ["ベスト"]、理由「子供服だった」でタイトルに「キッズ」→ ["キッズ"]。
   ブランド名・モデル名・色・サイズ・「ダウン」「美品」のような どの出品にもある言葉は入れない。
2) points: 写真や説明で見分けるポイントを、短い日本語で（1〜2個。各30文字以内）。例: 「袖がない（ベスト）」
JSON だけで答えてください。"""

# 理由の中に出てきたら、タイトルにもあるときに除外ワードにしてよい言葉（簡単な取り出し用）
_KIND_WORDS = ["ベスト", "ジレ", "ノースリーブ", "コート", "ロングコート", "ジャケット", "ブルゾン", "パーカー", "キッズ", "子供", "ジュニア",
               "レディース", "メンズ", "ショート丈", "ロング丈", "ショート", "ロング", "ブーツ", "スニーカー", "パンプス", "サンダル",
               "ニット", "シャツ", "パンツ", "スカート", "ワンピース", "バッグ", "財布", "ライナー", "フードのみ", "ファーのみ"]


def _own_words(e: dict) -> set[str]:
    import free_research
    import model_extractor
    own = {mm._squash(w) for w in mm._FB_STOP}
    for w in ([e.get("brand", ""), e.get("name", "")] + list(e.get("words") or [])
              + free_research.brand_queries(e.get("brand", "")) + list(model_extractor.brand_aliases(e.get("brand", "")))):
        own.add(mm._squash(w))
        own.update(mm._squash(p) for p in re.split(r"\s+", mm._norm_text(w)))
    return {w for w in own if w}


def clean_words(e: dict, words: list[str], title: str, reason: str) -> list[str]:
    """除外ワードとして使ってよい言葉だけ残す（タイトルか理由にある・2〜20文字・自分のモデルの言葉でない・型番でない）"""
    import model_extractor
    own = _own_words(e)
    terms = mm.name_terms(e, e.get("brand", ""))
    pats = mm.number_patterns(mm.entry_numbers(e))
    tq, rq = mm._squash(title), mm._squash(reason)
    own_shape = shape_of(e)["item"]
    out = []
    for w in words:
        w = re.sub(r"\s+", " ", str(w or "")).strip(" 「」『』\"'、。")
        sq = mm._squash(w)
        if not (2 <= len(sq) <= 20) or (sq.isascii() and len(sq) < 3):
            continue
        if sq not in tq and sq not in rq:
            continue
        if sq in own or any(t in sq or sq in t for t in terms) or mm.match_number(w, pats) or model_extractor.has_brand(w, e.get("brand", "")):
            continue
        if re.fullmatch(r"[\d\-.]+|[SML]{1,3}|X{0,3}[SL]|\d+(?:CM|号)?", sq):
            continue
        # 自分の種類の語（ジャケットのモデルの「ジャケット」）は覚えない（全部外れてしまう）
        if own_shape and own_shape != "none" and _OWN_RE.get(own_shape) and re.fullmatch(_OWN_RE[own_shape], sq):
            continue
        if sq not in {mm._squash(x) for x in out}:
            out.append(w)
    return out[:3]


def simple_learn(e: dict, title: str, reason: str) -> dict:
    """AI を使わない取り出し: 理由とタイトルの両方に出てくる言葉 → 除外ワード。理由の文 → 見分けポイント"""
    cands = []
    rq = mm._norm_text(reason)
    for w in _KIND_WORDS:
        if mm._norm_text(w) in rq:
            cands.append(w)
    for tok in mm._fb_tokens(title):
        if mm._squash(tok) and mm._squash(tok) in mm._squash(reason):
            cands.append(tok)
    tq = mm._squash(title)
    words = [w for w in clean_words(e, cands, title, reason) if mm._squash(w) in tq]
    points = [reason[:60]] if reason else []
    return {"by": "simple", "words": words, "points": points}


def ai_ok() -> bool:
    import local_inspector
    try:
        return local_inspector.installed() and local_inspector.check_server(start=True)[0]
    except Exception:
        return False


def ai_learn(e: dict, title: str, reason: str) -> dict | None:
    import local_inspector
    if not ai_ok():
        return None
    prompt = _REASON_PROMPT.format(model=f"{e['brand']} {e['name']}", title=title or "（なし）", reason=reason)
    res = local_inspector.chat(prompt, [], _REASON_SCHEMA, timeout=90)
    if not res:
        return None
    # AI が言葉を出さないこともあるので、簡単な取り出し（理由とタイトルの両方にある言葉）も足す
    words = clean_words(e, [str(w) for w in (res.get("exclude_words") or [])] + simple_learn(e, title, reason)["words"],
                        title, reason)
    points = []
    for p in res.get("points") or []:
        p = re.sub(r"\s+", " ", str(p or "")).strip()[:40]
        if p and p not in points:
            points.append(p)
    return {"by": "ai", "words": words, "points": points[:2] or ([reason[:60]] if reason else [])}


def learn_reason(model_id: str, url: str) -> dict | None:
    """「違う」の理由から 除外ワード・見分けポイント を覚える（AI → だめなら簡単な取り出し）。結果は rules に足す"""
    data = load()
    item = next((x for x in data["items"] if x["model_id"] == model_id and x["url"] == url), None)
    e = next((x for x in mm.load()["entries"] if x["id"] == model_id), None)
    if not item or not e or not item.get("reason"):
        return None
    try:
        got = ai_learn(e, item.get("title", ""), item["reason"])
    except Exception as ex:
        print(f"  [学習] Mac内AIで理由を読めませんでした（{type(ex).__name__}）。簡単な取り出しにします")
        got = None
    if got is None:
        got = simple_learn(e, item.get("title", ""), item["reason"])
    with mm._lock:
        data = load()
        cur = next((x for x in data["items"] if x["model_id"] == model_id and x["url"] == url), None)
        if cur is None:
            return got
        cur["learned"] = got
        r = _rules(data, model_id)
        have = {mm._squash(w["word"]) for w in r["words"]}
        allow = {mm._squash(a["text"]) for a in r["allow"]}
        for w in got["words"]:
            if mm._squash(w) not in have and mm._squash(w) not in allow:
                r["words"].append({"word": w, "from": url, "date": mm._now(), "by": got["by"]})
                have.add(mm._squash(w))
        hp = {p["text"] for p in r["points"]}
        for p in got["points"]:
            if p not in hp:
                r["points"].append({"text": p, "from": url, "date": mm._now(), "by": got["by"]})
        r["words"] = r["words"][-WORDS_MAX:]
        r["points"] = r["points"][-POINTS_MAX:]
        save(data)
    print(f"  [学習] {e['brand']} {e['name']}: 除外ワード {got['words'] or 'なし'} / 見分けポイント {got['points'] or 'なし'}（{got['by']}）")
    return got


# ──────────────────────────────────────────────────────────────────────────────
# 写真のお手本（正しい例・違う例）
# ──────────────────────────────────────────────────────────────────────────────

def example_vectors(model_id: str) -> tuple[list[tuple[str, list[float]]], list[tuple[str, list[float], str]]]:
    """(正しい例 [(ファイル, ベクトル)], 違う例 [(ファイル, ベクトル, 理由)])"""
    right, wrong = [], []
    for x in model_items(model_id):
        if not x.get("fp") or x.get("fp_version") != mm.FP_VERSION:
            continue
        try:
            v = mm._unpack(base64.b64decode(x["fp"]))
        except Exception:
            continue
        if x["kind"] == "right":
            right.append((x.get("photo", ""), v))
        else:
            wrong.append((x.get("photo", ""), v, x.get("reason", "")))
    return right, wrong


def best_of(v, refs) -> tuple[float, str]:
    best, file = -1.0, ""
    for r in refs:
        s = mm.similarity(v, r[1])
        if s > best:
            best, file = s, r[0]
    return best, file


# ──────────────────────────────────────────────────────────────────────────────
# 種類・形（shape）
# ──────────────────────────────────────────────────────────────────────────────

ITEM_LABELS = {"jacket": "ジャケット・ブルゾン", "coat": "コート", "vest": "ベスト", "boots": "ブーツ", "shoes": "靴（ブーツ以外）"}
LENGTH_LABELS = {"short": "ショート丈", "mid": "ミドル丈", "long": "ロング丈"}
BOOT_LABELS = {"short": "ショート（くるぶし）", "mid": "ミドル（ふくらはぎ）", "long": "ロング（ひざ）"}
SLEEVE_LABELS = {"yes": "袖あり", "no": "袖なし"}
SHAPE_FIELDS = {"item": ITEM_LABELS, "length": LENGTH_LABELS, "boot": BOOT_LABELS, "sleeve": SLEEVE_LABELS}

_VEST_RE = (r"ベスト(?!セラー|コンディション|プライス|ショップ|価格|マッチ|バイ|ドレッサー|アンサー|ヒット|ポジション|バランス|サイズ|な|!|オブ)"
            r"|ジレ|GILET|(?<![A-Z])VEST(?![A-Z])|ノースリーブ|袖なし|袖無し|スリーブレス|SLEEVELESS")
_COAT_RE = r"(?<!レイン)コート(?!紙|ィング)|(?<![A-Z])COAT(?![A-Z])"
_JACKET_RE = r"ジャケット|ブルゾン|(?<![A-Z])JACKET|ライダース|スカジャン|パーカー|ダウン(?!ベスト|コート|ジレ)"
_SLEEVED_RE = r"ジャケット|ブルゾン|(?<![A-Z])JACKET|(?<!レイン)コート(?!紙|ィング)|(?<![A-Z])COAT(?![A-Z])|パーカー|長袖"
_BOOTS_RE = r"ブーツ(?!カット)|ブーティ|(?<![A-Z])BOOTS?(?![A-Z])"
_SHOES_RE = r"スニーカー|パンプス|サンダル|ローファー|ミュール|モカシン|スリッポン|SNEAKER"
_OWN_RE = {"jacket": _JACKET_RE, "coat": _COAT_RE, "vest": _VEST_RE, "boots": _BOOTS_RE, "shoes": _SHOES_RE}
_SLEEVE_WORDS_RE = r"長袖|半袖|七分袖|五分袖|7分袖|5分袖"
_SHORT_LEN_RE = r"ショート丈|ショート(?=コート|ダウン|ジャケット|\s|$)|クロップド|短丈|腰丈"
_LONG_LEN_RE = r"ロング丈|ロング(?=コート|ダウン|ジャケット|\s|$)|膝下丈|ひざ下丈"
_BOOT_SHORT_RE = r"ショートブーツ|アンクルブーツ|ブーティ|ショート丈|ANKLE\s?BOOTS"
_BOOT_LONG_RE = r"ロングブーツ|ニーハイ|サイハイ|ロング丈|LONG\s?BOOTS"
_BOOT_MID_NG_RE = r"ニーハイ|サイハイ|アンクルブーツ|ブーティ"
_TWO_WAY_RE = re.compile(r"2WAY|ツーウェイ|袖(?:の)?(?:取り外し|取外し|着脱|脱着)|取り外し可|取外し可|3WAY")
_ATTACHED_AFTER = re.compile(r"\s*(?:付|附|つき|ツキ|セット|風|柄|ライナー|インナー|にも|として|可|プリント)")
_ATTACHED_BEFORE = re.compile(r"(?:ライナー|インナー|取り外し|取外し|着脱|脱着|付属の?|\+|&|と|・)\s*$")
_SEP_RE = re.compile(r"[\s/|,、。・【】\[\]()「」『』!?★☆◆◇■□●○♪#:+~]")


def _infer_from_text(e: dict) -> dict:
    """モデル名・検索する言葉・検索ワード から種類・形を推定（分からない項目は入れない）"""
    t = mm._norm_text(" ".join([e.get("name", ""), e.get("query", "")] + list(e.get("words") or [])))
    out = {}
    if re.search(r"ベスト|ジレ|GILET|(?<![A-Z])VEST", t):
        out.update(item="vest", sleeve="no")
    elif re.search(r"ブーツ|ブーティ|BOOTS", t):
        out["item"] = "boots"
        if re.search(r"ロング|ニーハイ", t):
            out["boot"] = "long"
        elif re.search(r"ショート|アンクル|ブーティ", t):
            out["boot"] = "short"
        elif "ミドル" in t:
            out["boot"] = "mid"
    elif re.search(r"コート|トレンチ|チェスター|ステンカラー|(?<![A-Z])COAT", t):
        out.update(item="coat", sleeve="yes")
    elif re.search(r"ジャケット|ブルゾン|ライダース|スカジャン|JACKET|BLOUSON", t):
        out.update(item="jacket", sleeve="yes")
    elif re.search(r"ダウン|DOWN", t):
        out["sleeve"] = "yes"     # 「ダウン」だけではジャケットかコートか分からない。ベストでないことだけ
    if out.get("item") in ("coat", "jacket"):
        if re.search(r"ロング", t):
            out["length"] = "long"
        elif re.search(r"ショート", t):
            out["length"] = "short"
        elif re.search(r"ハーフ|ミドル", t):
            out["length"] = "mid"
    if re.search(r"ノースリーブ|袖なし", t):
        out["sleeve"] = "no"
    return out


def shape_of(e: dict) -> dict:
    """使う種類・形 {item, length, boot, sleeve, src: {項目: "user"|"category"|"name"|"photo"}}。値 "" = 判定しない。
    優先: 編集画面で選んだもの → カテゴリー → モデル名など → 登録写真"""
    import categories
    user = e.get("shape") or {}
    cat = categories.shape_from(e)      # カテゴリー（メルカリの小分類）から決まる種類・袖・丈（2026-12-04）
    name = _infer_from_text(e)
    photo = (e.get("shape_photo") or {}).get("shape") or {}
    out, src = {}, {}
    for k in SHAPE_FIELDS:
        u = user.get(k, "")
        if u == "none":
            out[k] = ""
            src[k] = "user"
        elif u:
            out[k], src[k] = u, "user"
        elif cat.get(k):
            out[k], src[k] = cat[k], "category"
        elif name.get(k):
            out[k], src[k] = name[k], "name"
        elif photo.get(k):
            out[k], src[k] = photo[k], "photo"
        else:
            out[k] = ""
    # ブーツの高さは靴のとき、丈は服のときだけ
    if out["item"] in ("boots", "shoes"):
        out["length"] = ""
        out["sleeve"] = ""
    elif out["item"]:
        out["boot"] = ""
    out["src"] = src
    return out


def clean_shape(v) -> dict:
    """画面からの種類・形 → 保存する形（"" = おまかせは保存しない。"none" = 判定しない）"""
    out = {}
    if not isinstance(v, dict):
        return out
    for k, labels in SHAPE_FIELDS.items():
        s = str(v.get(k) or "")
        if s == "none" or s in labels:
            out[k] = s
    return out


def shape_text(sh: dict) -> str:
    parts = []
    for k, labels in SHAPE_FIELDS.items():
        if sh.get(k):
            parts.append(labels.get(sh[k], sh[k]))
    return "・".join(parts)


def _token_at(t: str, s: int, e: int) -> str:
    a = s
    while a > 0 and not _SEP_RE.match(t[a - 1]):
        a -= 1
    b = e
    while b < len(t) and not _SEP_RE.match(t[b]):
        b += 1
    return t[a:b]


def _conflict(t: str, ng: str, own: str | None, allow: list[str]) -> tuple[re.Match | None, bool]:
    """(付属でない食い違う語の最初の一致, 自分の種類の語があったか)。自分の種類の語が先にあれば None"""
    own_m = re.search(own, t) if own else None
    for m in re.finditer(ng, t):
        if _ATTACHED_AFTER.match(t, m.end()) or _ATTACHED_BEFORE.search(t[:m.start()]):
            continue
        tok = mm._squash(_token_at(t, m.start(), m.end()))
        if any(a and a in tok for a in allow):
            continue
        # 自分の種類の語のほうが先 → 本体は自分の種類（後ろの語は SEO・付属・セットの説明とみなす）
        if own_m and own_m.start() < m.start() and not (own_m.start() <= m.start() < own_m.end()):
            return None, True
        if own_m and own_m.start() <= m.start() < own_m.end():
            continue    # 自分の種類の語の一部（「ダウンベスト」をベストのモデルで見たとき等）
        return m, bool(own_m)
    return None, bool(own_m)


def _rules_for(sh: dict) -> list[tuple[str, str | None, str]]:
    """(食い違う語, 自分の種類の語, 理由) の一覧"""
    item, out = sh.get("item"), []
    if item == "jacket":
        out += [(_VEST_RE, _JACKET_RE, "ベスト（袖なし）のため"), (_COAT_RE, _JACKET_RE, "コートのため")]
    elif item == "coat":
        out += [(_VEST_RE, _COAT_RE, "ベスト（袖なし）のため")]
    elif item == "vest":
        out += [(_SLEEVED_RE, _VEST_RE, "袖のあるアウター（ジャケット・コート）のため")]
    elif item == "boots":
        out += [(_SHOES_RE, _BOOTS_RE, "ブーツではない靴のため")]
    elif item == "shoes":
        out += [(_BOOTS_RE, _SHOES_RE, "ブーツのため")]
    if sh.get("sleeve") == "yes" and item not in ("jacket", "coat", "vest"):
        out.append((_VEST_RE, _SLEEVED_RE, "ベスト（袖なし）のため"))
    elif sh.get("sleeve") == "no" and item != "vest":
        out.append((_SLEEVE_WORDS_RE, _VEST_RE, "袖ありのため"))
    if item not in ("boots", "shoes"):
        if sh.get("length") == "long":
            out.append((_SHORT_LEN_RE, None, "ショート丈のため"))
        elif sh.get("length") == "short":
            out.append((_LONG_LEN_RE, None, "ロング丈のため"))
    if item == "boots" or sh.get("boot"):
        if sh.get("boot") == "long":
            out.append((_BOOT_SHORT_RE, None, "ショートブーツのため"))
        elif sh.get("boot") == "short":
            out.append((_BOOT_LONG_RE, None, "ロングブーツのため"))
        elif sh.get("boot") == "mid":
            out.append((_BOOT_MID_NG_RE, None, "ブーツの高さが違うため"))
    return out


def _desc_head(desc: str) -> str:
    """説明文の頭（300文字）。ハッシュタグ・「他にも出品中」等の行は除く（SEO・宣伝の語で誤って外さない）"""
    lines = [ln for ln in (desc or "").splitlines()
             if not re.search(r"#|＃|出品中|他にも|プロフ|検索用|キーワード|関連|お探しの", ln)]
    return "\n".join(lines)[:300]


def text_conflict(title: str, desc: str, sh: dict, allow: list[str] | None = None) -> tuple[str, str]:
    """タイトル（＋説明文の頭）が種類・形と食い違うなら (理由, 当たった語)。無ければ ("", "")"""
    allow_sq = [mm._squash(a) for a in (allow or []) if a]
    rules = _rules_for(sh)
    if not rules:
        return "", ""
    t = mm._norm_text(title)
    two_way = bool(_TWO_WAY_RE.search(t))
    d = mm._norm_text(_desc_head(desc)) if desc else ""
    if d and _TWO_WAY_RE.search(d):
        two_way = True
    for ng, own, reason in rules:
        if two_way and ng in (_VEST_RE, _SLEEVED_RE, _SLEEVE_WORDS_RE):
            continue   # 袖が取り外せる（2WAY）ものは、ジャケットにもベストにもなる
        m, has_own = _conflict(t, ng, own, allow_sq)
        if m:
            return reason, _token_at(t, m.start(), m.end())[:30]
        if has_own or re.search(ng, t):
            continue   # タイトルで本体が分かる（自分の種類の語がある・付属の語だけ）→ 説明文は見ない
        if d:
            m2, has_own2 = _conflict(d, ng, own, allow_sq)
            if m2 and not has_own2:
                return reason + "（説明文）", _token_at(d, m2.start(), m2.end())[:30]
    return "", ""


# ── 画像で種類・形を確かめる（Mac 内 AI） ─────────────────────────────

_TYPES = ["jacket", "coat", "vest", "boots", "shoes", "bag", "other"]
_LENS = ["short", "mid", "long", "na"]
_IMG_SYSTEM = """You compare two product photos for a resale shop. Image 1 is the REFERENCE item. Image 2 is a CANDIDATE listing.
Decide only the garment/shoe KIND and SHAPE, not color, brand, material or condition.
type: jacket = sleeved outerwear ending around the hips; coat = sleeved outerwear reaching the thigh or knee or longer; vest = no sleeves; boots; shoes = non-boot shoes.
length (outerwear: short=waist/hip, mid=thigh, long=knee or below; boots: short=ankle, mid=calf, long=knee): use na if not applicable.
verdict: clearly_different only if the KIND or LENGTH is obviously different (e.g. vest vs jacket, ankle boots vs knee boots, hip-length jacket vs knee-length coat). If photos are unclear, folded, partial, or you are not sure, answer unsure. Same kind with different color = same_kind."""
_POINTS_ADD = """
The shop owner noted how WRONG listings for this item differed (Japanese notes):
{points}
wrong_point: yes only if the CANDIDATE clearly shows one of these differences; otherwise no or unsure."""
TYPE_JA = {"jacket": "ジャケット", "coat": "コート", "vest": "ベスト（袖なし）", "boots": "ブーツ", "shoes": "ブーツ以外の靴", "bag": "バッグ",
           "other": "別の種類"}


def _img_schema(with_points: bool) -> dict:
    props = {"ref_type": {"type": "string", "enum": _TYPES}, "cand_type": {"type": "string", "enum": _TYPES},
             "ref_length": {"type": "string", "enum": _LENS}, "cand_length": {"type": "string", "enum": _LENS},
             "cand_sleeves": {"type": "string", "enum": ["yes", "no", "unknown"]},
             "verdict": {"type": "string", "enum": ["same_kind", "clearly_different", "unsure"]}}
    if with_points:
        props["wrong_point"] = {"type": "string", "enum": ["yes", "no", "unsure"]}
    return {"type": "object", "properties": props, "required": list(props)}


def _shape_cache_init() -> None:
    with database._conn() as conn:
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {_SHAPE_TABLE} (
            key TEXT PRIMARY KEY, result TEXT NOT NULL, created_at TEXT NOT NULL)""")


def _shape_cache_get(key: str) -> dict | None:
    with database._conn() as conn:
        row = conn.execute(f"SELECT result FROM {_SHAPE_TABLE} WHERE key = ?", (key,)).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["result"])
    except ValueError:
        return None


def _shape_cache_put(key: str, res: dict) -> None:
    with database._conn() as conn:
        conn.execute(f"INSERT OR REPLACE INTO {_SHAPE_TABLE} (key, result, created_at) VALUES (?, ?, ?)",
                     (key, json.dumps(res, ensure_ascii=False), mm._now()))


def image_verdict(res: dict, sh: dict) -> str:
    """AI の答え → 除外する理由（外さないなら ""）。「明らかに違う」と答え、しかも種類・袖・丈の食い違いが具体的にあるときだけ"""
    if not res or res.get("verdict") != "clearly_different":
        return ""
    ref_t = sh.get("item") or res.get("ref_type", "other")
    cand_t = res.get("cand_type", "other")
    if ref_t not in ("other", "bag") and cand_t not in ("other", "bag") and ref_t != cand_t:
        return f"{TYPE_JA.get(cand_t, '別の種類')}のため（画像判定）"
    if (sh.get("sleeve") == "yes" or ref_t in ("jacket", "coat")) and res.get("cand_sleeves") == "no":
        return "ベスト（袖なし）のため（画像判定）"
    order = {"short": 0, "mid": 1, "long": 2}
    user_len = sh.get("boot") if ref_t in ("boots", "shoes") else sh.get("length")
    ref_l = user_len or res.get("ref_length")
    cand_l = res.get("cand_length")
    if ref_l in order and cand_l in order:
        gap = abs(order[ref_l] - order[cand_l])
        if gap >= 2 or (user_len and gap >= 1):
            lab = BOOT_LABELS if ref_t in ("boots", "shoes") else LENGTH_LABELS
            return f"{lab[cand_l]}のため（画像判定）"
    return ""


def image_check(e: dict, sh: dict, cands: list, points: list[str], should_stop=None, on_step=None,
                mode: str = "free") -> dict[str, dict]:
    """cands: [(出品URL, 写真URL)] → {出品URL: {"exclude": 理由, "point": bool}}。
    mode（image_judge.resolve）: "free" = Mac内AI（Ollama。無ければ {}）/ "precise" = Claude API（2026-12-16。
    判定基準・出力の形は Mac内AI と同じ。失敗した件は Mac内AI で判定し直す）。キャッシュはモードで分ける"""
    import image_judge
    import local_inspector
    import photo_reader
    if not cands:
        return {}
    precise = mode == "precise"
    free_ok = ai_ok()
    if not precise and not free_ok:
        stats["image_skipped"] = "Mac内AI（Ollama）が使えないため、画像での確認は飛ばしました"
        return {}
    ref_file = (e.get("photos") or [{}])[0].get("file", "")
    ref_path = mm.photo_path(ref_file)
    if not ref_path:
        return {}
    with open(ref_path, "rb") as f:
        ref_raw = f.read()
    ref_b64 = local_inspector.prepare_image(ref_raw, 448) if free_ok else None
    ref_cl = image_judge.encode(ref_raw) if precise else None
    if precise and not ref_cl:
        precise = False
    if not precise and not ref_b64:
        return {}
    _shape_cache_init()
    pts = [p for p in points if p][:5]
    system = _IMG_SYSTEM + (_POINTS_ADD.format(points="\n".join(f"- {p}" for p in pts)) if pts else "")
    schema = _img_schema(bool(pts))
    prompt = "Image 1 = reference, Image 2 = candidate. Answer in JSON."
    # 無料版のキーは今までどおり（保存済みの判定を使い回す）。精度優先はモードとモデル名を入れて別のキーにする
    sig = hashlib.sha1(json.dumps([_SHAPE_VERSION, ref_file, local_inspector._settings("photo_local_model"), pts],
                                  ensure_ascii=False).encode()).hexdigest()[:12]
    sig_p = hashlib.sha1(json.dumps([_SHAPE_VERSION, ref_file, "precise", image_judge.PRECISE_MODEL, pts],
                                    ensure_ascii=False).encode()).hexdigest()[:12]
    out: dict[str, dict] = {}
    started = time.time()
    calls0, yen0 = image_judge.stats["calls"], image_judge.stats["yen"]
    for i, (url, img_url) in enumerate(cands):
        if should_stop and should_stop():
            break
        res, raw, stepped = None, None, False
        if precise and image_judge.usable():
            key_p = f"{e['id']}|{sig_p}|{img_url}"
            res = _shape_cache_get(key_p)
            if res is not None:
                stats["image_cached"] += 1
                image_judge.stats["cached"] += 1
            else:
                if on_step:
                    on_step(i + 1, len(cands))
                    stepped = True
                raw = photo_reader.download_bytes(img_url)
                cand = image_judge.encode(raw)
                if not cand:
                    continue
                res = image_judge.ask_compare(ref_cl, cand, system, schema, prompt)
                if res:
                    _shape_cache_put(key_p, res)
                else:
                    image_judge.stats["fallback"] += 1
                    print(f"      [画像の判定] Claude API で判定できなかったので"
                          + ("無料版（Mac内AI）で判定します" if free_ok else "、この件は確認しません（Mac内AI も使えません）")
                          + f": {url}")
        if res is None:
            if not (free_ok and ref_b64):
                continue
            key = f"{e['id']}|{sig}|{img_url}"
            res = _shape_cache_get(key)
            if res is not None:
                stats["image_cached"] += 1
            else:
                if on_step and not stepped:
                    on_step(i + 1, len(cands))
                if raw is None:
                    raw = photo_reader.download_bytes(img_url)
                b64 = local_inspector.prepare_image(raw, 448) if raw else None
                if not b64:
                    continue
                t0 = time.time()
                res = local_inspector.chat(prompt, [ref_b64, b64], schema, system=system, timeout=120)
                stats["image_calls"] += 1
                stats["image_seconds"] += time.time() - t0
                if not res:
                    continue
                _shape_cache_put(key, res)
        stats["image_checked"] += 1
        out[url] = {"exclude": image_verdict(res, sh), "point": bool(pts) and res.get("wrong_point") == "yes", "raw": res}
    if stats["image_calls"]:
        print(f"  [画像で種類・形の確認] {len(out)}件（新しく AI で見た {stats['image_calls']}件・1件 平均 "
              f"{stats['image_seconds'] / max(1, stats['image_calls']):.1f}秒・合計 {time.time() - started:.0f}秒）")
    if mode == "precise":
        print(f"  [画像の判定] 精度優先（Claude API）{image_judge.stats['calls'] - calls0}件・"
              f"約¥{image_judge.stats['yen'] - yen0:,.0f}（このモデル・確認した {len(out)}件）")
    return out


_GUESS_SCHEMA = {"type": "object", "properties": {
    "type": {"type": "string", "enum": _TYPES}, "length": {"type": "string", "enum": _LENS},
    "sleeves": {"type": "string", "enum": ["yes", "no", "unknown"]}}, "required": ["type", "length", "sleeves"]}
_GUESS_SYSTEM = """Look at the product photo and classify only its KIND and SHAPE.
type: jacket = sleeved outerwear ending around the hips; coat = sleeved outerwear reaching the thigh or knee or longer; vest = no sleeves; boots; shoes = non-boot shoes; bag; other.
length (outerwear: short=waist/hip, mid=thigh, long=knee or below; boots: short=ankle, mid=calf, long=knee; na if not applicable or unsure)."""


def guess_shape(entry_id: str, save_it: bool = True) -> dict:
    """登録写真（1枚目）を Mac 内 AI に見せて種類・形を推定し、shape_photo に保存する"""
    import local_inspector
    e = mm._find(mm.load(), entry_id)
    if not ai_ok():
        raise ValueError("Mac内AI（Ollama）が使えないため、写真から推定できません（自分で選んでください）")
    file = (e.get("photos") or [{}])[0].get("file", "")
    path = mm.photo_path(file)
    if not path:
        raise ValueError("登録写真が見つかりません")
    with open(path, "rb") as f:
        b64 = local_inspector.prepare_image(f.read(), 448)
    res = local_inspector.chat("Classify this item. Answer in JSON.", [b64], _GUESS_SCHEMA, system=_GUESS_SYSTEM, timeout=120)
    if not res:
        raise ValueError("Mac内AIから答えが返ってきませんでした（もう一度お試しください）")
    sh = {}
    t = res.get("type")
    if t in ITEM_LABELS:
        sh["item"] = t
        if t in ("jacket", "coat"):
            sh["sleeve"] = "yes"
        elif t == "vest":
            sh["sleeve"] = "no"
    ln = res.get("length")
    if ln in LENGTH_LABELS and t in ("coat",):
        sh["length"] = ln          # 丈はコートのときだけ使う（ジャケットはほぼショート）
    if ln in BOOT_LABELS and t == "boots":
        sh["boot"] = ln
    if save_it:
        with mm._lock:
            data = mm.load()
            cur = mm._find(data, entry_id)
            cur["shape_photo"] = {"file": file, "shape": sh, "date": mm._now()}
            mm.save(data)
    return sh


def ensure_photo_shapes(entries: list[dict]) -> None:
    """種類が分からないモデルだけ、登録写真から1回推定しておく（Ollama がある Mac だけ。写真が変われば推定し直す）"""
    need = []
    for e in entries:
        sh = shape_of(e)
        if sh["item"] or (e.get("shape") or {}).get("item") == "none":
            continue
        file = (e.get("photos") or [{}])[0].get("file", "")
        if (e.get("shape_photo") or {}).get("file") == file:
            continue
        need.append(e)
    if not need or not ai_ok():
        return
    for e in need:
        try:
            sh = guess_shape(e["id"])
            print(f"  [種類・形] {e['brand']} {e['name']}: 登録写真から「{shape_text(sh) or '分からない'}」と推定しました")
        except Exception as ex:
            print(f"  [種類・形] {e['brand']} {e['name']}: 写真から推定できませんでした（{ex}）")


# ──────────────────────────────────────────────────────────────────────────────
# リサーチの結果に当てはめる
# ──────────────────────────────────────────────────────────────────────────────

def apply(e: dict, deals: list, descs: dict, settings: dict, step=None, should_stop=None) -> None:
    """1モデルの結果（Deal の一覧）に、覚えた除外ワード・種類・形の文章と画像の判定を当てはめる（消さずに印を付ける）。
    registered に excluded {reason, by, text} / learn {demoted, note, right_before} を書く"""
    data = load()
    rules = rules_of(e["id"], data)
    words = [w["word"] for w in rules["words"]]
    allow = [a["text"] for a in rules["allow"]]
    points = [p["text"] for p in rules["points"]]
    rights = {x["url"] for x in data["items"] if x["model_id"] == e["id"] and x["kind"] == "right"}
    sh = shape_of(e)
    import categories
    mcls = categories.of_entry(e)
    for d in deals:
        r = d.free_info["registered"]
        url = d.item.url
        desc = descs.get(url, "") or ""
        if url in rights:
            r.setdefault("learn", {})["right_before"] = True
            continue      # 前に「正しい」にした出品は外さない
        if words:
            hit = mm.has_excluded(d.item.title, words) or (desc and mm.has_excluded(desc, words))
            if hit:
                r["excluded"] = {"reason": f"覚えた除外ワード「{hit}」があるため", "by": "learned", "text": hit}
                stats["learned_excluded"] += 1
                print(f"    [除外・覚えた言葉] 「{hit}」: {d.item.title[:60]}")
                continue
        if r.get("tier") == "A":
            continue      # 型番一致は種類・形・カテゴリーでは外さない（出品者のカテゴリーの付け間違いもあるため）
        # カテゴリー（仕入れ先のカテゴリーが取れたものだけ）: 種類が違う（strong）→ 外す。
        # 同じアウターの別の小分類・性別違い（weak）→ 写真だけで見つけたもの（C・写真だけのモデル）だけ外す。モデル名が合う B は残す
        if mcls and d.item.category:
            power, why = categories.check(e, d.item.category, mcls, d.item.title)
            if power == "strong" or (power == "weak" and r.get("tier") in ("C", None)):
                r["excluded"] = {"reason": why, "by": "category", "text": " > ".join(d.item.category[-3:])}
                stats["category_excluded"] += 1
                print(f"    [除外・カテゴリー] {why}: {d.item.title[:60]}")
                continue
            if categories.exact_match(mcls, d.item.category):
                r["category_same"] = True
        reason, tok = text_conflict(d.item.title, desc, sh, allow)
        if reason:
            r["excluded"] = {"reason": reason, "by": "text", "text": tok}
            stats["text_excluded"] += 1
            print(f"    [除外・文章] {reason}: {d.item.title[:60]}")
    # 見分けるポイント（2026-12-16）: 上限内の C だけ（A・B は見せない・除外しない。2026-12-17）を AI で「合う / 合わない / わからない」。判定したものは下の画像の確認を省く
    if e.get("look_point"):
        import look_judge
        try:
            look_judge.apply(e, deals, settings, rights, step=step, should_stop=should_stop)
        except Exception as ex:
            print(f"  [見分けるポイント] エラー（飛ばして続けます）: {type(ex).__name__}: {ex}")
    # 画像: 文章で残った 上限内の B・C（正しい例にとても似ているものは除く）
    if not settings.get("model_shape_image_check", True):
        return
    strong = float(settings.get("model_match_strong", mm.DEFAULTS["model_match_strong"]))
    targets = [d for d in deals if d.item.image_url and not d.free_info["registered"].get("excluded")
               and d.free_info["registered"].get("tier") in ("B", "C", None) and not d.free_info["registered"].get("over_cap")
               and d.item.url not in rights and (d.free_info["registered"].get("sim_right") or 0) < strong
               # 見分けるポイントで判定した候補・今まで捨てていた候補（look_only）は見ない（2026-12-16）
               and not d.free_info["registered"].get("look") and not d.free_info["registered"].get("look_only")
               # カテゴリーがモデルと同じ小分類 → 種類・袖は確かめ済み。丈・ブーツの高さを見ないモデルなら画像は省く（時間の短縮）
               and not (d.free_info["registered"].get("category_same") and not sh.get("length") and not sh.get("boot"))]
    n_same = sum(1 for d in deals if d.free_info["registered"].get("category_same"))
    if n_same:
        stats["category_same"] += n_same
    if not targets:
        return
    targets.sort(key=lambda d: (d.free_info["registered"].get("tier") or "Z", -(d.free_info["registered"].get("similarity") or 0)))
    targets = targets[:IMAGE_MAX]
    label = f"{e['brand']} {e['name']}"

    import image_judge
    mode = image_judge.resolve(settings)   # 画像の判定: 無料（Mac内AI）/ 精度優先（Claude API）の分岐はここだけ

    def on_step(done, n):
        if step:
            step(f"{label}：写真で種類・形を確認中（{done}/{n}・{'有料AI' if mode == 'precise' else 'Mac内AI'}）")
    res = image_check(e, sh, [(d.item.url, d.item.image_url) for d in targets], points, should_stop, on_step, mode=mode)
    for d in targets:
        v = res.get(d.item.url)
        if not v:
            continue
        r = d.free_info["registered"]
        if v["exclude"]:
            r["excluded"] = {"reason": v["exclude"], "by": "image", "text": ""}
            stats["image_excluded"] += 1
            print(f"    [除外・画像] {v['exclude']}: {d.item.title[:60]}")
        elif v["point"]:
            lr = r.setdefault("learn", {})
            lr["demoted"] = True
            lr["note"] = "覚えた見分けポイントに当てはまるかもしれません（画像判定）"
            stats["point_demoted"] += 1


def summary_line() -> str:
    s = stats
    parts = [f"カテゴリーで除外 {s['category_excluded']}件", f"文章で除外 {s['text_excluded']}件", f"画像で除外 {s['image_excluded']}件", f"覚えた除外ワードで除外 {s['learned_excluded']}件",
             f"「違う」の写真に似ていて順位を下げた {s['demoted'] + s['point_demoted']}件", f"「正しい」の写真で見つけた・上げた {s['right_boost']}件"]
    img = (f" / 画像の確認 {s['image_checked']}件（AI {s['image_calls']}件・{s['image_seconds']:.0f}秒・保存済み {s['image_cached']}件）"
           if s["image_checked"] else "")
    if s["category_same"]:
        img += f" / カテゴリーがモデルと同じ候補 {s['category_same']}件（丈・ブーツの高さを見ないモデルは画像の確認を省略）"
    return "[種類・形と学習] " + "・".join(parts) + img + (f" / {s['image_skipped']}" if s["image_skipped"] else "")
