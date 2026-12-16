// モデル登録（写真と相場を登録して、写真が同じ出品だけ探す）。保存はサーバー側の model_registry.json / model_photos/（/api/models*）
// research.js の後に読み込む（OPTIONS・state・cond・$・esc・num・yen・collectConditions・postResearch などを使う）

let MR = null;                 // /api/models の内容
const mr = {
  files: [],                   // これから登録する写真（File）
  picks: [],                   // メルカリのURLから取り込んだ写真 [{url, on}]（on のものを登録する）
  target: '',                  // '' = 「探す」のモデルすべて / 'id:xxxx' = そのモデルだけ
  editId: null, confirmDel: null, busy: false, msgTimer: null,
};

function isModelView() { return !!$('modelView') && !$('modelView').hidden; }
async function showModels() {
  showView('model');
  if (!MR) await mrLoad();
  mrRender();
}
async function mrLoad() {
  try {
    MR = await (await fetch('/api/models')).json();
  } catch (e) { MR = null; }
}
// 仕入れ上限の割合（%）。この Mac のブラウザに覚えておく（読めなければ 50%）。
// 2026-11-30 に既定を 50% → 60%、2026-12-16 に売れ値の中央値 → 平均にして既定を 50% に戻した。
// 前の版のキー（v1・v2）の値は使わず、v3 で覚え直す（前に保存した割合は一度だけ 50% に戻る）
const MR_BUY_RATIO_DEFAULT = 50;
function mrBuyRatio() {
  let v = MR_BUY_RATIO_DEFAULT;
  try {
    localStorage.removeItem('rieki-mr-buy-ratio-v1');
    localStorage.removeItem('rieki-mr-buy-ratio-v2');
    v = Number(localStorage.getItem('rieki-mr-buy-ratio-v3')) || MR_BUY_RATIO_DEFAULT;
  } catch (e) { /* 保存できない環境 */ }
  return Math.min(100, Math.max(10, v));
}
function mrSetBuyRatio(v) {
  try { localStorage.setItem('rieki-mr-buy-ratio-v3', String(v)); } catch (e) { /* 保存できない環境 */ }
}
function mrUsesWords(e) { return !!(e.words || []).length; }
function mrEntries() { return (MR && MR.entries) || []; }
function mrPhotoUrl(file) { return `/api/models/photo/${encodeURIComponent(file)}`; }

function mrMsg(text, ok) {
  const el = $('mrMsg');
  el.textContent = text;
  el.classList.toggle('warn', !ok);
  clearTimeout(mr.msgTimer);
  if (ok) mr.msgTimer = setTimeout(() => { el.textContent = ''; }, 5000);
}
async function mrApi(method, url, body, isForm) {
  try {
    const opt = { method };
    if (isForm) opt.body = body;
    else if (body) { opt.headers = { 'Content-Type': 'application/json' }; opt.body = JSON.stringify(body); }
    const data = await (await fetch(url, opt)).json();
    if (data.models) MR = data.models;
    return data;
  } catch (e) {
    return { ok: false, error: 'サーバーに接続できません（start.command で起動しているか確認してください）' };
  }
}

// ── 登録フォーム ─────────────────────────────────
function mrAddFiles(list) {
  const max = (MR && MR.max_photos) || 8;
  for (const f of list) {
    if (!f || !String(f.type).startsWith('image/')) continue;
    if (mr.files.length >= max) { mrMsg(`写真は1モデル${max}枚までです`, false); break; }
    mr.files.push(f);
  }
  mrRenderPreviews();
}
function mrRenderPreviews() {
  const box = $('mrPreviews');
  box.querySelectorAll('img').forEach(i => URL.revokeObjectURL(i.src));
  box.innerHTML = mr.files.map((f, i) =>
    `<div class="mr-thumb"><img src="${esc(URL.createObjectURL(f))}" alt=""><button type="button" class="mr-thumb-x" data-mr-unpick="${i}" title="この写真をやめる" aria-label="この写真をやめる">×</button></div>`).join('');
}
// メルカリの商品ページのURL → 写真を並べて、登録する写真を選ぶ（押すたびに 選ぶ/外す）
function mrRenderPicks() {
  $('mrPicks').innerHTML = mr.picks.map((p, i) =>
    `<button type="button" class="mr-thumb mr-pick ${p.on ? 'on' : ''}" data-mr-pick="${i}" title="${p.on ? '登録する写真（押すと外す）' : '押すと登録する写真にする'}" aria-pressed="${p.on}"><img src="${esc(p.url)}" alt="" referrerpolicy="no-referrer" loading="lazy"><span class="mr-pick-mark">✓</span></button>`).join('');
}
function mrUrlMsg(text, ok) { const el = $('mrUrlMsg'); el.textContent = text; el.classList.toggle('warn', !ok); }
async function mrFetchUrl() {
  const url = $('mrUrl').value.trim();
  if (!url) { mrUrlMsg('メルカリの商品ページのURLを貼ってください', false); return; }
  $('mrFetchBtn').disabled = true;
  mrUrlMsg('メルカリのページを読んでいます…（10秒ほど）', true);
  const d = await mrApi('POST', '/api/models/fetch', { url });
  $('mrFetchBtn').disabled = false;
  if (!d.ok) { mrUrlMsg(d.error || '取り込めませんでした', false); return; }
  const it = d.item;
  mr.picks = it.images.map((u, i) => ({ url: u, on: i === 0 }));
  mrRenderPicks();
  let note = `写真 ${it.images.length}枚。登録する写真を押して選んでください（1枚目は選択済み）。`;
  // 売り切れの商品だけ、売れた値段を相場の欄に入れる（出品中の値段は売れた値段ではないので、知らせるだけ）
  if (it.price && it.sold && !$('mrPrice').value) {
    $('mrPrice').value = it.price;
    note += ` 相場の欄に、売れた値段 ${yen(it.price)} を入れました（直せます）。`;
  } else if (it.price) {
    note += ` ${it.sold ? '売れた値段' : '出品中の値段'}は ${yen(it.price)}。`;
  }
  if (it.title) note += ` 商品名：${it.title}`;
  mrUrlMsg(note, true);
}

