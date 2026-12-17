# 利益発見ツール2（Mercari arbitrage sourcing tool のコピー）

> **これは「利益発見ツール2」（画面の名前は 2026-12-04 から「仕入れモデルリサーチ」）**: 2026-11-14 に `~/program/rieki-hakken`（元の「利益発見ツール」）から作った独立コピー。
> - 場所: `/Users/apple/program/rieki-hakken-2`。ローカル画面は **127.0.0.1:8766**（元は 8765。同時に起動できる。環境変数は `RIEKI2_PORT`）
> - **2026-11-18 から public リポジトリ `takenoriosaka/rieki-hakken-2`（main）で仲間（物販ONE生）に配布**（下の「仲間への配布」）。
>   履歴は引き継がず新しい初回コミットで公開（それ以前の .git は `~/program/.rieki-hakken-2.git-backup-20261118`）。
> - 起動: デスクトップの `仕入れモデルリサーチ.command`（2026-12-04 に `利益発見ツール2.command` から改名。中身は start.command を呼ぶだけ）。アイコンは青（元は緑）
> - **名前の変更（2026-12-04）**: 画面の見出し・タブ名・Mac通知・起動時の表示は「仕入れモデルリサーチ」。内部の名前（リポジトリ rieki-hakken-2・フォルダ・ポート 8766・ログやデータのファイル名・GitHub の URL・
>   setup の保存先 ~/rieki-hakken-2）は変えない（仲間の自動更新が壊れるため）。仲間の setup が作るデスクトップのアイコン名（`SHORTCUT_NAME`）も旧名「利益発見ツール2」のまま（既にいる仲間の Mac に2つできるのを避けるため）。
> - main.py 本番実行の自動 git push はなし。元の利益発見ツールのファイルには触れないこと

## 仲間への配布（2026-11-18 追加）
- 仲間に送る1行（ターミナルに貼る）: `bash <(curl -fsSL https://raw.githubusercontent.com/takenoriosaka/rieki-hakken-2/main/setup_for_friend.command)`
  → ~/rieki-hakken-2 に clone（ログイン不要）・uv で Python 3.12 venv・Chromium・ブランド一覧の取り込み（パスワード不要）・デスクトップ「利益発見ツール2.command」（青）・8766 で起動。
  元の利益発見ツール（~/rieki-hakken・8765・「利益発見ツール」）と同じ Mac に入れても衝突しない。テスト用の環境変数は RIEKI2_DIR / RIEKI2_DESKTOP / RIEKI2_BRANCH / RIEKI2_BRANDS_PASSWORD（暗号化方式のときだけ）/ RIEKI_SKIP_PLAYWRIGHT / RIEKI_NO_LAUNCH。
- `start.command` は起動前に git fetch → 新版があれば `git pull --ff-only`。`.rieki_friend_mode`（仲間の Mac だけ。本人の Mac に置かないこと）があれば追跡ファイルの変更を stash してから更新。
  本人の Mac（マーカーなし）は未コミット変更に触れない（ff できなければ警告だけ）。
- **ブランド一覧（物販ONEのブランド一覧の書き写し）は 2026-11-26 から平文 `brands.json`（git 管理・public）で配る**（ユーザーがリスクを承知で選択。それまでは暗号化 brands.enc＋パスワード）。
  中身はブランド名（name_ja）・英字（name_en）・グループ・ジャンルだけ（9グループ・399件。note/メモは入れない）。
  course_brands.json・course_genre_notes.*（教材要約）・my_list.json・.brands_password は絶対にコミットしない（.gitignore 済み）。
  - 本人: course_brands.json を直したら `./venv/bin/python export_brands.py`（brands.json があれば brands.json を作り直す）→ `git add brands.json` → commit → push。
  - 仲間: パスワード入力はなし。setup の 5/7 と start.command の `sync_brands`（仲間の Mac だけ）が `brands_sync.py --auto` を呼び、
    brands.json の SHA-256（`.brands_json.sha256`、git 管理外）が変わったときだけ取り込む。
    brands_sync.py は brands.json があれば `--set-password`/`--check` もパスワードを見ず、set_brands_password.command も入力画面を出さず取り込むだけ
    （更新直後の起動は古い start.command がメモリ上で動くため。.brands_password の有無どちらの仲間もパスワード画面は出ない）。
  - 取り込みは `my_list.import_course_new_only`: 取り込んだ名前（正規化）を my_list.json の `course_imported` に記録し、記録済み・同名ありは足さない。
    仲間が追加・編集・削除・オン/オフした登録は上書きも復活もしない（既に brands.enc から取り込んだ仲間は二重にならない）。足した分はオフ（ルイヴィトンだけオン）。
  - 暗号化の仕組み（brands.enc・export_brands.py --enc・brands_sync.py・set_brands_password.command・.brands_password）は残置。brands.json が無いときだけ従来どおり動く。
  - **暗号化方式（B案など）に戻すとき**: `./venv/bin/python export_brands.py --enc` → `git rm brands.json` → `git add brands.enc` → commit → push（各スクリプトは brands.json が無ければ自動でパスワード方式に戻る。使い方案内①の文言も戻す）。
    ただし一度 public に平文を置いた履歴は消えない。

## 画面はモデル登録だけ（2026-12-03、ブランチ simplify/model-only）
- 画面は「モデル登録 → 調査中 → 結果」の3つだけ。フリーリサーチ・マイブランド・型番で探す・入口3択・☆気になる/見た・結果の履歴・みんなで共有の欄は画面から外した
  （local_ui/my_list.js は削除。サーバー側の free_research.py・my_list.py・/api/mylist*・/api/history・/api/marks・model_share.py などは残置＝モデルのリサーチや仲間の取り込みが使う部品もあるため）。
- research.js は共通部分（仕入れ先・取得件数の保存、進み具合、結果、「✕ 違う」、使い方案内）だけ。使い方案内の「表示しない」は `rieki-guide-hide-v2`。
- 写真のタグ読み取り・傷汚れ確認（無料）は画面に出さず、前の版で保存した選択（無ければ既定）を送る。有料の写真AI確認は常にオフ。
- 前の版の画面に戻すときは main ブランチ（`git checkout main` → 8766 を再起動）。

## モデル登録（写真と相場を登録して探す。2026-11-26 追加）
- `.rieki_no_update`（git 管理外）があるあいだ start.command は自動更新をしない（本人の Mac に置いている。配布版を直接直して push する側のため）。
- **登録モデルの配布（2026-12-01）**: 本人がモデルを足したら `./venv/bin/python export_models.py`（shared_models/models.json＋photos/〔長辺800px〕を作り直す。
  特徴量込み・オン/オフ・「違う」の記録・共有設定は入れない）→ `git add shared_models` → commit → push。
  仲間の Mac（.rieki_friend_mode）は app.py 起動時に `models_sync.run_auto` が新しい ID だけ追加（オフで開始・`shared_imported` に記録し、編集・削除したものは復活させない。特徴量は版や長さが違えばその Mac で計算し直す）。
  2026-12-04: 取り込み済みの ID でも仲間のモデルに category が無ければ配布側の category を1回だけ補う（`shared_category_filled` に記録。仲間の設定は上書きしない・後で消したら入れ直さない・ほかの項目は変えない）。
  2026-12-09: 取り込み済みの ID でも、仲間が検索ワードを変えていなければ配布の検索ワードに入れ替える（SYNC_VERSION 4）。取り込んだ時の配布の検索ワードを
  model_registry.json の `shared_words`（ID→言葉）に控え、仲間の今の言葉が控えと同じなら入れ替え・違えば仲間の言葉のまま（控えも変えない）。控えが無い（前に取り込んだ）ときは
  空か、前に配った言葉（export_models が git 履歴＋今の models.json から各モデルに入れる `words_old`）と同じなら入れ替え。オン/オフ・写真・名前・相場・カテゴリー・updated_at は変えない・削除したものは復活しない。
  覚えた除外ワード（model_learn）・「違う」の記録は配らない。
  控え .shared_models.sha256 は「SHA-256 v<SYNC_VERSION>」。取り込み方を変えたら models_sync.SYNC_VERSION を上げる（中身が同じでも次の起動で1回確認し直す）。テスト `tests/test_models_sync.py`。
- 目的: フリーリサーチ・マイブランドは「ブランド×ジャンル」の全体相場で計算するので、モデルごとの値段の差が出ない。
  売れると分かっているモデルの **写真と相場（手入力）** を登録し、写真が同じ出品だけを、その相場で計算する。
- `model_match.py`（登録・照合・リサーチ）、画面は `local_ui/model_reg.js`（ヘッダー「モデル登録」・はじめにの「登録したモデルを写真で探す」）、
  API は app.py の `/api/models*`、`/api/research` に `mode: "model"`（`model_ids` が空なら「探す」のモデルすべて）。
- 保存: `model_registry.json`（ブランド・モデル名・検索する言葉・相場・オン/オフ・写真の特徴量）と `model_photos/`（JPEG）。
- 照合: 出品の1枚目の写真（検索結果のサムネイル）を Apple Vision で背景を消して商品だけにし（VNGenerateForegroundInstanceMaskRequest、macOS 14 以上。
  できなければ元の写真）、VNGenerateImageFeaturePrintRequest の特徴量のコサイン類似度を登録写真と比べる。無料・Mac 内・API なし。
  `settings.model_match_strong`（既定 0.80）以上 = 一致（確かさ 高）、`model_match_weak`（既定 0.74）以上 = 似ている・要確認（確かさ 中）、未満は結果に出さない。
  出品写真の特徴量は DB の `model_fp_cache`（写真URL＋`FP_VERSION`）に保存。前処理を変えたら `FP_VERSION` を上げる（登録写真は次のリサーチで計算し直して保存）。
- リサーチ: 同じ ブランド×検索する言葉 のモデルは1回の検索でまとめて照合。検索語 =「ブランド（カタカナ・英字）＋ 検索する言葉」。
  仕入れ値の上限 = 登録相場 × 1.30 ×（1−手数料）− 送料 − 最低利益額。利益 = 登録相場 × タイトルの状態の係数（analyzer.calculate_deal そのまま）。
  結果は free_info `{mode: "model", basis: "registered", confidence, registered: {name, price, similarity, level, photo}}`、category = 登録したモデル名
  （結果画面の「種類」の絞り込みがモデルごとになる）。カードに登録写真を並べて目で見比べられる。
- メルカリのURLから登録（2026-11-26）: `model_match.fetch_mercari`（商品ページの写真・商品名・値段・売り切れか）→ `/api/models/fetch`。
  写真は `static.mercdn.net/item/detail/` のURLだけ受け取る（`download_mercari_photos`）。相場の欄に値段を入れるのは売り切れの商品だけ。
