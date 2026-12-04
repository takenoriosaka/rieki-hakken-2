// ローカル画面の共通部分（app.py の /api/* と通信する）
// 画面は「モデル登録（model_reg.js）→ 調査中 → 結果」の3つだけ（2026-12-03 にモデル登録以外の機能を画面から外した）

const STORAGE_KEY = 'rieki-research-conditions-v1';   // 仕入れ先・取得件数などの保存先（前の版と同じキー。前の版の項目は消さずに残す）
const PHOTO_LOCAL_DEFAULT_VERSION = 2;
const SOURCE_LABELS = { yahoo_auctions: 'ヤフオク', mercari_cheap: 'メルカリ安値', sekaist: 'セカスト', vector_park: 'ベクトルパーク', trefac: 'トレファク', rakuma: 'ラクマ', yahoo_flea: 'Yahoo!フリマ', yahoo_shopping: 'Yahoo!ショッピング', kind: 'KIND（カインドオル）', rakuten: '楽天市場' };
const SOURCE_ICONS = { yahoo_auctions: '🔨', mercari_cheap: '🛍️', sekaist: '👕', vector_park: '💼', trefac: '♻️', rakuma: '📦', yahoo_flea: '🏪', yahoo_shopping: '🛒', kind: '🧥', rakuten: '🛍' };
// 取得件数（仕入れ先1か所あたり）の選択肢。サーバー側の上限も 300件
const PER_SOURCE_PRESETS = [[50, '少なめ'], [100, '普通'], [150, '多め'], [200, 'もっと'], [250, 'たっぷり'], [300, '最大']];

let OPTIONS = null;
const state = { sources: new Set() };
const cond = { min_profit: 3000, per_source: 50, photo_ocr: true, photo_local: true };

let RESULTS = [];
let LAST = null;               // 直近のステータス（結果つき）
let currentSort = 'tier';
let filterSource = '';
let filterGenre = '';          // 結果の「モデル」の絞り込み（category = 登録したモデル名）
let filterConf = '';           // 一致の強さ（高=A / 中=B / 低=C）
let pollTimer = null;
let tickTimer = null;
let lastRunning = null;
// 実行中の途中経過: 結果の画面を見ている間に届いた分は PENDING に置き、ボタンを押したときに反映する
let PENDING = null;
let liveVersionSeen = -1;

// ── ユーティリティ ───────────────────────────────────────
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function $(id) { return document.getElementById(id); }
const yen = n => '¥' + Math.round(Number(n) || 0).toLocaleString();
const num = n => Math.round(Number(n) || 0).toLocaleString();
function fmtDuration(sec) {
  sec = Math.max(0, Math.round(sec));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  if (h) return `${h}時間${m}分`;
  return `${m}分${s}秒`;
}

// ── 画面切り替え ─────────────────────────────────────────
function showView(name) {
  ['model', 'progress', 'result'].forEach(v => { $(v + 'View').hidden = v !== name; });
  $('navModel').classList.toggle('on', name === 'model');
  $('navResults').classList.toggle('on', name === 'result');
  $('navProgress').classList.toggle('on', name === 'progress');
  window.scrollTo(0, 0);
}
function backToConditions() { showModels(); }

// ── 結果画面の操作 ───────────────────────────────────────
document.addEventListener('click', e => {
  const so = e.target.closest('#sortSeg [data-sort]');
  if (so) { currentSort = so.dataset.sort; renderResults(); return; }
  const fs = e.target.closest('[data-fsource]');
  if (fs) { filterSource = fs.dataset.fsource; renderResults(); return; }
  const fc = e.target.closest('[data-fconf]');
  if (fc) { filterConf = fc.dataset.fconf; renderResults(); return; }
  const fg = e.target.closest('[data-fgenre]');
  if (fg) { filterGenre = fg.dataset.fgenre; renderResults(); return; }
  const rj = e.target.closest('[data-reject]');
  if (rj) { openWrong(rj.dataset.reject); return; }
  const ws = e.target.closest('[data-wrong-send]');
  if (ws) { rejectDeal(ws.dataset.wrongSend); return; }
  const wc = e.target.closest('[data-wrong-cancel]');
  if (wc) { delete WRONG_OPEN[wc.dataset.wrongCancel]; renderResults(); return; }
  const rt = e.target.closest('[data-right]');
  if (rt) { rightDeal(rt.dataset.right); return; }
  const ur = e.target.closest('[data-unreject]');
  if (ur) { undoReject(ur.dataset.unreject, ur.dataset.mid); return; }
});

document.addEventListener('input', e => {
  const t = e.target.closest('[data-wrong-text]');
  if (t) WRONG_OPEN[t.dataset.wrongText] = t.value;
});
document.addEventListener('keydown', e => {
  const t = e.target.closest && e.target.closest('[data-wrong-text]');
  if (t && e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); rejectDeal(t.dataset.wrongText); }
});

// ── 設定の保存/復元（localStorage。仕入れ先・取得件数・最低利益額） ───────────
function readSaved() {
  try {
    const s = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null');
    return s && typeof s === 'object' && !Array.isArray(s) ? s : null;
  } catch (e) { return null; }
}
function saveState() {
  try {
    const c = readSaved() || {};   // 前の版の項目（ジャンル・ブランドの選択など）は消さない
    c.sources = [...state.sources];
    c.per_source = String(cond.per_source);
    c.min_profit = String(cond.min_profit);
    c.sources_v2 = 1;
    c.sources_v3 = 1;   // KIND・楽天市場を足した版（2026-12-03）
    localStorage.setItem(STORAGE_KEY, JSON.stringify(c));
  } catch (e) { /* 保存できなくても動作には影響なし */ }
}
function snapPerSource(v) {
  const n = Number(v);
  if (!isFinite(n) || n <= 0) return 50;
  return PER_SOURCE_PRESETS.map(p => p[0]).reduce((a, b) => (Math.abs(b - n) < Math.abs(a - n) ? b : a));
}
function restoreState() {
  const saved = readSaved();
  const d = OPTIONS.defaults || {};
  const knownSrc = new Set(OPTIONS.sources.map(s => s.key));
  if (saved && Array.isArray(saved.sources)) {
    saved.sources.forEach(v => { if (knownSrc.has(v)) state.sources.add(v); });
    if (!saved.sources_v2 && OPTIONS.sources.filter(s => s.key !== 'yahoo_shopping').every(s => saved.sources.includes(s.key))) state.sources.add('yahoo_shopping');
    // 2026-12-03 に足した KIND・楽天市場: 前の7か所をすべて選んでいた人は、新しい2か所も選んだ状態で始める
    const NEW_V3 = ['kind', 'rakuten'];
    if (!saved.sources_v3 && OPTIONS.sources.filter(s => !NEW_V3.includes(s.key) && s.key !== 'yahoo_shopping').every(s => saved.sources.includes(s.key))) {
      NEW_V3.forEach(k => { if (knownSrc.has(k)) state.sources.add(k); });
    }
  }
  if (!state.sources.size) OPTIONS.sources.forEach(s => state.sources.add(s.key));
  const n = (v, def) => (v === '' || v == null || !isFinite(Number(v)) ? def : Math.max(0, Number(v)));
  cond.min_profit = n(saved?.min_profit, d.min_profit ?? 3000);
  cond.per_source = snapPerSource(saved?.per_source ?? d.per_source);
  // 写真のタグ読み取り・傷汚れ確認（無料）は画面に出さず、前の版の選択（無ければ既定）をそのまま使う
  cond.photo_ocr = typeof saved?.photo_ocr === 'boolean' ? saved.photo_ocr : !!d.photo_ocr;
  const localSaved = saved && saved.photo_local_v === PHOTO_LOCAL_DEFAULT_VERSION && typeof saved.photo_local === 'boolean';
  cond.photo_local = localSaved ? saved.photo_local : !!d.photo_local;
}
// リサーチの条件（モデル登録の画面から送る共通部分）
function collectConditions() {
  return {
    categories: [], brands: [], models: [], model_numbers: [], free_numbers: '',
    min_profit: String(cond.min_profit),
    min_roi: '0',
    auction_hours: '',
    auction_only: false,
    per_source: String(cond.per_source),
    sources: [...state.sources],
    photo_check: false,   // 有料の写真AI確認は使わない
    photo_ocr: !!(OPTIONS.photo_ocr_available && cond.photo_ocr),
    photo_local: !!(OPTIONS.photo_local_available && cond.photo_local),
    yahoo_shopping_new: false,
  };
}