async function mrAdd() {
  if (mr.busy) return;
  const brand = $('mrBrand').value.trim(), name = $('mrName').value.trim(), price = $('mrPrice').value.trim();
  if (!brand) { mrMsg('ブランドを入れてください', false); $('mrBrand').focus(); return; }
  if (!name) { mrMsg('モデル名を入れてください', false); $('mrName').focus(); return; }
  if (!price) { mrMsg('相場を入れてください', false); $('mrPrice').focus(); return; }
  const picked = mr.picks.filter(p => p.on).map(p => p.url);
  if (!mr.files.length && !picked.length) { mrMsg('写真を1枚以上選んでください', false); return; }
  const fd = new FormData();
  fd.append('brand', brand); fd.append('name', name); fd.append('query', $('mrQuery').value.trim()); fd.append('price', price);
  fd.append('words', $('mrWords').value);
  mr.files.forEach(f => fd.append('photos', f, f.name || 'photo'));
  picked.forEach(u => fd.append('photo_urls', u));
  mr.busy = true; $('mrAddBtn').disabled = true;
  mrMsg('登録しています…', true);
  const d = await mrApi('POST', '/api/models', fd, true);
  mr.busy = false; $('mrAddBtn').disabled = false;
  if (!d.ok) { mrMsg(d.error || '登録できませんでした', false); return; }
  mr.files = []; mr.picks = [];
  mrRenderPreviews(); mrRenderPicks();
  $('mrUrl').value = ''; mrUrlMsg('', true);
  $('mrName').value = ''; $('mrPrice').value = '';   // 同じブランド・同じ検索の言葉で続けて登録しやすいように、その2つは残す
  $('mrWords').value = '';
  mrMsg(`「${name}」を登録しました`, true);
  mrRender();
  $('mrName').focus();
}

