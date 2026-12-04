/* ==========================================================================
   UGI Font · 工作台
   一个任务：把文本排成 32 位透明 text-mask。
   ========================================================================== */
'use strict';

const $ = (id) => document.getElementById(id);
const FAM_RENDER_CAP = 600;      // 一次最多渲染多少个家族分组
const LINE_MAX = 50;             // 输入契约 v1：单行文本 ≤ 50 字
/* 「当前选择字体」没有数量上限：15 只是卡片默认显示行数（见 WF_DISPLAY_ROWS），
   手动加入 / 按 tag 勾选 / 替换建议都不截断，生成张数 = 当前选择字体数。 */

const state = {
  cfg: null,
  page: 'work',
  channel: 'cloud',
  mode: 'smart_tag',
  fonts: [],
  groups: [],
  poolIndex: new Map(),
  open: new Set(),               // 用户手动展开的家族
  qOpen: null,                   // 搜索时临时展开的家族（null = 未计算）
  sel: new Set(),
  work: [],
  manual: new Set(),             // 字库池手动加入的字体：权限最高，自动同步不覆盖
  bad: new Set(),                // 上次任务里加载失败的字体
  running: false,
  selFile: '',          // 预览面板当前选中的结果文件
  paused: false,
  stopping: false,               // 已点「结束」，等服务端收尾：中断按钮立刻复位
  results: [],
  startedAt: 0,
  curIdx: 0,                     // 「当前文本行」对应的文本框行号
  replaceBad: [],                // 本次缺字 / 不可用的字体 value
  replacePool: [],               // 按 tag + 白名单排出的替换候选
  tagPick: null,                 // 「按 tag 勾选」的结果视图：{values:Set, words:[]}
};

let pollTimer = null;
let saveTimer = null;
let busyTag = false;

/* 字库池搜索：名称优先，名称不命中的关键词再走 tag 矢量搜索（OR） */
const searchState = { key: '', values: new Set(), words: [] };
let searchSeq = 0;
let searchTimer = null;

const MODE_HINT = {
  smart_tag: '默认。先用结巴分词提取关键词，再按「智能tag + 指定tag」挑字体；手动加入的字体始终优先保留。',
  random: '把当前选择字体打乱顺序，每次生成不同；手动加入的字体始终优先保留。',
  specified: '全部当前选择字体，顺序不变，每个各出 1 张；手动加入的字体置顶。',
};

const MODE_LABEL = {
  smart_tag: '智能tag', random: '随机', specified: '指定',
};

/* ------------------------------------------------------------------ 工具 */

function clamp(v, lo, hi) { return Math.min(hi, Math.max(lo, v)); }

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

function toast(msg, kind) {
  const t = $('toast');
  t.textContent = msg;
  t.className = 'toast on' + (kind ? ' ' + kind : '');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.className = 'toast'; }, 2400);
}

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  };
  let res;
  try { res = await fetch(path, opt); }
  catch (e) { return { ok: false, error: '无法连接本地服务' }; }
  let data = null;
  try { data = await res.json(); } catch (e) { data = { ok: false, error: '响应不是 JSON' }; }
  if (!res.ok && data && !data.error) data.error = 'HTTP ' + res.status;
  return data;
}

function setSeg(container, active) {
  container.querySelectorAll('button').forEach((b) => {
    const key = b.dataset.channel || b.dataset.mode;
    b.classList.toggle('on', key === active);
  });
}

/* ---- base url / api url 联动 ---------------------------------------- */
function firstBaseUrl(text) {
  return String(text || '').split(/[\r\n,;，；]+/).map((x) => x.trim())
    .filter(Boolean)[0] || '';
}
function derivedListfonts(endpoint) {
  const e = String(endpoint || '').trim();
  if (!e) return '';
  return e.replace(/\/ugi\/?$/, '/listfonts');
}
function syncApiEndpoint() {
  const base = firstBaseUrl($('apiBaseUrls').value);
  const field = $('apiEndpoint');
  if (!field || !base) return;
  // base 现在是站点根；渲染接口在它下面补 /api（用户若已带 /api 也不重复拼）。
  const b = base.replace(/\/+$/, '');
  field.value = (b.endsWith('/api') ? b : b + '/api') + '/ugi';
}

/* ------------------------------------------------------------------ 主 page */

function showPage(name) {
  state.page = ['work', 'param', 'api', 'admin'].indexOf(name) >= 0 ? name : 'work';
  if (state.page === 'admin') unlockAdmin();
  $('mainNav').querySelectorAll('.tab').forEach((b) => {
    b.classList.toggle('on', b.dataset.page === state.page);
  });
  $('pageWork').classList.toggle('on', state.page === 'work');
  $('pageParam').classList.toggle('on', state.page === 'param');
  const apiPage = $('pageApi');
  if (apiPage) apiPage.classList.toggle('on', state.page === 'api');
  const adminPage = $('pageAdmin');
  if (adminPage) adminPage.classList.toggle('on', state.page === 'admin');
  if (state.page === 'admin') loadAdmin();
  if (location.hash !== '#' + state.page) {
    history.replaceState(null, '', '#' + state.page);
  }
}

/* 超级后台：默认隐藏。地址栏加 #admin，或连点左上角 logo 5 次解锁。 */
let adminOpen = false;

function unlockAdmin() {
  adminOpen = true;
  const tab = $('tabAdmin');
  if (tab) tab.hidden = false;
}

/* ------------------------------------------------------------------ 配置 */

function fillForm(cfg) {
  const ta = $('text');
  ta.value = cfg.text || '';
  ta.selectionStart = ta.selectionEnd = 0;   // 首屏「当前文本行」落在第 1 行
  $('smartTag').value = cfg.smart_tag || '';
  $('fontSize').value = cfg.font_size;
  $('maskMargin').value = cfg.mask_margin;
  $('charGap').value = cfg.char_gap ?? 0;
  $('opticalFit').checked = !!cfg.optical_fit;
  if ($('debugApi')) $('debugApi').checked = !!cfg.debug_api;

  const api = cfg.api || {};
  $('apiBaseUrls').value = (api.base_url || firstBaseUrl(api.base_urls) || '').trim();
  $('apiTimeout').value = api.ugi_timeout;
  $('apiOutput').value = api.ugi_output_format === 'b64' ? 'b64' : 'file';
  $('apiEndpoint').value = api.ugi_endpoint || '';
  $('apiStandard').value = api.ugi_standard_url || '';
  syncStandardLink();
  $('apiKey').value = api.ugi_key || '';
  if ($('headerKey')) $('headerKey').value = api.ugi_key || '';
  renderKeyList(api.key_history || []);
  const baseEl = $('apiBaseUrls');
  if (baseEl) baseEl.addEventListener('input', syncApiEndpoint);
  const keyEl = $('apiKey');
  if (keyEl) keyEl.addEventListener('change', () => applyKeyPick(keyEl.value));
  const stdEl = $('apiStandard');
  if (stdEl) stdEl.addEventListener('input', syncStandardLink);

  $('outputDir').value = cfg.output_dir || '';

  // 单一字库池（mtag 授权 ∩ 云端可达）：本地字库已移除
  state.channel = 'cloud';
  state.mode = cfg.font_mode || 'smart_tag';
  if (!MODE_LABEL[state.mode]) state.mode = 'smart_tag';   // 旧配置里的 mixed 已移除，归一到默认
  state.work = (cfg.work_fonts || []).slice();
  state.manual = new Set(Array.isArray(cfg.manual_fonts) ? cfg.manual_fonts : []);
  setSeg($('fontModeSeg'), state.mode);
  $('fontModeLabel').textContent = MODE_LABEL[state.mode] || state.mode;
  $('modeHint').textContent = MODE_HINT[state.mode] || '';

  updateLineInfo();
  markTagLine();          // 初始化不覆盖已保存的 tag，之后由光标切行 / 启动刷新触发
  jobHint();
}

function readForm() {
  const cfg = JSON.parse(JSON.stringify(state.cfg || {}));
  cfg.font_size = clamp(parseInt($('fontSize').value, 10) || 160, 24, 1200);
  cfg.mask_margin = clamp(parseInt($('maskMargin').value, 10) || 0, 0, 16);
  cfg.char_gap = clamp(parseInt($('charGap').value, 10) || 0, 0, 60);
  cfg.optical_fit = $('opticalFit').checked;
  cfg.debug_api = !!($('debugApi') && $('debugApi').checked);
  cfg.channel = state.channel;
  cfg.font_mode = state.mode;
  cfg.smart_tag = $('smartTag').value.trim();
  cfg.text = $('text').value;
  cfg.current_text = currentLine();
  cfg.output_modes = ['single'];            // 只出单行文本
  cfg.work_fonts = state.work.slice();
  cfg.selected_fonts = state.work.slice();
  cfg.manual_fonts = [...state.manual].filter((v) => state.work.includes(v));
  cfg.api = Object.assign({}, cfg.api, {
    ugi_timeout: clamp(parseFloat($('apiTimeout').value) || 40, 5, 180),
    ugi_output_format: $('apiOutput').value === 'b64' ? 'b64' : 'file',
    base_urls: mergedBaseList($('apiBaseUrls').value),
    base_url: firstBaseUrl($('apiBaseUrls').value),
    api_url_new: firstBaseUrl($('apiBaseUrls').value)
      ? firstBaseUrl($('apiBaseUrls').value) + '/newid' : (cfg.api || {}).api_url_new,
    ugi_endpoint: $('apiEndpoint').value.trim(),
    ugi_listfonts: derivedListfonts($('apiEndpoint').value.trim()),
    ugi_standard_url: $('apiStandard').value.trim(),
    standard_urls: mergedStandardList($('apiStandard').value),
    ugi_key: $('apiKey').value.trim(),
  });
  cfg.output_dir = $('outputDir').value.trim();
  return cfg;
}

function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => saveConfig(true), 900);
}

async function saveConfig(silent) {
  const beforeKey = (state.cfg && state.cfg.api && state.cfg.api.ugi_key) || '';
  const cfg = readForm();
  const d = await api('/api/config', { config: cfg });
  if (!d.ok) { toast(d.error || '保存失败', 'bad'); return null; }
  state.cfg = d.config;
  renderDirState(d.dirs);
  const afterKey = (d.config && d.config.api && d.config.api.ugi_key) || '';
  if (beforeKey !== afterKey) {
    // 换 Key：服务端在后台依次同步账号信息 / 额度缓存 / 白名单 / 字库池，
    // 这里轮询几拍把界面与字体池刷到最新。
    setKeyState('Key 已变更，正在同步账号 / 白名单 / 字库池…');
    toast('Key 已变更，后台同步中…', 'ok');
    [1200, 3000, 6000].forEach((ms) => setTimeout(() => {
      refreshIdentityHint();
      loadFonts();
    }, ms));
  } else {
    refreshIdentityHint();
    if (!silent) toast('设置已保存', 'ok');
  }
  return d;
}

/* ---- 换 Key：选完 / 改完立刻同步全部相关部分 -------------------------
   相关部分 = Key 本身 → 账号信息 → 额度缓存 → 白名单 → 字库池 → work_fonts。
   服务端 /api/identity/apply-key 一次做完前四步，字库池在后台重建。 */