// ── リサーチ実行 ──────────────────────────────────────────
function isRunning() { return !!(LAST && LAST.state === 'running'); }

async function postResearch(c, errId, btnId) {
  $(btnId).disabled = true;
  try {
    const res = await fetch('/api/research', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(c) });
    const data = await res.json();
    if (!data.ok) { $(errId).textContent = data.error || '開始できませんでした'; $(btnId).disabled = false; return; }
    RESULTS = [];
    PENDING = null;
    liveVersionSeen = -1;
    filterSource = ''; filterGenre = ''; filterConf = '';
    LAST = { state: 'running', index: 0, total: 0, keyword: '', started_at: new Date().toISOString(), logs: [], conditions: c, found_count: 0 };
    showProgress(LAST);
    showView('progress');
    startPolling();
  } catch (e) {
    $(errId).textContent = 'サーバーに接続できません（start.command で起動しているか確認してください）';
    $(btnId).disabled = false;
  }
}

async function stopResearch(confirmed) {
  if (!confirmed) { $('stopConfirm').hidden = false; return; }
  $('stopConfirm').hidden = true;
  $('stopBtn').disabled = true;
  $('stopBtn').textContent = '中止しています…';
  try { await fetch('/api/stop', { method: 'POST' }); } catch (e) { /* 次のポーリングで反映 */ }
}
function cancelStop() { $('stopConfirm').hidden = true; }

function startPolling() {
  clearInterval(pollTimer);
  clearInterval(tickTimer);
  pollStatus();
  pollTimer = setInterval(pollStatus, 1500);
  tickTimer = setInterval(() => { if (lastRunning) { updateTimes(lastRunning); renderLiveBanner(); } }, 1000);
}

let polling = false;
let sawRunning = false;

// ── 終わったときのお知らせ（Mac の通知と音はサーバー側 app._notify） ─────
const BASE_TITLE = document.title;
let toastTimer = null;
function showToast(html, ms) {
  const t = $('toast');
  t.innerHTML = html;
  t.hidden = false;
  clearTimeout(toastTimer);
  if (ms) toastTimer = setTimeout(() => { t.hidden = true; }, ms);
}
function hideToast() { $('toast').hidden = true; }
function announceFinish(s) {
  const n = (s.results || RESULTS).length;
  const msg = s.state === 'done' ? `✅ リサーチが終わりました（${n}件見つかりました）`
    : s.state === 'stopped' ? `⏹ リサーチを中止しました（ここまでに ${n}件）`
    : '⚠ エラーでリサーチが止まりました';
  const btn = s.state === 'error' ? '' : '<button type="button" onclick="hideToast();showResultsView()">結果を見る</button>';
  showToast(`<span>${esc(msg)}</span>${btn}<button type="button" onclick="hideToast()" aria-label="閉じる">×</button>`, 30000);
  if (document.hidden) document.title = `${s.state === 'error' ? '⚠' : '✅'} 終わりました - ${BASE_TITLE}`;
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) document.title = BASE_TITLE; });
async function pollStatus() {
  if (polling) return;
  polling = true;
  try { await pollStatusOnce(); } finally { polling = false; }
}

async function pollStatusOnce() {
  let s;
  try { s = await (await fetch('/api/status')).json(); } catch (e) { return; }
  if (s.state === 'running') {
    sawRunning = true;
    LAST = s;
    if (s.live && s.live.version !== liveVersionSeen) await fetchLive();
    showProgress(LAST);
    renderLiveBanner();
    return;
  }
  clearInterval(pollTimer);
  clearInterval(tickTimer);
  lastRunning = null;
  PENDING = null;
  liveVersionSeen = -1;
  let full = s;
  try { full = await (await fetch('/api/status?results=1')).json(); } catch (e) { /* 結果なしで続行 */ }
  LAST = full;
  RESULTS = full.results || [];
  showProgress(full);
  updateNav();
  if (sawRunning) { sawRunning = false; announceFinish(full); }
  if (full.state === 'error') { showView('progress'); return; }
  renderResults();
  showView('result');
}

async function fetchLive() {
  let full;
  try { full = await (await fetch('/api/status?results=1')).json(); } catch (e) { return; }
  if (full.state !== 'running' || !full.live) return;
  liveVersionSeen = full.live.version;
  LAST = full;
  receiveLive(full.results || []);
}

function receiveLive(rows) {
  const onResults = !$('resultView').hidden;
  if (!onResults || !RESULTS.length) {
    RESULTS = rows;
    PENDING = null;
    if (onResults) renderResults();
    return;
  }
  PENDING = liveDiff(RESULTS, rows).any ? rows : null;
}
function liveSig(r) {
  return [r.estimated_profit, r.photo_pending ? 1 : 0, r.photo_condition ? r.photo_condition.rank : '', r.condition_label].join('|');
}
function liveDiff(cur, next) {
  const before = new Map(cur.map(r => [r.url, liveSig(r)]));
  const after = new Set(next.map(r => r.url));
  let added = 0, changed = 0, removed = 0;
  next.forEach(r => {
    if (!before.has(r.url)) added++;
    else if (before.get(r.url) !== liveSig(r)) changed++;
  });
  cur.forEach(r => { if (!after.has(r.url)) removed++; });
  return { added, changed, removed, any: added + changed + removed > 0 };
}
function applyPending() {
  if (PENDING) RESULTS = PENDING;
  PENDING = null;
  renderResults();
}

