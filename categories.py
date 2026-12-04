"""
登録モデルのカテゴリー（2026-12-04）: メルカリのカテゴリー（性別 > 大分類 > 小分類）をモデルに設定し、
カテゴリーが違う出品を「除外した商品」に入れる・相場（売れ値）の計算から外す。

- メルカリのカテゴリーの木は mercari_categories.json（jp.mercari.com が読む api.mercari.jp/master/v2/datasets/item_categories
  をログインなしで取得したもの。id: [名前, 親のid]）。
- 出品のカテゴリーは仕入れ先ごとに「カテゴリーの名前の並び」（例: ["メンズファッション", "ジャケット、上着", "ダウンジャケット"]）で受け取り、
  classify() で 性別・種類（kind）に直して比べる（メルカリ以外のサイトも名前で対応づける）。
  メルカリ = 検索結果の categoryId → この木の名前 / ヤフオク = categoryPath / Yahoo!フリマ = category.path /
  ラクマ = 検索結果のリンクの title（「メンズのジャケット/アウター(ダウンジャケット)」）/ 楽天 = genres（2段目までで粗い）。
  Yahoo!ショッピング（カテゴリーは番号だけ）・トレファク・ベクトルパークはカテゴリーを取らない（今までどおり文章→画像で判定）。
- 食い違いの強さ:
  strong = 種類が違う（ベスト⇔袖のあるアウター、ブーツ⇔ブーツ以外の靴、服⇔靴・バッグ・小物、トップス・パンツ…、キッズ）
           → 型番一致（A）以外は除外。相場の計算からも外す（型番一致は外さない）
  weak   = 同じアウターの中の別の小分類（ダウンジャケット⇔ブルゾン・コート など）・性別違い・ブーツの高さ違い
           → 写真だけで見つけた出品（C・写真だけのモデル）だけ除外。モデル名が合う B は残す（出品者のカテゴリーの付け間違いがあるため）
"""

import json
import os
import re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TREE_PATH = os.path.join(BASE_DIR, "mercari_categories.json")

_tree: dict | None = None


def _load() -> dict:
    global _tree
    if _tree is None:
        try:
            with open(TREE_PATH, encoding="utf-8") as f:
                _tree = json.load(f).get("categories") or {}
        except (OSError, ValueError):
            _tree = {}
    return _tree


def mercari_path(cid) -> list[str]:
    """メルカリのカテゴリーID → 名前の並び（上から。例: ["ファッション", "メンズ", "ジャケット・アウター", "ダウンジャケット"]）。
    知らない ID は []"""
    t = _load()
    out, cur, guard = [], str(cid or ""), 0
    while cur and cur in t and guard < 10:
        name, parent = t[cur]
        out.append(name)
        cur, guard = parent, guard + 1
    return list(reversed(out))


def mercari_name(cid) -> str:
    t = _load()
    v = t.get(str(cid or ""))
    return v[0] if v else ""


GENDER_ROOT = {"men": "2", "women": "1"}
GENDER_LABELS = {"men": "メンズ", "women": "レディース"}


def ui_tree() -> dict:
    """モデル編集画面のカテゴリーの選択肢: {"men": [大分類 {id, name, children: [小分類 {id, name, children}]}], "women": [...]}"""
    t = _load()
    kids: dict[str, list] = {}
    for cid, (name, parent) in t.items():
        kids.setdefault(parent, []).append((cid, name))

    def node(cid, name, depth):
        ch = kids.get(cid, [])
        out = {"id": cid, "name": name}
        if ch and depth < 3:
            out["children"] = [node(c, n, depth + 1) for c, n in ch]
        return out
    return {g: [node(c, n, 1) for c, n in kids.get(root, [])] for g, root in GENDER_ROOT.items()}


# ── 名前の並び → 性別・種類 ───────────────────────────────────

_SKIP_RE = re.compile(r"^(?:その他|一般|.*一般|[A-Z0-9]+サイズ|.*サイズ|フリーサイズ|ファッション|shopping|オークション|メンズファッション|"
                      r"レディースファッション|メンズ|レディース|紳士|婦人|男性|女性|ブランド別|ブランド|.*\(その他\))$")