- **みんなで共有（2026-11-27）**: `model_share.py`。置き場所は 共有用の GitHub 非公開リポジトリ（URL と合言葉は画面で入力）
  （`models/<id>.json` = ブランド・モデル名・検索する言葉・相場・写真のファイル名、`photos/<ファイル名>`）。GitHub の Contents API で1ファイルずつ読み書き。
  画面は モデル登録 の「🌐 みんなで共有」（共有のURL＋合言葉 →「つなぐ」）、API は `/api/models/share`（action: connect / sync / disconnect）。
  合言葉 = そのリポジトリだけに使える GitHub の fine-grained トークン（Contents: Read and write）。空なら git に保存済みの GitHub ログインを使う（持ち主の Mac）。
  設定は `model_share.json`（合言葉を含む。600・.git/info/exclude 済み。コミットしない・人に渡さない）。
  登録・編集・削除のたびに送る（`push` / `remove`。失敗したら `dirty` / `trash` に控えて次の同期で送る）。受け取りは モデル登録 を開いたとき
  （30秒に1回まで）・「今すぐ同期」・モデルのリサーチ開始前。共有から消えたモデル（`known` にあったID）はこの Mac からも消す。
  オン/オフと写真の特徴量は共有しない（特徴量は受け取った Mac で計算）。共有から来た内容は `_clean_remote` で形を確かめる。
  2026-12-01 修正: この Mac の `updated_at` が共有より新しければ上書きせず送り直す。共有に無い検索ワード・型番・除外ワードはこの Mac の分を残す（古い版が型番だけ書いた共有でアゴルドの検索ワードが消えた。`tests/test_model_share_merge.py`）。
- **2026-12-08: 型番・除外ワードの欄を削除（ユーザー要望「検索ワードに型番も入れるので要らない」）**: 登録・編集の欄は検索ワードだけ。
  型番は検索ワードに入れる。検索ワードのうち型番の形の言葉（空白なし・英字と数字を含む・英数字とハイフンだけ・型番部分5文字以上。`model_match.is_number_word`）を
  自動で型番として照合する（`entry_numbers`。A 型番一致・年式違いも一致は今までどおり）。検索は 型番以外の言葉 → 型番（末尾 -D を除いた形）、売り切れの相場は型番以外の言葉（無ければ型番）。
  「検索ワードで探す（仕入れ上限だけで判定・最低利益額と AI の傷確認を使わない）」かどうかは検索ワードがあるかだけで決める（`_uses_words`）。
  昔のデータ（`numbers` / `exclude`）は `model_match.load` → `migrate_entry` で 型番を検索ワードの後ろに足し（重複なし・順番どおり）、除外ワードは捨てる。
  古い画面の PUT の numbers も検索ワードに足す。model_share（古い版の共有の numbers も足す。共有に検索ワードが無ければこの Mac の型番以外の検索ワード＋共有の型番）・
  models_sync（`_clean`。SYNC_VERSION 3）・export_models も検索ワードだけ。除外ワード候補の［追加］は 覚えた除外ワード（`model_learn.add_word`、`/api/models/<id>/learn/add`）に入る。
  テスト `tests/test_words_only.py`。移行前の登録の控え model_registry.json.bak-20261208-133842-words-only。
  同日、カシミヤ100% のモデル（グッチ テーラードジャケット・アルマーニ チェスターコート）に「ブランド カシミヤ/カシミア ジャケット/コート」の検索ワードを入れた（この2モデルは 2026-12-15 に削除済み）。
- **2026-12-08: 決め手の言葉（`name_terms`）から空白入りのブランド名を除く**: 「RALPH LAUREN スーツ」が RALPH・LAUREN に分かれて決め手の言葉になり、タイトルにブランド名があるだけで B になっていた。
  分ける前に ブランド名の全部のつづり（`brand_spellings` = brand・登録のブランド・brand_queries・brand_aliases・my_list の別名表・auto_name_en）を長い順に文から除く（`_brand_phrase_res`。空白・ハイフン・中黒・長音は無視。
  前後が文字につながっていれば除かない＝ポールスミスコレクション・バーバリーズは今までどおり。英字は英数字との境目だけ見る）。検索語・型番(A)・カテゴリーは変えていない。
  登録53件中12件の決め手の言葉が変わった（PAUL/SMITH・RALPH/LAUREN・ヴィヴィアン・ボッテガ・ドルガバ・D&G・MACKINTOSH・DIESEL などが消えた）。テスト `tests/test_brand_phrase.py`。
- **2026-12-09: 一般的な言葉は決め手（B）にしない・キッズ/付属品だけ/小物を除外**（ヤフオク53件のリサーチで B 1,470件のほとんどが「スーツ」「ステンカラーコート」等だけで B だった）:
  `_GENERIC_WORDS` に種類（スーツ・トレンチコート・ワンピース・ロングブーツ…）・付属（フード・金ボタン・ライナー付き）・色柄・素材（当時はカシミヤを除いていた＝カシミヤ100%のモデルの決め手。**2026-12-15 に廃止、カシミヤ/カシミアは常に一般的な言葉**）・
  別ライン（ジョルジオ・ロンドン・ブラックレーベル・ムッシュ・コレクション…）を追加。`_is_generic_part`: ブランド名と一般的な言葉と意味のない字（混・柄・100%）を除いて2文字以上残らなければ決め手にしない。
  登録のモデル名はカッコ・中黒でも分ける（「ダウンコート(ポリテアマ)」→ポリテアマ）。短い言葉は境目を見る（`_short_rx`/`_short_ok`: G9 は G90 に当たらない、カタカナ2文字 ラグ・チマ は前後がカタカナでない時だけ＝後ろが一般的な言葉なら可）。
  決め手の言葉も型番も無いモデル（53件中38件）は B にならず C（写真）だけ、仕入れ上限は登録した相場（`sold_market` がメルカリを見ない。`no_terms`）。
  `junk_reason`（タイトル）: キッズ（キッズ・子供・ジュニア・チルドレン・ベビー〔ベビーピンク等は除く〕・80〜140cm/サイズ120〔着丈等は除く〕）・付属品だけ（保存袋・ハンガー・ショッパー・ノベルティ等が 本体の言葉より前／本体の言葉なし／「のみ」「〜枚」「購入時の」。「保存袋付き」は外さない）・
  財布・バッグ・小物（バッグ/小物のモデル以外）→ A も含めて「除外した商品」（by kids/accessory/goods）。売り切れの相場からも外す（覚えた除外ワード〔タイトル〕も）。
  ログに 検索ワードごとの件数（`stats.query_hits`・最後に0件の検索ワード一覧）・説明文の取れなかった件数。タトラス CIMA の検索ワードに「タトラス チマ」「TATRAS CIMA」、アルマーニ カシミヤコートに覚えた除外ワード（エンポリオ・コレツィオーニ等）。テスト `tests/test_generic_terms.py`。
- **2026-12-09: 表に無いブランドのつづりも決め手の言葉から除く・シートの49件で出た一般的な言葉を追加**: 「GREEDY RACING レザージャケット」の GREEDY・RACING が決め手になっていた（brands.json に無いブランド）。
  `brand_spellings` に ①小さな別名表 `_EXTRA_BRAND_SPELLINGS`（グリーディレーシング・エデュケーションフロムヤングマシーン・ヘレンカミンスキー・ロベルタ・イヴ・サンローラン〔サンローランパリ〕・ヴェルサーチェ〔ヴェルサーチ〕・コーチ・ヴィヴィアン）
  ②モデル自身の検索ワードの頭の英字の並び（`_own_latin_brand`: カタカナのブランド名で始まる検索ワードがあり、英字の並び＋アイテムの言葉で、後ろの言葉が同じか両方とも一般的な言葉だけのとき。「タトラス アゴルド」＋「AGORDO ダウン」の AGORDO は取らない）を足す（決め手の言葉にだけ使う。検索語は変えない）。
  `_GENERIC_WORDS` に 牛革・ベロア・ラフィア等の素材、長傘・日傘・パンプス・ハット・ぬいぐるみ・テディベア・スリーピース・ハンドバッグ・ビニールバッグ・スイングトップ等の種類、パンチングメッシュ・ロゴ・黒タグ・刺繍・装飾・ベルト、カーキ・ダークグレー・ドット・水玉・レオパード・無地、別ライン（ジャンニ・ウーマン・クレストブリッジ）を追加
  （「ゴールド」は入れない＝アゴルドが消える）。短い英数字（MA-1）も一般的な言葉なら除く。（当時: カシミヤ/カシミアはモデル名に「カシミヤ100%」があるモデルだけ決め手。**2026-12-15 に廃止＝どのモデルでも一般的な言葉**）
  登録102件中36件の決め手の言葉が変わり、決め手も型番も無い（C だけ）モデルは 47→78件。テスト `tests/test_brand_own_spelling.py`。
- **2026-12-15: ブランド名の直後に続けて書いた短い決め手の言葉は境目を見ない**: グッチ ブーツ（3a922b716d）の決め手が「シマ」（カタカナ2文字）になり、「グッチシマ ブーツ」「グッチシマダークブラウンラバー」が B にならなかった。
  カタカナ2文字の決め手（`_short_rx` の対象）は、直前がそのモデルのブランド名のつづり（`brand_spellings` を _squash した形・2文字以上。空白をはさまない。中黒・ハイフン・長音は無視）なら
  前のカタカナも後ろのカタカナ（`_short_ok`）も見ずに一致（グッチシマ・GUCCIシマ・タトラスチマ）。`Term.rx_bare`（前の境目なしの正規表現）・`Term.brand_prefixes`、`match_name` の `_after_brand`。
  シマウマ等の誤一致は気にしない（ユーザー確認済み）。単独の短い言葉（GUCCI シマ／チマチマ・ラグジュアリーは不可）・G9 などの英数字・長い言葉は今までどおり。テスト `tests/test_brand_attached_term.py`。
- **2026-12-15: カシミヤ/カシミアはどのモデルでも一般的な言葉（決め手にしない）**: ユーザー「モデル名ではない」。カシミヤ100% のモデルだけ カシミヤ を決め手にしていた例外（`_CASHMERE_100_RE`・`_CASHMERE_WORDS`）を削除し、
  `_GENERIC_WORDS`（素材）に カシミヤ・カシミア・CASHMERE を足した。「カシミヤ100%」も 100%/% が意味のない字なので決め手にならない（アルマーニ テーラードジャケット(カシミヤ100%・茶) f474c2adf5 → 決め手なし＝C だけ）。
  検索ワード・検索は変えていない。登録110件中この1件だけ決め手の言葉が変わった。テスト `tests/test_brand_own_spelling.py`（test_cashmere）。