async function applyKeyPick(key) {
  const v = String(key || '').trim();
  if (!v) return;
  // 首页顶栏和参数页两个输入框始终显示同一把待应用 Key
  if ($('apiKey')) $('apiKey').value = v;
  if ($('headerKey')) $('headerKey').value = v;
  if (v === state._lastKeyApplied || v === ((state.cfg || {}).api || {}).ugi_key) {
    refreshIdentityHint();
    return;
  }
  setKeyState(`正在切换到 ${maskKey(v)} …（账号 / 额度 / 白名单 / 字库池）`);
  const btn = $('btnClearKey');
  if (btn) btn.disabled = true;
  try {
    const d = await api('/api/identity/apply-key?key=' + encodeURIComponent(v));
    state._lastKeyApplied = v;
    const bad = (d.steps || []).filter((s) => !s.ok);
    const it = d.identity || {};
    if (d.ok) {
      setKeyState(`当前：${it.username || '—'} · ${it.product || '—'} · Key 尾号 ${d.key_tail || v.slice(-6)}`
        + ` · 白名单 ${(d.white_list || {}).count || 0} 套`);
      toast('Key 已切换，相关配置已同步', 'ok');
    } else {
      setKeyState(`切换未完全成功：${bad.map((s) => `${s.name}：${s.detail}`).join('；') || '未知原因'}`);
      toast('Key 切换未完全成功', 'bad');
    }
    const cfgRes = await api('/api/config');
    if (cfgRes && cfgRes.config) { state.cfg = cfgRes.config; fillForm(cfgRes.config); }
    [1200, 3000].forEach((ms) => setTimeout(() => { refreshIdentityHint(); loadFonts(); }, ms));
  } catch (err) {
    setKeyState('切换失败：' + (err.message || err));
    toast('Key 切换失败', 'bad');
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* 顶栏 / API 设置里的身份提示：账号 · 套餐 · Key 尾号 · 白名单套数 */
async function refreshIdentityHint() {
  try {
    const d = await api('/api/identity');
    if (!d || !d.ok) return;
    const it = d.identity || {};
    const tail = d.key_tail || '';
    const wl = d.white_list || {};
    if (tail) {
      setKeyState(`当前：${it.username || '—'} · ${it.product || '—'} · Key 尾号 ${tail} · 白名单 ${wl.count || 0} 套`);
    } else {
      setKeyState('当前：匿名免费额度（无 Key）');
    }
  } catch (err) { /* 提示失败不影响主流程 */ }
}

/* ------------------------------------------------------------------ 文本 */

/* 「当前文本行」= 光标落在文本池的第几行；落在空行时退回到第一个有内容的行 */
function curIndex() {
  const ta = $('text');
  const raw = ta.value || '';
  const arr = raw.split('\n');
  const pos = clamp(ta.selectionStart || 0, 0, raw.length);
  let idx = raw.slice(0, pos).split('\n').length - 1;
  if (!(arr[idx] || '').trim()) {
    const first = arr.findIndex((l) => l.trim());
    if (first >= 0) idx = first;
  }
  return clamp(idx, 0, arr.length - 1);
}

function currentLine() {
  const arr = ($('text').value || '').split('\n');
  return arr[state.curIdx] || '';
}

/* 改「当前文本行」= 改文本池里对应的那一行（t 字段） */
function setLineAt(idx, value) {
  const ta = $('text');
  const arr = (ta.value || '').split('\n');
  while (arr.length <= idx) arr.push('');
  arr[idx] = value;
  ta.value = arr.join('\n');
}

function updateLineInfo() {
  const arr = ($('text').value || '').split('\n');
  const n = arr.filter((l) => l.trim()).length;
  state.curIdx = curIndex();
  $('lineCount').textContent = n ? `第 ${state.curIdx + 1} / ${arr.length} 行` : '空';
  const box = $('curLine');
  const cur = arr[state.curIdx] || '';
  if (document.activeElement !== box) box.value = cur;
  box.title = `第 ${state.curIdx + 1} 行（t）· 当前文本行，可直接编辑，会同步回文本池`;
  updateLenInfo();
  followCurrentLine();     // 光标换行 / 本行内容变化 → 智能 tag 同步变化
}

/* 单行 ≤ 50 字：label 常显当前文本行字数，超限标红 */
function updateLenInfo() {
  const info = $('lenInfo');
  if (!info) return;
  const cur = (currentLine() || '').trim();
  const len = [...cur].length;
  info.textContent = `当前文本行 ${len} / ${LINE_MAX} 字` + (len > LINE_MAX ? ' · 超出，请精简' : '');
  info.classList.toggle('over', len > LINE_MAX);
  const over = ($('text').value || '').split('\n').some((l) => [...l.trim()].length > LINE_MAX);
  $('lineCount').classList.toggle('over', over);
  return len;
}

/* ------------------------------------------- 当前文本行变化 → 智能 tag 同步变化 */

let tagFollowTimer = null;
let lastTagKey = '';
let tagSeq = 0;

/* 记住当前「行号 + 行内容」，用于判断光标是否切到了另一行 / 本行是否被改写 */
function markTagLine() {
  lastTagKey = state.curIdx + '|' + (currentLine() || '').trim();
  clearTimeout(tagFollowTimer);
}

/* 策略下的预计出图张数，与后端 matrix_font_plan 的口径保持一致 */
/* 三种策略都出「当前选择字体」全集（手动加入的必出），区别只在顺序与自动重算 */
function expectedShots() {
  return state.work.length;
}

function followCurrentLine() {
  const line = (currentLine() || '').trim();
  if (!line) return;
  const key = state.curIdx + '|' + line;
  if (key === lastTagKey) return;
  lastTagKey = key;
  clearTimeout(tagFollowTimer);
  tagSeq += 1;
  const seq = tagSeq;
  tagFollowTimer = setTimeout(() => syncTagForLine(line, seq), 280);
}

/* 启动 / 手动「重新识别」时强制按当前文本行刷新一次 */
function refreshTagForCurrentLine() {
  const line = (currentLine() || '').trim();
  if (!line) return Promise.resolve(false);
  markTagLine();
  tagSeq += 1;
  return syncTagForLine(line, tagSeq);
}

async function syncTagForLine(line, seq) {
  let r = null;
  try {
    r = await api('/api/smart-tag', { text: line, topk: 6, follow: true });
  } catch (_) { return false; }
  if (seq !== tagSeq) return false;                 // 已有更新的当前文本行，丢弃过期结果
  if (!r || !r.ok) return false;
  const box = $('smartTag');
  if (document.activeElement === box) return false; // 用户正在手改 tag，不抢输入
  const next = r.smart_tag || '';
  if (box.value === next) return false;
  box.value = next;
  scheduleSave();
  // 智能tag 策略下 tag 变了要连带刷新「当前选择字体」，策略才真正起作用
  if (state.mode === 'smart_tag' && state._workInited) await syncWorkByTag(true);
  return true;
}

/* ------------------------------------------------------------------ 字库池 */

async function loadFonts() {
  const d = await api('/api/fonts');
  if (!d.ok) { $('poolList').innerHTML = '<div class="empty">字库读取失败</div>'; return; }
  state.fonts = d.fonts || [];
  state.poolIndex = new Map(state.fonts.map((f) => [f.value, f]));
  searchState.key = '';
  searchState.values = new Set();
  searchState.words = [];
  renderPool();
  renderWork();
}

/* 重新拉云端字库清单：服务器陆续上线新字体时用。
   拉完轮询 catalog-status 直到就绪再读字库池；不动「当前选择字体」。 */
async function reloadFonts() {
  const btn = $('btnReloadFonts');
  if (btn && btn.disabled) return;
  const label = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = '刷新中…'; }
  try {
    await api('/api/catalog?refresh=1&cloud=1');
    let ready = false;
    for (let i = 0; i < 20; i += 1) {
      await new Promise((r) => setTimeout(r, 1000));
      const d = await api('/api/catalog-status');
      if (d && d.ok) {
        $('pillFonts').textContent = `可用字体总数：${(d.display_fonts ?? d.usable_fonts) || 0}。`;
        if (d.ready) { ready = true; break; }
      }
    }
    await loadFonts();
    await ensureDefaultWork();
    const total = (state.fonts || []).length;
    toast(ready ? `字库已刷新：${total} 款可选` : `刷新超时，保留现有 ${total} 款`, ready ? 'ok' : 'bad');
  } catch (e) {
    toast('刷新失败：' + (e && e.message ? e.message : '网络异常'), 'bad');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = label || '刷新字库'; }
  }
}

/* 家族名去掉数字：ACIDBRANCH1 / ACIDBRANCH7 归到 ACIDBRANCH，CLAY3 / clay4 归到 CLAY
   （文件名里的编号、变体号不参与分家；比较用大小写不敏感，显示保留首次出现的写法） */
function famLabel(f) {
  const raw = f.family || f.stem || f.name || f.value || '未分组';
  const base = raw.replace(/\d+/g, '').replace(/[\s._-]+$/, '').trim();
  return base || raw;
}

function famKey(f) {
  return famLabel(f).toLowerCase();
}

/* 搜索词：空格 / 逗号 / 顿号都算分隔（tag 串统一空格分隔，这里兼容手输） */
function searchWords() {
  // 搜索框不拆英文点：字体名本身常带点（zw.CLAY3_002F）
  return ($('poolSearch').value || '').trim().toLowerCase()
    .split(/[\s,，;；、。·|]+/).filter(Boolean);
}

/* 关键词搜索：字体名 / 文件名 / 家族名 */
function nameHit(f, w) {
  const s = ((f.name || '') + ' ' + (f.value || '') + ' '
    + (f.family || '') + ' ' + (f.stem || '')).toLowerCase();
  return s.includes(w);
}

/* 搜索栏先按名称匹配；名称不命中的关键词，再用 tag 矢量搜索的结果补齐 */
function filteredFonts() {
  if (state.tagPick) {
    return state.fonts.filter((f) => state.tagPick.values.has(f.value));
  }
  const words = searchWords();
  if (!words.length) return state.fonts;
  const tagHits = (searchState.key === words.join(' ') && searchState.values.size)
    ? searchState.values : null;
  return state.fonts.filter((f) => words.some((w) => nameHit(f, w))
    || (tagHits && tagHits.has(f.value)));
}

/* 名称没有命中的关键词 → 后端 tag 语义匹配（矢量搜索），结果并入过滤集 */
async function vectorSearchPool() {
  const words = searchWords();
  const reset = () => {
    if (!searchState.key) return;
    searchState.key = '';
    searchState.values = new Set();
    searchState.words = [];
    renderPool();
  };
  if (!words.length) { reset(); return; }
  const misses = words.filter((w) => w.length >= 2
    && !state.fonts.some((f) => nameHit(f, w)));
  if (!misses.length) { reset(); return; }
  const seq = ++searchSeq;
  const d = await api('/api/font-search', { words: misses, limit: 400 });
  if (seq !== searchSeq) return;
  if (!d || !d.ok) { reset(); return; }
  searchState.key = words.join(' ');
  searchState.values = new Set(d.values || []);
  searchState.words = misses;
  renderPool();
}

/* 按 tag 勾选 = 「矢量搜索 → 结果视图 → 全部勾选」。
   上一版只改 state.sel、列表还是 4700 个字体，勾中的散在里面看不见，
   看起来就像按钮没反应。现在改成：命中的字体单独成一屏（全选），
   点「加入 →」才写进「当前选择字体」。 */
async function pickByTag() {
  const tags = ($('smartTag').value || '').trim() || (currentLine() || '').trim();
  const words = tags.split(/[\s,，;；、。.·|/]+/).filter(Boolean);
  if (!words.length) { toast('先有当前 tag（或当前文本行）', 'bad'); return; }
  const btn = $('btnTagPick');
  const label = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = '搜索中…'; }
  try {
    const d = await api('/api/font-search', { words, tag_only: true, limit: 300 });
    if (!d || !d.ok) { toast((d && d.error) || '矢量搜索失败', 'bad'); return; }
    const vals = (d.values || []).filter((v) => state.poolIndex.has(v));
    if (!vals.length) {
      state.tagPick = null;
      renderPool();
      toast('当前 tag 没有匹配到字体，换个词试试', 'bad');
      return;
    }
    state.tagPick = { values: new Set(vals), words };
    state.sel = new Set(vals);      // 命中即全部勾选
    $('poolSearch').value = '';
    searchState.key = '';
    searchState.values = new Set();
    searchState.words = [];
    state.qOpen = null;
    state.open = new Set();
    vals.forEach((v) => {
      const f = state.poolIndex.get(v);
      if (f) state.open.add(famKey(f));
    });
    renderPool();
    scheduleSave();
    toast(`tag 命中 ${vals.length} 个，已全部勾选 · 点「加入 →」生效`, 'ok');
  } catch (err) {
    toast('矢量搜索失败：' + (err.message || err), 'bad');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = label || '按 tag 勾选'; }
  }
}

/* 退出「按 tag 勾选」的结果视图，回到完整字库池（勾选保留） */
function clearTagPick() {
  if (!state.tagPick) return;
  state.tagPick = null;
  state.qOpen = null;
  renderPool();
}

function buildGroups(rows) {
  const map = new Map();
  rows.forEach((f) => {
    const k = famKey(f);
    if (!map.has(k)) map.set(k, { label: famLabel(f), items: [] });
    map.get(k).items.push(f);
  });
  return [...map.entries()]
    .map(([key, g]) => ({
      key,
      label: g.label,
      fams: new Set(g.items.map((f) => f.family || f.stem || '')).size,
      items: g.items.slice().sort((a, b) => (a.name || '').localeCompare(b.name || '')),
    }))
    .sort((a, b) => a.key.localeCompare(b.key, 'zh'));
}

/* 字库池里始终显示完整文件名（不含目录）：后端 display_font_name 已去目录，
   前端不再剥家族前缀，否则 zw.CLAY3_001F 只剩 001F，认不出是哪款字体。 */
function shortName(f) {
  return fontDisplay(f);
}

/* 字体格式后缀：云端清单的 ext（ttf / otf / zip），名字自带后缀时以名字为准 */
/* 云端 /api/listfonts 只返回字体名：ttf 是「字体名列表」的字段名，不是格式。
   界面只显示字体名本体，不显示目录、也不拼假后缀。
   注意不能叫 fontLabel：文件下方已有一个同名的 value→名字 函数，会互相覆盖。 */
function fontDisplay(f) {
  const raw = String((f && (f.stem || f.name || f.value)) || '');
  /* 兜底：去掉目录前缀（后端已经去掉，这里再兜一层——
     旧缓存 / 手工塞进配置里的字体名可能还带「ugi-fonts/」这种目录） */
  const i = raw.lastIndexOf('/');
  return i >= 0 ? raw.slice(i + 1) : raw;
}

function withExt(name, f) {
  return String(name || '');
}

function updateSelHint() {
  $('selHint').textContent = state.sel.size ? `已勾选 ${state.sel.size} 个` : '未勾选';
}

/* 勾选 ≡ 当前选择字体：已在 work 里的字体在字库池里必须保持勾选 */
function syncSelFromWork() {
  state.work.forEach((v) => state.sel.add(v));
}

/* 整体替换 / 清空「当前选择字体」后，勾选必须严格等于新的 work，
   否则字库池会残留已不属于当前选择的「幽灵勾选」。 */
function resetSelToWork() {
  state.sel = new Set(state.work);
}

/* 手动加入权限最高：
   1) 任何自动同步（按 tag / 切行 / 换策略 / 启动填充）都先算 tag 结果，再叠加手动字体；
   2) 手动字体置顶并优先占位；没有数量上限，不挤掉任何自动字体；
   3) 因此与智能tag 无关的字体也能稳定留在「当前选择字体」里并参与出图。 */
function applyAutoWork(vals, silent, persist, label) {
  const ok = (v) => !!v && (!state.poolIndex || state.poolIndex.has(v));
  const pinned = [...state.manual].filter(ok);
  const seen = new Set(pinned);
  const rest = [];
  (vals || []).forEach((v) => {
    if (!ok(v) || seen.has(v)) return;
    seen.add(v);
    rest.push(v);
  });
  state.work = [...pinned, ...rest];
  state.manual = new Set(pinned);        // 收敛：被白名单挤掉的不留幽灵
  resetSelToWork();
  renderWork(); renderPool(); jobHint();
  if (persist !== false) scheduleSave();
  if (!silent) {
    const tip = pinned.length ? ` · 保留 ${pinned.length} 个手动加入` : '';
    toast(`${label} ${state.work.length} 个字体${tip}`, 'ok');
  }
  return true;
}