_KIDS_RE = re.compile(r"キッズ|ベビー|子供|子ども|こども|ジュニア")
_MEN_RE = re.compile(r"メンズ|紳士|男性")
_WOMEN_RE = re.compile(r"レディース|婦人|女性")

# (種類, パターン)。1つの名前を上から順に見て、最初に当たったもの。名前は深い（細かい）ほうから見る
_KIND_RULES = [
    ("vest", r"ベスト(?!セラー)|ジレ"),
    (None, r"^ブーツ・革靴$|^靴$|^シューズ$"),                     # どちらとも言えない（ブーツとローファー等が同じ分類）
    ("boots", r"ブーツ|ブーティ|長靴"),
    ("shoes", r"スニーカー|ローファー|ビジネスシューズ|革靴|パンプス|サンダル|ミュール|モカシン|スリッポン|デッキシューズ|"
              r"フラットシューズ|バレエシューズ|レインシューズ|ドレスシューズ"),
    ("outer", r"^(?:ジャケット・アウター|ジャケット/アウター|ジャケット、上着|コート・ジャケット|アウター|ジャケット|上着)$"),
    ("down", r"ダウン"),
    ("coat", r"コート(?!ディネート)"),
    ("jacket", r"ジャケット|ブルゾン|ジャンパー(?!スカート)|マウンテンパーカ|ライダース|スタジャン|スカジャン|カバーオール|MA-1|"
               r"フライト|Gジャン|ポンチョ|ケープ"),
    ("setup", r"スーツ(?!ケース)|セットアップ|タキシード|燕尾服|モーニング"),
    ("onepiece", r"ワンピース|ドレス|オールインワン"),
    ("skirt", r"スカート"),
    ("wear", r"下着|アンダーウェア|インナー|ルームウェア|パジャマ|水着|ラッシュガード|レッグウェア|靴下|ソックス|タイツ|着物|浴衣|学生服"),
    ("pants", r"パンツ|スラックス|ズボン|ジーンズ|デニム(?!ジャケット)|サロペット|オーバーオール|ボトムス"),
    ("tops", r"トップス|Tシャツ|カットソー|シャツ|ブラウス|ニット|セーター|カーディガン|ボレロ|パーカー|スウェット|トレーナー|"
             r"ポロシャツ|タンクトップ|キャミソール|チュニック|ジャージ|ノースリーブ|ベアトップ"),
    ("bag", r"バッグ|リュック|ポーチ|財布|ケース"),
    ("goods", r"小物|アクセサリー|時計|帽子|ネクタイ|ベルト|マフラー|ストール|手袋|サングラス|眼鏡|メガネ|ハンカチ|ウィッグ|"
              r"ヘアアクセ|カフス|傘"),
]
_KIND_RULES = [(k, re.compile(p)) for k, p in _KIND_RULES]
_NON_FASHION_ROOTS = {"ゲーム・おもちゃ・グッズ", "ホビー・楽器・アート", "チケット", "本・雑誌・漫画", "CD・DVD・ブルーレイ",
                      "スマホ・タブレット・パソコン", "テレビ・オーディオ・カメラ", "生活家電・空調", "スポーツ",
                      "アウトドア・釣り・旅行用品", "コスメ・美容", "ダイエット・健康", "食品・飲料・酒", "キッチン・日用品・その他",
                      "家具・インテリア", "ペット用品", "DIY・工具", "フラワー・ガーデニング", "ハンドメイド・手芸", "車・バイク・自転車"}

KIND_LABELS = {"vest": "ベスト", "boots": "ブーツ", "shoes": "靴（ブーツ以外）", "outer": "ジャケット・アウター", "down": "ダウン",
               "coat": "コート", "jacket": "ジャケット・ブルゾン", "setup": "スーツ・セットアップ", "onepiece": "ワンピース",
               "skirt": "スカート", "wear": "下着・ルームウェア等", "pants": "パンツ", "tops": "トップス", "bag": "バッグ・財布",
               "goods": "小物・アクセサリー", "kids": "キッズ・ベビー", "other": "服・靴以外"}
_OUTER = {"outer", "down", "coat", "jacket", "vest"}
_SLEEVED = {"down", "coat", "jacket"}
_SHOES = {"boots", "shoes"}
_CLOTHES = _OUTER | {"setup", "onepiece", "skirt", "pants", "tops"}


