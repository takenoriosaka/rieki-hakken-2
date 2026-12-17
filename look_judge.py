"""
見分けるポイント（2026-12-16 追加）

・モデルの `look_point`（写真で見える特徴を1行。例「ボルデュック（リボンの帯が交差する）柄。色違い可」）があるとき、
  検索ワードのモデルのリサーチ（model_match._scan_words）で、上限内（over_cap でない）の C（写真だけ似ている）候補を
  AI に見せて「見分けるポイントに合うか」を yes / no / unsure ＋短い理由（日本語）で答えさせる。
  写真の似ている度が weak 未満で今まで捨てていた候補も対象（`look_only` の印。model_match 側で作る）。
  2026-12-17: A（型番一致）・B（モデル名一致）は AI に見せない・見分けるポイントでは決して除外しない（時間の節約も兼ねる）。
・AI は image_judge.resolve(settings) の分岐: 無料 = Mac内AI（Ollama qwen3-vl）/ 精度優先 = Claude API。
  精度優先で失敗した件は無料版で判定し直す。
・見せるのは 登録写真の1枚目（Image 1）と 候補の1枚目の写真（Image 2）。
・yes → 残す（look_only は C に入れる）。no → 除外（excluded.by = "look"。look_only は model_match 側で黙って落とす）。
  unsure・失敗 → 今までのルール。判定した候補には「画像で種類・形の確認」（model_learn.image_check）を重ねない。
・判定は DB の model_look_cache に保存（出品URL＋写真URL＋見分けるポイント＋AIモデル名＋プロンプトの版）。
・1モデルで AI に見せるのは settings.model_look_max（既定 150）件まで。
・試験（ヤフオク「エルメス Tシャツ」150件・リボン柄）で、無料AIが長袖を「Tシャツではない」と落としたので、
  袖の長さ・色・撮り方・着用/平置きの違いは、見分けるポイントに書かれていない限り問わない、とプロンプトに書いた。
  版1（「柄の大きさ・角度の違いは問わない」なし）＋見分けるポイントに「斜めに」「Tシャツ」を入れた形では長袖5件を
  「斜めに交差する柄ではない」と落とした（17/22）。版2 で柄の大きさ・密度・角度は問わないと足し、見分けるポイントから種類（Tシャツ）を外した。
  見分けるポイントに書いた言葉は AI が厳しく見るので、違ってよい点（袖の長さ・柄の向きなど）を狭める言葉は入れない。
"""

import hashlib
import json
import time

import database

PROMPT_VERSION = 2           # プロンプトを変えたら上げる（キャッシュのキーに入る）
DEFAULT_MAX = 150            # 1モデルで AI に見せる最大件数（settings.model_look_max）
FREE_EDGE = 448              # Mac内AI に送る写真の長辺（px）
_TABLE = "model_look_cache"
VERDICTS = ("yes", "no", "unsure")

SCHEMA = {"type": "object",
          "properties": {"verdict": {"type": "string", "enum": list(VERDICTS)},
                         "reason": {"type": "string"}},
          "required": ["verdict", "reason"]}

_SYSTEM = """You check second-hand listing photos for a resale shop.
Image 1 is a REFERENCE photo of the item the shop wants: {item}.
Image 2 is a CANDIDATE listing photo.
The shop owner says this item is recognised by the following visible feature (written in Japanese):
"{point}"
Decide whether the item in Image 2 has this feature.
Rules:
- Judge ONLY the feature written above. Image 1 is just one example of it.
- The candidate may differ from Image 1 in sleeve length (short or long sleeves), colour, size, and how the photo is taken (worn by a person, on a mannequin or hanger, laid flat, folded, angle, background, close-up) and condition. These differences do NOT matter unless the feature above explicitly mentions them. For example a long-sleeve T-shirt or cut-and-sewn top still counts as a T-shirt, and the same pattern in another colour still counts.
- If the feature names a pattern, print, logo, material or decoration, it must actually be visible on the candidate item. The pattern may be bigger, smaller, denser, sparser or at different angles than in Image 1. A clearly different pattern, a plain item, or only a small brand logo = "no".
- The item must be the same broad kind of thing as the reference (for example a top vs a bag, scarf, tie, shoes, book or box = "no").
- "unsure" only when the photo is too small or unclear, the item is hidden, or several items are shown and you cannot tell which one is for sale.
Answer in JSON: verdict = "yes" / "no" / "unsure"; reason = one short sentence in Japanese (max 40 characters) describing what you see on the candidate."""
_USER = "Image 1 = reference, Image 2 = candidate. Does the candidate have the feature? Answer in JSON."