// ── 一覧 ─────────────────────────────────────
function mrRowHtml(e) {
  const photos = e.photos.map(f =>
    `<div class="mr-thumb"><img src="${esc(mrPhotoUrl(f))}" alt="" loading="lazy">${e.photos.length > 1 ? `<button type="button" class="mr-thumb-x" data-mr-delphoto="${esc(e.id)}|${esc(f)}" title="この写真を消す" aria-label="この写真を消す">×</button>` : ''}</div>`).join('');
  let main;
  if (mr.editId === e.id) {
    main = `<div class="mr-edit">
        <input type="text" class="text-in" id="mrEditBrand" value="${esc(e.brand)}" placeholder="ブランド" aria-label="ブランド">
        <input type="text" class="text-in" id="mrEditName" value="${esc(e.name)}" placeholder="モデル名" aria-label="モデル名">
        <input type="text" class="text-in" id="mrEditQuery" value="${esc(e.query)}" placeholder="検索する言葉（空欄ならブランド名だけ）" aria-label="検索する言葉">
        <input type="number" class="text-in" id="mrEditPrice" value="${esc(e.price)}" min="500" step="500" placeholder="相場（円）" aria-label="相場（円）">
        <div class="mr-field-wide"><label class="field-label" for="mrEditWords">検索ワード <small>「、」か改行で区切る。型番もここに入れてください</small></label>
          <textarea class="text-in mr-area" id="mrEditWords" rows="2">${esc((e.words || []).join('、'))}</textarea></div>
        <div class="mr-field-wide"><label class="field-label" for="mrEditLook">見分けるポイント（写真で見える特徴を1行） <small>例：リボンの帯が交差する柄のTシャツ。色違いもOK。書くと、見つかった商品の写真を AI が見て、合わないものを「除外した商品」に入れます。空なら使いません</small></label>
          <input type="text" class="text-in" id="mrEditLook" maxlength="120" value="${esc(e.look_point || '')}" placeholder="（空でもOK）"></div>
        <div class="mr-field-wide"><div class="field-label">カテゴリー <small>メルカリのカテゴリー（性別 &gt; 大分類 &gt; 小分類）。カテゴリーが違う出品を「除外した商品」に入れ、相場の計算からも外します（型番一致は外しません）。種類・袖・丈もここから自動で決めます（保存後に反映）</small></div>
          ${mrCatSelects(mrCatInit(e))}</div>
        <div class="mr-field-wide"><div class="field-label">種類・形 <small>違う種類（ジャケットを探しているのにベスト など）を外すのに使います。「おまかせ」は名前や写真から自動で決めます</small></div>
          ${mrShapeSelects(e)}
          ${MR && MR.ai_installed ? `<button type="button" class="ghost-btn ml-small" data-mr-guess="${esc(e.id)}" title="登録写真の1枚目を Mac内AI に見せて、種類・丈を推定します（10秒ほど）">📷 写真から推定（Mac内AI）</button>` : ''}
          <span class="hint" id="mrGuessMsg"></span></div>
      </div>
      <div class="mr-row-btns">
        <button type="button" class="primary-btn" data-mr-save="${esc(e.id)}">保存</button>
        <button type="button" class="ghost-btn ml-small" data-mr-cancel>やめる</button>
        <span class="hint warn" id="mrEditMsg"></span>
      </div>`;
  } else {
    const del = mr.confirmDel === e.id
      ? `<span class="hint warn">消しますか？</span><button type="button" class="ghost-btn ml-small" data-mr-del-yes="${esc(e.id)}">消す</button><button type="button" class="ghost-btn ml-small" data-mr-del-no>やめる</button>`
      : `<button type="button" class="ghost-btn ml-small" data-mr-del="${esc(e.id)}">🗑 削除</button>`;
    main = `<div class="mr-brand">${esc(e.brand)}</div>
      <div class="mr-title">${esc(e.name)}</div>
      <div class="mr-meta">相場 <b>${yen(e.price)}</b>　／　${mrUsesWords(e)
        ? `検索ワード：「${esc((e.words || []).join('」「') || '（なし）')}」`
        : `検索：「${esc([e.brand, e.query].filter(Boolean).join(' '))}」`}　／　写真 ${e.photos.length}枚</div>
      <div class="mr-meta" title="カテゴリーが違う出品を外すのに使います（✏️ 編集で変えられます）">カテゴリー：${e.category && e.category.text ? esc(e.category.text) : '<span class="hint">未設定（✏️ 編集で選べます）</span>'}</div>
      ${e.look_point ? `<div class="mr-meta" title="見つかった商品の写真を AI が見て、この特徴に合うか確かめます（✏️ 編集で変えられます）">見分けるポイント：${esc(e.look_point)}</div>` : ''}
      ${e.shape && e.shape.text ? `<div class="mr-meta" title="違う種類・形の出品を外すのに使います（✏️ 編集で変えられます）">種類・形：${esc(e.shape.text)}${mrShapeSrc(e)}</div>` : ''}
      ${e.rejected ? `<div class="mr-meta">「違う」を押した出品 <b>${e.rejected}</b>件（次から出しません）</div>` : ''}
      ${mrLearnHtml(e)}
      ${(e.exclude_suggest || []).length ? `<div class="mr-suggest">除外ワード候補：${e.exclude_suggest.map(x =>
          `<span class="mr-sg">${esc(x.word)}<small>（違う${x.count}件に出現）</small><button type="button" class="ghost-btn ml-small" data-mr-addex="${esc(e.id)}" data-word="${esc(x.word)}">追加</button></span>`).join('')}</div>` : ''}
      ${mr.soldFor === e.id ? mrSoldHtml(e) : ''}
      <div class="mr-row-btns">
        <button type="button" class="ghost-btn ml-small" data-mr-edit="${esc(e.id)}">✏️ 編集</button>
        <button type="button" class="ghost-btn ml-small" data-mr-addphoto="${esc(e.id)}">📷 写真を足す</button>
        <button type="button" class="ghost-btn ml-small" data-mr-sold="${esc(e.id)}" title="メルカリで売れた同じモデルの写真を並べます。選んだ写真を登録写真に足せます（3〜5枚あると見つけやすい）">🛒 メルカリの売り切れ写真から追加</button>
        <button type="button" class="ghost-btn ml-small" data-mr-only="${esc(e.id)}">これだけ調べる</button>
        ${del}
      </div>`;
  }
  return `<div class="mr-row ${e.enabled ? 'is-on' : ''}" data-mr-row="${esc(e.id)}">
    <div class="mr-row-photos">${photos}</div>
    <div class="mr-row-main">${main}</div>
    <label class="mr-onoff"><input type="checkbox" data-mr-toggle="${esc(e.id)}" ${e.enabled ? 'checked' : ''}> <span>${e.enabled ? '探す' : '探さない'}</span></label>
  </div>`;
}
function mrRender() {
  if (!MR) {
    $('mrList').innerHTML = '<div class="mr-empty">サーバーに接続できません（start.command で起動しているか確認してください）</div>';
    return;
  }
  $('mrUnavailable').hidden = !!MR.available;
  $('mrOtakara').hidden = !MR.otakara;
  const es = mrEntries();
  const brands = [...new Set([...es.map(e => e.brand), ...(((OPTIONS && OPTIONS.free) || {}).brands || []).map(b => (b && b.name) || b)])].filter(b => typeof b === 'string');
  $('mrBrandList').innerHTML = brands.slice(0, 500).map(b => `<option value="${esc(b)}"></option>`).join('');
  $('mrCount').innerHTML = `登録 <b>${es.length}</b>件（探す <b>${es.filter(e => e.enabled).length}</b>件）`;
  $('mrList').innerHTML = es.length ? es.map(mrRowHtml).join('')
    : '<div class="mr-empty">まだ登録がありません。上の欄に、ブランド・モデル名・相場・写真を入れて登録してください。</div>';
  mrRenderResearch();
}