def classify(names: list[str] | None) -> dict:
    """カテゴリーの名前の並び（上から）→ {gender: men/women/"", kind: 種類/"", boot: long/short/"", leaf: いちばん細かい名前,
    label: 理由に出す短い名前}。分からなければ kind = """
    names = [str(n).strip() for n in (names or []) if str(n or "").strip()]
    out = {"gender": "", "kind": "", "boot": "", "leaf": "", "label": ""}
    if not names:
        return out
    if names[0] in _NON_FASHION_ROOTS:
        out.update(kind="other", leaf=names[-1], label=names[-1])
        return out
    joined = " ".join(names)
    if _MEN_RE.search(joined) and not _WOMEN_RE.search(joined):
        out["gender"] = "men"
    elif _WOMEN_RE.search(joined) and not _MEN_RE.search(joined):
        out["gender"] = "women"
    useful = [n for n in names if not _SKIP_RE.match(n)]
    out["leaf"] = useful[-1] if useful else names[-1]
    out["names"] = useful
    if _KIDS_RE.search(joined):
        out.update(kind="kids", label=out["leaf"])
        return out
    for n in reversed(useful):
        hit = None
        for kind, pat in _KIND_RULES:
            if pat.search(n):
                hit = (kind,)
                break
        if hit is None:
            continue
        if hit[0] is None:
            continue      # この名前ではどちらとも言えない → 上の名前を見る
        out["kind"] = hit[0]
        if hit[0] == "boots":
            if re.search(r"ロング|ニーハイ|サイハイ", n):
                out["boot"] = "long"
            elif re.search(r"ブーティ|ショート|アンクル", n):
                out["boot"] = "short"
        break
    g = GENDER_LABELS.get(out["gender"], "")
    out["label"] = (g + "の" if g else "") + out["leaf"]
    return out


def conflict(model: dict, item: dict) -> tuple[str, str]:
    """(強さ "strong"/"weak"/"", 理由)。model / item は classify() の結果"""
    mk, ik = model.get("kind", ""), item.get("kind", "")
    reason = f"カテゴリーが「{item.get('label') or item.get('leaf')}」のため"
    if ik == "kids" and mk != "kids":
        return "strong", reason
    if mk and ik and mk != ik:
        if "outer" in (mk, ik) and mk in _OUTER and ik in _OUTER:
            pass                                   # 「ジャケット・アウター」だけ分かる → 小分類は問わない
        elif mk in _OUTER and ik in _OUTER:
            if "vest" in (mk, ik):
                return "strong", reason            # ベスト ⇔ 袖のあるアウター
            return "weak", reason                  # ダウン ⇔ コート ⇔ ジャケット（出品者の付け方で揺れる）
        elif "setup" in (mk, ik) and {mk, ik} <= _CLOTHES:
            return "weak", reason                  # スーツ・セットアップ ⇔ 上着・スカート・ワンピース等（上下の片方のカテゴリーに入れる出品者もいる）
        else:
            return "strong", reason
    if mk and ik and mk == ik and mk in ("jacket", "coat") and not _same_leaf(model, item):
        return "weak", reason                      # 同じジャケット（コート）でも別の小分類（テーラード ⇔ ブルゾン 等）
    if mk and ik and mk == ik == "boots" and model.get("boot") and item.get("boot") and model["boot"] != item["boot"]:
        return "weak", reason
    if model.get("gender") and item.get("gender") and model["gender"] != item["gender"]:
        return "weak", reason
    return "", ""


_GENERIC_TOKENS = {"ジャケット", "コート", "アウター", "上着", "その他", "一般"}


def _tokens(name: str) -> list[str]:
    return [t for t in re.split(r"[・/、()（）\s]+", name or "") if len(t) >= 2 and t not in _GENERIC_TOKENS]


def _same_leaf(model: dict, item: dict) -> bool:
    """小分類の名前が同じものを指すか（メンズ「トレンチコート」⇔ レディース「トレンチコート・スプリングコート」、
    「レザージャケット・ライダース」⇔「ダブルライダース」なども同じとみなす）。出品の上の分類の名前も見る"""
    mt = _tokens(model.get("leaf", ""))
    if not mt:
        return True
    names = item.get("names") or [item.get("leaf", "")]
    it = [t for n in names[-2:] for t in _tokens(n)]
    return any(a in b or b in a for a in mt for b in it)