stats = {"checked": 0, "new": 0, "seconds": 0.0, "yes": 0, "no": 0, "unsure": 0, "failed": 0, "cached": 0,
         "dropped": 0, "skipped_over_max": 0}


def reset_stats() -> None:
    stats.update({"checked": 0, "new": 0, "seconds": 0.0, "yes": 0, "no": 0, "unsure": 0, "failed": 0, "cached": 0,
                  "dropped": 0, "skipped_over_max": 0})


def clean_point(v) -> str:
    """画面から来た見分けるポイント → 1行（改行は空白に・前後の空白なし・120文字まで）"""
    s = " ".join(str(v or "").split())
    if len(s) > 120:
        raise ValueError("見分けるポイントは120文字までにしてください")
    return s


def point_of(e: dict) -> str:
    return clean_point((e or {}).get("look_point"))


def build_system(e: dict) -> str:
    item = f"{e.get('brand', '')} {e.get('name', '')}".strip()
    return _SYSTEM.format(item=item, point=point_of(e))


def free_model() -> str:
    import local_inspector
    return str(local_inspector._settings("photo_local_model"))


def max_of(settings: dict) -> int:
    try:
        return max(0, int((settings or {}).get("model_look_max", DEFAULT_MAX)))
    except (TypeError, ValueError):
        return DEFAULT_MAX


# ── キャッシュ（DB） ──────────────────────────────────────────