function itemRow(f, fullName) {
  const picked = state.sel.has(f.value);
  const row = el('div', 'item' + (picked ? ' picked' : ''));
  const cb = document.createElement('input');
  cb.type = 'checkbox';
  cb.checked = picked;
  cb.addEventListener('change', () => {
    if (cb.checked) {
      state.sel.add(f.value);
    } else {
      state.sel.delete(f.value);
      // 取消已选字体的勾选 = 把它从「当前选择字体」里移除
      const i = state.work.indexOf(f.value);
      if (i >= 0) state.work.splice(i, 1);
      state.manual.delete(f.value);
      state.bad.delete(f.value);
    }
    row.classList.toggle('picked', cb.checked);
    // 单个子项变化时同步所属家族的「全选 / 半选」复选框
    const fam = row.closest('.fam');
    if (fam) {
      const head = fam.querySelector('.fam-head input');
      const boxes = [...fam.querySelectorAll('.fam-body .item input')];
      if (head && boxes.length) {
        const on = boxes.filter((b) => b.checked).length;
        head.checked = on === boxes.length;
        head.indeterminate = on > 0 && on < boxes.length;
      }
    }
    updateSelHint();
    renderWork();
    jobHint();
    scheduleSave();
  });
  row.appendChild(cb);
  const nm = el('span', 'nm', fullName ? fontDisplay(f) : withExt(shortName(f), f));
  nm.title = fontDisplay(f) + (f.size_mb ? ` · ${f.size_mb}M` : '');
  row.appendChild(nm);
  if (f.size_mb) row.appendChild(el('span', 'meta', f.size_mb + 'M'));
  if (state.work.includes(f.value)) row.appendChild(el('span', 'meta', '已选'));
  // 该字体是「矢量搜索（tag 语义）」命中来的，不是名称命中
  if (searchState.key && searchState.values.has(f.value)
      && !searchWords().some((w) => nameHit(f, w))) {
    const t = el('span', 'meta taghit', 'tag');
    t.title = `关键词「${(searchState.words || []).join(' / ')}」经 tag 矢量搜索命中`;
    row.appendChild(t);
  }
  row.addEventListener('click', (ev) => {
    if (ev.target === cb) return;
    cb.checked = !cb.checked;
    cb.dispatchEvent(new Event('change'));
  });
  return row;
}

function famBlock(g, open) {
  const wrap = el('div', 'fam' + (open ? ' open' : ''));
  const head = el('div', 'fam-head');
  head.appendChild(el('span', 'caret', '▶'));

  const body = el('div', 'fam-body');
  // 合并了多个家族时，子项用完整文件名，避免「002F」这种重名看不出来源
  const merged = (g.fams || 1) > 1;
  const fill = () => {
    if (body.dataset.filled) return;
    body.dataset.filled = '1';
    const frag = document.createDocumentFragment();
    g.items.forEach((f) => frag.appendChild(itemRow(f, merged)));
    body.appendChild(frag);
  };
  if (open) fill();

  const cb = document.createElement('input');
  cb.type = 'checkbox';
  const selCount = g.items.filter((f) => state.sel.has(f.value)).length;
  cb.checked = selCount === g.items.length;
  cb.indeterminate = selCount > 0 && selCount < g.items.length;
  cb.addEventListener('click', (ev) => ev.stopPropagation());
  cb.addEventListener('change', () => {
    g.items.forEach((f) => {
      if (cb.checked) {
        state.sel.add(f.value);
      } else {
        state.sel.delete(f.value);
        const i = state.work.indexOf(f.value);
        if (i >= 0) state.work.splice(i, 1);
        state.manual.delete(f.value);
        state.bad.delete(f.value);
      }
    });
    body.querySelectorAll('.item').forEach((row) => {
      const box = row.querySelector('input');
      if (box) box.checked = cb.checked;
      row.classList.toggle('picked', cb.checked);
    });
    cb.indeterminate = false;
    updateSelHint();
    renderWork(); jobHint(); scheduleSave();
  });
  head.appendChild(cb);
  const nm = el('span', 'fam-nm', g.label || g.key);
  nm.title = merged ? `${g.label} · ${g.fams} 个家族合并，共 ${g.items.length} 个字体` : (g.label || g.key);
  head.appendChild(nm);
  head.appendChild(el('span', 'fam-n', '×' + g.items.length));

  head.addEventListener('click', () => {
    const willOpen = !wrap.classList.contains('open');
    if (willOpen) fill();
    wrap.classList.toggle('open', willOpen);
    if (willOpen) state.open.add(g.key); else state.open.delete(g.key);
    if (state.qOpen) {
      if (willOpen) state.qOpen.add(g.key); else state.qOpen.delete(g.key);
    }
  });

  wrap.appendChild(head);
  wrap.appendChild(body);
  return wrap;
}

function renderPool() {
  syncSelFromWork();
  const box = $('poolList');
  const q = ($('poolSearch').value || '').trim();
  const rows = filteredFonts();
  box.innerHTML = '';

  if (!rows.length) {
    const msg = state.tagPick ? 'tag 筛选没有命中字体，点「清除 tag 筛选」回到完整字库池'
      : (q ? '没有匹配的字体' : '字库池没有字体');
    box.appendChild(el('div', 'empty', msg));
    $('poolCount').textContent = '0';
    updateSelHint();
    return;
  }

  state.groups = buildGroups(rows);
  if (!q) state.qOpen = null;
  else if (!state.qOpen) state.qOpen = new Set(state.groups.map((g) => g.key));

  const frag = document.createDocumentFragment();
  state.groups.slice(0, FAM_RENDER_CAP).forEach((g) => {
    if (g.items.length === 1) {
      frag.appendChild(itemRow(g.items[0], true));
    } else {
      const openBySearch = !!q && !!state.qOpen && state.qOpen.has(g.key);
      frag.appendChild(famBlock(g, state.open.has(g.key) || openBySearch));
    }
  });
  box.appendChild(frag);

  if (state.groups.length > FAM_RENDER_CAP) {
    box.appendChild(el('div', 'empty', '仅显示前 ' + FAM_RENDER_CAP + ' 个组，可用搜索缩小范围'));
  }

  const words = searchWords();
  const tagHit = (words.length && searchState.key === words.join(' '))
    ? rows.filter((f) => searchState.values.has(f.value)
      && !words.some((w) => nameHit(f, w))).length
    : 0;
  const pickClear = $('btnTagPickClear');
  if (state.tagPick) {
    // 「按 tag 勾选」的结果视图：只显示命中项，全部已勾选
    $('poolCount').textContent = `tag 勾选 · ${rows.length} 个`;
    $('poolCount').title = `tag 筛选：${(state.tagPick.words || []).join(' / ') || '—'}`
      + '；点「清除 tag 筛选」回到完整字库池';
    if (pickClear) pickClear.hidden = false;
  } else {
    $('poolCount').textContent = `${state.groups.length} 组 · ${rows.length} 个`
      + (tagHit ? ` · tag ${tagHit}` : '');
    $('poolCount').title = tagHit
      ? `其中 ${tagHit} 个来自 tag 矢量搜索：${(searchState.words || []).join(' / ')}`
      : '当前字库池结果';
    if (pickClear) pickClear.hidden = true;
  }
  updateSelHint();
}

function renderWork() {
  const box = $('wfList');
  box.innerHTML = '';
  state.work = state.work.filter((v, i, a) => a.indexOf(v) === i);
  syncSelFromWork();
  $('wfCount').textContent = state.work.length;
  if (!state.work.length) {
    box.appendChild(el('div', 'empty', '还没有选字体：左侧勾选后点「加入 →」'));
    return;
  }
  state.work.forEach((val, i) => {
    const f = state.poolIndex.get(val);
    const bad = state.bad.has(val);
    const row = el('div', 'item');
    const nm = el('span', 'nm', f ? fontDisplay(f) : withExt(val, null));
    if (f) nm.title = f.value;
    else { nm.title = '不在当前字库池内，刷新字库或重新选一款'; nm.style.opacity = .62; }
    row.appendChild(nm);
    if (state.manual.has(val)) {
      const pin = el('span', 'meta pin', '手动');
      pin.title = '字库池手动加入 · 权限最高：按 tag 勾选 / 光标切行 / 换策略都不会移除';
      row.appendChild(pin);
    }
    if (bad) {
      row.appendChild(el('span', 'meta bad', '缺字/不可用'));
      const sw = el('span', 'swap', '换');
      sw.title = '按 tag + 白名单给这个字体找替换';
      sw.addEventListener('click', (ev) => {
        ev.stopPropagation();
        suggestReplacements([val]);
      });
      row.appendChild(sw);
    }
    else if (!f) row.appendChild(el('span', 'meta', '不在当前字库'));
    const x = el('span', 'x', '×');
    x.title = '移除';
    x.addEventListener('click', (ev) => {
      ev.stopPropagation();
      state.work.splice(i, 1);
      state.sel.delete(val);
      state.manual.delete(val);
      state.bad.delete(val);
      renderWork(); renderPool(); jobHint(); scheduleSave();
    });
    row.appendChild(x);
    box.appendChild(row);
  });
}

/* ------------------------------------------- 用量：剩余时间 / 可用次数 / 升级提醒 */

/* 平台下发的「周期标识」：优先 URL 查询参数（平台打开 Skill 时带上），
   其次本地缓存。Skill 只比较它是否变化，不感知支付动作、不判断租期到期。 */
function cycleMarker() {
  try {
    const p = new URLSearchParams(location.search);
    const q = p.get('cycle') || p.get('CycleEndTime') || p.get('cycle_end') || '';
    if (q) { localStorage.setItem('ugi_cycle', q); return q; }
  } catch (e) { /* location 不可用时忽略 */ }
  try { return localStorage.getItem('ugi_cycle') || ''; } catch (e) { return ''; }
}