# ── モデルのカテゴリー（model_registry.json の entry["category"] = {"id": メルカリのID, "both": 性別を問わない}） ──

def clean(v) -> dict:
    """画面からのカテゴリー → 保存する形。空・知らない ID は {}"""
    if not isinstance(v, dict):
        return {}
    cid = str(v.get("id") or "").strip()
    if not cid or cid not in _load():
        return {}
    path = mercari_path(cid)
    if len(path) < 3 or path[0] != "ファッション":
        return {}
    out = {"id": cid}
    if v.get("both"):
        out["both"] = True
    return out


def of_entry(e: dict) -> dict:
    """モデルのカテゴリー → classify() の形＋{id, both, path, text}。未設定なら {}"""
    c = e.get("category") or {}
    cid = str(c.get("id") or "")
    if not cid:
        return {}
    path = mercari_path(cid)
    if not path:
        return {}
    cls = classify(path)
    if c.get("both"):
        cls["gender"] = ""
    shown = path[1:]
    if c.get("both"):
        shown = ["メンズ・レディース"] + path[2:]
    cls.update(id=cid, both=bool(c.get("both")), path=path, text=" > ".join(shown))
    return cls


# 小分類 → 種類・形（model_learn の shape と同じ形）。ダウンジャケットはメルカリでロング丈のダウンコートも入るので 袖あり だけ
def shape_from(e: dict) -> dict:
    cls = of_entry(e)
    if not cls:
        return {}
    k, leaf = cls["kind"], cls["leaf"]
    out = {}
    if k == "vest":
        out.update(item="vest", sleeve="no")
    elif k == "down":
        out["sleeve"] = "yes"
    elif k == "coat":
        out.update(item="coat")
        if "ポンチョ" not in leaf and "ケープ" not in leaf:
            out["sleeve"] = "yes"
        if "ロング" in leaf:
            out["length"] = "long"
    elif k == "jacket":
        if re.search(r"ポンチョ|ケープ", leaf):
            pass
        else:
            out.update(item="jacket", sleeve="yes")
    elif k == "boots":
        out["item"] = "boots"
        if cls.get("boot"):
            out["boot"] = cls["boot"]
    elif k == "shoes":
        out["item"] = "shoes"
    return out


def item_class(it) -> dict:
    """出品（Item）のカテゴリー → classify() の形。取れていなければ {}"""
    names = getattr(it, "category", None)
    if not names:
        return {}
    return classify(names)


# タイトルの種類の語（カテゴリーより タイトルを信じる場合に使う）
_TITLE_KIND = {
    "down": r"ダウン(?!ベスト|ジレ|\s*ベスト)|DOWN\s*JACKET",
    "vest": r"ベスト(?!セラー)|ジレ|GILET|(?<![A-Z])VEST(?![A-Z])|ノースリーブ",
    "coat": r"(?<!レイン)コート(?!紙)|(?<![A-Z])COAT(?![A-Z])",
    "jacket": r"ジャケット|ブルゾン|ライダース|スカジャン|スタジャン|(?<![A-Z])JACKET",
    "boots": r"ブーツ(?!カット)|ブーティ|(?<![A-Z])BOOTS?(?![A-Z])",
    "shoes": r"スニーカー|パンプス|サンダル|ローファー|ミュール|モカシン|スリッポン|SNEAKER",
    "setup": r"セットアップ|スーツ(?!ケース)",
    "onepiece": r"ワンピース",
    "skirt": r"スカート",
}


def title_overrides(mcls: dict, names: list[str], title: str) -> bool:
    """カテゴリーは違うが、タイトルにモデルの種類の語があり 出品のカテゴリーの種類の語が無い → タイトルを信じて外さない
    （楽天の店が付けたジャンルの間違い「ブーツ → 化粧ポーチ」、ヤフオクの「ダウンベスト → ダウンジャケット」などの対策）。
    性別だけの食い違いには使わない"""
    if not title or not mcls:
        return False
    if not conflict(dict(mcls, gender=""), classify(names))[0]:
        return False          # 種類は合っている（性別などの食い違い）
    t = title.upper()
    own = _TITLE_KIND.get(mcls.get("kind", ""))
    if mcls.get("kind") == "outer" or not own or not re.search(own, t):
        return False
    other = _TITLE_KIND.get(classify(names).get("kind", ""))
    return not (other and re.search(other, t))