def _cache_init() -> None:
    with database._conn() as conn:
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {_TABLE} (
            key TEXT PRIMARY KEY, result TEXT NOT NULL, created_at TEXT NOT NULL)""")


def cache_key(url: str, img_url: str, point: str, model: str) -> str:
    return hashlib.sha1(json.dumps([url, img_url, point, model, PROMPT_VERSION], ensure_ascii=False).encode()).hexdigest()


def _cache_get(key: str) -> dict | None:
    with database._conn() as conn:
        row = conn.execute(f"SELECT result FROM {_TABLE} WHERE key = ?", (key,)).fetchone()
    if not row:
        return None
    try:
        v = json.loads(row["result"])
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _cache_put(key: str, res: dict) -> None:
    import model_match as mm
    with database._conn() as conn:
        conn.execute(f"INSERT OR REPLACE INTO {_TABLE} (key, result, created_at) VALUES (?, ?, ?)",
                     (key, json.dumps(res, ensure_ascii=False), mm._now()))


def normalize(res) -> dict | None:
    """AI の答え → {verdict, reason}。形が違えば None"""
    if not isinstance(res, dict):
        return None
    v = str(res.get("verdict") or "").strip().lower()
    if v not in VERDICTS:
        return None
    reason = " ".join(str(res.get("reason") or "").split())[:60]
    return {"verdict": v, "reason": reason}


# ── 判定 ─────────────────────────────────────────────

def judge(e: dict, cands: list, mode: str = "free", should_stop=None, on_step=None) -> dict[str, dict]:
    """cands: [(出品URL, 写真URL)] → {出品URL: {verdict, reason, model}}。答えが無かった件は入れない。
    mode: "free" = Mac内AI（Ollama）/ "precise" = Claude API（失敗した件は Mac内AI で判定し直す）"""
    import image_judge
    import local_inspector
    import model_learn
    import model_match as mm
    import photo_reader
    point = point_of(e)
    if not point or not cands:
        return {}
    precise = mode == "precise"
    free_ok = model_learn.ai_ok()
    if not precise and not free_ok:
        print("  [見分けるポイント] Mac内AI（Ollama）が使えないため、確認を飛ばしました（今までのルールで判定します）")
        return {}
    ref_path = mm.photo_path((e.get("photos") or [{}])[0].get("file", ""))
    if not ref_path:
        return {}
    with open(ref_path, "rb") as f:
        ref_raw = f.read()
    ref_free = local_inspector.prepare_image(ref_raw, FREE_EDGE) if free_ok else None
    ref_cl = image_judge.encode(ref_raw) if precise else None
    if precise and not ref_cl:
        precise = False
    if not precise and not ref_free:
        return {}
    _cache_init()
    system = build_system(e)
    m_free = free_model()
    m_pre = image_judge.PRECISE_MODEL
    out: dict[str, dict] = {}
    for i, (url, img_url) in enumerate(cands):
        if should_stop and should_stop():
            break
        res, raw, used = None, None, ""
        if precise and image_judge.usable():
            key = cache_key(url, img_url, point, m_pre)
            res = _cache_get(key)
            if res is not None:
                stats["cached"] += 1
                image_judge.stats["cached"] += 1
                used = m_pre
            else:
                if on_step:
                    on_step(i + 1, len(cands))
                raw = photo_reader.download_bytes(img_url)
                cand = image_judge.encode(raw)
                if cand:
                    t0 = time.time()
                    res = normalize(image_judge.ask_compare(ref_cl, cand, system, SCHEMA, _USER))
                    stats["seconds"] += time.time() - t0
                    stats["new"] += 1
                    if res:
                        _cache_put(key, res)
                        used = m_pre
                    else:
                        image_judge.stats["fallback"] += 1
        if res is None and free_ok and ref_free:
            key = cache_key(url, img_url, point, m_free)
            res = _cache_get(key)
            if res is not None:
                stats["cached"] += 1
                used = m_free
            else:
                if on_step and not precise:
                    on_step(i + 1, len(cands))
                if raw is None:
                    raw = photo_reader.download_bytes(img_url)
                b64 = local_inspector.prepare_image(raw, FREE_EDGE) if raw else None
                if b64:
                    t0 = time.time()
                    res = normalize(local_inspector.chat(_USER, [ref_free, b64], SCHEMA, model=m_free, system=system,
                                                         timeout=120, num_predict=200))
                    stats["seconds"] += time.time() - t0
                    stats["new"] += 1
                    if res:
                        _cache_put(key, res)
                        used = m_free
        if res is None:
            stats["failed"] += 1
            continue
        stats["checked"] += 1
        stats[res["verdict"]] += 1
        out[url] = {**res, "model": used}
    return out


def targets_of(deals: list, rights: set | None = None) -> list:
    """AI に見せる候補: 上限内・C だけ（A 型番一致・B モデル名一致は見せない。2026-12-17）・まだ除外していない・
    前に「正しい」にしていない・写真がある。並び順: C（似ている度の高い順）→ 似ている度が低くて今まで捨てていた候補（look_only）"""
    rights = rights or set()
    out = []
    for d in deals:
        r = d.free_info["registered"]
        if (not d.item.image_url or r.get("excluded") or r.get("tier") in ("A", "B") or r.get("over_cap")
                or d.item.url in rights):
            continue
        out.append(d)

    def key(d):
        r = d.free_info["registered"]
        group = 1 if r.get("look_only") else 0
        return (group, -(r.get("similarity") or 0))
    out.sort(key=key)
    return out


def apply(e: dict, deals: list, settings: dict, rights: set | None = None, step=None, should_stop=None) -> int:
    """1モデルの結果に見分けるポイントの判定を当てはめる（registered.look / excluded by "look"）。AI で確認した件数を返す"""
    if not point_of(e) or not settings.get("model_look_check", True):
        return 0
    import image_judge
    targets = targets_of(deals, rights)
    limit = max_of(settings)
    if len(targets) > limit:
        stats["skipped_over_max"] += len(targets) - limit
        targets = targets[:limit]
    if not targets:
        return 0
    mode = image_judge.resolve(settings)
    label = f"{e['brand']} {e['name']}"
    before = dict(stats)

    def on_step(done, n):
        if step:
            step(f"{label}：見分けるポイントを確認中（{done}/{n}・{'有料AI' if mode == 'precise' else 'Mac内AI'}）")
    res = judge(e, [(d.item.url, d.item.image_url) for d in targets], mode, should_stop, on_step)
    for d in targets:
        v = res.get(d.item.url)
        if not v:
            continue
        r = d.free_info["registered"]
        r["look"] = {"verdict": v["verdict"], "reason": v["reason"]}
        if v["verdict"] == "no" and r.get("tier") not in ("A", "B"):   # A・B は決して除外しない（念のため）
            why = "見分けるポイントに合わないため" + (f"（AI: {v['reason']}）" if v["reason"] else "")
            r["excluded"] = {"reason": why, "by": "look", "text": v["reason"]}
            if not r.get("look_only"):
                print(f"    [除外・見分けるポイント] {v['reason']}: {d.item.title[:60]}")
    d_ = {k: stats[k] - before[k] for k in ("checked", "new", "seconds", "yes", "no", "unsure", "failed")}
    avg = d_["seconds"] / d_["new"] if d_["new"] else 0.0
    print(f"  [見分けるポイント] AIで確認 {d_['checked']}件（新しく {d_['new']}件・平均 {avg:.1f}秒）"
          f"→ 合う {d_['yes']}件・合わない {d_['no']}件・わからない {d_['unsure']}件"
          + (f"・答えなし {d_['failed']}件" if d_["failed"] else "")
          + (f"（{image_judge.label(mode)}）" if mode == "precise" else ""))
    return d_["checked"]