function liveProgressText(s) {
  const total = s.total || 0;
  if (!total) return '準備中…';
  return `${Math.min((s.index || 0) + 1, total)} / ${total}`;
}

function renderLiveBanner() {
  const b = $('liveBanner');
  if (!b) return;
  const s = LAST;
  if (!s || s.state !== 'running') { b.hidden = true; return; }
  b.hidden = false;
  const lv = s.live || {};
  const n = s.result_count ?? RESULTS.length;
  const sec = s.started_at ? Math.max(0, (Date.now() - new Date(s.started_at).getTime()) / 1000) : 0;
  const what = lv.photo_phase
    ? `写真で傷・汚れを確認中：${Math.min(lv.photo_done || 0, lv.photo_total || 0)} / ${lv.photo_total || 0}件`
    : `検索中：${liveProgressText(s)}`;
  $('liveText').textContent = `🔍 ${what} ・ 見つかった商品 ${n}件 ・ 経過 ${fmtDuration(sec)}`;
  $('liveSub').textContent = '途中経過です。リサーチが終わると最終の結果に置き換わります。';
  const btn = $('liveNewBtn');
  if (PENDING) {
    const d = liveDiff(RESULTS, PENDING);
    const parts = [];
    if (d.added) parts.push(`新しい商品 ${d.added}件`);
    if (d.changed) parts.push(`更新 ${d.changed}件`);
    if (d.removed) parts.push(`除外 ${d.removed}件`);
    btn.textContent = `${parts.join('・')} — クリックで表示`;
    btn.hidden = false;
  } else {
    btn.hidden = true;
  }
}

function updateNav() {
  const running = isRunning();
  $('navProgress').hidden = !running;
  const liveN = running ? (LAST.result_count || 0) : 0;
  $('navResults').hidden = running ? !liveN : (!LAST || LAST.state === 'idle' || LAST.state === 'error');
  if (!$('navResults').hidden) $('navResults').textContent = running ? `途中結果を見る（${liveN}件）` : `結果を見る（${(LAST.results || RESULTS).length}件）`;
  if (typeof isModelView === 'function' && isModelView()) mrRenderFinal();
  renderLastBanner();
}

// モデル登録の画面の上に出す「実行中です／前回の結果」
function renderLastBanner() {
  const b = $('lastBanner');
  if (isRunning()) {
    b.hidden = false;
    b.innerHTML = `<span>⏳ リサーチを実行中です</span><button type="button" class="link-btn" onclick="showView('progress')">進み具合を見る →</button>`;
    return;
  }
  if (!LAST || !['done', 'stopped'].includes(LAST.state)) { b.hidden = true; return; }
  const when = (LAST.finished_at || '').replace('T', ' ').slice(0, 16);
  b.hidden = false;
  b.innerHTML = `<span>📋 前回の結果：<b>${RESULTS.length}件</b>${when ? `（${esc(when)}）` : ''}</span><button type="button" class="link-btn" onclick="showResultsView()">前回の結果を見る →</button>`;
}

function condSummary(c) {
  if (!c || typeof c !== 'object') return '';
  if (c.mode === 'model') return modelCondSummary(c);
  return '';
}

function showProgress(s) {
  const running = s.state === 'running';
  if (running) lastRunning = s;
  $('stopBtn').hidden = !running;
  if (!running) $('stopConfirm').hidden = true;
  if (running && $('stopBtn').textContent !== '中止しています…') { $('stopBtn').disabled = false; }
  if (running && s.stop_requested) { $('stopBtn').disabled = true; }
  $('progressActions').hidden = running;
  const liveN = running && s.live ? (s.result_count || 0) : 0;
  $('liveJump').hidden = !liveN;
  if (liveN) $('liveJumpBtn').textContent = `見つかった商品を今すぐ見る（${liveN}件）`;
  const total = s.total || 0;
  const qFrac = running ? searchFrac(s) : 0;
  const done = running ? s.index + qFrac : (s.state === 'done' ? total : s.index);
  const pct = total ? Math.round(done / total * 100) : 0;
  $('barFill').style.width = (running ? Math.max(pct, 2) : pct) + '%';
  $('bigBar').setAttribute('aria-valuenow', pct);
  $('bigBar').classList.toggle('running', running);
  $('pctText').textContent = `${pct}%`;
  $('kwCount').textContent = total ? `${running ? Math.min(s.index + 1, total) : done} / ${total} モデル` : '準備中…';
  const titles = { running: '🔍 リサーチ中…', done: '✅ リサーチ完了', stopped: '⏹ リサーチを中止しました', error: '⚠ エラーで停止しました' };
  $('progressTitle').textContent = titles[s.state] || s.state;
  $('progressCond').textContent = condSummary(s.conditions);
  if (running) {
    $('nowBrand').textContent = s.keyword || '準備中…';
    $('nowKeyword').textContent = s.keyword ? '' : 'ブラウザを起動しています';
    $('foundText').textContent = `${s.live ? (s.result_count || 0) : (s.found_count || 0)}件`;
    $('progressNote').textContent = '見つかった商品は、終わるのを待たずに結果の画面で見られます。終わったら Mac の通知と音でお知らせします。';
  } else if (s.state === 'error') {
    $('nowBrand').textContent = 'エラー';
    $('nowKeyword').textContent = s.error || '';
    $('progressNote').textContent = '条件を見直して、もう一度お試しください。';
  } else {
    $('nowBrand').textContent = `該当 ${s.result_count ?? RESULTS.length}件`;
    $('nowKeyword').textContent = s.finished_at ? `${s.finished_at.replace('T', ' ')} 完了` : '';
    $('foundText').textContent = `${s.result_count ?? 0}件`;
    $('progressNote').textContent = '';
  }
  updateTimes(s);
  renderPhotoRead(s.photo_ocr, s.photo_local);
  const box = $('logBox');
  const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 10;
  box.textContent = (s.logs || []).join('\n');
  if (atBottom) box.scrollTop = box.scrollHeight;
  updateNav();
}

const SEARCH_SHARE = 0.2;
function searchFrac(s) {
  return s.q_total ? Math.min(1, (s.q_index || 0) / s.q_total) * SEARCH_SHARE : 0;
}