// ── カテゴリー（モデル編集。メルカリの 性別 > 大分類 > 小分類 > 細分類）──────────
// 選択は名前で持つ（mr.cat = {g: ''|'men'|'women'|'both', names: [大分類, 小分類, 細分類]}）。「両方」はメンズ・レディースの木を名前で合わせたもの
function mrCatTree(g) {
  const T = (MR && MR.categories) || {};
  if (g !== 'both') return T[g] || [];
  const merge = lists => {
    const out = [], by = {};
    lists.forEach(list => (list || []).forEach(n => {
      if (!by[n.name]) { by[n.name] = { id: n.id, name: n.name, kids: [] }; out.push(by[n.name]); }
      if (n.children) by[n.name].kids.push(n.children);
    }));
    out.forEach(n => { if (n.kids.length) n.children = merge(n.kids); delete n.kids; });
    return out;
  };
  return merge([T.men, T.women]);
}
function mrCatInit(e) {
  const c = e.category || {};
  if (!c.id || !c.path) { mr.cat = { g: '', names: [] }; return mr.cat; }
  const g = c.both ? 'both' : (c.path[1] === 'メンズ' ? 'men' : 'women');
  mr.cat = { g, names: c.path.slice(2) };
  return mr.cat;
}
function mrCatSelects(st) {
  const gOpts = [['', '未設定（カテゴリーで外さない）'], ['men', 'メンズ'], ['women', 'レディース'], ['both', 'メンズ・レディース両方']];
  let html = `<div><label for="mrCat-g">性別</label><select class="text-in" id="mrCat-g" data-mr-cat="g">${gOpts.map(([v, l]) =>
    `<option value="${v}" ${v === st.g ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>`;
  let level = st.g ? mrCatTree(st.g) : [];
  const names = ['大分類', '小分類', '細分類'];
  for (let i = 0; i < 3 && level && level.length; i++) {
    const cur = st.names[i] || '';
    html += `<div><label for="mrCat-${i}">${names[i]}</label><select class="text-in" id="mrCat-${i}" data-mr-cat="${i}">
      <option value="">${i === 0 ? '選んでください' : '（ここまで）'}</option>${level.map(n =>
      `<option value="${esc(n.name)}" ${n.name === cur ? 'selected' : ''}>${esc(n.name)}</option>`).join('')}</select></div>`;
    const node = level.find(n => n.name === cur);
    if (!node) break;
    level = node.children;
  }
  return `<div class="mr-shape mr-cat">${html}</div>`;
}
function mrCatValue() {
  const st = mr.cat || { g: '', names: [] };
  if (!st.g) return {};
  let level = mrCatTree(st.g), id = '';
  for (const nm of st.names) {
    const node = (level || []).find(n => n.name === nm);
    if (!node) break;
    id = node.id; level = node.children;
  }
  return id ? { id, both: st.g === 'both' } : {};
}

// ── 種類・形（モデル編集）と 学習した内容（「正しい」「違う」から覚えたこと） ──────────
const MR_SHAPE_NAMES = { item: '種類', length: '丈', boot: 'ブーツの高さ', sleeve: '袖' };
function mrShapeSelects(e) {
  const labels = (MR && MR.shape_labels) || {};
  const sh = e.shape || { user: {}, use: {}, src: {} };
  return `<div class="mr-shape">${Object.keys(MR_SHAPE_NAMES).map(k => {
    const auto = sh.src && sh.src[k] && sh.src[k] !== 'user' && sh.use[k] ? `おまかせ（${(labels[k] || {})[sh.use[k]] || sh.use[k]}）` : 'おまかせ';
    const cur = (sh.user || {})[k] || '';
    const opts = [['', auto], ['none', '判定しない'], ...Object.entries(labels[k] || {})];
    return `<div><label for="mrShape-${k}">${esc(MR_SHAPE_NAMES[k])}</label><select class="text-in" id="mrShape-${k}" data-mr-shape="${k}">${opts.map(([v, l]) =>
      `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>`;
  }).join('')}</div>`;
}
function mrShapeSrc(e) {
  const src = Object.values((e.shape && e.shape.src) || {});
  if (!src.length) return '';
  if (src.every(x => x === 'user')) return '';
  if (src.includes('photo')) return ' <small>（一部は登録写真から自動で推定）</small>';
  if (src.includes('category')) return ' <small>（カテゴリーなどから自動で決定）</small>';
  return ' <small>（モデル名などから自動で推定）</small>';
}
function mrLearnHtml(e) {
  const L = e.learn;
  if (!L || !(L.right || L.wrong || L.words.length || L.points.length || L.allow.length)) return '';
  const del = (kind, value, title) => `<button type="button" class="mr-thumb-x mr-learn-x" data-mr-learndel="${esc(e.id)}" data-kind="${kind}" data-value="${esc(value)}" title="${esc(title)}" aria-label="${esc(title)}">×</button>`;
  const chip = (kind, text, sub) => `<span class="mr-sg">${esc(text)}${sub ? `<small>${esc(sub)}</small>` : ''}${del(kind, text, 'これを忘れる（消す）')}</span>`;
  const open = mr.learnOpen && mr.learnOpen.has(e.id);
  return `<details class="mr-learn" data-mr-learn="${esc(e.id)}" ${open ? 'open' : ''}>
    <summary>📚 学習した内容（正しい ${L.right}件・違う ${L.wrong}件・除外ワード ${L.words.length}個）</summary>
    <div class="hint">結果カードの「✓ 正しい」「✕ 違う」から覚えたことです。次のリサーチで自動で使います。合わないものは × で消せます。</div>
    ${L.words.length ? `<div class="mr-learn-sec"><h4>覚えた除外ワード（この言葉がある出品は「除外した商品」に入れます）</h4><div class="mr-learn-chips">${L.words.map(w => chip('word', w.word, w.by === 'ai' ? '（AI）' : '')).join('')}</div></div>` : ''}
    ${L.points.length ? `<div class="mr-learn-sec"><h4>見分けポイント（Mac内AI が写真を見るときに使います）</h4><div class="mr-learn-chips">${L.points.map(p => chip('point', p.text, '')).join('')}</div></div>` : ''}
    ${L.allow.length ? `<div class="mr-learn-sec"><h4>除外しない言葉（「除外した商品」で「正しい」を押したもの）</h4><div class="mr-learn-chips">${L.allow.map(a => chip('allow', a.text, '')).join('')}</div></div>` : ''}
    ${L.examples.length ? `<div class="mr-learn-sec"><h4>お手本（正しい例）と 違う例</h4><div class="mr-learn-ex">${L.examples.map(x => `<div class="mr-ex">
        ${x.photo ? `<img src="${esc(mrPhotoUrl(x.photo))}" alt="" loading="lazy">` : '<div class="cmp-img noimg">📷</div>'}
        <div class="${x.kind === 'right' ? 'k-right' : 'k-wrong'}">${x.kind === 'right' ? '✓ 正しい' : '✕ 違う'}</div>
        ${x.reason ? `<div>理由：${esc(x.reason)}${x.learning ? '<small>（覚えています…）</small>' : ''}</div>` : ''}
        <a class="mr-ex-title" href="${esc(x.url)}" target="_blank" rel="noopener" title="${esc(x.title)}">${esc(x.title || x.url)}</a>
        ${del('example', x.url, 'この記録を消す（違うの記録なら、次のリサーチでまた出ます）')}</div>`).join('')}</div></div>` : ''}
  </details>`;
}

// ── メルカリの売り切れ写真から登録写真を足す ───────────────────
function mrSoldHtml(e) {
  if (mr.soldBusy) return '<div class="mr-sold hint">メルカリの売り切れを読んでいます…（20秒ほど）</div>';
  if (mr.soldErr) return `<div class="mr-sold hint warn">${esc(mr.soldErr)}</div>`;
  const list = mr.soldItems || [];
  if (!list.length) return '<div class="mr-sold hint">同じモデルの売り切れが見つかりませんでした（検索ワードを見直してください）</div>';
  const room = ((MR && MR.max_photos) || 8) - e.photos.length;
  return `<div class="mr-sold">
    <div class="hint">足したい写真を押して選んでください（あと${room}枚まで）。写真が別のモデルなら選ばないでください。</div>
    <div class="mr-previews mr-picks">${list.map((p, i) =>
      `<button type="button" class="mr-thumb mr-pick ${p.on ? 'on' : ''}" data-mr-soldpick="${i}" title="${esc(p.title)}（${yen(p.price || 0)}）" aria-pressed="${!!p.on}"><img src="${esc(p.image)}" alt="" referrerpolicy="no-referrer" loading="lazy" onerror="this.closest('button').remove()"><span class="mr-pick-mark">✓</span></button>`).join('')}</div>
    <div class="mr-row-btns"><button type="button" class="primary-btn" data-mr-soldadd="${esc(e.id)}">選んだ写真を足す</button>
      <button type="button" class="ghost-btn ml-small" data-mr-soldclose>閉じる</button></div>
  </div>`;
}
async function mrOpenSold(id) {
  mr.soldFor = id; mr.soldItems = []; mr.soldErr = ''; mr.soldBusy = true;
  mrRender();
  try {
    const d = await (await fetch(`/api/models/${encodeURIComponent(id)}/sold_photos`)).json();
    if (d.ok) mr.soldItems = d.items.map(x => ({ ...x, on: false })); else mr.soldErr = d.error || '読めませんでした';
  } catch (err) { mr.soldErr = 'サーバーに接続できません'; }
  mr.soldBusy = false;
  mrRender();
}
async function mrAddSold(id) {
  const urls = (mr.soldItems || []).filter(p => p.on).map(p => p.image);
  if (!urls.length) { mr.soldErr = ''; mrMsg('写真を選んでください', false); return; }
  const fd = new FormData();
  urls.forEach(u => fd.append('photo_urls', u));
  mr.soldBusy = true; mrRender();
  const d = await mrApi('POST', `/api/models/${encodeURIComponent(id)}/photos`, fd, true);
  mr.soldBusy = false;
  if (d.ok) { mr.soldFor = null; mrMsg(`写真を${urls.length}枚足しました`, true); }
  else mrMsg(d.error || '写真を足せませんでした', false);
  mrRender();
}
async function mrAddExclude(id, word) {
  const e = mrEntries().find(x => x.id === id);
  if (!e) return;
  const d = await mrApi('POST', `/api/models/${encodeURIComponent(id)}/learn/add`, { word });
  mrMsg(d.ok ? `覚えた除外ワードに「${word}」を足しました` : (d.error || '足せませんでした'), !!d.ok);
  mrRender();
}

// ── リサーチ ────────────────────────────────────
function mrTargetEntries() {
  const es = mrEntries();
  if (mr.target.startsWith('id:')) return es.filter(e => e.id === mr.target.slice(3));
  return es.filter(e => e.enabled);
}
function mrRenderResearch() {
  const es = mrEntries();
  if (mr.target.startsWith('id:') && !es.some(e => e.id === mr.target.slice(3))) mr.target = '';
  $('mrTarget').innerHTML = `<option value="">「探す」にしたモデルすべて（${es.filter(e => e.enabled).length}件）</option>` +
    es.map(e => `<option value="id:${esc(e.id)}" ${mr.target === 'id:' + e.id ? 'selected' : ''}>${esc(e.brand)} ${esc(e.name)} だけ</option>`).join('');
  $('mrMinProfit').value = cond.min_profit;
  // 最低利益額は、検索ワード・型番の無いモデル（写真だけで探す）を調べるときだけ使うので、そのときだけ出す
  $('mrMinProfitCard').hidden = !mrTargetEntries().some(e => !mrUsesWords(e));
  $('mrBuyRatio').value = mrBuyRatio();
  mrRenderImageMode();
  $('mrPerSourceSeg').innerHTML = PER_SOURCE_PRESETS.map(([n, label]) =>
    `<button type="button" class="${Number(cond.per_source) === n ? 'on' : ''}" data-mr-per="${n}"><b>${esc(label)}</b><span>${n}件</span></button>`).join('');
  $('mrSources').innerHTML = OPTIONS.sources.map(s =>
    `<label class="switch-line"><input type="checkbox" data-mr-source="${esc(s.key)}" ${state.sources.has(s.key) ? 'checked' : ''}> <span>${SOURCE_ICONS[s.key] || ''} ${esc(SOURCE_LABELS[s.key] || s.key)}</span></label>`).join('');
  mrRenderFinal();
}
// 画像の判定（2026-12-16）: 無料（Mac内AI）/ 精度優先（有料AI）。オーナーの Mac で API キーがあるときだけ出す
function mrRenderImageMode() {
  const card = $('mrImageModeCard');
  const ok = !!(OPTIONS && OPTIONS.image_precise_available);
  card.hidden = !ok;
  if (!ok) return;
  const precise = cond.image_mode === 'precise';
  $('mrImageModeSeg').innerHTML = [['free', '無料', 'Mac内AI'], ['precise', '精度優先', '有料AI・料金がかかります']].map(([v, b, s]) =>
    `<button type="button" class="${(precise ? 'precise' : 'free') === v ? 'on' : ''}" data-mr-image="${v}"><b>${esc(b)}</b><span>${esc(s)}</span></button>`).join('');
  $('mrImageModeNote').hidden = !precise;
}
function mrError() {
  if (MR && !MR.available) return 'この Mac では写真の照合が使えません';
  if (!mrEntries().length) return 'まずモデルを登録してください';
  if (!mrTargetEntries().length) return '「探す」になっているモデルがありません';
  if (!state.sources.size) return '仕入れ先を1つ以上選んでください';
  return '';
}
function mrRenderFinal() {
  const ts = mrTargetEntries();
  const groups = new Set(ts.map(e => mrUsesWords(e) ? `#${e.id}` : `${e.brand}|${e.query}`)).size;
  const err = mrError();
  const byWords = ts.some(mrUsesWords);
  $('mrFinalLine').textContent = err || `モデル ${ts.length}件 × 仕入れ先 ${state.sources.size}か所を調べます（目安 ${groups * 2}〜${groups * 4}分）。` +
    (byWords ? '結果は A 型番一致 → B モデル名一致 → C 写真だけ似ている の順に出します。' : '写真が同じ出品だけを出します。');
  $('mrStartBtn').disabled = isRunning() || !!err;
  $('mrStartBtn').textContent = isRunning() ? '⏳ リサーチ実行中です' : '🔍 リサーチ開始';
}
function collectModelConditions() {
  const c = collectConditions();
  const ts = mrTargetEntries();
  return { ...c, mode: 'model', categories: [], brands: [], models: [], model_numbers: [], free_numbers: '',
    model_ids: mr.target.startsWith('id:') ? [mr.target.slice(3)] : [], buy_ratio: mrBuyRatio(),
    model_label: mr.target.startsWith('id:') && ts[0] ? `「${ts[0].name}」だけ` : `${ts.length}件` };
}
async function mrStartResearch() {
  $('mrErrorLine').textContent = '';
  const err = mrError();
  if (err) { $('mrErrorLine').textContent = err; return; }
  saveState();
  await postResearch(collectModelConditions(), 'mrErrorLine', 'mrStartBtn');
}
function modelCondSummary(c) {
  const parts = [`登録モデル：${c.model_label || '「探す」のモデル'}`];
  if (c.buy_ratio) parts.push(`仕入れ上限 売れ値の平均の${num(c.buy_ratio)}%`);
  if (c.per_source) parts.push(`取得 ${num(c.per_source)}件`);
  if (c.image_mode === 'precise') parts.push('画像の判定 精度優先（有料AI）');
  return parts.join(' / ');
}
function mrScrollResearch() { $('mrResearch').scrollIntoView({ behavior: 'smooth', block: 'start' }); }

// ── 操作 ─────────────────────────────────────
async function mrSaveEdit(id) {
  const d = await mrApi('PUT', `/api/models/${encodeURIComponent(id)}`, {
    brand: $('mrEditBrand').value, name: $('mrEditName').value, query: $('mrEditQuery').value, price: $('mrEditPrice').value,
    words: $('mrEditWords').value,
    look_point: $('mrEditLook').value,
    category: mrCatValue(),
    shape: Object.fromEntries([...document.querySelectorAll('[data-mr-shape]')].map(el => [el.dataset.mrShape, el.value]).filter(([, v]) => v)) });
  if (!d.ok) { $('mrEditMsg').textContent = d.error || '保存できませんでした'; return; }
  mr.editId = null;
  mrRender();
}
let mrPhotoTarget = null;
const mrPhotoInput = Object.assign(document.createElement('input'), { type: 'file', accept: 'image/*', multiple: true, hidden: true });
document.body.appendChild(mrPhotoInput);
mrPhotoInput.addEventListener('change', async () => {
  const files = [...mrPhotoInput.files];
  mrPhotoInput.value = '';
  if (!files.length || !mrPhotoTarget) return;
  const fd = new FormData();
  files.forEach(f => fd.append('photos', f, f.name || 'photo'));
  const d = await mrApi('POST', `/api/models/${encodeURIComponent(mrPhotoTarget)}/photos`, fd, true);
  mrMsg(d.ok ? '写真を足しました' : (d.error || '写真を足せませんでした'), !!d.ok);
  mrRender();
});

// ── お宝図鑑から取り込む（本人の Mac だけ。otakara_import.py / POST /api/models/otakara）──────────
async function mrOtakaraImport() {
  if (mr.busy) return;
  mr.busy = true;
  const btn = $('mrOtakaraBtn'), msg = $('mrOtakaraMsg');
  btn.disabled = true;
  msg.classList.remove('warn');
  msg.textContent = '取り込み中…（1件 10〜20秒ほど）';
  $('mrOtakaraResult').innerHTML = '';
  const data = await mrApi('POST', '/api/models/otakara');
  mr.busy = false;
  btn.disabled = false;
  if (!data.ok) { msg.classList.add('warn'); msg.textContent = data.error || '取り込めませんでした'; return; }
  const r = data.result || {};
  const made = r.created || [], fail = r.failed || [], skip = (r.skipped || []).filter(s => s.reason !== '取り込み済み');
  msg.textContent = made.length ? `${made.length}件のモデルを登録しました（「探さない」で登録。確認してから「探す」にしてください）`
    : `新しく取り込む投稿はありませんでした（${String(r.since || '').replace(/-/g, '/')} 以降の投稿が対象）`;
  const row = c => `<li><b>${esc(c.brand)}</b> ${esc(c.name)}　相場 ${yen(c.price)}　写真 ${c.photo ? esc(c.photo) : 'なし'}<br><small>検索ワード：${esc((c.words || []).join('、') || 'なし')}${c.by_ai ? '' : '（AI が使えず、ジャンルから作りました）'}</small></li>`;
  $('mrOtakaraResult').innerHTML =
    (made.length ? `<ul class="mr-otakara-list">${made.map(row).join('')}</ul>` : '') +
    (fail.length ? `<div class="hint warn">登録できなかった投稿：${fail.map(f => `${esc(f.brand)}（${esc(f.error)}）`).join('、')}</div>` : '') +
    (skip.length ? `<div class="hint">飛ばした投稿：${skip.map(s => `${esc(s.brand)}（${esc(s.reason)}）`).join('、')}</div>` : '');
  mrRender();
}

$('modelView').addEventListener('click', async e => {
  const t = e.target.closest('button');
  if (!t) return;
  const ds = t.dataset;
  if (t.id === 'mrPick') { $('mrFiles').click(); return; }
  if (t.id === 'mrAddBtn') { mrAdd(); return; }
  if (t.id === 'mrFetchBtn') { mrFetchUrl(); return; }
  if (t.id === 'mrOtakaraBtn') { mrOtakaraImport(); return; }
  if (ds.mrPick !== undefined) { const p = mr.picks[Number(ds.mrPick)]; if (p) p.on = !p.on; mrRenderPicks(); return; }
  if (ds.mrUnpick !== undefined) { mr.files.splice(Number(ds.mrUnpick), 1); mrRenderPreviews(); return; }
  if (ds.mrAll) { await mrApi('POST', '/api/models/toggle', { enabled: ds.mrAll === 'on' }); mrRender(); return; }
  if (ds.mrEdit) { mr.editId = ds.mrEdit; mr.confirmDel = null; mrRender(); $('mrEditName').focus(); return; }
  if (ds.mrCancel !== undefined) { mr.editId = null; mrRender(); return; }
  if (ds.mrSave) { mrSaveEdit(ds.mrSave); return; }
  if (ds.mrDel) { mr.confirmDel = ds.mrDel; mrRender(); return; }
  if (ds.mrDelNo !== undefined) { mr.confirmDel = null; mrRender(); return; }
  if (ds.mrDelYes) { mr.confirmDel = null; await mrApi('DELETE', `/api/models/${encodeURIComponent(ds.mrDelYes)}`); mrRender(); return; }
  if (ds.mrAddphoto) { mrPhotoTarget = ds.mrAddphoto; mrPhotoInput.click(); return; }
  if (ds.mrDelphoto) {
    const [id, file] = ds.mrDelphoto.split('|');
    const d = await mrApi('DELETE', `/api/models/${encodeURIComponent(id)}/photos/${encodeURIComponent(file)}`);
    if (!d.ok) mrMsg(d.error || '写真を消せませんでした', false);
    mrRender();
    return;
  }
  if (ds.mrSold) { mrOpenSold(ds.mrSold); return; }
  if (ds.mrSoldpick !== undefined) { const p = (mr.soldItems || [])[Number(ds.mrSoldpick)]; if (p) p.on = !p.on; mrRender(); return; }
  if (ds.mrSoldadd) { mrAddSold(ds.mrSoldadd); return; }
  if (ds.mrSoldclose !== undefined) { mr.soldFor = null; mrRender(); return; }
  if (ds.mrAddex) { mrAddExclude(ds.mrAddex, ds.word); return; }
  if (ds.mrLearndel) {
    const d = await mrApi('POST', `/api/models/${encodeURIComponent(ds.mrLearndel)}/learn/delete`, { kind: ds.kind, value: ds.value });
    mrMsg(d.ok ? '消しました' : (d.error || '消せませんでした'), !!d.ok);
    mrRender();
    return;
  }
  if (ds.mrGuess) {
    t.disabled = true; $('mrGuessMsg').textContent = '登録写真を見ています…（10〜30秒）';
    const d = await mrApi('POST', `/api/models/${encodeURIComponent(ds.mrGuess)}/shape/guess`);
    t.disabled = false;
    if (!d.ok) { $('mrGuessMsg').textContent = d.error || '推定できませんでした'; return; }
    const e2 = mrEntries().find(x => x.id === ds.mrGuess);
    const keep = Object.fromEntries([...document.querySelectorAll('[data-mr-shape]')].map(el => [el.dataset.mrShape, el.value]));
    const box = t.closest('.mr-field-wide');
    if (box && e2) {
      box.querySelector('.mr-shape').outerHTML = mrShapeSelects(e2);
      Object.entries(keep).forEach(([k, v]) => { const el = document.querySelector(`[data-mr-shape="${k}"]`); if (el) el.value = v; });
    }
    $('mrGuessMsg').textContent = `写真からの推定：${d.text || '分かりませんでした'}（「おまかせ」のときに使います）`;
    return;
  }
  if (ds.mrOnly) { mr.target = 'id:' + ds.mrOnly; mrRenderResearch(); mrScrollResearch(); return; }
  if (ds.mrPer) { cond.per_source = Number(ds.mrPer); saveState(); mrRenderResearch(); return; }
  if (ds.mrImage) { cond.image_mode = ds.mrImage === 'precise' ? 'precise' : 'free'; saveState(); mrRenderImageMode(); mrRenderFinal(); return; }
});
$('modelView').addEventListener('toggle', e => {
  const t = e.target;
  if (!t.dataset || !t.dataset.mrLearn) return;
  if (!mr.learnOpen) mr.learnOpen = new Set();
  if (t.open) mr.learnOpen.add(t.dataset.mrLearn); else mr.learnOpen.delete(t.dataset.mrLearn);
}, true);
$('modelView').addEventListener('change', e => {
  const t = e.target;
  if (!t || !t.dataset || t.dataset.mrCat === undefined) return;
  const st = mr.cat || (mr.cat = { g: '', names: [] });
  if (t.dataset.mrCat === 'g') { st.g = t.value; st.names = []; }
  else { const i = Number(t.dataset.mrCat); st.names = st.names.slice(0, i); if (t.value) st.names[i] = t.value; }
  const box = t.closest('.mr-cat');
  if (box) box.outerHTML = mrCatSelects(st);
});
$('modelView').addEventListener('change', async e => {
  const t = e.target, ds = t.dataset || {};
  if (t.id === 'mrFiles') { mrAddFiles([...t.files]); t.value = ''; return; }
  if (t.id === 'mrTarget') { mr.target = t.value; mrRenderResearch(); return; }
  if (t.id === 'mrBuyRatio') { const v = Math.min(100, Math.max(10, Number(t.value) || MR_BUY_RATIO_DEFAULT)); t.value = v; mrSetBuyRatio(v); mrRenderFinal(); return; }
  if (t.id === 'mrMinProfit') { cond.min_profit = Math.max(0, Number(t.value) || 0); saveState(); mrRenderFinal(); return; }
  if (ds.mrToggle) { await mrApi('PUT', `/api/models/${encodeURIComponent(ds.mrToggle)}`, { enabled: t.checked }); mrRender(); return; }
  if (ds.mrSource) {
    if (t.checked) state.sources.add(ds.mrSource); else state.sources.delete(ds.mrSource);
    saveState(); mrRenderFinal();
  }
});
$('modelView').addEventListener('keydown', e => {
  if (e.key !== 'Enter' || e.isComposing) return;
  if (e.target.id === 'mrUrl') { e.preventDefault(); mrFetchUrl(); }
  else if (e.target.tagName === 'TEXTAREA') { /* 改行で区切れるように、Enter では登録・保存しない */ }
  else if (e.target.closest('#mrForm') && e.target.tagName === 'INPUT') { e.preventDefault(); mrAdd(); }
  else if (e.target.closest('.mr-edit') && mr.editId) { e.preventDefault(); mrSaveEdit(mr.editId); }
});
// 写真のドラッグ＆ドロップ・貼り付け（⌘V）
const mrDrop = $('mrDrop');
['dragenter', 'dragover'].forEach(n => mrDrop.addEventListener(n, e => { e.preventDefault(); mrDrop.classList.add('is-over'); }));
['dragleave', 'drop'].forEach(n => mrDrop.addEventListener(n, e => { e.preventDefault(); mrDrop.classList.remove('is-over'); }));
mrDrop.addEventListener('drop', e => mrAddFiles([...(e.dataTransfer ? e.dataTransfer.files : [])]));
document.addEventListener('paste', e => {
  if (!isModelView() || !e.clipboardData) return;
  const imgs = [...e.clipboardData.items].filter(i => i.kind === 'file' && i.type.startsWith('image/')).map(i => i.getAsFile()).filter(Boolean);
  if (imgs.length) { e.preventDefault(); mrAddFiles(imgs); }
});