- **2026-12-16: ヤフオクに混ざる Yahoo!フリマ出品の説明文・写真の取得間隔を空ける（同日 1秒 → 2秒）・フリマの 429 を1回再試行**: ヤフオクだけで109件リサーチしたら「[Yahoo!フリマ] 説明文取得エラー … 429」が489件（フリマ出品 約675件中）。ヤフオクの検索結果に混ざるフリマ出品（source は yahoo_auctions のまま）を
  ヤフオクの間隔0秒で連続取得していたため。`main._wait_turn`: URL が paypayfleamarket.yahoo.co.jp なら source に関係なく yahoo_flea の間隔（2秒・前回のフリマ取得から）、ヤフオク本体は今までどおり0秒（間隔はフリマとヤフオクで別々）。
  説明文（`fetch_descriptions`・`_scan_keywords` の説明文ループ・`free_research._fetch_descriptions`）と写真URL（`_get_image_urls`）の全ループで使う。`yahoo_flea_market.get_description` は 429 なら10秒待って1回だけ再試行（`_get_item_page`）、
  連続3回失敗（`_GIVE_UP_AFTER`）で以降は再試行しない・成功でリセット・スキャン開始時に `reset_retry_state()`。テスト `tests/test_flea_interval.py`。
  **同日 1秒 → 2秒**: 1秒でも直近のリサーチで 429 が 2,473件中286件出たため。フリマの商品ページの間隔は `yahoo_flea_market.ITEM_INTERVAL`（=2）の1か所にまとめ、
  `DESCRIPTION_FETCHERS` / `IMAGE_FETCHERS` の yahoo_flea がこれを使う（本来の yahoo_flea もヤフオクに混ざるフリマも、説明文も写真URLも2秒）。429 時の10秒待ち1回再試行・連続3回で打ち切りはそのまま。
- **2026-12-16: 仕入れ上限を「平均 × 50%」に**（ユーザー要望）: 検索ワードのモデルの仕入れ上限 = メルカリ売り切れ（型番かモデル名が合うもの・カテゴリー違い/キッズ/付属品だけ等は今までどおり外す）の
  **平均**（`free_research.summarize` の `mean`＝中央値と同じく10件以上なら上下10%を除いた分）× 割合。以前は中央値。売り切れ3件未満は今までどおり登録した相場 × 割合。
  `model_match.sold_market` の戻り値に `base`（上限のもと＝平均 or 登録相場）・`mean`・`max`/`min`（取れた売り切れ全部）・`used` を足し、上限・検索の上限・結果の registered.price は `base` を使う。
  根拠の1行は `model_match.buy_cap`（ログ「[仕入れ上限] メルカリ売り切れ N件: 最高・最低・平均・中央値 → 平均 ¥X × 50% → 仕入れ上限 ¥Y（送料込み）」。画面には出さない）。
  既定の割合 50%（`DEFAULT_BUY_RATIO`・app.py・model_reg.js の `MR_BUY_RATIO_DEFAULT`）。画面で保存した割合は localStorage のキーを `rieki-mr-buy-ratio-v3` に上げ、v1/v2 は消す（前に保存した 40% 等は一度だけ 50% に戻る）。
  画面の説明（仕入れ上限の欄・使い方案内）も「平均」に。テスト `tests/test_buy_cap_mean.py`。
- **2026-12-16: 画像の判定モード（無料 / 精度優先）のスイッチ（まずオーナー専用）**: 画像認識を高度化していく第一歩。`settings.image_mode` = "free"（既定・Mac内AI）| "precise"（精度優先・Claude API・有料）。
  画面はモデル登録「② リサーチ開始」の「仕入れ上限」の隣のカード「画像の判定」（無料 Mac内AI ／ 精度優先 有料AI・料金がかかります。精度優先のときは小さく「Claude API を使います。1回のリサーチで数百〜千円台かかることがあります」）。
  選択は research.js の保存（`rieki-research-conditions-v1` の `image_mode`）で次回も覚える。リクエストの `image_mode` → app.py が settings に入れる。
  出すのは `image_judge.precise_available()`（= `photo_reader.status()`: .env に ANTHROPIC_API_KEY があり .rieki_friend_mode が無い Mac）のときだけ（/api/options の `image_precise_available`）。それ以外は無料固定（届いても `image_judge.resolve` が "free"）。
  分岐は `image_judge.resolve(settings)` の1か所（将来の DINOv2・19項目の詳細比較などもここで分ける）。今変わるのは `model_learn.image_check`（「外し方 → 画像」の候補写真と登録写真の見比べ）だけ:
  精度優先なら Claude API（`image_judge.PRECISE_MODEL` = claude-opus-5-5、effort medium、写真は長辺768px）で、プロンプト（`_IMG_SYSTEM`・`_POINTS_ADD`）と出力の形（`_img_schema` に additionalProperties:false を足しただけ）・`image_verdict`・excluded の扱いは Mac内AI と同じ。
  API 呼び出しは `photo_reader._call_api(..., system, schema, effort, track=False)`（写真AI確認の統計・料金上限・「止める」に数えない）・料金は `photo_reader.usage_yen`。
  キャッシュ `model_shape_cache` は精度優先だけ別のキー（["precise", モデル名] を含む。無料版のキーは今までどおり）。API が失敗した件は無料版（Mac内AI）で判定し直してログに出す・APIキー無効/権限なしならこのリサーチの残りは無料版。
  20件上限（`IMAGE_MAX`）などは同じ。ログはリサーチ開始時「[画像の判定] 精度優先（Claude API）・モデル …」、モデルごと・最後に「[画像の判定] 精度優先（Claude API）N件・約¥X」。
  有料の写真AI確認（`photo_check_enabled`）とは別物（オンにしない）。登録写真から種類を推定（`guess_shape`）・「違う」の理由の学習は今までどおり Mac内AI。
  実際の API で2件確認（ダウンジャケット vs ダウンベスト → clearly_different・vest、vs 別ブランドのダウンジャケット → same_kind。2件で約¥3.4・1件2〜5秒）。テスト `tests/test_image_mode.py`。
- **2026-12-16: 検索ワードは「ブランド ジャンル」の2語（カタカナ版・英字版）。型番・モデル名のあるモデルは例外**（ユーザー決定）:
  1モデルにつき「グッチ ブーツ」「GUCCI ブーツ」の2つ（2語の間は半角スペース1つ・ジャンルはどちらも同じカタカナの一般的な言い方＝テーラードジャケット→ジャケット、ロングブーツ→ブーツ、セットアップスーツ/スカートスーツ/スリーピース→スーツ 等）。
  ライン名はブランド名として空白なしの1語（ジョルジオアルマーニ・エンポリオアルマーニ・バーバリーブラックレーベル・バーバリーズ・バーバリーロンドン・マッキントッシュフィロソフィー・ジャンニヴェルサーチ・イヴサンローラン・
  ブラックレーベルクレストブリッジ・ヴィヴィアンウエストウッドレッドレーベル・ポールスミスブラックレーベル・ポールスミスブリティッシュコレクション 等。英字版は GIORGIO ARMANI のように空白入りでよい）。英字のつづりが無いブランド（ワイズ・カンタベリー・上のライン名の一部）はカタカナ版だけ。
  **型番・モデル名（愛称）のあるモデル（タトラス アゴルド/ポリテアマ/CIMA、モンクレール ブルガリ、バラクータ G9 等18件）と ヴィヴィアンの傘2件（Vivienne Westwood 傘）は書き換えない**。
  登録110件中90件の words を画面の編集と同じ PUT /api/models/<id> で書き換えた（他の項目は変えず updated_at だけ更新。控え model_registry.json.bak-20261216-140511-brand-genre）。
  決め手の言葉は検索ワードからも作るので、検索ワードにしかなかった決め手（グッチ ブーツ のシマ・エルメス Tシャツ のボルデュック・ポールスミス コート のミニクーパー・バーバリー ロングコート のシェットランド 等）は消えた。
  **同日追記（ユーザー決定）: 柄・シリーズ名（ボルデュック・シマ・ケリー・ミニクーパー・シグネチャー等）も例外（今の検索ワードのまま）**。エルメス Tシャツ(リボン柄) が「エルメス Tシャツ」だと
  狙いの柄が検索に入らず激減したため。上で書き換えた5件（87441bd9ce エルメス Tシャツ(リボン柄)・3a922b716d グッチ ブーツ・ec8c04c10b エルメス ビニールバッグ(ケリー型…)・
  155d809e82 ポールスミス ショート丈コート(ワゴンカー柄裏地)・a0c217e5ad コーチ トートバッグ(シグネチャー…)）の words を 控え bak-20261216-140511-brand-genre の書き換え前に戻した
  （PUT /api/models/<id>・words だけ。戻す前の控え model_registry.json.bak-20261216-172821-pattern-restore）。決め手の言葉（ボルデュック・シマ・ケリー・不思議の国・ミニクーパー・シグネチャー）も戻った。
  `otakara_import.clean_words` は柄・シリーズ名を一般的でない言葉として見るので、残っていれば今までのルール（3個まで）になる（`tests/test_otakara_import.py` の test_pattern_series_words）。
  AI のプロンプトも「名前のある柄・シリーズ名は愛称と同じく入れてよい・名前の無い柄・素材・細部は入れない」に。
  英字版のライン名（GIORGIO ARMANI の ARMANI・BURBERRY BLACK LABEL の BLACK）が決め手にならないよう `_EXTRA_BRAND_SPELLINGS` に アルマーニ・バーバリーのつづりを足した。
  お宝図鑑の取り込み `otakara_import.clean_words` も同じルール: 色・性別・ムッシュ・デカ等を外したあと、全部の言葉に型番・一般的でない言葉（model_match の `_GENERIC_SQ`/`_is_generic_part`）が無ければ
  `brand_genre_words` で「ブランド ジャンル」の2語（ライン名の表 `LINE_BRANDS`・ジャンルは投稿のアイテム名か言葉の中のアイテム語を `simple_genre` で一般的な言い方に）、あれば今までどおり3個まで。AI のプロンプトも同じルールに。テスト `tests/test_otakara_import.py`。