function updateTimes(s) {
  if (!s.started_at) { $('elapsedText').textContent = '—'; $('remainText').textContent = '—'; return; }
  const start = new Date(s.started_at).getTime();
  const end = s.state === 'running' ? Date.now() : (s.finished_at ? new Date(s.finished_at).getTime() : Date.now());
  const sec = Math.max(0, (end - start) / 1000);
  $('elapsedText').textContent = fmtDuration(sec);
  if (s.state !== 'running') { $('remainText').textContent = s.state === 'done' ? '完了' : '—'; return; }
  const total = s.total || 0;
  if (!total) { $('remainText').textContent = '計算中…'; return; }
  const done = s.index + searchFrac(s);
  if (done < 0.005) { $('remainText').textContent = '1件目の完了後に表示'; return; }
  const rest = sec / done * (total - done);
  const m = Math.round(rest / 60);
  $('remainText').textContent = m < 1 ? 'あと1分未満' : m >= 60 ? `あと約${Math.floor(m / 60)}時間${m % 60}分` : `あと約${m}分`;
}

// ── 結果表示 ─────────────────────────────────────────────
function remainSeconds(d) {
  return d.end_time ? d.end_time - Date.now() / 1000 : null;
}
function formatRemain(sec) {
  if (sec <= 0) return '終了';
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60);
  if (h >= 48) return `残り${Math.floor(h / 24)}日${h % 24}時間`;
  if (h >= 1) return `残り${h}時間${m}分`;
  return `残り${m}分`;
}

function copyDealText(btnEl, text) {
  const done = () => {
    const original = btnEl.innerHTML;
    btnEl.textContent = 'コピーしました';
    setTimeout(() => { btnEl.innerHTML = original; }, 1500);
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done, () => {});
  }
}

function showResultsView() {
  if (PENDING) { RESULTS = PENDING; PENDING = null; }
  renderResults();
  showView('result');
}

// 「✕ 違う」「✓ 正しい」を押した出品（モデルID|URL）。保存はサーバーの model_feedback.json（この Mac だけ）
const REJECTED = new Set();
const RIGHTED = new Set();
const WRONG_OPEN = {};         // 「違う」の理由を入れている途中のカード（URL → 入力中の文）
function isRejected(d) {
  const r = d.free_info && d.free_info.registered;
  return !!(r && r.id && REJECTED.has(r.id + '|' + d.url));
}
function isRighted(d) {
  const r = d.free_info && d.free_info.registered;
  return !!(r && r.id && RIGHTED.has(r.id + '|' + d.url));
}
function isExcluded(d) {
  const r = d.free_info && d.free_info.registered;
  return !!(r && r.excluded && !isRighted(d));
}
function openWrong(url) {
  if (WRONG_OPEN[url] === undefined) WRONG_OPEN[url] = '';
  renderResults();
  const el = document.querySelector(`[data-wrong-text="${CSS.escape(url)}"]`);
  if (el) el.focus();
}
function feedbackBody(d, r, kind, reason) {
  const ex = r.excluded || {};
  return { kind, model_id: r.id, url: d.url, title: d.title, source: d.source, tier: r.tier, matched: r.matched, found_by: r.found_by,
    image_url: d.image_url || '', reason: reason || '', excluded_by: ex.by || '', excluded_text: ex.text || '' };
}
async function rejectDeal(url) {
  const d = (RESULTS || []).find(x => x.url === url);
  const r = d && d.free_info && d.free_info.registered;
  if (!r) return;
  const reason = String(WRONG_OPEN[url] || '').trim();
  delete WRONG_OPEN[url];
  REJECTED.add(r.id + '|' + url);
  RIGHTED.delete(r.id + '|' + url);
  renderResults();
  try {
    const res = await (await fetch('/api/models/feedback', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(feedbackBody(d, r, 'wrong', reason)) })).json();
    if (res.models && typeof MR !== 'undefined') MR = res.models;
    showToastLine(res.ok ? `「違う」を記録しました（このモデルで ${res.feedback.count}件）。次のリサーチから出しません。` +
      (reason ? '理由から覚えた言葉は、モデル登録の「📚 学習した内容」に出ます（少しかかることがあります）。' : '') : (res.error || '記録できませんでした'), url, r.id);
  } catch (err) { showToastLine('サーバーに接続できないため、記録できませんでした'); }
}
async function rightDeal(url) {
  const d = (RESULTS || []).find(x => x.url === url);
  const r = d && d.free_info && d.free_info.registered;
  if (!r) return;
  const key = r.id + '|' + url;
  if (RIGHTED.has(key)) {          // もう一度押すと取り消し
    RIGHTED.delete(key);
    renderResults();
    try {
      const res = await (await fetch('/api/models/feedback', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model_id: r.id, url, undo: true }) })).json();
      if (res.models && typeof MR !== 'undefined') MR = res.models;
    } catch (err) { /* 次のリサーチで直る */ }
    showToastLine('「正しい」を取り消しました');
    return;
  }
  RIGHTED.add(key);
  renderResults();
  try {
    const res = await (await fetch('/api/models/feedback', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(feedbackBody(d, r, 'right', '')) })).json();
    if (res.models && typeof MR !== 'undefined') MR = res.models;
    showToastLine(res.ok ? (r.excluded ? '「正しい」を記録しました。この外し方は次から使いません。写真もお手本として覚えました。'
      : '「正しい」を記録しました。写真をお手本として覚え、似ている出品を上に出します。') : (res.error || '記録できませんでした'));
  } catch (err) { showToastLine('サーバーに接続できないため、記録できませんでした'); }
}
async function undoReject(url, id) {
  REJECTED.delete(id + '|' + url);
  renderResults();
  try {
    const res = await (await fetch('/api/models/feedback', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model_id: id, url, undo: true }) })).json();
    if (res.models && typeof MR !== 'undefined') MR = res.models;
  } catch (err) { /* 次のリサーチで直る */ }
  showToastLine('取り消しました');
}
function showToastLine(text, url, id) {
  const el = $('rejectLine');
  if (!el) return;
  el.innerHTML = esc(text) + (url ? ` <button type="button" class="ghost-btn ml-small" data-unreject="${esc(url)}" data-mid="${esc(id)}">取り消す</button>` : '');
  el.hidden = false;
  clearTimeout(showToastLine.t);
  showToastLine.t = setTimeout(() => { el.hidden = true; }, 8000);
}

function profitTier(p) { return p >= 10000 ? 'high' : p >= 5000 ? 'mid' : 'low'; }