function fmtTs(t) {
  const n = Number(t);
  if (!n || !isFinite(n)) return '—';
  const d = new Date(n * 1000);
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function applyUsage(u) {
  if (!u) return;
  state.usage = u;
  // 产品名：由服务端按 mtag 授权清单自动定档后下发，显示在 logo 右侧
  const brand = $('brandName');
  const pname = (u.tier && u.tier.display_name) || '';
  if (brand) {
    brand.textContent = 'ugi-font';
    const t = u.tier || {};
    brand.title = [
      t.position ? `${t.position} · ${u.tag || ''}` : (u.tag || ''),
      t.library ? `字库 ${t.library} 款` : '',
      '注册送免费卡 · 商用按字体数目 / 包月在 z-w.vip 开通',
      t.monthly_cap ? `月上限 ${t.monthly_cap} 张` : '',
    ].filter(Boolean).join(' · ');
    document.title = 'ugi-font' + ' · 标题字 text-mask';
  }
  const cap = Number(u.cap || 0);
  const used = Number(u.used || 0);
  const remain = Math.max(0, cap - used);
  const isApi = !!u.api_mode;
  const days = (u.days_left === undefined || u.days_left === null) ? '—' : u.days_left;
  const totalDays = Number(u.period_days || 30);
  const timePill = $('pillTime');
  if (timePill) {
    if (isApi) {
      timePill.textContent = '剩余时间：长期有效（按次计费）';
      timePill.title = '按次模式：没有包月到期时间，也不按自然月倒计时；可用次数以服务端剩余次数为准。';
    } else {
      const src = u.days_left_source;
      const basis = src === 'cycle'
        ? `按包月档开通的到期时间计算`
        : (src === 'register'
          ? `免费卡自领卡日起算 30 天（第 ${totalDays} 天）`
          : `按本月剩余天数计算`);
      const longTerm = Number(days) > 3650;
      timePill.textContent = longTerm ? '剩余时间：长期' : `剩余时间：${days} / ${totalDays} 天`;
      const ends = u.period_end ? `\n本周期结束：${fmtTs(u.period_end)}` : '';
      timePill.title = `${basis}\n本周期首次：${fmtTs(u.first_ts)}\n最近出图：${fmtTs(u.last_active)}${ends}`;
    }
  }
  const q = $('pillQuota');
  if (q) {
    if (isApi) {
      const left = Number(u.count_quota || 0);
      q.textContent = `可用次数：${left} 次（按次计费）`;
      q.className = 'pill ' + (left <= 0 ? 'bad' : 'dim');
    } else {
      q.textContent = `可用次数：${remain} / ${cap} 张`;
      q.className = 'pill ' + (u.over_limit ? 'bad' : (u.near_limit ? 'warn' : 'dim'));
    }
  }
  const tip = $('upgradeTip');
  const txt = $('upgradeText');
  const lvl = u.level || (u.over_limit ? 'blocked' : (u.near_limit ? 'near' : 'ok'));
  const show = lvl === 'near' || lvl === 'over' || lvl === 'blocked';
  if (tip) tip.hidden = !show;
  if (show && txt) {
    const head = lvl === 'blocked' ? '额度已用尽'
      : (lvl === 'over' ? '已超月上限' : '接近月上限');
    txt.innerHTML = `<b>${head}</b> · ${u.message || ''}`
      + `（${u.tag || ''} · 已用 ${used}/${cap} 张 · 商用请到 z-w.vip 按字体数目 / 包月开通）`;
  }
  const sync = u.sync || u.cycle_sync;
  if (sync && sync.changed) {
    toast(sync.reason === 'activated' ? '包月档已同步：用量已重置'
                                      : '已检测到新包月周期：用量已重置', 'ok');
  }
}

async function pollUsage() {
  const m = cycleMarker();
  const d = await api('/api/usage' + (m ? '?cycle=' + encodeURIComponent(m) : ''));
  if (d && d.ok !== false) applyUsage(d);
}

/* ------------------------------------------- 白名单约束 + 默认当前文本行匹配 */

/* 过滤掉不在白名单（state.poolIndex）内的当前选择字体：不显示、不参与计算 */
function sanitizeWork() {
  if (!Array.isArray(state.work) || !state.poolIndex) return 0;
  const before = state.work.length;
  state.work = state.work.filter((v) => state.poolIndex.has(v));
  state.manual = new Set([...state.manual].filter((v) => state.poolIndex.has(v)));
  if (state.work.length !== before) resetSelToWork();
  return before - state.work.length;
}

/* 用「当前文本行」匹配到的字体填充当前选择字体（只保留白名单内） */
async function initWorkFromCurrentLine(silent, persist) {
  const line = (currentLine() || '').trim();
  let tags = line;
  if (line) {
    // 用当前文本行文本做智能 tag 识别，而不是沿用上次保存的 smart_tag
    const st = await api('/api/smart-tag', { text: line, topk: 6, follow: true });
    if (st && st.ok && st.smart_tag) tags = st.smart_tag;
  } else {
    tags = ($('smartTag').value || '').trim();
  }
  if (!tags || !String(tags).trim()) return false;
  const d = await api('/api/work-fonts', {
    tags: tags, top_n: (state.cfg && state.cfg.tag_top_n) || 5,
  });
  if (!d.ok || !d.work_fonts || !d.work_fonts.length) {
    if (!silent) toast('没匹配到字体，换个 tag 试试', 'bad');
    return false;
  }
  // 先按当前文本行的 tag 出结果，再叠加手动加入的字体（手动权限最高）
  return applyAutoWork(d.work_fonts, silent, persist, '已按当前文本行同步');
}

/* 目录就绪后：刷新白名单字体 → 默认按当前文本行匹配填充 → 过滤非白名单 */
async function ensureDefaultWork() {
  if (state._workInited) return;
  state._workInited = true;
  await loadFonts();
  const auto = !(state.cfg && state.cfg.auto_work_fonts === false);
  // 默认：启动即用「当前文本行匹配字体」填充（auto_work_fonts 关闭时尊重已保存选择）
  if (auto && await initWorkFromCurrentLine(true, false)) return;
  sanitizeWork();
  renderWork(); jobHint();
}

/* ------------------------------------------------------------------ 智能 tag */

/* 字库池搜索栏的 tag 快捷标签：点一下即以该 tag 做矢量搜索 */
async function loadPoolTags() {
  const box = $('poolTags');
  if (!box || box.dataset.loaded) return;
  box.dataset.loaded = '1';
  const d = await api('/api/tag-pools');
  if (!d || !d.ok) { box.hidden = true; return; }
  // 中文 tag 优先（英文描述性 tag 对中文用户没意义）
  const cn = (d.cloud || []).filter((t) => t.lang !== 'en');
  const rows = (cn.length >= 6 ? cn : (d.cloud || []));
  rows.slice(0, 12).forEach((t) => {
    const name = String(t.tag || '').trim();
    if (!name) return;
    const c = el('span', 'chip', name);
    c.title = `${name} · 约 ${t.count || 0} 套字体；点一下填入「当前 tag」并按 tag 勾选`;
    c.addEventListener('click', () => {
      $('smartTag').value = name;
      $('smartTag').dispatchEvent(new Event('input'));
      pickByTag();
    });
    box.appendChild(c);
  });
  if (!box.children.length) box.hidden = true;
}

/* ------------------------------------------------------------------ 超级后台 */

/* 隐含 api 只在 #admin 页面调用；普通页面不做任何请求，也不渲染入口。 */
const NEWID_FIELDS = [
  ['id', 'ID'], ['uid', 'UID'], ['username', '测试账号'], ['password', '密码'],
  ['key', '免费版测试 Key'], ['product', '套餐'], ['level', '档位'],
  ['free_quota', '免费额度'], ['base_url', '服务端入口'], ['created_at', '创建时间'],
];

let adminData = null;
let newIdBundle = null;

async function loadAdmin() {
  const d = await api('/api/admin/hidden');
  if (!d || !d.ok) { toast('超级后台数据读取失败', 'bad'); return; }
  adminData = d;
  $('adminBase').textContent = d.base_url || '—';
  renderAdminAssets(d.assets || {});
  renderHiddenApis(d.apis || []);
  const ident = d.identity || {};
  if (ident.username || ident.key) {
    newIdBundle = ident;
    renderNewIdTable(ident, '当前身份（来自 config.json，密码为上次领取时保存的值）');
  }
}

function fmtAdminTime(v) {
  const n = Number(v);
  if (!n || String(v).length < 10) return v;
  const d = new Date(n * 1000);
  const pad = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} `
    + `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function renderNewIdTable(data, note) {
  const tb = $('newIdTable').querySelector('tbody');
  tb.innerHTML = '';
  NEWID_FIELDS.forEach(([k, label]) => {
    const v = data[k];
    if (v === undefined || v === null || v === '') return;
    const tr = document.createElement('tr');
    tr.appendChild(el('td', '', label));
    tr.appendChild(el('td', '', k === 'created_at' || k === 'fetched_at'
      ? String(fmtAdminTime(v)) : String(v)));
    tb.appendChild(tr);
  });
  if (!tb.children.length) {
    tb.innerHTML = '<tr><td colspan="2" class="muted">尚未领取</td></tr>';
  }
  $('newIdHint').textContent = note || '';
  $('btnCopyId').disabled = !newIdBundle;
  if (!data.__test) $('btnNewIdApply').disabled = false;
}

async function fetchNewId(apply) {
  const btn = apply ? $('btnNewIdApply') : $('btnNewId');
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = apply ? '写入中…' : '领取中…';
  try {
    const d = await api('/api/admin/hidden-api', {
      name: 'newid', apply: !!apply, remark: 'UGI 超级后台 · 新人套装',
    });
    if (!d || !d.ok) { toast((d && d.error) || '领取失败', 'bad'); return; }
    newIdBundle = d.data || {};
    renderNewIdTable(newIdBundle,
      `${apply ? '已写入当前身份 · ' : ''}${d.ms}ms · ${d.url || ''}`);
    if (apply) {
      $('btnNewIdApply').disabled = true;
      await loadConfig();
      await loadFonts();
      toast('新人套装已套用：Key / 白名单 / 字库池已更新', 'ok');
    } else {
      toast('新人套装已创建，点「写入当前身份」即可套用', 'ok');
    }
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
}

function renderHiddenApis(apis) {
  const box = $('hiddenApis');
  box.innerHTML = '';
  if (!apis.length) {
    box.appendChild(el('div', 'empty', '没有读到隐含 api 定义'));
    return;
  }
  apis.forEach((a) => {
    const card = el('div', 'admin-api');
    const head = el('div', 'aa-head');
    head.appendChild(el('b', '', a.title || a.name));
    head.appendChild(el('span', 'tag', a.method || 'GET'));
    head.appendChild(el('span', 'grow'));
    const btn = el('button', 'btn ghost sm', '测试');
    btn.addEventListener('click', () => testHiddenApi(a.name));
    head.appendChild(btn);
    card.appendChild(head);
    card.appendChild(el('div', 'aa-url', a.url || ''));
    if (a.params && a.params.length) {
      card.appendChild(el('div', 'muted', '参数：' + a.params.join('；')));
    }
    if (a.desc) card.appendChild(el('div', 'muted', a.desc));
    box.appendChild(card);
  });
}

async function testHiddenApi(name) {
  const ta = $('hiddenResp');
  ta.value = '请求中…';
  const d = await api('/api/admin/hidden-api', { name });
  ta.value = JSON.stringify(d, null, 2);
  if (!d || !d.ok) toast((d && d.error) || '测试失败', 'bad');
  else toast(`${name} 测试通过 · ${d.ms}ms`, 'ok');
}

async function copyNewIdBundle() {
  if (!newIdBundle) return;
  const lines = NEWID_FIELDS
    .filter(([k]) => newIdBundle[k] !== undefined && newIdBundle[k] !== '')
    .map(([k, label]) => `${label}: ${newIdBundle[k]}`);
  try {
    await navigator.clipboard.writeText(lines.join('\n'));
    toast('套装已复制到剪贴板', 'ok');
  } catch (e) {
    toast('复制失败，请手动选中表格内容', 'bad');
  }
}

function renderAdminAssets(a) {
  const box = $('adminAssets');
  box.innerHTML = '';
  [['logo 图', a.logo, '/assets/ugi-logo-512.jpg'],
   ['mtag 字库（json 压缩包）', a.mtag, ''],
   ['当前用户白名单', a.whitelist, '/assets/whitelist_usr.json']].forEach(([label, info, url]) => {
    if (!info) return;
    const row = el('div', 'admin-asset');
    row.appendChild(el('b', '', label));
    row.appendChild(el('span', 'muted path', info.path || ''));
    const meta = [info.exists ? `${info.size_kb} KB` : '文件缺失'];
    if (info.count) meta.push(`${info.count} 条`);
    row.appendChild(el('span', 'tag', meta.join(' · ')));
    const link = document.createElement('a');
    link.className = 'btn ghost sm';
    link.textContent = '打开';
    link.href = url || (info.url || '#');
    link.target = '_blank';
    link.rel = 'noreferrer noopener';
    row.appendChild(link);
    box.appendChild(row);
  });
  box.appendChild(el('div', 'muted',
    '云端清单只返回字体名（不提供格式字段）'
    + `；白名单 ${adminData ? adminData.whitelist_count || 0 : 0} 套`));
}

async function loadTagPresets() {
  const d = await api('/api/tag-presets');
  const box = $('tagPresets');
  box.innerHTML = '';
  if (!d.ok) return;
  (d.presets || []).forEach((p) => {
    // 「赛博霓虹 · 科技海报」这类预设名按点号拆成两个独立 chip，
    // 点哪片就按哪片搜索（与 tag 快捷标签行为一致）。
    const parts = String(p.name || '').split(/[·。．.]+/).map((x) => x.trim()).filter(Boolean);
    (parts.length ? parts : [String(p.name || '')]).forEach((part) => {
      const c = el('span', 'chip', part);
      c.title = `${part}｜${p.hint || p.text}（点一下填入当前 tag 并按 tag 勾选）`;
      c.addEventListener('click', () => {
        $('smartTag').value = part;
        $('smartTag').dispatchEvent(new Event('input'));
        pickByTag();
      });
      box.appendChild(c);
    });
  });
}

async function autoTag() {
  const text = currentLine() || $('text').value;
  if (!text.trim()) { toast('先输入文本', 'bad'); return; }
  const r = await api('/api/smart-tag', { text: text, topk: 6, follow: true });
  if (!r.ok) { toast(r.error || '识别失败', 'bad'); return; }
  $('smartTag').value = r.smart_tag || '';
  tagSeq += 1;                 // 让在途的自动跟随结果失效，不用旧 tag 覆盖本次识别
  markTagLine();
  toast('智能tag：' + (r.smart_tag || '（空）'), 'ok');
  scheduleSave();
  if (state.mode === 'smart_tag' && state._workInited) await syncWorkByTag(true);
}

async function syncWorkByTag(silent) {
  const tags = $('smartTag').value.trim() || currentLine();
  const d = await api('/api/work-fonts', {
    tags: tags, top_n: (state.cfg && state.cfg.tag_top_n) || 5,
  });
  if (!d.ok || !d.work_fonts || !d.work_fonts.length) {
    if (!silent) toast('没匹配到字体，换个 tag 试试', 'bad');
    return false;
  }
  // 只保留授权白名单 ∩ 云端可达的字体；先按 tag 出结果，再叠加手动加入的字体
  return applyAutoWork(d.work_fonts, silent, true, '已按当前 tag 重选');
}

/* --------------------------------------------- 缺字 / 不可用字体 → 替换建议（tag + 白名单） */

function fontLabel(v) {
  const f = state.poolIndex.get(v);
  return f ? (f.stem || f.name || v) : v;
}

/* 缺字 / 不可用字体定位：优先用后端结构化的 failed_fonts（准确的字体 value），
   老版本服务或异常路径再退回从 skipped / errors 文本里模糊推断。 */
function resolveBadValues(s) {
  const hit = [];
  (Array.isArray(s.failed_fonts) ? s.failed_fonts : []).forEach((v) => {
    if (state.work.includes(v)) { hit.push(v); return; }
    if (!v || String(v).length < 4) return;      // 过短片段不做模糊匹配，避免误伤
    const near = state.work.find((w) => w === v || w.endsWith(v) || v.endsWith(w)
      || (v.length >= 8 && (w.includes(v) || v.includes(w))));
    if (near && !hit.includes(near)) hit.push(near);
  });
  if (hit.length) return hit;
  return resolveBadFromText(s.skipped, s.errors);
}

/* skipped / errors 里可能是字体名、文件名或 value，尽量映射回 work 的 value */
function resolveBadFromText(skipped, errors) {
  const raw = [...(skipped || []), ...(errors || [])]
    .map((x) => String(x || '').trim()).filter(Boolean);
  const found = new Set();
  raw.forEach((s) => {
    if (state.work.includes(s)) { found.add(s); return; }
    if (s.length < 3) return;               // 过短的片段不做模糊匹配，避免误伤
    state.work.forEach((v) => {
      const label = fontLabel(v);
      if (s.includes(v) || v.includes(s) || s.includes(label) || label.includes(s)) found.add(v);
    });
  });
  return [...found];
}

function hideReplaceTip() {
  $('replaceTip').hidden = true;
  state.replaceBad = [];
  state.replacePool = [];
}

/* 用「智能 tag + 指定 tag」向 /api/work-fonts 取排序结果，再按白名单池过滤 */
async function suggestReplacements(badVals) {
  const bad = (badVals || []).filter((v) => state.work.includes(v));
  state.replaceBad = bad;
  const tip = $('replaceTip');
  const list = $('replaceList');
  tip.hidden = false;
  $('replaceTitle').textContent = bad.length
    ? `${bad.length} 个字体缺字 / 不可用 → 替换建议`
    : '生成未全部成功 → 按 tag 推荐可替换字体';
  $('btnReplaceAll').hidden = !bad.length;
  list.innerHTML = '<span class="rt-empty">正在按 tag + 白名单匹配…</span>';

  const tags = ($('smartTag').value || '').trim() || (currentLine() || '').trim();
  const d = await api('/api/work-fonts', { tags: tags, top_n: 24 });
  const rows = d.records || [];
  const byValue = new Map(rows.map((r) => [String(r.value || ''), r]));
  const vals = d.work_fonts || rows.map((r) => r.value);
  const taken = new Set([...state.replaceBad, ...state.work]);
  const cand = [];
  vals.forEach((v) => {
    // 只保留授权白名单（当前字库池）内、且未被选中 / 未出问题的字体
    if (!v || taken.has(v) || !state.poolIndex.has(v)) return;
    const rec = byValue.get(v) || {};
    cand.push({ value: v, label: fontLabel(v), tags: rec.tags || '' });
    taken.add(v);
  });
  state.replacePool = cand.slice(0, 8);

  list.innerHTML = '';
  if (!state.replacePool.length) {
    list.appendChild(el('span', 'rt-empty',
      '白名单内没有可替换的字体；试试改「当前 tag」或点「按 tag 勾选」'));
    return;
  }
  state.replacePool.forEach((c) => {
    const chip = el('button', 'rt-chip', c.label);
    chip.title = `${c.value}` + (c.tags ? ` · tag: ${c.tags}` : '')
      + (bad.length ? `\n替换：${bad.map(fontLabel).join('、')}` : '\n点选加入当前选择字体');
    chip.addEventListener('click', () => applyReplacement([c.value]));
    list.appendChild(chip);
  });
}

/* 点选一个候选：有坏字体就等量替换一个，没有就直接加入 */
function applyReplacement(values) {
  const bad = state.replaceBad.slice(0, values.length);
  bad.forEach((v) => {
    state.work = state.work.filter((x) => x !== v);
    state.sel.delete(v);
    state.manual.delete(v);
    state.bad.delete(v);
  });
  values.forEach((v) => {
    if (!state.work.includes(v)) state.work.push(v);
    state.manual.add(v);          // 用户点选加入 = 手动加入，后续 tag 同步不覆盖
    state.sel.add(v);
  });
  // 与后端出图顺序一致：手动加入的字体置顶（无数量上限）
  const pins = state.work.filter((v) => state.manual.has(v));
  const autos = state.work.filter((v) => !state.manual.has(v));
  state.work = [...pins, ...autos];
  state.replaceBad = state.replaceBad.slice(values.length);
  if (!state.replaceBad.length) hideReplaceTip();
  else $('replaceTitle').textContent = `${state.replaceBad.length} 个字体缺字 / 不可用 → 替换建议`;
  renderWork(); renderPool(); jobHint(); scheduleSave();
  toast(bad.length ? `已替换 ${bad.length} 个字体` : '已加入当前选择字体', 'ok');
}

/* ------------------------------------------------------------------ 渲染 */

function jobHint() {
  const wf = state.work.length;
  const cur = (currentLine() || '').trim();
  const shots = expectedShots();
  const short = cur.length > 12 ? cur.slice(0, 12) + '…' : cur;
  const hint = !wf ? '还没选字体'
    : (cur ? `当前文本行「${short}」· ${MODE_LABEL[state.mode] || state.mode} → 预计 ${shots} 张`
           : '当前文本行为空');
  $('jobHint').textContent = hint;
  $('jobHint').title = hint + `（当前选择 ${wf} 个字体）`;
}

async function render() {
  // 按钮被 setButtons 判为可点（已点「结束」进入收尾、或轮询超过 10s 没确认）时，
  // render() 也必须放行去调 /api/render；否则界面看着能点、点了却只弹「任务进行中」，
  // 就是「生成结束后再点生成没反应」。判据与 setButtons 完全一致。
  const stale = state.running && state.lastPollAt
    && (Date.now() - state.lastPollAt) > 10000;
  if (state.running && !state.stopping && !stale) { toast('任务进行中', 'bad'); return; }
  if (!state.work.length) { toast('先选字体并「加入 →」', 'bad'); return; }
  // 只出「当前文本行」× 字体策略给出的字体序列
  const cur = (currentLine() || '').trim();
  if (!cur) { toast('当前文本行为空：请在文本池里输入或选中一行', 'bad'); return; }
  if ([...cur].length > LINE_MAX) {
    toast(`当前文本行 ${[...cur].length} 字，超出单行 ${LINE_MAX} 字上限，请精简`, 'bad');
    return;
  }
  hideReplaceTip();
  const cfg = readForm();
  if (!await saveConfig(true)) return;
  state.results = [];
  $('results').innerHTML = '';
  $('logs').textContent = '';
  $('bar').style.width = '0%';
  $('stateText').textContent = '正在启动任务…';
  const d = await api('/api/render', { text: cur, options: cfg,
                                      render_matrix: true, cycle: cycleMarker() });
  if (!d.ok) {
    const e = d.error || '启动失败';
    // 把拒绝原因落到日志框并自动切到「运行日志」，避免“日志为空、不知道为什么没出图”。
    const lb = $('logs');
    if (lb) lb.textContent = `[${new Date().toLocaleTimeString()}] 生成被拒：${e}`;
    const rt = $('runTabs');
    if (rt) {
      const logTab = rt.querySelector('.tab[data-rtab="log"]');
      if (logTab) logTab.click();
    }
    toast(e, 'bad');
    if (d.usage) applyUsage(d.usage);
    $('stateText').textContent = e;
    return;
  }
  if (d.usage) applyUsage(d.usage);
  if (d.cycle_sync && d.cycle_sync.changed) {
    toast(d.cycle_sync.reason === 'activated' ? '包月档已同步：用量已重置'
                                              : '已检测到新包月周期：用量已重置', 'ok');
    pollUsage();
  }
  if (d.reminder) toast(d.reminder, (d.usage && d.usage.over_limit) ? 'bad' : 'ok');
  state.running = true;
  state.paused = false;
  state.stopping = false;
  state.startedAt = Date.now();
  state.lastPollAt = Date.now();
  setButtons();
  $('stateText').textContent = `运行中 · ${MODE_LABEL[state.mode] || state.mode} · 预计 ${d.total} 张`
    + (d.font_mode_note ? ` · ${d.font_mode_note}` : '');
  startPoll();
}

function setButtons() {
  // 已点「结束」后任务进入收尾：中断/继续立即失效并复位，不必等最后一张图跑完
  const live = state.running && !state.stopping;
  const stale = state.running && state.lastPollAt
    && (Date.now() - state.lastPollAt) > 10000;
  // 生成按钮与 render() 的放行判据保持一致：正在收尾（已点「结束」）或轮询超时
  // 时也允许点，后端 /api/render 会直接接管旧任务，避免「结束后生成按钮一直灰着＝没反应」。
  $('btnRender').disabled = state.running && !state.stopping && !stale;
  $('btnPause').disabled = !live;
  $('btnStop').disabled = !live;
  $('btnPause').textContent = (live && state.paused) ? '继续' : '中断';
  $('btnPause').classList.toggle('on', live && state.paused);
  $('stateTag').textContent = !state.running ? '空闲'
    : (state.stopping ? '正在结束' : (state.paused ? '已中断' : '运行中'));
}

function startPoll() {
  clearTimeout(pollTimer);
  let fails = 0;                 // 连续失败次数：服务端卡住 / 报错时用来兜底
  const tick = async () => {
    let s = null;
    try {
      s = await api('/api/state');
    } catch (err) {
      s = null;
    }
    if (!s || !s.ok) {
      fails += 1;
      if (fails >= 3) {
        // 连续 3 次拿不到状态：别让按钮永远卡在「生成中」，
        // 界面先复位，用户可以直接重来（真在跑的服务端会继续跑，不冲突）
        state.running = false;
        state.paused = false;
        state.stopping = false;
        setButtons();
        $('stateText').textContent = '与本地服务失联，界面已复位；可重新生成或刷新页面';
        toast('本地服务无响应，已复位按钮', 'bad');
        return;
      }
      pollTimer = setTimeout(tick, 900);
      return;
    }
    fails = 0;
    state.lastPollAt = Date.now();
    try {
      applyState(s);
    } catch (err) {
      // 单个字段异常不能把整个轮询链断掉
      console && console.warn && console.warn('applyState', err);
    }
    if (s.status === 'running') {
      pollTimer = setTimeout(tick, 550);
    } else {
      state.running = false;
      state.paused = false;
      state.stopping = false;
      setButtons();
      // 授权/额度类失败：不是「缺字」，给明确原因，别再走「替换建议」（那张那张都会同样 403/429）。
      if (s.auth_error) {
        hideReplaceTip();
        if (s.usage) applyUsage(s.usage);
        $('stateText').textContent = s.auth_error;
        toast(s.auth_error, 'bad');
        if (!s.usage) pollUsage();
        return;
      }
      const bad = resolveBadValues(s);
      if (bad.length) { state.bad = new Set(bad); renderWork(); }
      if (bad.length || (s.errors || []).length) suggestReplacements(bad);
      else hideReplaceTip();
      // 服务端把用量快照随状态一起下发：结束的这一拍就能刷新次数/剩余时间，
      // 不用等下一次 /api/usage（否则会读到记账前的旧值）
      if (s.usage) applyUsage(s.usage);
      $('stateText').textContent = summaryText(s);
      const n = (s.results || []).length;
      const u = s.usage;
      const quota = u ? ` · 本月已用 ${u.used || 0}/${u.cap || 0} 张` : '';
      if (s.status === 'stopped') toast(`已结束 · 已出 ${n} 张${quota}`, 'warn');
      else if (s.status === 'done') toast(`生成完成 ${n} 张${quota}`, 'ok');
      else if (s.status === 'error') toast(s.last_error || '任务出错', 'bad');
      if (!s.usage) pollUsage();
    }
  };
  tick();
}

function summaryText(s) {
  if (s.auth_error) return s.auth_error;
  const label = { done: '完成', stopped: '已结束', error: '出错', idle: '空闲' }[s.status] || s.status;
  const skipped = s.skipped || [];
  const badCount = (s.failed_fonts || []).length || skipped.length;
  return `${label} · 成功 ${(s.results || []).length} 张`
    + ((s.errors || []).length ? ` · 失败 ${s.errors.length} 条` : '')
    + (badCount ? ` · ${badCount} 个字体缺字/不可用` : '')
    + (s.elapsed ? ` · ${s.elapsed}s` : '');
}

/* 刷新页面后把服务端上一次任务的结果接回来（正在跑就继续轮询） */
async function restoreState() {
  let s = null;
  try { s = await api('/api/state'); } catch (_) { return; }
  if (!s || !s.ok) return;
  if (s.status === 'running') {
    state.running = true;
    state.stopping = !!s.stopping;
    state.paused = !!s.paused;
    setButtons();
    applyState(s);
    startPoll();
    return;
  }
  if (!(s.results || []).length && !(s.logs || []).length) return;
  applyState(s);
  const bad = resolveBadValues(s);
  if (bad.length) { state.bad = new Set(bad); renderWork(); }
  $('stateText').textContent = summaryText(s);
  $('stateTag').textContent = { done: '完成', stopped: '已结束', error: '出错' }[s.status] || '空闲';
}

function applyState(s) {
  const pct = s.total ? Math.round((s.done / s.total) * 100) : 0;
  $('bar').style.width = pct + '%';
  if (s.status === 'running') {
    $('stateText').textContent = `${s.done} / ${s.total} · ${s.current || ''}`;
    state.paused = !!s.paused;
    // 本地已点「结束」时不再被在途的旧响应改回去，避免按钮闪一下又变回可用
    state.stopping = state.stopping || !!s.stopping;
    setButtons();
  }
  if (s.usage && s.usage.used !== undefined) applyUsage(s.usage);
  if (s.results) {
    const sig = (a) => a.length + ':' + (a[0] ? a[0].file : '') + ':' + (a.length ? a[a.length - 1].file : '');
    if (sig(s.results) !== sig(state.results)) {
      state.results = s.results;
      renderResults();
    }
  }
  if (s.logs && s.logs.length) {
    $('logs').textContent = s.logs.join('\n');
    $('logs').scrollTop = $('logs').scrollHeight;
  }
}

function resultThumb(r) {
  const t = el('div', 'thumb');
  const img = document.createElement('img');
  img.loading = 'lazy';
  img.src = '/api/preview?file=' + encodeURIComponent(r.file) + '&t=' + (r.bytes || 0);
  img.alt = r.text || '';
  t.appendChild(img);
  t.appendChild(el('div', 'cap', `${r.width}×${r.height}`));
  t.title = `${r.text}\n${r.font}\n留边 ${r.mask_margin}px · 光学校正 ×${r.optical}`
    + (r.api_cmd ? `\n${r.api_cmd}` : '');
  t.addEventListener('click', () => selectResult(r, t));
  t.addEventListener('dblclick', () => openLightbox(r));
  if (state.selFile && r.file === state.selFile) t.classList.add('on');
  return t;
}

function renderResults() {
  const box = $('results');
  if (!box) return;
  box.innerHTML = '';
  const cnt = $('resultCount');
  if (cnt) cnt.textContent = state.results.length ? `${state.results.length} 张` : '';
  const tcnt = $('tabResultCount');
  if (tcnt) tcnt.textContent = String(state.results.length);
  if (!state.results.length) {
    box.appendChild(el('div', 'empty', '生成后在这里预览'));
    return;
  }
  state.results.slice().reverse().forEach((r) => box.appendChild(resultThumb(r)));
  // 有新结果就自动预览最新一张（不算用户手动选过的那张）
  if (!state.selFile || !state.results.some((r) => r.file === state.selFile)) {
    const first = state.results[state.results.length - 1];
    selectResult(first, box.querySelector('.thumb'));
  } else {
    const cur = state.results.find((r) => r.file === state.selFile);
    if (cur) selectResult(cur, box.querySelector('.thumb.on'));
  }
}

function selectResult(r, node) {
  if (!r) return;
  state.selFile = r.file;
  const img = $('previewImg');
  const empty = $('previewEmpty');
  if (img) {
    img.hidden = false;
    img.src = '/api/preview?file=' + encodeURIComponent(r.file) + '&t=' + (r.bytes || 0);
    img.alt = r.text || '';
  }
  if (empty) empty.hidden = true;
  const meta = $('previewMeta');
  if (meta) {
    meta.textContent = `${r.text || ''} · ${r.font || ''} · ${r.width}×${r.height} · 留边 ${r.mask_margin}px`;
  }
  const box = $('results');
  if (box) box.querySelectorAll('.thumb').forEach((n) => n.classList.remove('on'));
  if (node) node.classList.add('on');
}

function openLightbox(r) {
  $('lbImg').src = '/api/preview?file=' + encodeURIComponent(r.file);
  $('lbInfo').textContent = `${r.text} · ${r.font} · ${r.width}×${r.height} · 留边 ${r.mask_margin}px`;
  $('lightbox').classList.add('on');
}

/* ------------------------------------------------------------------ 目录 / 探测 */

function renderDirState(dirs) {
  if (!dirs) return;
  const o = dirs.output_dir || {};
  const fmt = (d) => (d.exists ? (d.writable ? '可写' : '只读') : '不存在');
  $('dirState').textContent = `输出目录 ${fmt(o)}（字库池走 UGI-API 云通道）`;
}

async function probe() {
  $('probeInfo').textContent = '正在请求云接口…';
  $('probeInfo').style.color = '';
  const cfg = readForm();
  const d = await api('/api/probe', {
    endpoint: cfg.api.ugi_endpoint, key: cfg.api.ugi_key, size: cfg.font_size,
    timeout: cfg.api.ugi_timeout, text: '中华大字库',
  });
  if (!d.ok) {
    $('probeInfo').textContent = '失败：' + (d.error || '未知错误');
    $('probeInfo').style.color = 'var(--bad)';
    toast('云接口测试失败', 'bad');
    return;
  }
  $('probeInfo').textContent = `正常 · ${d.text || '中华大字库'} · ${d.font} · ${d.width}×${d.height}`;
  toast('云接口可用', 'ok');
}

/* ------------------------------------------------------------------ 事件绑定 */

/* 演示站 / 标准参考站：输入框改了就同步到右侧「打开」热链接 */
function syncStandardLink() {
  const a = $('linkStandard');
  if (!a) return;
  const url = ($('apiStandard').value || '').trim() || 'http://z-w.vip';
  a.href = url;
  a.title = url;
}

/* 只是「卡片默认显示 15 行」的量高基准，不是字体数量上限：
   选中的字体多于 15 个时全部保留并出图，列表内部滚动即可。 */
const WF_DISPLAY_ROWS = 15;

function fitBand(force) {
  const band = $('listBand');
  const card = document.querySelector('.workgrid .wf');
  const list = $('wfList');
  if (!band || !card || !list) return;
  const probe = el('div', 'item', '字');
  probe.style.cssText = 'position:absolute;left:-9999px;top:0;visibility:hidden';
  list.appendChild(probe);
  const rowH = probe.getBoundingClientRect().height || 19;
  probe.remove();
  const chrome = Math.max(0, card.getBoundingClientRect().height - list.getBoundingClientRect().height);
  let saved = 0;
  try { saved = Number(localStorage.getItem('ugi.bandH2')) || 0; } catch (_) { saved = 0; }
  const manual = saved >= 220 && !force;
  // 默认按 15 行量高（仅显示）；窗口装不下时按 86vh 收敛（最少 6 行）；人手调过就沿用记录的高度
  const room = Math.floor((window.innerHeight * 0.86 - chrome) / (rowH || 30));
  const rows = Math.max(6, Math.min(WF_DISPLAY_ROWS, room > 0 ? room : WF_DISPLAY_ROWS));
  band.style.height = Math.round(manual ? saved : chrome + rowH * rows + 2) + 'px';
}

/* 等高带拖拽手柄 */
/* 顶栏高度 → CSS 变量，让主 tab 条精确吸顶在顶栏下方（顶栏换行时也同步） */
function syncTopHeight() {
  const top = document.querySelector('.top');
  if (!top) return;
  document.documentElement.style.setProperty('--topH',
    Math.round(top.getBoundingClientRect().height) + 'px');
}

function bindBandSplit() {
  const band = $('listBand');
  const split = $('bandSplit');
  let saved = 0;
  try { saved = Number(localStorage.getItem('ugi.bandH2')) || 0; } catch (_) { saved = 0; }
  if (saved >= 220) band.style.height = saved + 'px';

  split.addEventListener('pointerdown', (ev) => {
    ev.preventDefault();
    split.setPointerCapture(ev.pointerId);
    split.classList.add('dragging');
    const startY = ev.clientY;
    const startH = band.getBoundingClientRect().height;
    const maxH = Math.round(window.innerHeight * 0.78);
    $('wfList').style.minHeight = '0px';

    const onMove = (e) => {
      const h = Math.min(maxH, Math.max(200, startH + e.clientY - startY));
      band.style.height = h + 'px';
    };
    const onUp = () => {
      split.classList.remove('dragging');
      split.removeEventListener('pointermove', onMove);
      split.removeEventListener('pointerup', onUp);
      split.removeEventListener('pointercancel', onUp);
      try {
        localStorage.setItem('ugi.bandH2', String(Math.round(band.getBoundingClientRect().height)));
      } catch (_) { /* 隐私模式忽略 */ }
    };
    split.addEventListener('pointermove', onMove);
    split.addEventListener('pointerup', onUp);
    split.addEventListener('pointercancel', onUp);
  });
}

function mergedBaseList(picked) {
  const cur = String(picked || '').trim();
  const all = Array.isArray(state.baseAll) ? state.baseAll.slice() : [];
  const out = [];
  [cur, ...all].forEach((u) => {
    const v = String(u || '').trim().replace(/\/+$/, '');
    if (v && out.indexOf(v) < 0) out.push(v);
  });
  return out.join('\n');
}

async function loadBases(force) {
  const st = $('baseState');
  const input = $('apiBaseUrls');
  const btn = $('btnProbeBase');
  if (!input) return;
  if (btn) { btn.disabled = true; btn.textContent = '探测中…'; }
  if (st) st.textContent = '正在并发探测所有入口…';
  try {
    const d = await api('/api/bases');
    const rows = d.bases || [];
    state.baseRows = rows;
    state.baseAll = rows.map((r) => r.url);
    const current = String(input.value || '').trim().replace(/\/+$/, '');
    const curRow = rows.find((r) => r.url === current);
    if (!current || (curRow && !curRow.ok)) {
      const pick = d.suggest || current;
      if (pick) input.value = pick;
      syncApiEndpoint();
    }
    const okCount = rows.filter((r) => r.ok).length;
    if (st) {
      st.textContent = okCount
        ? `可用 ${okCount}/${rows.length} 个入口；当前：${input.value || '未选'}`
        : `全部 ${rows.length} 个入口暂不可用，先保留当前配置`;
    }
  } catch (err) {
    if (st) st.textContent = `探测失败：${err.message || err}`;
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '探测'; }
  }
}

/* ---- 通用「可编辑下拉」：点 ▾ 永远展开全部候选项 ---------------------
   <datalist> 在输入框已有值时只显示匹配项，用户会以为只有一条；
   这里自己画弹层，展开时无条件渲染全部，并带上「可用 / 延时」标注。 */
function setupCombo(wrapId, inputId, itemsFn, onPick) {
  const wrap = $(wrapId);
  const input = $(inputId);
  if (!wrap || !input) return null;
  const btn = wrap.querySelector('.combo-btn');
  const pop = wrap.querySelector('.combo-pop');
  if (!btn || !pop) return null;

  function render(keyword) {
    const items = (itemsFn() || []).filter((i) => String(i && i.value || '').trim());
    const q = String(keyword || '').trim().toLowerCase();
    const list = q
      ? items.filter((i) => i.value.toLowerCase().includes(q)
        || String(i.meta || '').toLowerCase().includes(q))
      : items;
    pop.innerHTML = list.length
      ? list.map((i) => `<div class="combo-item${i.value === input.value ? ' on' : ''}"
            data-v="${esc(i.value)}">
            <span class="ci-v">${esc(i.value)}</span>
            <span class="ci-m${i.ok === false ? ' bad' : ''}">${esc(i.meta || '')}</span>
          </div>`).join('')
      : '<div class="combo-empty">暂无候选（先点「探测」）</div>';
  }

  function open() {
    render('');                 // 展开时永远显示全部
    pop.hidden = false;
    wrap.classList.add('open');
  }
  function close() {
    pop.hidden = true;
    wrap.classList.remove('open');
  }

  btn.addEventListener('click', (ev) => {
    ev.preventDefault();
    if (pop.hidden) open(); else close();
  });
  input.addEventListener('focus', open);
  input.addEventListener('input', () => { render(input.value); pop.hidden = false; });
  pop.addEventListener('mousedown', (ev) => {
    const item = ev.target.closest('.combo-item');
    if (!item) return;
    ev.preventDefault();
    input.value = item.dataset.v;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    close();
    if (onPick) onPick(item.dataset.v);
  });
  document.addEventListener('click', (ev) => {
    if (!wrap.contains(ev.target)) close();
  });
  return { render, open, close };
}

function baseItems() {
  const rows = Array.isArray(state.baseRows) ? state.baseRows : [];
  if (!rows.length) {
    return (state.baseAll || []).map((u) => ({ value: u, meta: '未探测' }));
  }
  return rows.map((r) => ({
    value: r.url, ok: r.ok,
    meta: `${r.ok ? '可用' : '不可用'} ${r.ms}ms`,
  }));
}

function standardItems() {
  const rows = Array.isArray(state.standardRows) ? state.standardRows : [];
  if (!rows.length) {
    return (state.standardAll || []).map((u) => ({ value: u, meta: '未探测' }));
  }
  return rows.map((r) => ({
    value: r.url, ok: r.ok,
    meta: `${r.ok ? '可用' : '不可用'} ${r.ms}ms`,
  }));
}

function keyItems() {
  const hist = (state.cfg && state.cfg.api && state.cfg.api.key_history) || [];
  return hist.filter((k) => String(k || '').trim())
    .map((k) => ({ value: k, ok: true, meta: maskKey(k) }));
}

/* ---- 演示站：可编辑下拉 + 自动探测 ---------------------------------- */
function mergedStandardList(picked) {
  const cur = String(picked || '').trim();
  const all = Array.isArray(state.standardAll) ? state.standardAll.slice() : [];
  const out = [];
  [cur, ...all].forEach((u) => {
    const v = String(u || '').trim().replace(/\/+$/, '');
    if (v && out.indexOf(v) < 0) out.push(v);
  });
  return out.join('\n');
}

async function loadStandards(force) {
  const st = $('standardState');
  const input = $('apiStandard');
  const btn = $('btnProbeStandard');
  if (!input) return;
  if (btn) { btn.disabled = true; btn.textContent = '探测中…'; }
  if (st) st.textContent = '正在并发探测演示站…';
  try {
    const d = await api('/api/standards');
    const rows = d.sites || [];
    state.standardRows = rows;
    state.standardAll = rows.map((r) => r.url);
    const cur = String(input.value || '').trim().replace(/\/+$/, '');
    const curRow = rows.find((r) => r.url === cur);
    if (!cur || (curRow && !curRow.ok)) {
      const pick = d.suggest || cur;
      if (pick) input.value = pick;
    }
    syncStandardLink();
    const okCount = rows.filter((r) => r.ok).length;
    if (st) {
      st.textContent = okCount
        ? `可用 ${okCount}/${rows.length} 个演示站；当前：${input.value || '未选'}`
        : `全部 ${rows.length} 个演示站暂不可用，先保留当前配置`;
    }
  } catch (err) {
    if (st) st.textContent = `探测失败：${err.message || err}`;
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '探测'; }
  }
}