- **2026-12-16: 「探す」を37件に絞った・見分けるポイント（`look_point`）で無料AIが絞る**（ユーザー決定）:
  試験（ヤフオク「エルメス Tシャツ」150件からリボン柄を探す・目視の正解22件）で Apple Vision の似ている度 3/22、Mac内AI（Ollama qwen3-vl:8b-instruct に柄を直接聞く）19/22・誤認識0、
  Claude 22/22・誤認識0。無料AIの取りこぼし3件はすべて長袖（「長袖はTシャツではない」と判断）。→ **無料AIを採用し、無料AIが活きるモデルに絞る**。
  - 37件だけ「探す」オン・残り73件はオフ（削除はしない。画面と同じ PUT /api/models/<id> {enabled}。控え model_registry.json.bak-20261216-192441-focus37）:
    柄・ロゴ・色が決め手の19件（87441bd9ce ec8c04c10b c7437a09cf 3a922b716d 4fee864229 d5c10aade3 a0c217e5ad 40169775f9 872db52a0c 98a3aebefa
    f1e549a25b 9eba28ec60 9ed33714d4 31b50e3fa6 0caf433cdb aa4677f156 20ef9f3ff1 c3818e2c53 6edf5ec0bb）＋ 型番・モデル名が強い18件（タトラス・モンクレール ブルガリ・バラクータ G9・
    カナダグース・ピレネックス・ボッテガ ラグソール・ロベルタ バゴンギ 等）。
  - 柄・ロゴ・色の19件に `look_point`（写真で見える特徴を1行。例「ボルデュック（リボンの帯が交差する）柄。色違い可」）を入れ、
    検索ワードに「カタカナブランド ジャンル」の2語が無いものに足した（エルメス Tシャツ・コーチ トートバッグ の2件。柄名を書いていない出品も AI で拾うため。英字版は足さない）。
  - 画面: モデルの編集に「見分けるポイント（写真で見える特徴を1行）」の欄（120文字まで・空なら項目ごと消す＝機能は動かない）。一覧の行にも1行出す。
    **model_share（みんなで共有）には送らない**（`_remote_doc` に入れない・受け取りでこの Mac の分を消さない）。export_models / models_sync（新しく取り込むモデルだけ）には入れる。
  - `look_judge.py`: 検索ワードのモデル（`_scan_words`）で look_point があれば、上限内（over_cap でない）かつ A でない候補（B も、似ている度が weak 未満で今まで捨てていた候補も）を
    `image_judge.resolve` の分岐で 無料=Ollama qwen3-vl / 精度優先=Claude（失敗した件は無料版）に、登録写真1枚目＋候補の1枚目の写真を見せて yes/no/unsure＋理由（日本語）の JSON で答えさせる。
    プロンプトは試験の prompt.py を一般化（見分けるポイントを差し込む）し、**袖の長さ・色・撮り方・着用/平置きの違いは見分けるポイントに書かれていない限り問わない**（長袖の取りこぼし対策）。
    - yes → 残す（B は B、それ以外は C。`registered.look` {verdict, reason}。カードに「AI: 水色地に茶色のボルデュック柄」の1行）。似ている度が weak 未満でも C に入れる。
    - no → 除外（excluded.by = "look"・理由「見分けるポイントに合わないため（AI: …）」→「除外した商品」）。B でも除外（→ 2026-12-17 に変更: A・B は見せない・除外しない）。
      **ただし似ている度が weak 未満で今まで捨てていた候補（`look_only`）は、yes 以外（no・unsure・答えなし・ほかの理由で除外）なら今までどおり出さない**（除外した商品が100件以上に増えるのを避けた。`model_match._settle_look_only`）。
    - unsure・AI 失敗 → 今までのルール。判定した候補（と look_only）には「画像で種類・形の確認」（model_learn.image_check）を重ねない。
    - 順番は B → C（似ている度の高い順）→ look_only。1モデル最大 150件（`settings.model_look_max`）。止める設定 `settings.model_look_check`（既定 True）。
    - キャッシュ DB `model_look_cache`（出品URL＋写真URL＋look_point＋AIモデル名＋`PROMPT_VERSION`）。プロンプトを変えたら PROMPT_VERSION を上げる。
    - ログ「[見分けるポイント] AIで確認 N件（新しく M件・平均 x秒）→ 合う a件・合わない b件・わからない c件」（モデルごと・最後に合計）。
    - 呼び出しは model_learn.apply の中（覚えた除外ワード・カテゴリー・文章で外した後、画像の確認の前）。
  - 試験150件を新しいプロンプトの無料AIで再判定: **22件中21件を拾い、誤認識1件**（前の無料AI 19/22・誤認識0）。長袖5件中4件を拾った（残る1件 46 は「交差する柄ではない」と誤答）。誤認識はロープ柄（紺地の綱の総柄）の半袖Tシャツ。150件で約18.6分（1件 平均 7.4秒・途中で遅くなる時間帯あり）。版1（柄の大きさ・角度の注意なし＋見分けるポイント「…斜めに交差する）柄のTシャツ…」）は 17/22・誤認識0 で、長袖を「斜めに交差する柄ではない」と落とした → 版2（PROMPT_VERSION 2）で「柄の大きさ・密度・角度は問わない」を足し、見分けるポイントをユーザー案どおり「ボルデュック（リボンの帯が交差する）柄。色違い可」にした。見分けるポイントに書いた言葉は AI が厳しく見るので、違ってよい点（袖・柄の向き等）を狭める言葉は入れないこと。
  テスト `tests/test_look_point.py`。
- **2026-12-17: 見分けるポイントの AI は C だけを絞る（A・B は除外しない）**（ユーザー決定）:
  A（型番一致）・B（モデル名一致＝タイトルにモデル名の言葉がある）の候補は、見分けるポイントの AI では決して除外しない。
  時間の節約のため A・B は AI に見せもしない（`look_judge.targets_of` で C と look_only だけ。カードの「AI: …」の1行も A・B には出ない）。
  念のため `look_judge.apply` でも tier が A・B なら「合わない」でも除外しない。AI に見せない B は今までどおり「画像で種類・形の確認」（model_learn.image_check）の対象。
  AI に見せる順番は C（似ている度の高い順）→ look_only。それ以外（キャッシュ・PROMPT_VERSION・look_only は yes 以外出さない・model_look_max）は変えていない。
  テスト `tests/test_look_point.py` の test_a_b_never_excluded。
- **2026-12-17: 「探す」オンの37件を一覧の上に・仲間へ配布**（ユーザー決定）:
  モデル登録の一覧は model_registry.json の `entries` の並び順そのまま（`model_match.view` も model_reg.js も並べ替えない。新規は末尾）。
  → データだけ並べ替えた: オン37件を先頭（元の相対順のまま）・オフ73件を後ろ（同じく相対順のまま）。控え model_registry.json.bak-20261217-111349-reorder37。
  export_models を実行して push（109件・新しい ID 0件・検索ワードが変わったもの83件・look_point 19件）。配布にオン/オフは入らず、仲間の並び順も変わらない
  （models_sync は既存の並びに触れず新しい ID を末尾に足すだけ）。仲間の変化は「自分で変えていない配布モデルの検索ワードが新しい言葉に入れ替わる」だけ。
  修正: models_sync が新しく取り込むモデルに look_point を保存していなかった（`_clean` で読むが entry にコピーしていなかった）→ コピーするように（SYNC_VERSION は据え置き）。
  取り込み済みの ID には look_point は入らない（設計どおり）ので、今いる仲間には届かず、新しく setup した仲間にだけ入る。テスト `tests/test_models_sync.py` の test_look_point_new_only。