function renderResults() {
  const s = LAST || {};
  const running = s.state === 'running';
  renderLiveBanner();
  const metaParts = [];
  const stateLabel = { done: '完了', stopped: '途中で中止（ここまでの結果）', error: 'エラー' }[s.state];
  if (running) metaParts.push('リサーチ実行中（ここまでに見つかった商品）');
  if (s.finished_at) metaParts.push(`${s.finished_at.replace('T', ' ').slice(0, 16)} ${stateLabel || ''}`);
  const cs = condSummary(s.conditions);
  if (cs) metaParts.push(`条件：${cs}`);
  $('resultMeta').textContent = metaParts.join('　');

  const allRows = RESULTS.slice();
  // 種類・形・覚えた除外ワードで外した商品は、件数に入れず一番下の「除外した商品」に出す
  const excludedAll = allRows.filter(r => isExcluded(r) && !isRejected(r));
  const all = allRows.filter(r => !isExcluded(r));
  const total = all.reduce((a, r) => a + (Number(r.estimated_profit) || 0), 0);
  const best = all.slice().sort((a, b) => b.estimated_profit - a.estimated_profit)[0];
  const nOver = all.filter(r => r.free_info && r.free_info.registered && r.free_info.registered.tier && r.free_info.registered.over_cap).length;
  const hasTierAll = all.some(r => r.free_info && r.free_info.registered && r.free_info.registered.tier);
  $('summaryTiles').innerHTML = `
    <div class="tile"><div class="tile-label">${hasTierAll ? '仕入れ上限内' : '該当件数'}</div><div class="tile-value">${all.length - nOver}<small>件</small></div>${hasTierAll && nOver ? `<div class="tile-sub">ほかに上限を超えている ${nOver}件</div>` : ''}</div>
    <div class="tile"><div class="tile-label">合計見込み利益</div><div class="tile-value profit">${yen(total)}</div></div>
    <a class="tile tile-best ${best ? '' : 'disabled'}" ${best ? `href="${esc(best.url)}" target="_blank" rel="noopener"` : ''}>
      <div class="tile-label">最高利益の商品</div>
      ${best ? `<div class="tile-value profit">${yen(best.estimated_profit)}</div><div class="tile-sub">${esc(best.brand || '')} ${esc(best.title)}</div>` : '<div class="tile-value">—</div>'}
    </a>`;

  const countBy = key => all.reduce((m, r) => (m[r[key]] = (m[r[key]] || 0) + 1, m), {});
  const srcCounts = countBy('source'), genCounts = countBy('category');
  if (filterSource && !srcCounts[filterSource]) filterSource = '';
  if (filterGenre && !genCounts[filterGenre]) filterGenre = '';
  const chip = (attr, val, label, n, cur) => `<button type="button" class="chip ${cur === val ? 'on' : ''}" ${attr}="${esc(val)}">${esc(label)} <span class="chip-n">${n}</span></button>`;
  const hasTier = all.some(r => r.free_info && r.free_info.registered && r.free_info.registered.tier);
  // 検索ワード・型番の結果は、A/B/C の数を「上限内」だけで数える（下の見出しの件数と同じ。上限を超えている出品は別に数える）
  const isOver = r => !!(r.free_info && r.free_info.registered && r.free_info.registered.over_cap);
  const confCounts = all.reduce((m, r) => { const c = r.free_info && r.free_info.confidence; if (c && !(hasTier && isOver(r))) m[c] = (m[c] || 0) + 1; return m; }, {});
  $('confFilterRow').hidden = !Object.keys(confCounts).length;
  if (filterConf && !confCounts[filterConf]) filterConf = '';
  const confLabel = hasTier ? { 高: 'A 型番一致', 中: 'B モデル名一致', 低: 'C 写真だけ似ている' } : { 高: '写真が一致', 中: '似ている（要確認）', 低: 'その他' };
  $('confFilter').innerHTML = chip('data-fconf', '', 'すべて', all.length, filterConf) +
    ['高', '中', '低'].filter(k => confCounts[k]).map(k => chip('data-fconf', k, confLabel[k], confCounts[k], filterConf)).join('');
  $('sourceFilter').innerHTML = chip('data-fsource', '', 'すべて', all.length, filterSource) +
    Object.keys(srcCounts).map(k => chip('data-fsource', k, `${SOURCE_ICONS[k] || ''} ${SOURCE_LABELS[k] || k}`, srcCounts[k], filterSource)).join('');
  $('genreFilter').innerHTML = chip('data-fgenre', '', 'すべて', all.length, filterGenre) +
    Object.keys(genCounts).map(k => chip('data-fgenre', k, k || 'その他', genCounts[k], filterGenre)).join('');
  document.querySelectorAll('#sortSeg [data-sort]').forEach(b => b.classList.toggle('on', b.dataset.sort === currentSort));

  const items = all
    .filter(r => (!filterSource || r.source === filterSource) && (!filterGenre || r.category === filterGenre)
      && (!filterConf || (r.free_info && r.free_info.confidence === filterConf)) && !isRejected(r))
    .sort((a, b) => {
      if (currentSort === 'tier') {
        const ta = tierKey(a), tb = tierKey(b);
        return ta[0] - tb[0] || tb[1] - ta[1] || b.estimated_profit - a.estimated_profit;
      }
      if (currentSort === 'remain') {
        const ra = remainSeconds(a), rb = remainSeconds(b);
        if (ra === null && rb === null) return b.estimated_profit - a.estimated_profit;
        if (ra === null) return 1;
        if (rb === null) return -1;
        return ra - rb;
      }
      return b.estimated_profit - a.estimated_profit;
    });
  $('countLine').textContent = items.length === all.length ? `${items.length}件を表示中` : `${all.length}件中 ${items.length}件を表示中`;

  const container = $('cardsContainer');
  const exHtml = excludedHtml(excludedAll);
  if (!all.length && running) {
    container.innerHTML = `<div class="empty">
      <div class="empty-icon">⏳</div>
      <div class="empty-title">まだ見つかっていません</div>
      <div class="empty-text">リサーチ中です。見つかりしだい、ここに表示されます。</div></div>`;
    return;
  }
  if (!all.length) {
    container.innerHTML = `<div class="empty">
      <div class="empty-icon">🔎</div>
      <div class="empty-title">同じモデルの出品は見つかりませんでした</div>
      <div class="empty-text">検索ワードを増やす・仕入れ先を増やす・取得件数を増やすと見つかりやすくなります。</div>
      <button type="button" class="primary-btn" onclick="showModels()">モデル登録にもどる</button></div>` + exHtml;
    return;
  }
  if (!items.length) {
    container.innerHTML = '<div class="empty"><div class="empty-title">この絞り込みに当てはまる商品はありません</div></div>' + exHtml;
    return;
  }
  // 検索ワード・型番で探した結果は「一致の強さ」順のとき A / B / C の見出しで分ける
  if (hasTier && currentSort === 'tier') {
    const over = items.filter(d => d.free_info && d.free_info.registered && d.free_info.registered.over_cap);
    const main = items.filter(d => !over.includes(d));
    const mk = tierMarket(items);
    container.innerHTML = (mk ? `<div class="tier-market">💴 ${esc(mk.basis)}</div>` : '') + ['A', 'B', 'C', ''].map(t => {
      const group = main.filter(d => { const r = d.free_info && d.free_info.registered; return ((r && r.tier) || '') === t; });
      if (!group.length) return '';
      const head = TIER_HEADS[t] || ['その他', ''];
      return `<div class="tier-head tier-head-${esc(t || 'X')}"><h3>${esc(head[0])} <span class="tier-count">${group.length}件</span></h3>${head[1] ? `<p>${esc(head[1])}</p>` : ''}</div>` +
        group.map(cardHtml).join('');
    }).join('') + (over.length ? `<details class="over-cap"><summary>上限を超えている <span class="tier-count">${over.length}件</span>
        <small>本体＋送料が仕入れ上限より高い出品（値下げを待つなら参考に）</small></summary>
        <div class="card-grid">${over.map(cardHtml).join('')}</div></details>` : '') + exHtml;
    return;
  }
  container.innerHTML = items.map(cardHtml).join('') + exHtml;
}
// 一番下の折りたたみ「除外した商品（理由つき）」。消さずに残し、間違って外れていたら「正しい」で戻せる
function excludedHtml(list) {
  if (!list.length) return '';
  return `<details class="over-cap excluded-box"><summary>除外した商品（理由つき） <span class="tier-count">${list.length}件</span>
      <small>カテゴリーが違う・種類・形が違う（ベスト・丈など）や、覚えた除外ワードで外した商品。間違って外れていたら「✓ 正しい」を押すと、次から外しません</small></summary>
      <div class="card-grid">${list.map(cardHtml).join('')}</div></details>`;
}