/* ---- 授权 Key：可编辑下拉 + 清除（全链路同步） ---------------------- */
function maskKey(k) {
  const v = String(k || '');
  if (v.length <= 16) return v;
  return v.slice(0, 10) + '…' + v.slice(-6);
}

function renderKeyList(history) {
  const dl = $('keyList');
  if (!dl) return;
  const rows = (history || []).filter((k) => String(k || '').trim());
  dl.innerHTML = rows.map((k) => {
    const m = maskKey(k);
    return `<option value="${k}" label="${m}">${m}</option>`;
  }).join('');
}

async function clearKey() {
  const cur = String($('apiKey').value || '').trim();
  const ask = cur
    ? `清除当前 Key（${maskKey(cur)}）？\n会同时清空白名单，并重新领取一套免费身份。`
    : '当前没有 Key。要重新领取一套免费身份吗？';
  if (!window.confirm(ask)) return;
  const btn = $('btnClearKey');
  if (btn) { btn.disabled = true; btn.textContent = '处理中…'; }
  try {
    const d = await api('/api/identity/clear-key');
    if (!d.ok) { toast(d.error || '清除失败', 'bad'); return; }
    const cfgRes = await api('/api/config');
    if (cfgRes && cfgRes.config) { state.cfg = cfgRes.config; fillForm(cfgRes.config); }
    await loadFonts();
    const ident = d.identity || {};
    if (d.reissued && ident.username) {
      setKeyState(`已清除并重新领取身份：${ident.username}（Key 尾号 ${String(ident.key || '').slice(-6)}）`);
      toast('已重新领取免费身份', 'ok');
    } else {
      setKeyState('已清除 Key，当前按匿名免费额度出图');
      toast('Key 已清除', 'ok');
    }
  } catch (err) {
    toast('清除失败：' + (err.message || err), 'bad');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '清除'; }
  }
}