- **2026-12-08: 一致した言葉の表示を書いたままの形に**: `name_terms` の要素は `Term`（値は照合用の _squash 済みの形＝照合は今までどおり、`.display` は NFKC・長音そのまま・前後のカッコ除去）。`match_name`/`classify` は表示の形（ロングブーツ）を返す（以前は「ロングブツ」が画面に出ていた）。前の版で保存した結果（カードの一致の言葉・ログの「モデル名として見る言葉」）は app の `_fix_matched` / `_fix_logs`（起動時の last_result 読み込み・履歴）で直す。テスト `tests/test_term_display.py`。
- **検索ワード・型番で探す（2026-11-30。型番・除外ワードの欄は 2026-12-08 に削除＝上）**: 登録に任意の `words`（検索ワード）・`numbers`（型番。年式違いもまとめて）・`exclude`（除外ワード）。
  画面は登録フォームと編集に3つの欄（「、」か改行区切り）。どれかがあるモデルは1モデル1組で `_scan_words`: 検索ワード＋型番（末尾 -D を除いた形）で
  各仕入れ先を直接検索 → URL で重複除去 → 除外ワード・偽物等を除く → 文字で判定（タイトル → 型番一致でなければ説明文 `_DESC_MAX`=200件まで）:
  A=型番一致 / B=モデル名一致 / C=文字は合わないが写真の似ている度 ≥ weak。写真は足切りにせず並び順に使う。無いモデルは従来どおり。
  型番の照合 `number_patterns`: 「頭1文字＋英字1〜4＋年2桁＋季節＋番号」の形（タトラス）は年・系統（TK/TKE/TA…）を問わず一致、前に英字・番号の後に数字が続けば不一致
  （LTA-4148 が A4148 に誤一致した対策。TR 付き・2020MTK… は可）。それ以外の形は文字の間の空白・ハイフンだけ許す。
  モデル名 = 登録のモデル名＋検索ワードからブランド名・型番・一般的な言葉（`_GENERIC_WORDS`）を除いた残り（空白・ハイフン・長音を無視して照合）。
  **仕入れ上限** = メルカリ売り切れ（検索ワードで取り、型番かモデル名が合うものだけ）の**平均** × 割合（画面「仕入れ上限 …%」、既定50%、`settings.model_buy_ratio`。2026-12-16 に中央値・60% から変更＝下の 2026-12-16 の項）。
  売り切れ3件未満は「相場データ不足」で登録した相場を使う。上限は本体＋送料（`fill_shipping`）: ヤフオクは検索結果の JSON の送料
  （isFreeShipping / buyNowPriceShippingFee / currentPriceShippingFee）、Yahoo!ショッピングは商品ページ、Yahoo!フリマは全品送料込み、
  メルカリ・ラクマは商品ページの「配送料の負担」（送料込み=0・着払いは金額不明なので仮）、トレファクは商品ページの「送料 ¥650」
  （説明文を読んだついでに控え、DB の `model_ship_cache` に14日保存。無ければ本体が上限の1.2倍以下の出品だけ商品ページを読む）。
  分からない・着払い・ベクトルパーク = ¥1,000（仮）。カードに「送料 ¥850（出品ページより）」/「送料 ¥1,000（仮）」。既定の割合は50%。上限超えの定額は消さずに `over_cap`（結果の下の折りたたみ「上限を超えている」）。
  オークションは今の値段で落とさず「入札上限 = 上限 − 送料」と終了時刻を出す。このモードは利益額の条件と写真の傷・汚れ確認で落とさない。
  **2026-12-03（ブランチ feature/kind-rakuten）**: このモードの判定は **仕入れ上限だけ**。上限内なら計算上の利益がマイナスでも消さない
  （app.py の keep_free が利益率 ≥ 0 で落としていた。`model_match.is_words_deal` は素通し。analyzer.calculate_deal の「相場の20%未満は除く」も `sanity=False` で使わない）。
  オークションも 今の値段＋送料 が上限を超えていれば `over_cap`（=今の値段が入札上限を超えている。`is_over_cap`）。
  A/B/C の件数（ログの最後の行・画面の見出し・絞り込みのチップ・上のタイル「仕入れ上限内」）は、同じ出品・他の仕入れ先の同じ商品をまとめた最終結果の上限内だけで数える（`tier_counts`）。
  写真だけのモデル（検索ワード・型番なし）は従来どおり最低利益額で判定。テストは `tests/test_words_cap_rules.py`。
  **ZOZOUSED・KIND はリサーチ対象外（2026-12-04）**: 以前あった「ZOZOUSEDで見る」「KINDで見る」ボタン（結果カード・モデル一覧の行・dashboard_assets）と
  `model_match.zozoused_url`・`main_word`・free_info の zozo_url/zozo_word は削除した。仕入れ先にも入れていない（入れないこと）。
  結果画面: 「一致の強さ」順（既定）で A/B/C の見出し＋件数、カードは登録写真と出品写真の2枚並び・理由の1行・上限の1行・「✕ 違う」。
  結果画面に **写真の似ている度（数値）と「📊 相場の根拠」は出さない**（2026-12-04。モデル登録・編集の画面は別）。AI の傷判定は出す。
  **写真の一致・似かたの表示も出さない**（2026-12-04。「写真が一致」でも違う商品があり生徒が戸惑うため）: 「📷 写真が一致／似ている（要確認）」の印・「※ 別のモデルが混ざることがある似かたです」は削除。
  C の名前は画面では「C 型番・モデル名の記載なし（自分で確認）」（research.js の TIER_NAMES。サーバーの tier_label は使わない）。順位を下げた理由が写真の似かたなら「前に「違う」にした商品を参考にしました」と出す。写真だけのモデルは「一致の強さ」のチップを出さない。判定・並び順は変えていない。
  カードの一番上の帯は2段（上段=ブランド `.cm-brand`、下段=モデル名・ジャンル `.cm-name`。「…」で切らず折り返す。research.js の cardModelLabel）。
  画面の JS・CSS は app.py の `/` が index.html の `/ui/*.js|css` に `?v=<ファイルの更新時刻>` を付けて返す（index は no-store）。普通の再読み込みで新しい版になる。
  **「違う」**: `model_feedback.json`（git 管理外・人ごと。1件 = model_id/model/url/title/source/date/tier/matched/found_by）。次のリサーチから除く。
  「違う」の2件以上に出る言葉を除外ワード候補として一覧の行に出す（［追加］で足す。自動では足さない）。
  **「正しい / 違う」から覚える・種類と形で外す（2026-12-04、`model_learn.py`、テスト `tests/test_model_learn.py`）**: 本物の機械学習ではなく「覚えたルールとお手本が増える」方式。モデルごと・この Mac だけ。
  - 記録は同じ `model_feedback.json`（version 2: 1件に `kind` right/wrong・`reason`・`photo`/`fp`・`learned`、モデルごとの `rules` {words, points, allow}）。version 1 の記録は kind=wrong として読む。
    写真は `model_learn_photos/`（`L<モデルID>_<8桁>.jpg`、git 管理外。正しい 12枚・違う 20枚まで、古い順に写真だけ消す）。登録写真は置き換えない。`/api/models/photo/L…` でも出る。
  - カードの「✓ 正しい」: 写真をお手本に（次から 登録写真＋正しい写真 のいちばん似ている度で並べる・写真だけで C にも入る）。もう一度押すと取り消し。
    「✕ 違う」: カードの中に理由の欄（空でも送れる）→ その出品は次から出さない。理由は Mac 内 AI（Ollama の qwen3-vl、文字だけ・1〜2秒）で除外ワード・見分けポイントにし、
    **自動で次のリサーチに使う**（AI が無い Mac は 理由とタイトルの両方にある言葉＋理由の文そのまま）。覚えるのは別スレッド。違う写真のほうが似ている候補は消さずに順位を下げる（learn.demoted）。
  - 種類・形（`shape`: item/length/boot/sleeve。"" = おまかせ、"none" = 判定しない）: 編集画面のセレクト。おまかせ = モデル名・検索する言葉・検索ワードから推定
    （「ダウン」だけは 袖ありだけ）→ 分からなければ 登録写真1枚目を AI で推定（リサーチ開始時に1回、`shape_photo` に保存。編集画面の「📷 写真から推定」でも）。
    shape / shape_photo は共有しない（model_share の取り込みでも消さない）。
  - 外し方: 覚えた除外ワード（A も対象）→ 文章（タイトル、種類の語が無ければ説明文の頭300字。自分の種類の語が先なら残す・〜付き/ライナー/2WAY は数えない。A は外さない）
    → 画像（文章で残った 上限内の B・C（写真だけのモデルは全件）を 20件まで、候補写真と登録写真を AI に見比べさせ「明らかに違う」＋種類/袖/丈の具体的な食い違いのときだけ。1件 約6.5秒・DB `model_shape_cache` に保存。
      2026-12-16 から画像の判定モードが精度優先なら Claude API で見る＝下の 2026-12-16 の項）。
    外したものは消さずに `registered.excluded {reason, by: learned/text/image, text}` → 結果の一番下「除外した商品（理由つき）」。件数（tier_counts）には入れない。
    除外した商品の「正しい」→ 当たった言葉を「除外しない言葉」（allow）に（覚えた除外ワードならその言葉を忘れる）。
  - 学んだ内容はモデル一覧の行の「📚 学習した内容」に一覧（除外ワード・見分けポイント・除外しない言葉・お手本/違う例の写真と理由）、× で1件ずつ消せる（`/api/models/<id>/learn/delete`）。
  - 画像の確認を止める設定: `settings.model_shape_image_check`（既定 True）。
  **カテゴリー（2026-12-04、`categories.py`、テスト `tests/test_categories.py`）**: モデルに メルカリのカテゴリー（性別 > 大分類 > 小分類 > 細分類）を設定し、カテゴリー違いの出品を外す。
  - モデルの `category` = `{"id": メルカリのカテゴリーID, "both": true なら性別を問わない}`。編集画面の「カテゴリー」（性別＝未設定/メンズ/レディース/両方 → 大分類 → 小分類）。
    新規登録はモデル名・検索する言葉から はっきり分かるときだけ推定（`categories.guess`、性別は両方）。共有（model_share）では送らず上書きでも消さない。export_models / models_sync（仲間への配布）には入れる。
  - メルカリのカテゴリーの木 = `mercari_categories.json`（jp.mercari.com が読む `api.mercari.jp/master/v2/datasets/item_categories`。API は DPoP のトークンが要るので Playwright で画面を開いて応答を保存した。カテゴリーが増えたら同じ方法で取り直す）。
  - カテゴリーから 種類・袖・丈 を自動で決める（`categories.shape_from`。shape_of の優先は 画面で選んだもの → カテゴリー → 名前 → 写真）。ダウンベスト→ベスト・袖なし、ロングコート→コート・ロング、
    ダウンジャケット→袖ありだけ（メルカリはロングのダウンコートもダウンジャケットに入る。メンズにダウンコートの分類は無い）、ブーツ系→ブーツ（ロングブーツ/ブーティは高さも）。
  - 出品のカテゴリー（`Item.category` = 名前の並び）: メルカリ = 画面が読む検索API `entities:search` の応答の categoryId（ページを開くあいだ応答を横で読む `_capture_categories`。売り切れも `cat`。
    free_research の売り切れキャッシュのキーに `|c2`）/ ヤフオク = 検索結果の categoryPath / Yahoo!フリマ = category.path / ラクマ = 検索結果の写真リンクの title「…メンズのジャケット/アウター(ダウンジャケット)の商品詳細…」/
    楽天 = genres（「メンズファッション > コート・ジャケット」までで粗い → ベストとジャケットは区別できない）。2026-12-04 にログインなしで取得率ほぼ100%を確認。
    **Yahoo!ショッピング（検索結果のカテゴリーは番号だけ。名前は Client ID が要る API）・トレファク・ベクトルパークは取らない**（今までどおり文章→画像）。
  - 名前の並び → 性別・種類（`classify`: vest/boots/shoes/outer/down/coat/jacket/setup/onepiece/skirt/pants/tops/bag/goods/wear/kids/other）で比べる（`conflict`）:
    strong = 種類が違う（ベスト⇔袖のあるアウター、ブーツ⇔ブーツ以外の靴、服⇔靴・バッグ・小物、キッズ 等）→ A（型番一致）以外は除外・相場（`sold_market`）からも外す（型番一致は外さない）。
    weak = 同じアウターの別の小分類（ダウン⇔ブルゾン⇔コート、テーラード⇔ブルゾン）・性別違い・ブーツの高さ違い・セットアップ⇔上着/スカート/ワンピース → C と写真だけのモデルだけ除外（B は残す。出品者の付け間違いがあるため）。
    「ジャケット・アウター」だけ・「ブーツ・革靴 > その他」のような どちらとも言えないカテゴリーは外さない。理由は「カテゴリーが「メンズのダウンベスト・キルティングベスト」のため」（excluded.by = "category"）。
  - カテゴリーがモデルと同じ小分類（`category_same`）で 丈・ブーツの高さを見ないモデルは、画像での種類・形の確認を省く（1件 約6.5秒の短縮）。
  - 検索をカテゴリーで絞る（URL の category_id）ことはしていない（カテゴリー違いも「除外した商品」に残すため。網羅性優先）。
  「🛒 メルカリの売り切れ写真から追加」: 検索ワードの売り切れ（型番かモデル名が合うもの）の1枚目の写真を並べて選び、登録写真に足す。
  共有: words/numbers/exclude は入っているときだけ送る。共有側に無ければこの Mac の分を残す（古い版の人が上書きしても消えない）。
  アゴルドの型番の調べは docs/agolde_model_numbers.md（MTK18A453 は別モデル GIACINTO）。
- 限界（2026-11-26 にサンローランのクラッチ・トートで確認）: 同じ柄・同じ色の **形違い**（ジラフ柄のポーチ等）は 0.80 を超えることがある。
  登録写真を増やす（角度違い・色違い）と拾いやすくなるが、形違いの見分けは目での確認が必要。出品の2枚目以降の写真は見ていない。