def check(e: dict, names: list[str] | None, mcls: dict | None = None, title: str = "") -> tuple[str, str]:
    """モデル e と出品のカテゴリー名の並び（＋タイトル）→ (強さ, 理由)"""
    mcls = mcls if mcls is not None else of_entry(e)
    if not mcls or not names:
        return "", ""
    power, why = conflict(mcls, classify(names))
    if power and title and title_overrides(mcls, names, title):
        ic = classify(names)
        if mcls.get("gender") and ic.get("gender") and mcls["gender"] != ic["gender"]:
            return "weak", why       # 種類はタイトルを信じるが、性別の食い違いは残る
        return "", ""
    return power, why


def exact_match(mcls: dict, names: list[str] | None) -> bool:
    """出品のカテゴリーがモデルと同じ小分類（名前が同じ・性別が食い違わない）か。画像の確認を省くのに使う"""
    if not mcls or not names:
        return False
    ic = classify(names)
    if not ic.get("kind") or ic["kind"] != mcls.get("kind") or ic.get("leaf") != mcls.get("leaf"):
        return False
    return not (mcls.get("gender") and ic.get("gender") and mcls["gender"] != ic["gender"])


# モデル名・検索する言葉から、はっきり分かるときだけカテゴリーを推定する（新しく登録したモデル・一括の設定に使う）。
# 性別は名前から分からないので「メンズ・レディース両方」（both）。上から順に最初に当たったもの
_GUESS = [
    (r"ダウンベスト|ダウン\s*ジレ", "334"),
    (r"ムートンコート", "1447"),
    (r"ダウン(?:ジャケット|コート)?", "318"),
    (r"トレンチ", "326"),
    (r"ステンカラー", "325"),
    (r"チェスター", "1140"),
    (r"ピーコート|Pコート", "324"),
    (r"ダッフル", "323"),
    (r"モッズコート", "327"),
    (r"テーラード", "314"),
    (r"ノーカラージャケット", "315"),
    (r"ライダース|レザージャケット", "317"),
    (r"スカジャン", "329"),
    (r"スタジャン", "328"),
    (r"MA-1|フライトジャケット", "322"),
    (r"マウンテンパーカー", "332"),
    (r"Gジャン|デニムジャケット", "316"),
    (r"ブルゾン|ジャンパー", "330"),
    (r"ロングブーツ|ニーハイブーツ", "1498"),
    (r"ブーツ", "177"),
    (r"スニーカー", "345"),
    (r"スーツ", "367"),
    (r"セットアップ", "1488"),
    (r"ワンピース", "15"),
    (r"スカート", "14"),
    (r"Tシャツ", "302"),
    (r"カーディガン", "309"),
]
# 女性ものしかない分類（推定でも性別をレディースにする）
_WOMEN_ONLY = {"1447", "1498", "1488", "15", "14"}


def guess(e: dict) -> dict:
    """{"id", "both"} か {}。名前に種類の言葉が2種類以上ある（例: ダウンジャケット＋ベスト）ときは推定しない"""
    t = " ".join([str(e.get("name") or ""), str(e.get("query") or "")])
    hits = []
    for pat, cid in _GUESS:
        m = re.search(pat, t)
        if m:
            hits.append(cid)
            t = re.sub(pat, " ", t)      # 当たった言葉は消す（「ダウンベスト」の「ダウン」で二重に当てない）
    if not hits:
        return {}
    first = hits[0]
    kinds = {classify(mercari_path(c)).get("kind") for c in hits}
    # 同じ種類の言葉だけ（「ダウンジャケット」と「ダウン」等）なら OK。違う種類が混ざれば推定しない
    if len(kinds) > 1:
        return {}
    return {"id": first} if first in _WOMEN_ONLY else {"id": first, "both": True}