function setKeyState(text) {
  const el = $('keyState');
  if (el) el.textContent = text;
}

/* ---------------------------------------------------------------- API 说明 */

function esc(v) {
  return String(v == null ? '' : v)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/* ------------------------------------------------------------------ 后台 API Check */
async function loadCheckInventory(force) {
  if (state._checkLoaded && !force) return;
  const tb = $('checkTable').querySelector('tbody');
  tb.innerHTML = '<tr><td colspan="7" class="muted">读取中…</td></tr>';
  try {
    const d = await api('/api/admin/api-check');
    state._checkItems = d.items || [];
    renderCheckRows(state._checkItems, null);
    const groups = d.groups || {};
    const parts = Object.keys(groups).map((g) => `${g} ${groups[g]}`);
    $('checkSummary').textContent = `共 ${d.count || 0} 项 · ${parts.join(' / ')}`;
    state._checkLoaded = true;
  } catch (err) {
    tb.innerHTML = `<tr><td colspan="7" class="muted">读取失败：${esc(err.message || err)}</td></tr>`;
  }
}

function _checkKey(g, n) { return (g || '') + '|' + (n || ''); }

function renderCheckRows(items, checks) {
  const tb = $('checkTable').querySelector('tbody');
  if (!items || !items.length) {
    tb.innerHTML = '<tr><td colspan="7" class="muted">没有读到清单</td></tr>';
    return;
  }
  const byKey = {};
  (checks || []).forEach((c) => { byKey[_checkKey(c.group, c.name)] = c; });
  if (!state._checkResults) state._checkResults = {};
  (checks || []).forEach((c) => { state._checkResults[_checkKey(c.group, c.name)] = c; });
  const res = state._checkResults;
  tb.innerHTML = items.map((it) => {
    const k = _checkKey(it.group, it.name);
    const c = res[k];
    let flag = '<span class="muted">未验证</span>';
    if (c) {
      flag = c.skipped
        ? `<span class="muted" title="${esc(c.detail)}">跳过</span>`
        : (c.ok
          ? `<span class="tag-ok" title="${esc(c.detail)}">通过 ${c.ms || 0}ms</span>`
          : `<span class="tag-bad" title="${esc(c.detail)}">失败</span>`);
    }
    const cmd = c ? (c.cmd || '') : '';
    return `<tr>
      <td>${esc(it.group || '')}</td>
      <td>${esc(it.name || '')}</td>
      <td><code>${esc(it.method || '')}</code></td>
      <td><code title="${esc(cmd)}">${esc(it.path || '')}</code></td>
      <td>${esc(it.params || '')}${it.desc && it.group === '配置参数' ? ' ' + esc(it.desc) : ''}</td>
      <td>${flag}</td>
      <td><button class="btn ghost sm" data-check-g="${esc(it.group || '')}" data-check-n="${esc(it.name || '')}">验证</button></td>
    </tr>`;
  }).join('');
}

function _appendLog(text) {
  const box = $('checkLog');
  if (!box) return;
  box.value = (box.value ? box.value + '\n' : '') + text;
  box.scrollTop = box.scrollHeight;
}

async function runCheckOne(group, name) {
  const btn = document.querySelector(`button[data-check-g="${group}"][data-check-n="${name}"]`);
  if (btn) { btn.disabled = true; btn.textContent = '验证中…'; }
  _appendLog(`\n>>> 单行验证：${group} / ${name}（真实执行，含副作用项）`);
  try {
    const d = await api('/api/admin/api-check/verify-one', { group, name });
    if (!state._checkResults) state._checkResults = {};
    state._checkResults[_checkKey(group, name)] = d;
    renderCheckRows(state._checkItems || [], Object.values(state._checkResults));
    _appendLog(d.log || `[${d.ok ? 'PASS' : 'FAIL'}] ${d.detail || ''}`);
    toast(d.ok ? '验证通过' : '验证失败', d.ok ? 'ok' : 'bad');
  } catch (err) {
    _appendLog(`[ERR] ${err.message || err}`);
    toast('验证请求失败', 'bad');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '验证'; }
  }
}