## お宝図鑑から取り込む（2026-12-12、ブランチ feature/otakara-import。オーナー専用）
- `otakara_import.py`、API `POST /api/models/otakara`、画面はモデル登録の「📥 お宝図鑑から取り込む」（押したときだけ動く）。テスト `tests/test_otakara_import.py`。
- お宝図鑑（~/program/rieki-shohin-share）の Upstash Redis のハッシュ `rieki:posts` を **読み取り専用トークン**で HGETALL するだけ（`_READ_COMMANDS` 以外・`rieki:` 以外のキーは送らない）。
  設定は `.env.otakara`（git 管理外＝.gitignore の `.env.*`。`KV_REST_API_URL` と `KV_REST_API_READ_ONLY_TOKEN`。書き込みできるトークンは読まない）。
  無い Mac・`.rieki_friend_mode` の Mac ではボタンを出さない。
- 対象は postedAt（JST の日付）が `SINCE`=2026-12-06 以降。取り込んだ投稿 ID は model_registry.json の `otakara_imported`（投稿ID→{model_id, at}）。モデルを消しても入れ直さない。
  重複（duplicateOf）・販売価格なしは飛ばす。
- 投稿1件→モデル1件（探すオフ）: ブランド＝投稿、相場＝販売価格、写真＝売れた商品→仕入れ→その他（Gyazo は oEmbed で直リンクに）。写真が取れなければ写真なしで登録（`add_entry(allow_no_photo=True)`）。
  モデル名・検索ワード＝Mac 内 AI（local_inspector.chat、Ollama qwen3-vl・無料）→ `clean_words`（ブランド名必須・色なし・ムッシュ/デカ/ファーなし〔ローファーは可〕・ライン名は残す・3個まで）。
  性別（メンズ/レディース）はモデル名のカッコに足す。
  **2026-12-12 追加（ユーザー確定）: 検索ワードに性別（メンズ/レディース。MEN'S/LADIES 等も）と「ラインストーン」を入れない。**
  `clean_words` で語ごと外し、くっついた形（ラインストーンロゴ→ロゴ、メンズダウン→ダウン）も外す。外して同じになった言葉は1つにまとめる。
  ブランドのつづりそのもの（メンズビギ 等）は守る。AI のプロンプトにも「性別・細かい装飾（ラインストーン等）は入れない」と書いた。
  性別はモデル名のカッコには入れてよい。検索ワードを自動で作るのはリポジトリ内でこの `clean_words` だけ（既存の他モデルの検索ワードは書き換えない）。
  同日、取り込み済みのモンクレール2件（ニット帽 1af6d3055d・ダウンジャケット 22c9654c87）の検索ワードから上の語を外した（画面の編集と同じ PUT /api/models/<id>）。テスト `tests/test_otakara_import.py`。AI が使えなければ「ブランド＋ジャンル」。書き込む前に model_registry.json.bak-<日時>-otakara。

## プロジェクト概要
ヤフオク・メルカリ・セカストから転売案件を自動スキャンし、Webダッシュボードで確認するPythonツール。
（旧: メールで生徒に配信する仕組みだったが、ダッシュボード確認に一本化。メール配信機能は撤去済み）

## 実行方法
```bash
cd /Users/apple/program/rieki-hakken-2
source venv/bin/activate
python main.py --dry-run   # DB保存・ダッシュボード更新なしでスキャン確認
python main.py             # 本番実行（スキャン→DB保存→ダッシュボード再生成。git push はしない）
python generate_dashboard.py --open  # ダッシュボードHTMLだけ再生成してブラウザで開く
```

## 現在の状態
- スキャン: ローカル画面（app.py、127.0.0.1:8766）で使う
- `docs/index.html` の公開ダッシュボード（GitHub Pages）への自動反映は、利益発見ツール2 では行わない

## 未解決の課題
- **腕時計が0件問題**: オメガ・タグホイヤー・カルティエ時計が前回も今回も0件
  - 原因候補①: 価格帯バケット化（PRICE_BUCKET=10,000）で相場が取れていない
  - 原因候補②: `required_words`（時計・腕時計など）が厳しすぎてフィルタで落ちている
  - 原因候補③: `require_model_number=true` で型番照合できず全件スキップ
  - 調査方法: `python main.py --dry-run` を実行してログを確認する

## ファイル構成
- `main.py` - メインスキャン処理（スキャン→DB保存→ダッシュボード再生成。自動publishなし）
- `config.json` - キーワード・価格・カテゴリ設定
- `analyzer.py` - 相場取得・案件計算
- `model_extractor.py` - 型番抽出
- `database.py` - SQLite読み書き（スキーマ・マイグレーション含む）
- `generate_dashboard.py` - ダッシュボードHTML生成
- `docs/index.html` - 生成済みダッシュボード（元ツールからのコピー。利益発見ツール2 では公開しない）
- `arbitrage.db` - SQLiteキャッシュ・履歴DB（gitignore済み）
- `ocr_reader.py` - 写真のタグから型番を無料で読む（Mac 内蔵の OCR = Apple Vision。説明文にも型番が無い出品が対象。結果は photo_ocr_cache）
- `photo_reader.py` - 写真AI確認（有料・Claude API。既定オフ）。OCR でも型番が無い出品のタグ読み取りと、案件の傷・汚れ判定。結果は photo_read_cache / photo_inspect_cache
- `look_judge.py` - 見分けるポイント（look_point）を AI に確かめさせる（2026-12-16。yes/no/unsure・キャッシュ model_look_cache）
- `image_judge.py` - 画像の判定モード（無料=Mac内AI / 精度優先=Claude API。2026-12-16）。分岐の `resolve` と Claude での見比べ `ask_compare`（API 呼び出しは photo_reader を流用）
- `set_api_key.command` - Claude の API キーを `.env` に登録する（ダブルクリック。キー自体は含まない）
- `.env` - `ANTHROPIC_API_KEY`（写真から型番を読む機能を使うときだけ。gitignore済み。キーを絶対にコミットしないこと）

## 写真から型番を読む機能（2026-10 追加）
- `.env` に `ANTHROPIC_API_KEY` があり、かつ `.rieki_friend_mode` が無いときだけ動く（それ以外は静かに無効。anthropic も import しない）。
- 読んだ文字列は必ず `model_extractor.extract()` に通し、型番形式に当てはまるものだけ採用する。
- 設定は config.json の settings（`photo_read_model` 既定 claude-sonnet-5-5、`photo_read_max_yen_per_scan` 既定 1000円 など）。
- ローカルの `.git/hooks/pre-commit`（git 管理外）で API キーの文字列（sk-ant… で始まるもの）を含むファイルと `.env` のコミットを止めている。
- 2026-11 追加: 同じ API 呼び出しで写真の傷・汚れも判定する（5段階: 新品同様/目立った傷なし/やや傷あり/傷あり/状態悪い。
  `photo_reader.inspect_deals` → 結果は photo_inspect_cache（URL＋写真URL一覧＋判定基準の版 `_INSPECT_VERSION` で照合））。
  タイトルの状態と悪いほうを取り（`condition_checker.combine`）、利益を計算し直す（`analyzer.apply_photo_condition`、`main._check_photo_conditions`）。
  ローカル画面のステップ4「写真AI確認（有料・Claude API）」のチェックで1回ごとにオン/オフ（`settings.photo_check_enabled`、2026-11-06 から既定オフ）。料金上限は品番・状態で共有。

## 写真のタグ読み取り（無料・Mac内OCR、2026-11-06 追加）
- 型番照合でタイトル・説明文に型番が無い出品は、まず `ocr_reader.read_listings` で写真を OCR（Apple Vision の
  VNRecognizeTextRequest、accurate、ja-JP+en-US、言語補正なし）し、読めた文字を説明文と同じく `model_extractor` で照合する。
  型番は1行ずつ照合し、見つからなければ OCR の読み間違い（数字に隣接する O→0・I/l→1、タトラスの先頭 I→L）を直した行でも探す。
  モデル名は写真にブランド名も写っているときだけ採用。
- 使えるのは macOS で `pyobjc-framework-Vision`（requirements.txt。darwin のみ）が入っているときだけ。料金なし・ログインなし。
- キャッシュ photo_ocr_cache: キー＝出品URL＋写真URL一覧＋`_OCR_VERSION`。OCR の全文を保存し、照合はキャッシュからも毎回やり直す
  （model_extractor の形式を増やしたら OCR し直さずに反映）。
- ローカル画面のステップ4「写真のタグ読み取り（無料・Mac内OCR）」（`settings.photo_ocr_enabled`、既定オン）。
- **有料の写真AI確認（photo_reader）は既定オフ**（`settings.photo_check_enabled` 既定 False。画面の「写真AI確認（有料・Claude API）」は
  毎回オフから始まり、前回の選択も復元しない）。オンにしたときだけ OCR でも型番が無い出品を Claude で読み、案件の傷・汚れも判定する。
  既定の設定では Anthropic API は一切呼ばれない。
- 傷・汚れのローカル判定は `local_inspector.py`（下の「写真で傷・汚れ確認（無料・Mac内AI）」）。`ocr_reader.inspect_deals_local` からも呼べる。

## 写真で傷・汚れ確認（無料・Mac内AI、2026-11-06 追加）
- `local_inspector.py`: 案件の写真を Mac 内の Ollama（http://127.0.0.1:11434、既定モデル `qwen3-vl:8b-instruct`）に1枚ずつ見せ、
  傷・汚れの種類ごとに yes/maybe/no で答えさせて（英語の指示・JSON スキーマ指定）、重さ×yes の数から5段階のランクにする（`_aggregate`）。
  結果は有料版と同じ形（＋`source: "local"`, `model`）で、`condition_checker.combine`・`analyzer.apply_photo_condition` をそのまま使う。
- 有料の写真AI確認もオンのときは有料の判定を優先し、判定できなかった案件だけ無料で見る（`main._check_photo_conditions`）。
- キャッシュ photo_local_inspect_cache（キー＝`_LOCAL_VERSION`＋モデル名＋写真URL一覧）。有料版のキャッシュとは別。
- ローカル画面のステップ4「写真で傷・汚れ確認（無料・Mac内AI）」（`settings.photo_local_check_enabled`、既定オフ）。
  Ollama が入っていない Mac（知り合いの Mac 等）では項目ごと出さない。入っていて止まっていれば `ollama serve` を起動してみる
  （ログは logs/ollama_serve.log）。インストールはしない。
- 本人の Mac: Ollama は Homebrew（`brew install ollama`、/opt/homebrew/bin/ollama）。ログイン項目・brew services には登録していない。
- タグの文字の読み取り（`local_inspector.read_listings`、`settings.photo_local_read_enabled`、既定オフ）: OCR でも型番が無い出品の
  タグ写真を AI に書き写させ、`ocr_reader.extract_model` で照合する。