const TIER_HEADS = {
  A: ['A 型番一致', '商品名か説明文の型番が、登録した型番と同じ（年式・色違いも含む）。いちばん確か。'],
  B: ['B モデル名一致', '商品名か説明文にモデル名がある。写真が似ている順。'],
  C: ['C 写真だけ似ている', '型番もモデル名も書かれていないが、写真が似ている。別の商品のこともあるので写真で確かめてください。'],
};
// 仕入れ上限の根拠（モデルが1つだけのときに上に1行出す）
function tierMarket(items) {
  const ms = new Map();
  items.forEach(d => { const r = d.free_info && d.free_info.registered; if (r && r.market) ms.set(r.id, r.market); });
  return ms.size === 1 ? [...ms.values()][0] : null;
}
function capLine(r, d) {
  if (r.cap == null) return '';
  if (r.auction) {
    const end = d.end_time ? new Date(d.end_time * 1000) : null;
    const endText = end ? `　終了 ${end.getMonth() + 1}/${end.getDate()} ${String(end.getHours()).padStart(2, '0')}:${String(end.getMinutes()).padStart(2, '0')}` : '';
    return `<div class="cap-line">入札上限 <b>${yen(r.bid_cap)}</b>（上限 ${yen(r.cap)} から${esc(r.shipping_note || '送料')}を引いた額。今の値段 ${yen(d.purchase_price)}）${endText}</div>`;
  }
  const diff = r.buy_total - r.cap;
  return `<div class="cap-line ${r.over_cap ? 'over' : ''}">本体＋送料 <b>${yen(r.buy_total)}</b>（${esc(r.shipping_note || '')}）　仕入れ上限 ${yen(r.cap)}${r.over_cap ? `　<b>上限を ${yen(diff)} 超えています</b>` : `　あと ${yen(-diff)} 余裕`}</div>`;
}
function tierReason(r) {
  const parts = [];
  if (r.tier === 'A') parts.push(`型番 ${r.matched} が一致${r.matched_in === '説明文' ? '（説明文）' : ''}`);
  else if (r.tier === 'B') parts.push(`${r.matched_in || 'タイトル'}に『${r.matched}』`);
  else parts.push('型番・モデル名の記載なし');
  if (r.similarity != null) parts.push(`写真の似ている度 ${Number(r.similarity).toFixed(2)}`);
  return parts.join('　／　');
}
function tierKey(d) {
  const r = d.free_info && d.free_info.registered;
  const t = r && r.tier ? 'ABC'.indexOf(r.tier) : 3;
  const lr = (r && r.learn) || {};
  // 同じ段階の中では、前に「正しい」にした出品を先に、「違う」の例に似ている出品を後に
  const bonus = (lr.right_before || isRighted(d)) ? 1 : (lr.demoted ? -1 : 0);
  return [t < 0 ? 3 : t, bonus * 10 + ((r && r.similarity) || 0)];
}
function shippingNote(d) {
  if (d.shipping == null) return '';
  if (!d.shipping) return '<div class="pf-note">送料無料</div>';
  return `<div class="pf-note">本体${yen(d.base_price)}＋送料${yen(d.shipping)}${d.postage_estimated ? '（仮）' : ''}</div>`;
}

// カードの一番上に出す「ブランド　モデル名」（どの登録モデルの結果か）。
// 登録データ（MR。model_reg.js が起動時に読む）の表記をそのまま使う。見つからなければ結果に入っている名前で代わりにする
function cardModelLabel(d) {
  const reg = d.free_info && d.free_info.registered;
  const e = reg && reg.id && typeof mrEntries === 'function' ? mrEntries().find(x => x.id === reg.id) : null;
  const first = v => (Array.isArray(v) ? v : [v]).map(x => String(x || '').trim()).find(Boolean) || '';
  const brand = first([e && e.brand, d.brand]);
  const name = first([e && e.name, e && e.query, e && first(e.words), e && first(e.numbers), reg && reg.name, d.category, d.genre]);
  return [brand, name].filter(Boolean).join('　');
}