async function runCheckAll() {
  const btn = $('btnCheckAll');
  btn.disabled = true;
  btn.textContent = '验证中…';
  const box = $('checkLog');
  if (box) box.value = '';
  _appendLog('==== 全部验证开始（逐条真实执行）====');
  try {
    const d = await api('/api/admin/api-check/verify', {});
    state._checkResults = {};
    (d.checks || []).forEach((c) => { state._checkResults[_checkKey(c.group, c.name)] = c; });
    renderCheckRows(state._checkItems || [], d.checks || []);
    $('checkSummary').textContent = `验证完成：${d.passed || 0}/${d.total || 0} 通过`
      + (d.failed ? ` · ${d.failed} 项失败` : '') + (d.skipped ? ` · ${d.skipped} 项跳过` : '');
    _appendLog(d.log || '');
    _appendLog(`==== 结束：${d.passed}/${d.total} 通过，${d.failed} 失败，${d.skipped} 跳过 ====`);
    toast(d.failed ? `全部验证：${d.failed} 项失败` : '全部验证通过', d.failed ? 'bad' : 'ok');
  } catch (err) {
    _appendLog(`[ERR] ${err.message || err}`);
    toast('验证请求失败', 'bad');
  } finally {
    btn.disabled = false;
    btn.textContent = '全部验证';
  }
}

function renderApiRows(list) {
  const tb = $('apiTable').querySelector('tbody');
  if (!list || !list.length) {
    tb.innerHTML = '<tr><td colspan="5" class="muted">没有读到接口清单</td></tr>';
    return;
  }
  tb.innerHTML = list.map((a) => `<tr>
      <td>${esc(a.name || '')}</td>
      <td><code>${esc(a.method || '')}</code></td>
      <td><code>${esc(a.path || '')}</code></td>
      <td>${esc(a.params || '')}</td>
      <td>${esc(a.desc || '')}</td>
    </tr>`).join('');
}

async function loadApis(force) {
  if (state._apiLoaded && !force) return;
  const tb = $('apiTable').querySelector('tbody');
  tb.innerHTML = '<tr><td colspan="5" class="muted">读取中…</td></tr>';
  try {
    const d = await api('/api/apis');
    renderApiRows(d.apis || []);
    const base = d.base_url || '';
    const extra = (d.base_urls || []).length > 1 ? `（共 ${d.base_urls.length} 个备用入口）` : '';
    $('apiBaseInfo').textContent = base ? `当前入口：${base}${extra}` : '当前入口：未探测';
    state._apiLoaded = true;
  } catch (err) {
    tb.innerHTML = `<tr><td colspan="5" class="muted">读取失败：${esc(err.message || err)}</td></tr>`;
  }
}

function renderTestRows(checks) {
  const tb = $('testTable').querySelector('tbody');
  if (!checks || !checks.length) {
    tb.innerHTML = '<tr><td colspan="4" class="muted">没有结果</td></tr>';
    return;
  }
    tb.innerHTML = checks.map((c) => `<tr>
      <td>${esc(c.name)}</td>
      <td class="${c.ok ? 'tag-ok' : 'tag-bad'}">${c.ok ? '通过' : '失败'}</td>
      <td>${c.ms} ms</td>
      <td>${esc(c.detail)}${c.debug ? `<details class="selftest-debug"><summary>debug</summary><pre>${esc(c.debug)}</pre></details>` : ''}</td>
    </tr>`).join('');
}

async function runSelftest() {
  const btn = $('btnSelftest');
  const tb = $('testTable').querySelector('tbody');
  btn.disabled = true;
  btn.textContent = '测试中…';
  tb.innerHTML = '<tr><td colspan="4" class="muted">正在依次验证：入口 → 白名单 → 额度 → 渲染…</td></tr>';
  try {
    const d = await api('/api/selftest');
    renderTestRows(d.checks || []);
    const bad = (d.checks || []).filter((c) => !c.ok).length;
    $('testHint').textContent = bad
      ? `${d.checks.length - bad}/${d.checks.length} 通过，${bad} 项失败——看上表「详情」列。`
      : `全部 ${d.checks.length} 项通过。`;
    toast(bad ? `集成测试：${bad} 项失败` : '集成测试全部通过', bad ? 'bad' : 'ok');
  } catch (err) {
    tb.innerHTML = `<tr><td colspan="4" class="muted">测试失败：${esc(err.message || err)}</td></tr>`;
    toast('集成测试请求失败', 'bad');
  } finally {
    btn.disabled = false;
    btn.textContent = '集成测试';
  }
}