## 仕入れ先 Yahoo!ショッピング（2026-11-06 追加）
- `scrapers/yahoo_shopping.py`（仕入れ先キー `yahoo_shopping`）。ログインなし・Cookie なしの GET で、検索結果 `/search/<検索語>/0/<ページ>/` と
  商品ページ `store.shopping.yahoo.co.jp/<店>/<商品>.html` の `__NEXT_DATA__` を読む。公式 API（Client ID が必要）は使っていない。
- robots.txt で禁止されている検索パラメータ（pf/pt=価格、n=件数、view、ship 等）と `/searchbff/*/search/postageInfo` は使わない。
  使うのは `used`（1=中古 / 2=新品）・`X=2`（安い順）とページ番号だけ。価格の範囲は安い順に読んで上限を超えたら打ち切る（最大10ページ）。
- 既定は中古のみ（`settings.yahoo_shopping_condition`、既定 "used"。画面の「Yahoo!ショッピングは新品も含める」で "all"）。
- 仕入れ値は **表示価格＋送料**（PayPay ポイント・クーポンは数えない）。送料無料でない出品は、タイトルの照合のあと
  `main.fill_shopping_postage` → `yahoo_shopping.fill_postage` で商品ページの `postage.fee`（東京都あて）を足す。取れなければ
  `settings.yahoo_shopping_default_postage`（既定 1,000円）を仮に足す。在庫なし・販売終了はここで除く。`Item.shipping` / `base_price`。
- 中古ランク（検索結果 labels.hasUsed20/40/60/80 ＝ 目立った傷や汚れなし/やや傷や汚れあり/傷や汚れあり/全体的に状態が悪い）が
  タイトルの状態より悪ければ、その言葉をタイトルの末尾に【】で足して condition_checker に効かせる。
- 写真は `https://item-shopping.c.yimg.jp/i/l/<画像ID>`（長辺600px）。説明文・写真は商品ページを1回読んだら控えて再取得しない。

## 仕入れ先 楽天市場（2026-12-03 追加、ブランチ feature/kind-rakuten）
- `scrapers/rakuten.py`（仕入れ先キー `rakuten`）。ログインなし・Cookie なし・API キーなしの GET で、公開の検索結果
  `https://search.rakuten.co.jp/search/mall/<検索語>/?p=<ページ>` の `window.__INITIAL_STATE__`（state.data.ichibaSearch.items、1ページ45件）を読む。
- robots.txt で並び順（s）・価格（min/max）・件数（nitem）・filter 等は禁止 → ページ番号（p）だけ使う。並びは楽天のおすすめ順なので価格はこちらで絞る。
  ページ数は 取得件数÷45＋1（最大8ページ）、ページの間は2秒。429・エラーはその検索だけやめる（model_match は 429 なら30秒待ってこの回の楽天をやめる）。
- 新品・中古どちらも取る。楽天の画面には「中古」の絞り込み（URL の used=1）があるが使っていない。売り切れ（isSoldOut）は除く。
- 送料: 検索結果の shipping.price（0=送料無料、正の数=その送料）を Item.price に含め shipping/base_price に分ける（Yahoo!ショッピングと同じ形）。
  無い・送料無料ライン（39ショップ）で 3,980円未満 → 分からない扱いで ¥1,000（仮）。カードは「送料無料（検索結果より）」。説明文は読まない（タイトルだけで判定）。