function cardHtml(d) {
  const srcLabel = SOURCE_LABELS[d.source] || d.source;
  const tier = profitTier(d.estimated_profit);
  const rs = remainSeconds(d);
  let remainBadge = '';
  if (rs !== null) {
    const urgent = rs <= 86400;
    remainBadge = `<span class="badge ${urgent ? 'b-urgent' : 'b-remain'}">⏱ ${d.is_auction ? '' : '即決 '}${formatRemain(rs)}</span>`;
  }
  const searchText = [d.brand, d.model].filter(Boolean).join(' ') || d.keyword;
  // サーバーが作ったメルカリの検索語（mercari_query.py）。無い昔の結果は従来の検索語
  const mq = d.mercari_query && d.mercari_query.keyword ? d.mercari_query : null;
  const mercariText = mq ? mq.keyword : searchText;
  const searchTextAttr = esc(JSON.stringify(mercariText));
  const urlAttr = esc(JSON.stringify(d.url || ''));
  const cats = mq ? (mq.category_ids || []) : [];
  const mercariSearchUrl = `https://jp.mercari.com/search?keyword=${encodeURIComponent(mercariText)}&status=sold_out%7Ctrading&sort=created_time&order=desc&item_types=mercari` +
    (cats.length ? `&category_id=${cats.join(',')}` : '');
  const mercariTitle = `メルカリで『${mercariText}』を売り切れ・新しい順で検索`;
  const reg = d.free_info && d.free_info.registered ? d.free_info.registered : null;
  const outImg = d.image_url ? `<img class="cmp-img" src="${esc(d.image_url)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : '<div class="cmp-img noimg">🏷️</div>';
  const media = !reg ? `<a class="card-media" href="${esc(d.url)}" target="_blank" rel="noopener">${outImg}<span class="media-src">${SOURCE_ICONS[d.source] || ''} ${esc(srcLabel)}</span></a>` : `<div class="cmp-pair">
      <figure class="cmp-fig">${reg && reg.photo ? `<img class="cmp-img" src="/api/models/photo/${encodeURIComponent(reg.photo)}" alt="登録した写真" loading="lazy">` : '<div class="cmp-img noimg">📷</div>'}<figcaption>${reg && String(reg.photo || '').startsWith('L') ? '「正しい」にした写真' : '登録した写真'}</figcaption></figure>
      <a class="cmp-fig" href="${esc(d.url)}" target="_blank" rel="noopener">${outImg}<figcaption>${SOURCE_ICONS[d.source] || ''} ${esc(srcLabel)}の出品</figcaption></a>
    </div>`;
  const modelLabel = cardModelLabel(d);
  return `
  <article class="card${reg ? ' card-cmp' : ''}">
    ${modelLabel ? `<div class="card-model" title="${esc(modelLabel)}">${esc(modelLabel)}</div>` : ''}
    ${media}
    <div class="card-body">
      ${reg ? judgeHtml(d, reg) : ''}
      <div class="profit-box tier-${tier}">
        <div class="profit-label">見込み利益</div>
        <div class="profit-value">+${yen(d.estimated_profit)}</div>
        <div class="profit-roi">利益率 ${esc(d.roi_percent)}%</div>
      </div>
      <div class="price-flow">
        <div class="pf-box"><div class="pf-label">仕入れ${d.shipping != null ? '（送料込）' : ''}</div><div class="pf-value">${yen(d.purchase_price)}</div>${shippingNote(d)}</div>
        <div class="pf-arrow" aria-hidden="true">→</div>
        <div class="pf-box"><div class="pf-label">相場</div><div class="pf-value">${yen(d.reference_price)}</div></div>
      </div>
      <div class="card-badges">
        <span class="badge b-src">${esc(srcLabel)}</span>
        ${d.category ? `<span class="badge b-model">${esc(d.category)}</span>` : ''}
        ${remainBadge}
        ${d.photo_pending ? '<span class="badge b-pending">📷 写真確認待ち</span>' : ''}
        ${d.condition_label && d.condition_label !== '状態不明' && !d.photo_condition ? `<span class="badge b-cond">${esc(d.condition_label)}</span>` : ''}
        ${regBadge(d)}
      </div>
      ${reg ? learnNoteHtml(d, reg) : ''}
      ${reg ? `<div class="cmp-reason mr-tier-${esc(reg.tier || '')}">${esc(reg.tier ? tierReason(reg) : `写真の似ている度 ${Math.round((reg.similarity || 0) * 100)}%（${reg.level === 'weak' ? '似ている・要確認' : '一致'}）`)}</div>${capLine(reg, d)}` : ''}
      ${regInfoHtml(d)}
      ${photoConditionHtml(d)}
      <div class="card-brand">${esc(d.brand || '')}</div>
      <div class="card-title" title="${esc(d.title)}">${esc(d.title)}</div>
      <div class="card-actions">
        <button type="button" class="btn-sub" title="${esc(`検索語『${mercariText}』をコピー`)}" onclick="copyDealText(this, ${searchTextAttr})">📋 コピー</button>
        <a class="btn-sub btn-mercari" href="${esc(mercariSearchUrl)}" title="${esc(mercariTitle)}" target="_blank" rel="noopener noreferrer">メルカリ相場を見る</a>
        <button type="button" class="btn-sub btn-url" title="出品URLをコピー" onclick="copyDealText(this, ${urlAttr})">🔗 URLをコピー</button>
        ${reg && reg.zozo_url ? `<a class="btn-sub btn-zozo" href="${esc(reg.zozo_url)}" target="_blank" rel="noopener noreferrer" title="${esc(`ZOZOUSED（ZOZOTOWNの古着）で『${reg.zozo_word || ''}』を検索（新しいタブ。ツールは ZOZO を取得しません）`)}">ZOZOUSEDで見る</a>` : ''}
        ${reg && reg.zozo_word ? `<a class="btn-sub btn-kind" href="${esc('https://shop.kind.co.jp/search?q=' + encodeURIComponent(reg.zozo_word))}" target="_blank" rel="noopener noreferrer" title="${esc(`KIND（ブランド古着）で『${reg.zozo_word}』を検索（新しいタブ。ツールは KIND を取得しません）`)}">KINDで見る</a>` : ''}
      </div>
      <a class="card-btn" href="${esc(d.url)}" target="_blank" rel="noopener">商品を見る →</a>
    </div>
  </article>`;
}

// 「✓ 正しい」「✕ 違う」（違うは、何が違ったかを任意で書いてから送る）
function judgeHtml(d, reg) {
  const u = esc(d.url);
  if (WRONG_OPEN[d.url] !== undefined) {
    return `<div class="wrong-box">
      <label class="wrong-label" for="wr-${u}">何が違いましたか？<small>（書かなくても送れます）</small></label>
      <textarea class="text-in wrong-text" id="wr-${u}" data-wrong-text="${u}" rows="2" maxlength="200" placeholder="例：ベストだった／丈が長いコート／キッズ用">${esc(WRONG_OPEN[d.url])}</textarea>
      <div class="mark-btns"><button type="button" class="mark-btn reject-btn" data-wrong-send="${u}">✕ 違うとして送る</button>
        <button type="button" class="mark-btn" data-wrong-cancel="${u}">やめる</button></div>
      <div class="wrong-hint">書いた理由から、外す言葉や見分けるポイントを覚えて、次のリサーチで使います。</div>
    </div>`;
  }
  const right = isRighted(d);
  return `<div class="mark-btns judge-btns">
    <button type="button" class="mark-btn right-btn ${right ? 'on' : ''}" data-right="${u}" title="このモデルで合っている。写真をお手本として覚え、似ている出品を上に出します${reg.excluded ? '（この外し方は次から使いません）' : ''}">${right ? '✓ 正しい（記録済み）' : '✓ 正しい'}</button>
    <button type="button" class="mark-btn reject-btn" data-reject="${u}" title="このモデルではない。何が違ったかを書けます（空でもOK）。この画面から消え、次のリサーチからも出しません">✕ 違う</button>
  </div>`;
}
// 学習・種類・形の印（除外した理由・順位を下げた理由・前に「正しい」にした出品）
function learnNoteHtml(d, reg) {
  const out = [];
  if (reg.excluded && !isRighted(d)) out.push(`<div class="learn-note ex">🚫 除外：${esc(reg.excluded.reason)}</div>`);
  const lr = reg.learn || {};
  if (lr.right_before) out.push('<div class="learn-note ok">✓ 前に「正しい」にした商品です</div>');
  if (lr.demoted) out.push(`<div class="learn-note down">⚠ 順位を下げました：${esc(lr.note || '「違う」にした商品に似ています')}</div>`);
  return out.join('');
}

// 一致の強さのバッジ
function regBadge(d) {
  const f = d.free_info;
  const r = f && f.registered;
  if (!r) return '';
  if (r.tier) {
    const tip = { A: '型番が登録した型番（年式違いも含む）と同じ', B: '商品名か説明文にモデル名がある', C: '型番・モデル名は無いが、写真が登録写真に似ている（要確認）' }[r.tier] || '';
    return `<span class="badge conf mr-tier mr-tier-${esc(r.tier)}" title="${esc(tip)}">${esc(r.tier)} ${esc(r.tier_label || '')}</span>`;
  }
  return `<span class="badge conf conf-${esc(f.confidence)}" title="出品の写真と登録した写真の似ている度">${r.level === 'weak' ? '📷 似ている（要確認）' : '📷 写真が一致'}</span>`;
}
// 相場の根拠
function regInfoHtml(d) {
  const f = d.free_info;
  const r = f && f.registered;
  if (!r) return '';
  return `<div class="free-info mr-basis"><div>
      <div class="fi-head">📊 相場の根拠</div>
      <div class="fi-basis">${r.market ? `${esc(r.market.basis)}` : `登録した相場 <b>${yen(r.price)}</b>（自分で入力）に、出品の状態を掛けて計算`}
        ${r.found_by ? `<br><span class="fi-sub">検索した言葉：「${esc(r.found_by)}」</span>` : ''}</div>
      ${(r.tier ? r.tier === 'C' : r.level === 'weak') ? '<div class="fi-note">※ 別のモデルが混ざることがある似かたです。左の登録写真と見比べてください</div>' : ''}
      ${(f.also_on || []).length ? `<div class="fi-sub">同じ商品が他の仕入れ先にも: ${f.also_on.map(a => `<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(SOURCE_LABELS[a.source] || a.source)} ${yen(a.price)}</a>`).join('・')}</div>` : ''}
    </div></div>`;
}

// 写真で傷・汚れ確認（無料・Mac内AI）の判定（写真だけで探すモデルの結果に付くことがある）
const PHOTO_RANK_CLASS = { '新品同様': 'pr-1', '目立った傷なし': 'pr-2', 'やや傷あり': 'pr-3', '傷あり': 'pr-4', '状態悪い': 'pr-5' };
function photoConditionHtml(d) {
  const p = d.photo_condition;
  if (!p || !p.rank) return '';
  const issues = Array.isArray(p.issues) ? p.issues : [];
  const list = issues.length
    ? `<ul class="pc-issues">${issues.map(x => `<li><span class="sev sev-${esc(x.severity)}">${esc(x.severity)}</span>${esc(x.location)}${x.location && x.issue ? 'の' : ''}${esc(x.issue)}</li>`).join('')}</ul>`
    : '<div class="pc-none">写真で傷・汚れは見つかりませんでした</div>';
  return `<div class="photo-cond">
    <div class="pc-head"><span class="badge pc-rank ${PHOTO_RANK_CLASS[p.rank] || ''}">📷 ${esc(p.rank)}</span><span class="pc-conf">確信度 ${esc(p.confidence || '—')}</span></div>
    ${list}
    <div class="pc-note">※ AI による写真の判定です（見落とし・誤判定があります）。必ず写真を自分の目で確認してください。</div>
  </div>`;
}

// 調査中の画面の、写真の読み取り件数
function renderPhotoRead(o, l) {
  const lines = [];
  const ost = (o && o.stats) || {};
  if (o && o.available && ost.targets) lines.push(`🔎 写真のタグから型番を読む：${num(ost.targets)}件中 ${num(ost.adopted)}件で型番が分かりました`);
  const lst = (l && l.stats) || {};
  if (l && lst.inspect_targets) lines.push(`🖥 写真で傷・汚れをチェック：${num(lst.inspect_targets)}件中 ${num(lst.inspected)}件を確認`);
  $('photoStats').hidden = !lines.length;
  if (lines.length) $('photoStats').textContent = lines.join('　');
}

// ── 初期化 ───────────────────────────────────────────────
async function init() {
  try {
    OPTIONS = await (await fetch('/api/options')).json();
  } catch (e) {
    document.querySelector('main').innerHTML = '<div class="empty"><div class="empty-title">サーバーに接続できません</div><div class="empty-text">start.command をダブルクリックして起動してください。</div></div>';
    return;
  }
  try { restoreState(); } catch (e) { console.warn('前回の設定を復元できませんでした', e); }
  await showModels();
  if (!guideHidden()) openGuide();
  let s = null;
  try { s = await (await fetch('/api/status?results=1')).json(); } catch (e) { s = null; }
  if (!s) return;
  // 前の版の探し方（フリーリサーチ・マイブランドなど）の前回結果は、この画面では出さない
  if (s.state !== 'running' && !(s.conditions && s.conditions.mode === 'model')) return;
  LAST = s;
  if (s.state === 'running') {
    RESULTS = s.results || [];
    liveVersionSeen = s.live ? s.live.version : -1;
    showProgress(s);
    showView('progress');
    startPolling();
  } else if (s.state !== 'idle') {
    RESULTS = s.results || [];
    showProgress(s);
  }
  updateNav();
}

// ── 使い方の案内（起動時に表示。「今後は表示しない」で出さない。ヘッダーの「使い方」でいつでも） ─────
// 中身をモデル登録だけに変えたので、キーを v2 にして一度は新しい案内を見てもらう
const GUIDE_HIDE_KEY = 'rieki-guide-hide-v2';
function guideHidden() {
  try { return localStorage.getItem(GUIDE_HIDE_KEY) === '1'; } catch (e) { return false; }
}
let guideLastFocus = null;
function openGuide() {
  guideLastFocus = document.activeElement;
  $('guideHide').checked = guideHidden();
  $('guide').hidden = false;
  $('guideClose').focus();
}
function closeGuide() {
  try {
    if ($('guideHide').checked) localStorage.setItem(GUIDE_HIDE_KEY, '1');
    else localStorage.removeItem(GUIDE_HIDE_KEY);
  } catch (e) { /* 保存できなくても閉じる */ }
  $('guide').hidden = true;
  if (guideLastFocus && guideLastFocus.focus) guideLastFocus.focus();
}
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('guide').hidden) { e.preventDefault(); closeGuide(); } });
$('guide').addEventListener('click', e => { if (e.target === $('guide')) closeGuide(); });

// model_reg.js（後に読み込む）の関数を使うので、読み込みが終わってから始める
window.addEventListener('DOMContentLoaded', init);