function bind() {
  // 主 page
  $('mainNav').addEventListener('click', (ev) => {
    const b = ev.target.closest('button[data-page]');
    if (b) { showPage(b.dataset.page); if (b.dataset.page === 'api') loadApis(); }
  });
  window.addEventListener('hashchange', () => showPage(location.hash.replace('#', '')));

  bindBandSplit();
  const reloadApis = $('btnReloadApis');
  if (reloadApis) reloadApis.addEventListener('click', () => loadApis(true));
  const selftestBtn = $('btnSelftest');
  if (selftestBtn) selftestBtn.addEventListener('click', runSelftest);
  const probeBaseBtn = $('btnProbeBase');
  if (probeBaseBtn) probeBaseBtn.addEventListener('click', () => loadBases(true));
  if ($('apiBaseUrls')) setTimeout(() => loadBases(false), 600);
  setupCombo('baseCombo', 'apiBaseUrls', baseItems, () => syncApiEndpoint());
  setupCombo('standardCombo', 'apiStandard', standardItems, () => syncStandardLink());
  setupCombo('keyCombo', 'apiKey', keyItems, (v) => applyKeyPick(v));
  const copyLogsBtn = $('btnCopyLogs');
  if (copyLogsBtn) copyLogsBtn.addEventListener('click', async () => {
    const box = $('logs');
    const txt = (box && box.textContent || '').replace(/\u00a0/g, ' ').trim();
    if (!txt) { toast('日志为空，暂无可复制内容', 'bad'); return; }
    try {
      await navigator.clipboard.writeText(txt);
      toast(`已复制 ${txt.split('\n').length} 行日志`, 'ok');
    } catch (err) {
      // 回退：临时 textarea + execCommand
      const ta = document.createElement('textarea');
      ta.value = txt; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      let done = false;
      try { done = document.execCommand && document.execCommand('copy'); } catch (_) { done = false; }
      document.body.removeChild(ta);
      toast(done ? '已复制日志' : '复制失败，请手动选择日志复制', done ? 'ok' : 'bad');
    }
  });
  const clearLogsBtn = $('btnClearLogs');
  if (clearLogsBtn) clearLogsBtn.addEventListener('click', () => {
    const box = $('logs');
    if (box) box.textContent = '';
    toast('已清空日志显示', 'warn');
  });
  // 生成与结果：输出结果 / 运行日志 子 tab 切换
  const runTabs = $('runTabs');
  if (runTabs) {
    runTabs.querySelectorAll('.tab').forEach((tb) => tb.addEventListener('click', () => {
      const name = tb.dataset.rtab;
      runTabs.querySelectorAll('.tab').forEach((x) => x.classList.toggle('on', x === tb));
      document.querySelectorAll('.rtab').forEach((pane) => {
        pane.hidden = pane.dataset.rtabPane !== name;
      });
    }));
  }
  const clearKeyBtn = $('btnClearKey');
  if (clearKeyBtn) clearKeyBtn.addEventListener('click', clearKey);
  // 首页 logo 旁的 Key 填充栏：回车 / 失焦 / 点「应用」立即同步全部配置
  const headerKeyEl = $('headerKey');
  const applyHeaderKey = () => applyKeyPick(headerKeyEl ? headerKeyEl.value : '');
  if (headerKeyEl) {
    headerKeyEl.addEventListener('change', applyHeaderKey);
    headerKeyEl.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') { ev.preventDefault(); applyHeaderKey(); }
    });
  }
  const headerKeyBtn = $('btnHeaderKey');
  if (headerKeyBtn) headerKeyBtn.addEventListener('click', applyHeaderKey);
  const probeStdBtn = $('btnProbeStandard');
  if (probeStdBtn) probeStdBtn.addEventListener('click', () => loadStandards(true));
  if ($('apiStandard')) setTimeout(() => loadStandards(false), 900);
  if ($('keyState')) setTimeout(() => refreshIdentityHint(), 300);

  // v2 新架构：字库池恒为「字库池」（mtag 授权 ∩ 云端可达），
  // 字库池已单池化：没有本地 / 云通道切换，也没有本地字库。

  // 字体策略：切换后立刻在提示与预计张数上可见，并由后端决定本次字体序列
  $('fontModeSeg').addEventListener('click', async (ev) => {
    const b = ev.target.closest('button[data-mode]');
    if (!b || b.dataset.mode === state.mode) return;
    state.mode = b.dataset.mode;
    setSeg($('fontModeSeg'), state.mode);
    $('fontModeLabel').textContent = MODE_LABEL[state.mode] || b.textContent;
    $('modeHint').textContent = MODE_HINT[state.mode] || '';
    jobHint();
    scheduleSave();
    toast(`字体策略：${MODE_LABEL[state.mode] || state.mode} · 预计 ${expectedShots()} 张`, 'ok');
    // 智能tag：切进来就按当前文本行的 tag 重新挑字，让策略立刻起作用
    if (state.mode === 'smart_tag' && state._workInited) {
      await syncWorkByTag(true);
      jobHint();
    }
  });

  // 设置 Tab
  const setTabsEl = $('setTabs');
  if (setTabsEl) setTabsEl.addEventListener('click', (ev) => {
    const b = ev.target.closest('button[data-tab]');
    if (!b) return;
    setTabsEl.querySelectorAll('.tab').forEach((t) => t.classList.toggle('on', t === b));
    ['param', 'api'].forEach((k) => {
      $('pane' + k.charAt(0).toUpperCase() + k.slice(1)).classList.toggle('on', k === b.dataset.tab);
    });
  });

  // 文本
  const ta = $('text');
  ta.addEventListener('input', () => { updateLineInfo(); jobHint(); scheduleSave(); });
  ta.addEventListener('keyup', () => { updateLineInfo(); jobHint(); });
  ta.addEventListener('click', () => { updateLineInfo(); jobHint(); });

  const cur = $('curLine');
  cur.addEventListener('input', () => {
    setLineAt(state.curIdx, cur.value);
    const arr = ($('text').value || '').split('\n');
    const n = arr.filter((l) => l.trim()).length;
    $('lineCount').textContent = n ? `第 ${state.curIdx + 1} / ${arr.length} 行` : '空';
    updateLenInfo();
    followCurrentLine();
    jobHint(); scheduleSave();
  });
  cur.addEventListener('focus', () => {
    const ta2 = $('text');
    const arr = (ta2.value || '').split('\n');
    const before = arr.slice(0, state.curIdx).join('\n').length + (state.curIdx ? 1 : 0);
    ta2.selectionStart = ta2.selectionEnd = before + (arr[state.curIdx] || '').length;
  });

  // 字库池
  $('poolSearch').addEventListener('input', () => {
    state.qOpen = null;            // 搜索词变了，命中组重新自动展开
    if (state.tagPick) state.tagPick = null;   // 开始手搜就退出 tag 结果视图
    renderPool();                  // 先用名称匹配即时出结果
    clearTimeout(searchTimer);     // 名称没命中的关键词再走 tag 矢量搜索
    searchTimer = setTimeout(vectorSearchPool, 240);
  });
  const poolTagsBox = $('poolTags');
  if (poolTagsBox) loadPoolTags();
  $('btnExpandAll').addEventListener('click', () => {
    state.groups.forEach((g) => state.open.add(g.key));
    if (state.qOpen) state.qOpen = new Set(state.groups.map((g) => g.key));
    renderPool();
  });
  $('btnCollapseAll').addEventListener('click', () => {
    state.open.clear();
    if (state.qOpen) state.qOpen.clear();
    renderPool();
  });
  $('btnClearSel').addEventListener('click', () => {
    state.sel.clear();
    state.work = [];
    state.manual.clear();
    state.bad.clear();
    renderWork(); renderPool(); jobHint(); scheduleSave();
    toast('已取消全部勾选', 'ok');
  });
  $('btnReloadFonts').addEventListener('click', reloadFonts);
  $('btnSelectAll').addEventListener('click', () => {
    filteredFonts().forEach((f) => state.sel.add(f.value));
    renderPool();
    toast(`已勾选 ${filteredFonts().length} 个，点「加入 →」生效（无数量上限）`, 'ok');
  });
  $('btnAddWork').addEventListener('click', () => {
    if (!state.sel.size) { toast('先勾选字体', 'bad'); return; }
    const want = [...state.sel].filter((v) => !state.work.includes(v));
    if (!want.length) { toast('勾选的字体都已在当前选择里', 'ok'); return; }
    // 手动加入权限最高：不设数量上限，不挤掉任何已有字体（含 tag 自动挑的），
    // 因此与智能tag 无关的字体也加得进来，且后续自动同步不会移除。
    want.forEach((v) => {
      state.work.push(v);
      state.manual.add(v);          // 字库池手动加入：权限最高
    });
    // 与后端出图顺序一致：手动加入的字体立即置顶
    const pins = state.work.filter((v) => state.manual.has(v));
    const autos = state.work.filter((v) => !state.manual.has(v));
    state.work = [...pins, ...autos];
    // 加入后不清除勾选：已选择的字体在字库池里始终保持勾选
    renderWork(); renderPool(); jobHint(); scheduleSave();
    toast(`已手动加入 ${want.length} 个字体 · 置顶必出、不会被 tag 同步覆盖`, 'ok');
  });
  $('btnTagPick').addEventListener('click', pickByTag);
  const tagClear = $('btnTagPickClear');
  if (tagClear) tagClear.addEventListener('click', clearTagPick);
  $('btnClearWork').addEventListener('click', () => {
    state.work = [];
    state.sel.clear();
    state.manual.clear();
    state.bad.clear();
    renderWork(); renderPool(); jobHint(); scheduleSave();
  });

  // 超级后台（隐藏页 · #admin）
  const btnNewId = $('btnNewId');
  if (btnNewId) {
    btnNewId.addEventListener('click', () => fetchNewId(false));
    $('btnNewIdApply').addEventListener('click', () => fetchNewId(true));
    $('btnCopyId').addEventListener('click', copyNewIdBundle);
    $('adminSeg').addEventListener('click', (ev) => {
      const b = ev.target.closest('button[data-admin]');
      if (!b) return;
      $('adminSeg').querySelectorAll('.seg-btn')
        .forEach((x) => x.classList.toggle('on', x === b));
      $('paneNewId').classList.toggle('on', b.dataset.admin === 'newid');
      $('paneHidden').classList.toggle('on', b.dataset.admin === 'hidden');
      $('paneCheck').classList.toggle('on', b.dataset.admin === 'check');
      if (b.dataset.admin === 'check') loadCheckInventory(false);
    });
    const btnCheckAll = $('btnCheckAll');
    if (btnCheckAll) btnCheckAll.addEventListener('click', runCheckAll);
    const btnReloadCheck = $('btnReloadCheck');
    if (btnReloadCheck) btnReloadCheck.addEventListener('click', () => loadCheckInventory(true));
    const checkTable = $('checkTable');
    if (checkTable) checkTable.addEventListener('click', (ev) => {
      const b = ev.target.closest('button[data-check-g]');
      if (b) runCheckOne(b.dataset.checkG, b.dataset.checkN);
    });
  }
  // 连点 logo 5 次也能进超级后台（地址栏 #admin 之外的备用入口）
  const logo = document.querySelector('.brand .logo');
  if (logo) {
    let hits = 0;
    let last = 0;
    logo.addEventListener('click', () => {
      const now = Date.now();
      hits = (now - last > 900) ? 1 : hits + 1;
      last = now;
      if (hits >= 5) { hits = 0; showPage('admin'); }
    });
  }

  // 智能 tag
  $('btnAutoTag').addEventListener('click', autoTag);
  $('smartTag').addEventListener('input', scheduleSave);

  // 参数变更 → 自动保存 + 估算
  ['fontSize', 'maskMargin', 'charGap', 'opticalFit', 'apiPort', 'apiTimeout',
    'apiOutput', 'apiEndpoint', 'apiListfonts', 'apiStandard',
    'apiKey', 'apiBaseUrls', 'apiEndpoint', 'outputDir'].forEach((id) => {
    const n = $(id);
    if (!n) return;
    n.addEventListener('change', () => {
      if (id === 'apiStandard') syncStandardLink();
      jobHint(); scheduleSave();
    });
  });

  // 操作
  $('btnSave').addEventListener('click', () => saveConfig(false));
  $('btnReplaceAll').addEventListener('click', () => {
    const picks = state.replacePool.slice(0, state.replaceBad.length).map((c) => c.value);
    if (!picks.length) { toast('没有可用的替换字体', 'bad'); return; }
    applyReplacement(picks);
  });
  $('btnReplaceClose').addEventListener('click', hideReplaceTip);
  $('btnRender').addEventListener('click', render);
  $('btnPause').addEventListener('click', async () => {
    if (state.stopping) return;
    const d = await api('/api/pause', { paused: !state.paused });
    if (d.ok) { state.paused = d.paused; setButtons(); return; }
    // 服务端已不在跑（任务刚好结束）：顺手复位，别让「生成」一直灰着
    if (d.status && d.status !== 'running') {
      state.running = false;
      state.paused = false;
      state.stopping = false;
      setButtons();
    }
    toast(d.error || '操作失败', 'bad');
  });
  $('btnStop').addEventListener('click', async () => {
    if (!state.running || state.stopping) return;
    // 立刻复位：中断按钮回到「中断」并禁用、结束按钮禁用，不等服务端把
    // 最后一张图跑完（云端慢字体可能要几秒，否则看起来像按钮卡住）
    state.stopping = true;
    state.paused = false;
    setButtons();
    $('stateText').textContent = '正在结束…（已出图会保留并计入本月次数）';
    // 必须发 POST：后端 /api/stop 只在 do_POST 处理，GET 会落到 404 → CANCEL 永不置位 → 停不下来。
    // api() 在 body 为 undefined 时发 GET，这里显式传 {} 触发 POST。
    const d = await api('/api/stop', {});
    if (d && d.usage) applyUsage(d.usage);
    if (!d || !d.ok) {
      state.stopping = false;
      // 服务端明确说没有在跑的任务 → 直接收尾复位；否则保留 running 等轮询
      if (!d || !d.status || d.status !== 'running') {
        state.running = false;
        state.paused = false;
      }
      setButtons();
      toast((d && d.error) || '结束请求失败', 'bad');
      return;
    }
    if (!d.stopping) {          // 服务端本来就没在跑：直接收尾
      state.running = false;
      state.stopping = false;
      setButtons();
    }
    toast('已请求结束', 'warn');
    // 兜底：服务端迟迟不确认（卡在一次云端请求里）时把界面复位，允许重新生成
    const t0 = Date.now();
    const wait = setInterval(async () => {
      if (!state.stopping) { clearInterval(wait); return; }
      if (Date.now() - t0 < 15000) return;
      clearInterval(wait);
      state.running = false;
      state.paused = false;
      state.stopping = false;
      setButtons();
      $('stateText').textContent = '已请求结束（服务端仍在收尾）';
      toast('服务端仍在收尾，界面已复位；稍后可再次生成', 'bad');
    }, 700);
  });

  // 目录 / 探测
  $('btnOpenOut').addEventListener('click', () => api('/api/open-folder?which=output'));
  $('btnOpenOut2').addEventListener('click', () => api('/api/open-folder?which=output'));
  $('btnProbe').addEventListener('click', probe);

  // 生成新人 id：领套装 → 自动设为当前 Key → 重下白名单 → 重建字库池
  const newUserBtn = $('btnNewUser');
  if (newUserBtn) newUserBtn.addEventListener('click', async () => {
    if (!window.confirm('生成一套新人账号？\n\n会自动设为当前 Key，并重新下载白名单、重建字库池。')) return;
    newUserBtn.disabled = true;
    const old = newUserBtn.textContent;
    newUserBtn.textContent = '生成中…';
    $('probeInfo').textContent = '正在领取新人 id 并同步白名单…';
    try {
      const d = await api('/api/identity/new-user');
      if (d.ok) {
        $('probeInfo').textContent = `已生成新人：${d.username || '新人'} · Key 尾号 ${d.key_tail || ''} · ${(d.white_list || {}).count || 0} 套白名单`;
        toast('新人 id 已生成并设为当前 Key', 'ok');
        await loadConfig();
        await loadFonts();
        // 换新账号后额度要归零到新账号初始值：服务端已作废快照，这里重拉顶栏
        await pollUsage();
      } else {
        $('probeInfo').textContent = '生成失败：' + (d.error || '未知错误');
        toast('生成新人 id 失败', 'bad');
      }
    } catch (e) {
      $('probeInfo').textContent = '生成失败：无法连接本地服务';
      toast('生成新人 id 失败', 'bad');
    } finally {
      newUserBtn.disabled = false;
      newUserBtn.textContent = old;
    }
  });

  // 初始化：恢复出厂模式。二次确认后才调用后端（后端也要 confirm=true）。
  const resetBtn = $('btnFactoryReset');
  if (resetBtn) resetBtn.addEventListener('click', async () => {
    if (!window.confirm('恢复出厂模式？\n\n将清除测试账号 / Key / 白名单 / 当前字体选择，回到免费版初始状态；\n原状态会先备份到 factory_backup/。\n\n确定继续？')) return;
    resetBtn.disabled = true;
    const old = resetBtn.textContent;
    resetBtn.textContent = '初始化中…';
    try {
      const d = await api('/api/factory-reset', { confirm: true });
      if (!d.ok) { toast(d.error || '初始化失败', 'bad'); return; }
      toast('已恢复出厂模式，请重启 UGI-Font', 'ok');
      if (d.log) console.log('[factory-reset]\n' + d.log);
      // 初始化清了 Key：顶栏的剩余时间/可用次数要立刻回到免费卡初始值，
      // 不能停留在旧账号的数字。服务端已作废额度快照，这里重拉一次。
      await loadConfig();
      await pollUsage();
    } finally {
      resetBtn.disabled = false;
      resetBtn.textContent = old;
    }
  });

  const up = $('btnUpgrade');
  if (up) up.addEventListener('click', () => {
    const url = (state.cfg && state.cfg.api && state.cfg.api.ugi_standard_url) || 'http://z-w.vip';
    window.open(url, '_blank');
  });

  // 大图
  $('lightbox').addEventListener('click', () => $('lightbox').classList.remove('on'));
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') $('lightbox').classList.remove('on');
  });
}

/* ------------------------------------------------------------------ 启动 */

async function loadConfig() {
  const d = await api('/api/config');
  if (!d.ok) { toast(d.error || '配置读取失败', 'bad'); return; }
  state.cfg = d.config;
  fillForm(d.config);
  renderWork();
  renderDirState(d.dirs);
  applyUsage(d.usage);   // 顶栏不再显示授权 pill：logo 旁留空
}

async function pollCatalog(tries) {
  const n = tries === undefined ? 30 : tries;
    const d = await api('/api/catalog-status');
  if (d && d.ok) {
    const wl = (d.display_fonts ?? d.usable_fonts) || 0;
    $('pillFonts').textContent = `可用字体总数：${wl}。`;
    if (d.ready) { await ensureDefaultWork(); return; }
  }
  if (n > 1) setTimeout(() => pollCatalog(n - 1), 1000);
  else await ensureDefaultWork();   // 离线兜底：即使目录未就绪也初始化默认选择
}

async function boot() {
  bind();
  syncTopHeight();
  const topEl = document.querySelector('.top');
  if (topEl && window.ResizeObserver) {
    new ResizeObserver(syncTopHeight).observe(topEl);
  }
  showPage(location.hash.replace('#', ''));
  renderResults();
  await loadConfig();
  await loadFonts();
  refreshTagForCurrentLine();   // 启动即让智能 tag 与「当前文本行」一致
  requestAnimationFrame(() => fitBand());
  window.addEventListener('resize', () => {
    clearTimeout(fitBand._t);
    fitBand._t = setTimeout(() => fitBand(false), 160);
  });
  await loadTagPresets();
  await restoreState();
  pollCatalog();
  pollUsage();
  setInterval(pollUsage, 60000);
}

document.addEventListener('DOMContentLoaded', boot);