- **KIND（shop.kind.co.jp）は 2026-12-03 に試したが入れていない**: 検索結果は Boost Commerce（services.mybcapps.com）の外部 API から画面で描かれ、
  サイトの HTML には商品が無い。Shopify の /search/suggest.json は「Unsupported buyer locale」（日本語非対応）、/products.json・/collections/*.atom は 429。
  外部 API を直接呼ぶのは見送った。2026-12-04 にユーザーの判断で KIND・ZOZOUSED はリサーチ対象から外した（ボタンも削除）。

## フリーリサーチモード（2026-11-06 追加）
- `free_research.py`。ローカル画面のヘッダー「フリーリサーチ」。登録済みのモデル・型番に縛られず、ブランド（自由入力）×
  ジャンル（`GENRES`: セットアップ・スーツ/ジャケット/コート/ダウン/その他アウター/トップス/ボトムス/ワンピース/バッグ/靴/ネクタイ/小物＋自由入力。2026-11-16 に「その他アウター」(key outer)と「ネクタイ」(key tie。小物から独立)を追加）×
  仕入れ値の範囲（送料込み）× メンズ/レディース/指定なし で全仕入れ先を検索する。`/api/research` に `mode: "free"`。
- **ジャンルはメルカリのカテゴリに合わせる（2026-11-16）**: メルカリの小分類1つ = ツールのジャンル1つ（重ならない）。
  各ジャンルの `mercari`（{"men","women"} のカテゴリID。jp.mercari.com が読む `api.mercari.jp/master/v2/datasets/item_categories`
  で確認）と `hint`（画面のチップの title に「メルカリの「…」」で出す。フリーリサーチ・マイブランド登録）。
  アウター（メルカリの「ジャケット・アウター」）は小分類の名前で振り分け: 名前に「コート」→コート（ポンチョ・ケープコートも）/
  ダウン・キルティング→ダウン・中綿 / 名前に「ジャケット」＋MA-1（テーラード・ノーカラー・レザー/ライダース・Gジャン・ミリタリー・
  MA-1/フライト・ナイロン・フリース/ボア・ビジネスジャケット）→ジャケット / 残り（ジャンパー・ブルゾン・マウンテンパーカー・スタジャン・
  スカジャン・カバーオール・その他）→その他アウター。タイトルでは `outer_class()` が上から順に1つだけ決める（ダウン→コート→
  ジャケットの小分類名〔MA-1・ライダース・Gジャン等〕→ブルゾン系→ただの「ジャケット」）。トップス・ボトムス・ワンピースはアウターの語があれば除く。
  ネクタイ = メンズ>小物>ネクタイ＋フォーマル小物のボウタイ・礼服用ネクタイ。ネクタイピン・カフス・レインコートは小物（メルカリどおり）。
  スーツベスト・フォーマルシャツ→トップス、スラックス→ボトムス、サロペット/オーバーオール→ボトムス、ジャンパースカート→ワンピース。
  レディースの「Gジャン・デニムジャケット・カバーオール」は1つの小分類なのでカテゴリではジャケット（タイトルの「カバーオール」はその他アウター）。
- 相場: メルカリ売り切れ（ログインなし）。組み込みの12ジャンルは **「ブランド名だけ」をメルカリのカテゴリID で絞って検索**
  （URL の `category_id=1,2,3`。メンズ/レディースを選べばその性別のIDだけ・性別の語は付けない。キャッシュのキーにIDを含む）。
  カテゴリで絞った売り切れはタイトルのジャンルの語を見ない（`title_fits(by_category=True)`。はっきりコート/ダウンが別のアウターの
  カテゴリにある物と、セットアップ・バッグ等の conflict だけ除く）。画面の「メルカリで見る」にも同じ category_id を付ける。
  `settings.free_mercari_category_filter`=false で従来の方式。自由入力・型番のジャンル（mercari なし）は従来どおり
  「ブランド + ジャンルの検索語（+ メンズ/レディース）」で取り、タイトルにブランド・
  ジャンルの語があり、別アイテム・キッズ・付属品・まとめ売り・「〜風」・逆の性別でないものだけ。上下10%を除いた中央値・四分位。
  信頼度: 高=20件以上かつ (Q3−Q1)/中央値 ≤0.6、中=8件以上かつ ≤1.0、低=それ以外（3件未満は相場なし）。売り切れは
  `free_market_cache` テーブル（DB）に price_cache_hours 保存し、絞り込みは毎回やり直す。
- **服⇔小物の取り違え除外（2026-11-26）**: 出品タイトルの「ビジネス スーツ」等の検索対策の語で、ベルト・ネクタイがセットアップ・スーツの案件に混ざった対策。`accessory_item`（服8ジャンル: ベルト/ネクタイ・クラヴァット/タイピン・カフス/財布/バッグ/靴/アクセサリー/マフラー・帽子、セットアップはYシャツ等も）: 小物の語が服の語より前・服の語が無い・セットアップで上下の語なし → 除く。「〜付き/付属/セット/欠品/柄/プリント」「ウエストベルト・共布」「＋ネクタイ」は付属扱いで残す。逆向き `garment_item`（バッグ/靴/ネクタイ/小物）: 服の語が小物の語より前なら除く（後ろだけなら検索対策とみなして残す。ネクタイ・小物の conflict にあった服の語はこちらへ移した）。title_fits の中で効くので model_genre・売り切れ（カテゴリ絞り込み）でも同じ。
- 性別: `detect_gender`（タイトル→説明文→タトラス品番 MTA/LTA→スカート等のアイテム→紳士服サイズ A5 等）。不明は除かずに表示。
- 注目ポイント: `FEATURES`（利益商品共有 seed.json の特徴タグのうち文字で読めるもの）。売り切れの中でその特徴あり/なしの中央値を比べる。
- 型番: config.json に同じ ブランド×ジャンル のキーワードがある組（タトラス×ダウン 等）だけ、タイトル・説明文・写真のOCRで型番が
  取れたら型番の相場（analyzer.get_market_price、3件以上）に切り替える（信頼度 高）。
- ブランドの英字表記（`EXTRA_ALIASES`）は model_extractor.BRAND_ALIASES に無いものだけ実行中に足す。仕入れ先は `EN_QUERY` の英字名でも検索する。
- 入力候補: 登録済みのブランド＋ ~/program/rieki-shohin-share/data/seed.json の件数・平均利益（投稿者名は使わない）。

## マイブランド登録（旧名: 仕入れリスト。2026-11-14 追加、同日シンプル化）
- 自分で育てるブランド・ジャンルのリスト。ローカル画面のヘッダー「マイブランド登録」（2026-11-14 に「仕入れリスト」から改名。内部名・ファイル名は my_list のまま）。保存は **`my_list.json`**（.gitignore 済み・共有しない）。
  処理は `my_list.py`、画面は `local_ui/my_list.js`（research.js の後に読み込み）、API は app.py の `/api/mylist*`
  （GET 一覧 / POST entry 追加 / PUT・DELETE entry/<id> / POST toggle {ids|group, enabled}（group="" で全件） / POST genre {label[, remove]} / POST defaults {group, genres}）。
- （2026-11-14〜15 の旧仕様。11-16 に下の7項目へ拡張）**画面で登録・編集するのは3つだけ**（ユーザー要望「シンプルが良い」）: ブランド（入力候補 datalist〔OPTIONS.free.brands、登録済みは除く〕）・
  ジャンル（チップで複数。小さな「＋ ジャンルを作る」でその場で追加 → `custom_genres`）・上限価格（`price_max`、送料込み、空欄＝リサーチ画面の範囲）。
  グループ・英語のつづり・別名・下限価格・最低利益・メモ・グループの既定ジャンルの編集欄は画面から撤去（JSON・API には残る）。
- **2026-11-16 ユーザー要望で7項目に**: ブランド・ジャンル・型番（`model_numbers`、「、」かスペース区切り・大文字に）・モデル名（`models`、「、」区切り）・
  下限金額（`price_min`）・上限金額（`price_max`）・検索数（`per_source`: null=リサーチ画面の取得件数 / 50 少なめ / 100 普通 / 150 多め / 200 もっと / 250 たっぷり / 300 最大。50刻み。以前の20・80などは近い値に丸める）。
  キーが無い昔の分も読める。型番・モデル名があるブランドは `list_pairs` の `terms` になり、`free_research.model_genre` で
  「ブランド + 型番/モデル名」を1つずつ検索し、タイトルにその語（登録済みモデル名なら英字名・表記ゆれも。空白・ハイフン・長音は無視）がある出品だけ残す
  （ジャンルを1つだけ選んでいればそのジャンルの別アイテム除外・性別判定・型番の相場の切り替えも使う）。同じ出品は URL で1件に。
  下限・上限金額はブランドの指定がリサーチ画面の範囲より優先（空欄の側は画面の値）。検索数はその組だけ `search_items_per_source` を上書き。
  フリーリサーチ（マイブランド含む）は FOCUS_MODELS（ルイヴィトンの主力10モデル）の制限を通らないので、登録した型番・モデル名はそのまま調べられる。
- 英語のつづりは自動: 追加・改名のとき `auto_name_en`（`canonical_brand` で寄せた名前の free_research.EN_QUERY、無ければ
  BRAND_ALIASES/EXTRA_ALIASES の英字表記）を `name_en` に入れる。改名したら aliases は空に戻す。昔保存した name_en・aliases はそのまま使う。
- 1件の JSON = name・name_en・aliases・group（新規は「自分で追加」）・genres・enabled・memo・price_min/price_max/min_profit・origin 等。
  重複は `normalize_name`（中黒・空白・ヴ/ビ等を無視。name_en とも照合）で防ぐ。
- ジャンル未設定のブランドは、グループの既定のジャンル（`group_defaults`。既定値 `DEFAULT_GROUP_GENRES`: ハイブランド=バッグ・小物、
  その他小物=小物・バッグ、紳士=セットアップ・ジャケット・コート・ネクタイ、レディース=ワンピース・トップス・ボトムス・コート、他（自分で追加 含む）=アパレル）で調べる。
  一覧の行には「ジャンル：おまかせ（…）」と表示。
- 「マイブランドでリサーチ」: `/api/research` に `mode: "list"`（`list_ids`。`list_group` は互換のため残すが画面からは送らない）。
  調べるブランドは「オンのブランドすべて」か「これだけ調べる」の1ブランド（グループ指定は撤去。昔の localStorage `rieki-mylist-target-v1` は起動時に消す）。
  `my_list.to_free_request` が `list_pairs`（ブランド×ジャンル＋ブランドの上限価格）を作り、フリーリサーチ（`free_research.scan`）で1組ずつ順番に調べる
  （should_stop で中止可、1組の失敗では止めない）。上限価格はリサーチ画面の上限より優先、下限・最低利益はリサーチ画面の値（昔の price_min/min_profit は使わない）。
  ブランド名は `canonical_brand` でツールが知っている名前に寄せる（ルイ・ヴィトン→ルイヴィトン）。
  name_en・aliases は `register_aliases` が実行中だけ BRAND_ALIASES / EXTRA_ALIASES / EN_QUERY に足す（次の実行の前に元に戻す。英字2文字以下は照合に使わない）。
- 学校のブランド一覧の取り込み: `./venv/bin/python import_brands.py <course_brands.json>`（`my_list.import_course`）。取り込んだ分はオフ
  （ルイヴィトンだけオン）、同じブランドは追加しない（英字表記・ジャンルが空なら補うだけ）。group・memo も保存（画面には出ない）。何度実行しても大丈夫。
- 画面の作り（my_list.js）: 上から 説明カード（🌱 1行。たたんだ状態は localStorage `rieki-mylist-intro-collapsed-v1`）→
  追加の欄（ブランド＋上限価格＋「＋ 追加」、その下にジャンル。Enter でも追加。追加した行は少し光り、成功メッセージ。alert/confirm は使わない）→
  件数 → 検索・すべて/オンだけ/オフだけ → 「すべてオン」「すべてオフ」（全件）→ 1本の一覧（グループ分けなし。行ごとに「リサーチする / しない」スイッチ・
  ブランド・上限 ¥X か「上限なし」・ジャンル・✏️ 編集〔その行の中で3項目を編集。Enter で保存・Esc でやめる〕・🗑 削除〔その場で確認〕・これだけ調べる）。
- 見本: my_list.json が空なら最初に1回だけ `SAMPLE_ENTRIES`（ルイヴィトン=バッグ、ポールスミス PAUL SMITH=ジャケット。オン）を入れ、
  `"seeded": true` を保存（消しても入れ直さない）。見本は `"sample": true`（画面に「見本」バッジ＋「消しても大丈夫です」）、編集すると外れる。
- 条件を選ぶ・フリーリサーチの画面の上に「マイブランド：登録 N件（オン M件） ✏️ 登録・編集する」（`[data-ml-link]`、押すとマイブランド登録へ）。
- モデル・型番のリサーチ（条件を選ぶ）とフリーリサーチはそのまま使える。

## 2026-12-17: 「探す」オフの73件を削除（本人の Mac だけ。ユーザー決定）
- 110件 → 37件（残りは「探す」オンの37件そのまま・並びも同じ）。画面の削除と同じ DELETE /api/models/<id> を73回（`model_match.delete_entry` ＋ `model_share.remove`）。
  消えたもの: registry の entry と model_photos/ のそのモデルの写真（143枚。219→76枚）。model_share は未接続（model_share.json なし）なので共有への送信なし。
- 普段の削除が触らないものはそのまま残した: model_feedback.json の「正しい/違う」の記録・覚えた除外ワード（rules）、model_learn_photos/ の例の写真（消したモデルの分 33枚）、
  registry の `otakara_imported`（残るのでお宝図鑑から同じ投稿を取り込み直さない）。
- 控え: model_registry.json.bak-20261217-143606-delete73・model_feedback.json.bak-20261217-143606-delete73・model_photos.bak-20261217-143606-delete73.tgz（model_photos＋model_learn_photos）。
- 取り込み直しの心配なし: models_sync.run_auto は .rieki_friend_mode がある Mac だけ動く（本人の Mac には無い）。
- export_models / shared_models の commit / push はまだしていない（配布は 109件のまま）。後で export_models をすると配布は37件になり、
  消した73件の写真も shared_models/photos から消える。仲間の Mac の73件は消えない（models_sync は新しい ID を足すだけで削除しない）。新しく setup する仲間には37件だけ届く。

## 2026-12-17: 取り込み済みの仲間のモデルにも見分けるポイント（look_point）を届ける（ユーザー決定）
- models_sync: 検索ワードと同じ考え方。配った値を registry の `shared_look`（ID → 文字）に控え、仲間の今の look_point が控えと同じ
  （控えが無い＝今までの仲間は「空」）なら「変えていない」→ 配布の値を入れる。仲間が書いた・変えた値は上書きしない（控えも更新しない）。
  配布側が空なら何もしない（消さない）。削除したモデル（一覧に無い ID）は復活させない。updated_at・ほかの項目は変えない。新しく取り込むモデルも控えを記録。
- SYNC_VERSION 4 → 5（shared_models が同じままでも、仲間の次の起動で1回確認し直す＝今の配布の look_point 19件が届く）。
  起動時の表示「登録モデル N 件に見分けるポイントを入れました（自分で書いたモデルはそのままです）。」
- テスト `tests/test_models_sync.py`: test_look_point_new_and_existing（旧 test_look_point_new_only を置き換え）・
  test_look_point_edited_kept_deleted_not_revived・test_look_point_later_update。
- export_models はしていない（配布は 109件のまま。37件に減らすかは未定）。

## 2026-12-17: 配布を36件にして、仲間の Mac も本人と同じにする（ユーザー決定）
- export_models を実行: shared_models = 本人の登録37件のうち写真のある36件（TARO・ハイブリッド 42fa4a7d6f は写真が無く前から配っていない）。写真 76枚（外したモデルの写真は配布から消えた）。
- export_models: 前に配ったが今は配っていない ID を `removed` に入れる（git の履歴の models.json 全部から作る＝後の export でも消えない。
  ID ごとに配ったことのある形: past〔brand・name・query・price・写真のファイル名〕・words〔words_old と同じ〕・look_point・category）。今回 76件
  （12-17 に消した73件＋前に消したアルマーニ チェスターコート・ブルックスブラザーズ 金ボタン・グッチ カシミヤジャケットの3件）。配るモデルが0件なら書き出さない。
- models_sync（SYNC_VERSION 6）: `removed` の ID で、`shared_imported` にあり origin が shared_models のモデルを、仲間が変えていなければ消す
  （`_edited`: brand/name/query/price/写真のファイル名がどれかの配った形・検索ワードが空か配った形か shared_words の控え・look_point が空か配った値か控え・
  category が空か配った ID・shape なし。オン/オフは見ない）。変えたものは残して件数だけ（kept_edited）。仲間が足したモデルには触らない。
  1 ID につき1回（`shared_removed`）。消す前に model_registry.json.bak-<日時>-sync-remove と model_photos.bak-<日時>-sync-remove/（消す写真）。作れなければ消さない。
  消し方は delete_entry と同じ（一覧から外す＋写真を消す）だが model_share には送らない。取り込めるモデルが0件の配布・読めない配布では何も消さない。
- 並び順: 配布にあるモデルを配布の順に上、それ以外（仲間が足した・残した）は後ろに元の順。オン/オフは変えない。
- 起動時の表示「配布から外れた登録モデルを N 件消しました（自分で変えたので残したもの M 件・自分で足したモデル K 件はそのままです。…）」。
- 仲間に効くのは次の起動（start.command の git pull → app.py 起動時の models_sync.run_auto）。本人の Mac は .rieki_friend_mode が無いので動かない。
- 109件を取り込んだ仲間を模擬: 73件中 72件を消し・1件（相場を変えた）を残し・自分で足した1件はそのまま・配布の36件が上。
- テスト `tests/test_models_sync_remove.py`（変えていない→消える・変えた→残す・自分のモデル・控え・0件の配布・壊れた配布・1回だけ・並び順）。
- これで上の「仲間の Mac の73件は消えない」は変わった（変えていなければ消える）。
