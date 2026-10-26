'use strict';
const $ = id => document.getElementById(id);
const route = new URLSearchParams(location.hash.slice(1));
const token = route.get('token') || sessionStorage.getItem('agent-explain-token') || '';
if (token) sessionStorage.setItem('agent-explain-token', token);
const initialView = route.get('view') || 'overview';
const ui = {page: initialView, state: null, session: null, sessionOffset: 0, sessionQuery: '', before: null, paused: false,
  directory: '', archDirectory: '', file: null, query: '', scope: 'source', offset: 0, duplicateOffset: 0, duplicateQuery: '',
  question: '', focusMessage: null, contextLabel: '', codeStart: 1, symbolOffset: 0, edgeLimit: 20, expanded: new Set(), knowledge: localStorage.getItem('agent-explain-knowledge') !== 'off'};
let rendering = 0, polling = false, searchTimer;
const pages = {
  overview: ['让项目重新变得清楚', '工作概览', '先看 AI 正在做什么，再按需了解背后的设计。'],
  conversations: ['跟上进展，不必跟着读命令', '项目对话', '已有历史和正在写入的会话放在一起，准备、需求、结果清楚分开。'],
  architecture: ['从整体到局部', '架构与流程', '先认识每个目录，再沿着真实依赖走到具体脚本。'],
  files: ['每个脚本都有位置', '文件与职责', '查看它实现什么、依赖谁，以及能做到哪里。'],
  duplicates: ['把分支重新收拢', '重复与冗余', '先看哪些功能可能重叠，再核对入口与必要差异。'],
  chat: ['保持主对话专注', '独立追问', '短一点，讲明白。需要更深入时，再继续问。']
};
function el(tag, text, cls) { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; }
function btn(text, action, cls = 'button') { const n = el('button', text, cls); n.type = 'button'; n.onclick = action; return n; }
function tag(text, color = '') { return el('span', text, 'tag ' + color); }
function panel(title, content, badge) { const p = el('section', undefined, 'card'), h = el('div', undefined, 'card-head'); h.append(el('h2', title)); if (badge) h.append(badge); p.append(h); if (content) p.append(content); return p; }
function body(cls = 'card-body') { return el('div', undefined, cls); }
function empty(text) { return el('div', text, 'empty-state'); }
function formatNumber(n) { return Number(n || 0).toLocaleString('zh-CN'); }
function short(text, length = 120) { return text && text.length > length ? text.slice(0, length) + '…' : text || ''; }
function basename(path) { return (path || '').split(/[\\/]/).pop(); }
function date(seconds) { return seconds ? new Date(seconds * 1000).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false}) : ''; }
function savedStatus(value) { return {working: '最近轮次 · 工作中', completed: '最近轮次 · 已完成', interrupted: '最近轮次 · 已中断', unknown: '未记录轮次状态'}[value] || value; }
function statusName(value) { return {read: '已读取', excluded: '未展开', binary: '资源元数据', sensitive: '私密配置未读取', too_large: '超过读取阈值', decode_error: '编码待处理', error: '读取失败', linked: '链接未展开', directory: '目录'}[value] || value; }
function notice(text, error = false) { const n = $('notice'); n.textContent = text; n.className = 'notice' + (error ? ' error' : ''); n.hidden = !text; }
async function api(path, data) {
  const response = await fetch(path, {method: data === undefined ? 'GET' : 'POST', headers: {'X-Agent-Token': token, ...(data === undefined ? {} : {'Content-Type': 'application/json'})}, ...(data === undefined ? {} : {body: JSON.stringify(data)})});
  const result = await response.json(); if (!response.ok) throw new Error(result.error || '读取失败'); return result;
}
function queryURL(path, values) { return path + '?' + new URLSearchParams(Object.fromEntries(Object.entries(values).filter(([, v]) => v !== null && v !== undefined))); }
function rich(parent, text) {
  const chunks = String(text || '').split(/```[^\n]*\n/);
  chunks.forEach((chunk, i) => {
    if (i % 2) { parent.append(el('pre', chunk.replace(/```\s*$/, ''))); return; }
    for (const part of chunk.split(/\n\s*\n/)) {
      if (!part.trim()) continue;
      const heading = part.match(/^#{1,3}\s+([^\n]+)$/);
      const paragraph = el(heading ? 'h3' : 'p');
      const value = heading ? heading[1] : part.replace(/\*\*([^*]+)\*\*/g, '$1');
      let begin = 0;
      for (const match of value.matchAll(/\[([^\]]+)\]\(([^)]+)\)/g)) { paragraph.append(document.createTextNode(value.slice(begin, match.index)), el('span', match[1])); begin = match.index+match[0].length; }
      paragraph.append(document.createTextNode(value.slice(begin))); parent.append(paragraph);
    }
  });
}
function folded(parent, text, key, limit = 500) {
  const block = el('div', undefined, 'message-body'); parent.append(block);
  const expanded = ui.expanded.has(key);
  rich(block, expanded || text.length <= limit ? text : text.slice(0, limit) + '…');
  if (text.length > limit) { const toggle = btn(expanded ? '收起内容' : '展开完整内容 · ' + formatNumber(text.length) + ' 字', () => { ui.expanded.has(key) ? ui.expanded.delete(key) : ui.expanded.add(key); block.replaceChildren(); rich(block, ui.expanded.has(key) ? text : text.slice(0, limit) + '…'); toggle.textContent = ui.expanded.has(key) ? '收起内容' : '展开完整内容 · ' + formatNumber(text.length) + ' 字'; }, 'expand-button'); parent.append(toggle); }
}
function pathButton(path, line) { const n = btn(path, () => { ui.file = path; ui.codeStart = line || 1; ui.symbolOffset = 0; go('files'); }, 'path-link'); n.title = path; return n; }
function input(id, placeholder, value, change) { const n = el('input', undefined, 'search'); n.id = id; n.placeholder = placeholder; n.setAttribute('aria-label', placeholder); n.value = value; n.oninput = () => { change(n.value); clearTimeout(searchTimer); searchTimer = setTimeout(() => refreshPage(), 260); }; return n; }
function pager(total, offset, size, change) { const n = el('div', undefined, 'pager'), previous = btn('上一页', () => change(Math.max(0, offset-size)), 'button small ghost'), next = btn('下一页', () => change(offset+size), 'button small ghost'); previous.disabled = offset <= 0; next.disabled = offset+size >= total; n.append(previous, el('span', `${total ? offset+1 : 0}–${Math.min(offset+size, total)} / ${formatNumber(total)}`), next); return n; }
function breadcrumbs(path, change) { const n = el('div', undefined, 'folder-bar'); n.append(btn('项目根目录', () => change(''), 'folder-chip')); let acc = ''; for (const part of path.split('/').filter(Boolean)) { acc += (acc ? '/' : '') + part; const value = acc; n.append(el('span', '›', 'muted'), btn(part, () => change(value), 'folder-chip')); } return n; }
function ask(question, focus = null) { ui.question = question; ui.focusMessage = focus; ui.contextLabel = ui.file ? basename(ui.file) : focus !== null ? '选中的会话记录' : '当前项目与最近进展'; go('chat'); }
function go(page) {
  if (!pages[page]) page = 'overview';
  ui.page = page; const params = new URLSearchParams({token, view: page}); history.replaceState(null, '', '#' + params);
  document.querySelectorAll('[data-page]').forEach(b => b.classList.toggle('active', b.dataset.page === page));
  const names = pages[page]; $('page-eyebrow').textContent = names[0]; $('page-title').textContent = names[1]; $('page-subtitle').textContent = names[2];
  refreshPage();
}
function capturePosition() {
  const active = document.activeElement;
  const transcript = $('transcript');
  return {page: ui.page, atBottom: !transcript || transcript.scrollHeight-transcript.scrollTop-transcript.clientHeight < 45, scroll: [...document.querySelectorAll('[data-scroll]')].map(n => [n.dataset.scroll, n.scrollTop]), active: active?.id, caret: active?.selectionStart, details: [...document.querySelectorAll('details[data-key][open]')].map(n => n.dataset.key)};
}
function restorePosition(saved) {
  if (saved.page !== ui.page) return;
  for (const [key, value] of saved.scroll) { const n = [...document.querySelectorAll('[data-scroll]')].find(n => n.dataset.scroll === key); if (n) n.scrollTop = value; }
  for (const key of saved.details) { const n = [...document.querySelectorAll('details[data-key]')].find(n => n.dataset.key === key); if (n) n.open = true; }
  const focus = saved.active && $(saved.active); if (focus) { focus.focus({preventScroll: true}); if (saved.caret != null && focus.setSelectionRange) focus.setSelectionRange(saved.caret, saved.caret); }
}
async function refreshPage(preserve = false) {
  if (!ui.state) return;
  const request = ++rendering, selectedPage = ui.page, saved = preserve ? capturePosition() : null;
  try {
    let content;
    if (selectedPage === 'overview') content = overview();
    else if (selectedPage === 'conversations') content = await conversations();
    else if (selectedPage === 'files') content = await files();
    else if (selectedPage === 'architecture') content = await architecture();
    else if (selectedPage === 'duplicates') content = await duplicates();
    else content = await chat();
    if (request !== rendering || selectedPage !== ui.page) return;
    $('content').replaceChildren(content);
    if (saved) restorePosition(saved);
    if (selectedPage === 'conversations' && ui.before === null && !ui.paused) {
      const transcript = $('transcript');
      const prior = saved?.scroll.find(([key]) => key === 'transcript');
      if (!prior || saved?.atBottom) transcript?.scrollTo({top: transcript.scrollHeight});
    }
  } catch (error) { if (request === rendering) notice(error.message, true); }
}
function overview() {
  const s = ui.state, c = s.coverage, root = body('');
  const stats = el('div', undefined, 'stats');
  for (const [title, value, note] of [['项目会话', formatNumber(s.sessions), `${formatNumber(s.messages)} 条可读消息 · 自动跟随`], ['源码文件', `${formatNumber(c.source_read)} / ${formatNumber(c.source_files)}`, c.inventory_complete ? '本轮文件扫描完成' : '首轮扫描中，数量继续增加'], ['重复候选', c.inventory_complete ? formatNumber(s.duplicates) : '分析中', '候选供核对，不等于可删除'], ['未读范围', formatNumber(c.gaps), `${c.excluded_directories} 个目录未展开`]]) {
    const n = el('div', undefined, 'stat'); n.append(el('div', title, 'stat-title'), el('div', value, 'stat-value'), el('div', note, 'stat-note')); stats.append(n);
  }
  root.append(stats);
  const grid = el('div', undefined, 'overview-grid'), left = body('stack'), right = body('stack');
  const recent = body('activity'), latest = s.latest;
  if (latest) {
    const kicker = el('div', undefined, 'card-kicker'); kicker.append(tag(latest.agent === 'codex' ? 'Codex' : 'Claude', 'green'), el('span', savedStatus(latest.saved_turn))); recent.append(kicker);
    recent.append(el('div', '最近的准备 / 进展', 'activity-label'));
    const prep = body('activity-block'); folded(prep, latest.preparation || latest.text || '等待下一条可读消息。', 'overview-prep-'+(latest.preparation || '').length, 330); recent.append(prep, el('div', undefined, 'activity-separator'), el('div', '最近一次结果', 'activity-label'));
    const result = body('activity-block'); folded(result, latest.result || '当前记录还没有新的结果，准备消息会持续更新。', 'overview-result-'+(latest.result || '').length, 330); recent.append(result);
    recent.append(btn('进入这份对话，查看完整上下文 →', () => { ui.session = latest.conversation; ui.before = null; go('conversations'); }, 'reading-link'));
  } else recent.append(empty('正在寻找与这个项目关联的原生会话。\n你可以让 Codex / Claude 继续在原窗口工作。'));
  left.append(panel('现在在做什么', recent, tag('实时记录', 'green')));
  const maps = panel('换个角度，认识项目');
  for (const [icon, title, text, page] of [['◇', '看整体架构', '目录分别存放什么，彼此如何依赖', 'architecture'], ['▤', '找到具体脚本', '从职责、入口和引用走到每个文件', 'files'], ['⇄', '核对重复实现', '哪些代码可能承担相近的功能', 'duplicates']]) {
    const n = btn('', () => go(page), 'map-entry'); n.append(el('span', icon, 'entry-icon')); const copy = body(''); copy.append(el('strong', title), el('small', text)); n.append(copy, el('span', '›', 'chevron')); maps.append(n);
  }
  left.append(maps);
  if (ui.knowledge) {
    const knowledge = body('card-body'); knowledge.append(el('p', '技术名称不熟悉，不必先学透。可以直接问：它解决什么问题，为什么这样选，有哪些边界，还能用在哪里。独立助手会默认简短回答。', 'knowledge-text'));
    knowledge.append(btn('问问这一步为什么这样做 →', () => ask('请先用一句话解释当前步骤的目的，再简短介绍原理、选型和能力边界。'), 'reading-link'));
    const card = panel('需要时，再多了解一点', knowledge, tag(s.assistant === 'local' ? '本地提示' : '独立 '+s.assistant, 'purple')); card.classList.add('knowledge-card'); right.append(card);
  }
  const coverage = body(); coverage.append(el('p', c.inventory_complete ? '本轮文件扫描已完成。项目变化后会继续更新。' : '正在实际读取文件。先显示已读部分，完整关系与重复分析稍后补齐。', 'coverage-line'));
  coverage.append(el('p', `文本已读 ${formatNumber(c.read)} / ${formatNumber(c.eligible)}；静态依赖 ${formatNumber(s.imports)} 条。`, 'coverage-line'));
  const details = el('details', undefined, 'coverage-details'); details.dataset.key = 'coverage'; details.append(el('summary', '查看未读范围与边界'));
  for (const [key, label] of [['too_large', '超过读取阈值'], ['decode_error', '编码暂不可读'], ['sensitive', '私密配置未读取'], ['binary', '二进制资源仅盘点']]) details.append(el('p', `${label}：${formatNumber(c.status_counts[key])}`));
  details.append(el('p', `排除目录：${formatNumber(c.excluded_directories)} 个，内部文件数量未知。`), el('p', '静态关系不是运行时序；日志中的工作状态不证明进程仍存活。')); coverage.append(details);
  right.append(panel('这份认识有多完整', coverage));
  const follow = body(); follow.append(el('p', '这里的追问有自己的历史，不会写入主对话。用熟悉的语言问就可以。', 'coverage-line'), btn('打开独立追问 →', () => go('chat'), 'reading-link')); right.append(panel('不打断主对话', follow));
  grid.append(left, right); root.append(grid); return root;
}
async function conversations() {
  const data = await api(queryURL('/api/conversations', {q: ui.sessionQuery, offset: ui.sessionOffset, limit: 40}));
  if (!ui.session && data.items.length) ui.session = data.items[0].id;
  const root = body(''), toolbar = el('div', undefined, 'toolbar');
  toolbar.append(input('session-search', '查找会话或关键词…', ui.sessionQuery, value => { ui.sessionQuery = value; ui.sessionOffset = 0; }), el('span', `${data.total} 份记录，包含历史与子会话`, 'counter')); root.append(toolbar);
  const split = el('div', undefined, 'split'), list = body('scroll-panel'); list.dataset.scroll = 'sessions';
  for (const item of data.items) {
    const n = btn('', () => { ui.session = item.id; ui.before = null; ui.focusMessage = null; refreshPage(); }, 'session' + (item.id === ui.session ? ' selected' : ''));
    const top = body('session-top'); top.append(tag(item.agent === 'codex' ? 'Codex' : item.agent === 'claude' ? 'Claude' : item.agent, item.agent === 'claude' ? 'purple' : 'green'), el('span', item.saved_turn === 'working' ? '最近轮次工作中' : item.saved_turn === 'completed' ? '已完成一轮' : '', 'helper'));
    const meta = body('session-meta'); meta.append(el('span', `${item.messages} 条消息`), el('span', date(item.modified)));
    n.append(top, el('div', item.title || '尚无用户消息', 'session-title'), meta); n.title = item.source; list.append(n);
  }
  if (!data.items.length) list.append(empty('还没有匹配的会话。\n检查阅读设置中的来源，或等待新记录保存。'));
  const listPanel = panel('全部项目会话', list); listPanel.append(pager(data.total, ui.sessionOffset, 40, offset => { ui.sessionOffset = offset; refreshPage(); })); split.append(listPanel);
  if (ui.session) {
    const transcriptData = await api(queryURL('/api/messages', {id: ui.session, before: ui.before, limit: 30}));
    const pane = panel(short(transcriptData.title || '可读会话', 55)), actions = body('message-tools');
    const follow = el('label', undefined, 'toggle-label'), check = document.createElement('input'); check.type = 'checkbox'; check.checked = !ui.paused; check.onchange = () => { ui.paused = !check.checked; }; follow.append(check, el('span', '自动跟随')); actions.append(follow, btn('回到最新', () => { ui.before = null; ui.paused = false; refreshPage(); }, 'button small ghost')); pane.firstChild.append(actions);
    const transcript = body('scroll-panel messages'); transcript.id = 'transcript'; transcript.dataset.scroll = 'transcript';
    if (transcriptData.has_older) transcript.append(btn('查看更早的 30 条消息', () => { ui.before = transcriptData.before; refreshPage(); }, 'button small ghost'));
    for (const item of transcriptData.items) {
      const card = body('message' + (item.role === 'user' ? ' user' : '')), head = body('message-head');
      head.append(tag(item.role === 'user' ? '你的需求' : item.phase === 'preparation' ? '准备 / 进展' : '结果 / 总结', item.role === 'user' ? '' : item.phase === 'preparation' ? 'blue' : 'green'));
      if (item.timestamp) head.append(el('span', new Date(item.timestamp).toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit'})));
      card.append(head); folded(card, item.text, ui.session + ':' + item.id, item.role === 'user' ? 450 : 780);
      if (ui.knowledge && item.role !== 'user') card.append(btn('✧ 这一步为什么这样做？', () => { ui.file = null; ask('请简短解释这条记录的目的、使用的技术、选型理由和能力边界。需要时画一个小流程图。', item.id); }, 'message-why'));
      transcript.append(card);
    }
    if (!transcriptData.items.length) transcript.append(empty('这份会话已开始，等待第一条可读消息保存。'));
    transcript.append(el('p', '工具命令与内部思考已过滤。更早记录按页读取，不会因为界面折叠而丢弃。', 'helper')); pane.append(transcript); split.append(pane);
  } else split.append(panel('可读对话', empty('选择左侧会话，开始阅读。')));
  root.append(split); return root;
}
function disclosure(title, key, children) { const n = document.createElement('details'); n.dataset.key = key; n.append(el('summary', title)); for (const child of children) n.append(child); return n; }
async function fileDetails(path) {
  const f = await api(queryURL('/api/file', {path, start: ui.codeStart, symbol_offset: ui.symbolOffset}));
  ui.codeStart = f.source_start;
  const root = body(''), head = body('detail-header'); head.append(el('h2', basename(path)), el('p', path, 'detail-path'));
  const meta = body('session-top'); meta.append(tag(statusName(f.status), f.status === 'read' ? 'green' : 'amber'), tag(`${formatNumber(f.lines)} 行`), tag(f.engine === 'python-ast' ? 'Python 语法分析' : f.engine === 'lexical' ? '词法线索' : f.kind)); head.append(meta); root.append(head);
  const detail = body('detail-content'); detail.dataset.scroll = 'file-detail';
  detail.append(el('p', f.review?.role || f.purpose || f.reason || '职责仍需结合代码与调用者理解。', 'responsibility'));
  if (ui.knowledge) detail.append(btn('✧ 解释这个脚本的职责和设计', () => { ui.file = path; ask('请先一句话说明这个脚本的职责，再用简短流程说明它怎么工作、为什么这样设计，以及能力边界。'); }, 'button small'));
  if (f.reason) detail.append(el('p', f.reason, 'helper'));
  const entry = body('coverage-line'); entry.append(el('p', f.entries.length ? `发现 ${f.entries.length} 处 Python 主入口：${f.entries.map(n => 'L'+n).join('、')}` : '未发现 Python 主入口；可能由其他模块、框架或外部程序调用。'), el('p', f.review?.deployment || '上线位置：已确认本地路径，实际部署需运行或配置证据。'));
  detail.append(disclosure('入口与运行位置', path+':entry', [entry]));
  for (const [title, rows, total, field] of [['依赖哪些文件', f.outgoing, f.outgoing_total, 'to'], ['哪些文件引用它', f.incoming, f.incoming_total, 'from']]) {
    const links = body('link-list'); rows.forEach(e => links.append(pathButton(e[field], field === 'from' ? e.line : 1))); if (!rows.length) links.append(el('p', '暂未解析到对应的静态引用。', 'helper'));
    if (total > rows.length) links.append(el('p', `本页展示 ${rows.length}/${total} 条关系。`, 'helper'));
    detail.append(disclosure(`${title} · ${total}`, path+':'+field, [links]));
  }
  const definitions = body(''); for (const s of f.symbols) { const row = body('symbol'); row.append(el('span', s.name, 'symbol-name'), el('span', `L${s.line}–${s.end}`)); if (s.purpose) row.title = s.purpose; definitions.append(row); }
  if (f.symbol_total > 100) definitions.append(pager(f.symbol_total, ui.symbolOffset, 100, offset => { ui.symbolOffset = offset; refreshPage(); }));
  detail.append(disclosure(`脚本内部定义 · ${f.symbol_total}`, path+':symbols', [definitions]));
  const boundaries = body(''); for (const b of f.boundaries) boundaries.append(el('p', `L${b.line} · ${b.note}`, 'coverage-line')); if (!f.boundaries.length) boundaries.append(el('p', f.review?.boundary || '未发现明确的静态边界线索；不代表能力无限或没有限制。', 'helper'));
  detail.append(disclosure('能力边界的证据', path+':boundaries', [boundaries]));
  const duplication = body(''); duplication.append(el('p', f.duplicate_total ? `涉及 ${f.duplicate_total} 组重复候选。先核对调用入口，再判断是否需要合并。` : '尚未发现静态重复候选；这不等于不存在功能重叠。', 'coverage-line')); duplication.append(btn('到重复候选中核对 →', () => { ui.duplicateQuery = basename(path); ui.duplicateOffset = 0; go('duplicates'); }, 'reading-link')); detail.append(disclosure('是否与其他脚本重复', path+':duplicates', [duplication]));
  const source = body(''); if (f.source.length) {
    const code = body('code-view'); for (const line of f.source) { const row = body('code-line'); row.append(el('span', String(line.line), 'line-no'), el('code', line.text)); code.append(row); } source.append(code);
    source.append(pager(f.source_total, ui.codeStart-1, 120, offset => { ui.codeStart = offset+1; refreshPage(); }));
  } else source.append(el('p', '该文件没有可提供的已读文本。私密配置和二进制资源不会在这里打开内容。', 'helper'));
  detail.append(disclosure(`阅读代码证据 · ${formatNumber(f.source_total)} 行`, path+':source', [source])); root.append(detail); return root;
}
async function files() {
  const data = await api(queryURL('/api/files', {q: ui.query, directory: ui.directory, scope: ui.scope, offset: ui.offset, limit: 60})), root = body('');
  const toolbar = body('toolbar'); toolbar.append(input('file-search', '搜索文件名或路径…', ui.query, value => { ui.query = value; ui.offset = 0; }));
  const select = el('select', undefined, 'compact-select'); select.setAttribute('aria-label', '文件显示范围'); for (const [value, label] of [['source', '脚本 / 源码'], ['all', '全部文件台账']]) { const o = el('option', label); o.value = value; o.selected = ui.scope === value; select.append(o); } select.onchange = () => { ui.scope = select.value; ui.offset = 0; refreshPage(); }; toolbar.append(select, el('span', `${formatNumber(data.total)} 个文件`, 'counter')); root.append(toolbar, breadcrumbs(ui.directory, path => { ui.directory = path; ui.offset = 0; refreshPage(); }));
  const folders = body('folder-bar'); for (const f of data.folders) { const n = btn(`▤ ${f.name} · ${f.status === 'excluded' ? '未展开' : ui.scope === 'source' ? f.source : f.files}`, () => { ui.directory = f.path; ui.offset = 0; refreshPage(); }, 'folder-chip'); folders.append(n); } root.append(folders);
  const split = body('split files-split'), list = body('scroll-panel'); list.dataset.scroll = 'file-list';
  for (const f of data.items) {
    const n = btn('', () => { ui.file = f.path; ui.codeStart = 1; ui.symbolOffset = 0; refreshPage(true); }, 'file-row' + (ui.file === f.path ? ' selected' : ''));
    n.append(el('span', '▤', 'muted')); const copy = body('file-copy'); copy.append(el('div', basename(f.path), 'file-name'), el('div', f.path, 'file-path')); n.append(copy); if (f.duplicates) n.append(tag('重叠候选', 'amber')); else if (f.entry) n.append(tag('入口', 'green')); n.title = f.purpose || f.reason; list.append(n);
  }
  if (!data.items.length) list.append(empty(data.complete ? '没有匹配文件，或该目录已明确排除。' : '这部分还在扫描，文件会继续进入台账。'));
  const filePanel = panel('每个文件都有来处', list); filePanel.append(pager(data.total, ui.offset, 60, offset => { ui.offset = offset; refreshPage(); })); split.append(filePanel);
  if (ui.file) { try { const detail = await fileDetails(ui.file); const p = el('section', undefined, 'card'); p.append(detail); split.append(p); } catch (error) { ui.file = null; split.append(panel('文件台账已更新', empty('该文件已移出当前台账，或尚未读取。请在左侧重新选择。'))); } }
  else split.append(panel('从左侧选择一个脚本', empty('先看它实现什么。\n入口、依赖、定义与源码证据，可以逐层展开。')));
  root.append(split); return root;
}
async function architecture() {
  const data = await api(queryURL('/api/architecture', {directory: ui.archDirectory})), root = body(''); root.append(breadcrumbs(ui.archDirectory, path => { ui.archDirectory = path; refreshPage(); }));
  if (!data.complete) root.append(el('div', '正在读取文件。目录数量会继续更新，完整依赖关系在本轮扫描后补齐。', 'notice'));
  const cards = body('architecture-cards'); for (const n of data.nodes) {
    const card = btn('', () => { if (n.kind === 'file') { ui.file = n.path; go('files'); } else { ui.archDirectory = n.path; refreshPage(); } }, 'module');
    const top = body('module-top'); top.append(el('span', '▤', 'entry-icon'), tag(n.status === 'excluded' ? '未展开' : n.source ? '代码模块' : '文档 / 资源', n.status === 'excluded' ? 'amber' : n.source ? 'green' : ''));
    card.append(top, el('h2', n.name, 'module-name'), el('p', n.purpose || (n.status === 'excluded' ? '该目录未读取，内部数量未知。' : `${formatNumber(n.files)} 个文件，${formatNumber(n.source)} 个源码文件。`), 'module-note'), el('div', n.status === 'excluded' ? '范围说明已保留' : '展开这一层 →', 'module-bottom')); cards.append(card);
  }
  if (!data.nodes.length) cards.append(empty('该目录没有更多已展开的下级模块。可到文件页继续查看。')); root.append(cards);
  const legend = body('diagram-legend'); legend.append(el('span', '◇ 目录用途来自结构与已读文档'), el('span', '→ 连线来自静态引用，不代表运行顺序')); root.append(legend);
  const relationships = body('card-body relationship-list'); const edges = [...data.edges].sort((a, b) => b.count-a.count);
  for (const e of edges.slice(0, ui.edgeLimit)) { const row = body('relationship'); row.append(el('span', basename(e.from)), el('span', '→', 'arrow'), el('span', basename(e.to)), tag(e.count+' 处引用')); row.title = e.from+' → '+e.to; relationships.append(row); }
  if (!edges.length) relationships.append(el('p', data.complete ? '这一层尚未解析到跨目录静态引用。' : '完整依赖关系正在生成。', 'coverage-line'));
  const relationsPanel = panel('这些模块怎样联系', relationships, tag(`${edges.length} 组关系`)); if (edges.length > ui.edgeLimit) relationsPanel.append(btn('展开更多关系', () => { ui.edgeLimit += 20; refreshPage(true); }, 'reading-link')); root.append(relationsPanel);
  if (data.entries.length) { const entries = body('card-body link-list'); data.entries.forEach(f => entries.append(pathButton(f.path))); root.append(panel('这一层的脚本入口', entries)); } return root;
}
function duplicateCard(g, key) {
  const labels = {'same-file': '文件内容相同', 'same-implementation': '函数实现相同', 'renamed-implementation': '局部改名后的相同实现', 'role-overlap': '职责重叠线索'};
  const n = body('duplicate-card'), top = body('duplicate-top'); top.append(el('h3', labels[g.kind] || g.kind), tag(g.confidence === 'high' ? '较强证据' : '需要核对', g.confidence === 'high' ? 'blue' : 'amber')); n.append(top, el('p', g.reason));
  const members = body('duplicate-members'); const show = () => { members.replaceChildren(); const visible = ui.expanded.has(key) ? g.members : g.members.slice(0, 4); for (const m of visible) { const row = body('duplicate-member'); row.append(pathButton(m.path, m.line), el('small', `${m.symbol || ''} · L${m.line}${m.end ? '–'+m.end : ''}`)); members.append(row); } }; show(); n.append(members);
  if (g.members.length > 4) n.append(btn(`涉及 ${g.members.length} 个文件 / 定义，展开核对`, () => { ui.expanded.has(key) ? ui.expanded.delete(key) : ui.expanded.add(key); show(); }, 'expand-button')); return n;
}
async function duplicates() {
  const data = await api(queryURL('/api/duplicates', {q: ui.duplicateQuery, offset: ui.duplicateOffset, limit: 20})), root = body('');
  root.append(el('div', '重复候选不是删除建议。测试、平台适配、客户端与服务端，可能有必要保留相似代码。', 'caution'));
  const toolbar = body('toolbar'); toolbar.append(input('duplicate-search', '按涉及的文件路径筛选…', ui.duplicateQuery, value => { ui.duplicateQuery = value; ui.duplicateOffset = 0; }), el('span', `${formatNumber(data.total)} 组候选`, 'counter')); root.append(toolbar);
  if (!data.complete) root.append(el('p', '首轮扫描尚未结束，完整重复分析仍在生成。', 'helper'));
  for (let i = 0; i < data.items.length; i++) root.append(duplicateCard(data.items[i], 'duplicate:'+(i+ui.duplicateOffset)));
  if (!data.items.length) root.append(panel('保留判断的余地', empty(data.complete ? '当前筛选下没有静态候选。\n不同实现的功能重叠，仍可通过独立追问或 AI 逐段探索继续核对。' : '等待完整文件扫描与静态比较。')));
  root.append(pager(data.total, ui.duplicateOffset, 20, offset => { ui.duplicateOffset = offset; refreshPage(); })); return root;
}
async function setAssistant(value) { try { await api('/api/assistant', {assistant: value}); await poll(true); notice('解释后端已切换。主对话继续在原窗口运行。'); } catch (e) { notice(e.message, true); } }
async function chat() {
  const data = await api('/api/chat'), root = body('chat-layout'), intro = body('chat-intro'); intro.append(el('h2', '知道为什么，而不必马上学透'), el('p', '结合当前项目、选中的文件或对话来回答。这里有独立历史，不写入主会话。'));
  const choices = body('suggestions'); for (const [key, label] of [['local', '本地知识卡'], ['codex', '独立 Codex'], ['claude', '独立 Claude']]) { const n = btn(label, () => setAssistant(key), 'button small' + (ui.state.assistant === key ? ' primary' : '')); n.disabled = data.busy; choices.append(n); } intro.append(choices);
  const suggestions = body('suggestions'); for (const q of ['这一步为什么这样设计？', '这个技术解决什么问题？', '有哪些边界和可复用的地方？']) suggestions.append(btn(q, () => { ui.question = q; refreshPage(); }, 'suggestion')); intro.append(suggestions); root.append(intro);
  const history = body('chat-history'); for (const item of data.items) { const n = body('chat-answer'); n.append(tag(item.status, /本地|知识卡/.test(item.status) ? 'amber' : 'purple'), el('p', item.question, 'chat-question')); folded(n, item.answer, 'chat:'+item.id, 1600); history.append(n); } root.append(history);
  if (data.busy) root.append(el('p', '独立助手正在回答，项目与主对话继续更新…', 'busy-indicator pulse'));
  const form = el('form', undefined, 'chat-input'), question = document.createElement('textarea'); question.id = 'chat-question'; question.placeholder = '用熟悉的话问，例如：刚才新增的这个脚本，和原来的有什么区别？'; question.value = ui.question; question.maxLength = 4000; question.oninput = () => ui.question = question.value; form.append(question);
  const bottom = body('chat-input-bottom'); bottom.append(el('span', (ui.contextLabel || (ui.file ? basename(ui.file) : '当前项目与最近进展')) + ' · ' + (ui.state.assistant === 'local' ? '本地规则，非 AI' : '独立 '+ui.state.assistant), 'chat-context')); const submit = el('button', data.busy ? '回答中…' : '发送追问  ↗', 'button primary'); submit.type = 'submit'; submit.disabled = data.busy; bottom.append(submit); form.append(bottom);
  form.onsubmit = async e => { e.preventDefault(); if (!ui.question.trim() || data.busy) return; try { await api('/api/chat', {question: ui.question.trim(), file: ui.file, conversation: ui.session, message_id: ui.focusMessage}); ui.question = ''; await poll(true); } catch (error) { notice(error.message, true); } }; root.append(form); return root;
}
async function poll(force = false) {
  if (polling || ui.stopped) return; polling = true;
  try {
    const state = await api('/api/state'), previous = ui.state; ui.state = state;
    $('project-name').textContent = state.name; $('project-path').textContent = state.project; $('project-path').title = state.project; $('breadcrumb-project').textContent = state.name; $('session-count').textContent = state.sessions;
    document.title = state.name + ' · 项目阅读器'; $('connection').className = 'connection'; $('connection').replaceChildren(el('i', undefined, 'status-dot'), el('span', '实时连接正常'));
    const c = state.coverage; $('scan-label').textContent = c.inventory_complete ? `本轮已扫描 · ${formatNumber(c.inventoried_files)} 个文件 · ${formatNumber(c.source_read)} 个源码已读` : `正在读取 · ${formatNumber(c.inventoried_files)} 个文件已进入台账`;
    $('scan-label').title = state.scan_status; $('assistant-choice').value = ['local', 'codex', 'claude'].includes(state.assistant) ? state.assistant : 'local';
    $('analysis-status').textContent = state.semantic ? `${state.semantic.status} · ${state.semantic.validated}/${state.semantic.total} 段通过引用核验` : '尚未开启 AI 分段探索。';
    if (state.watch_error) notice('部分会话暂时无法读取：'+state.watch_error, true);
    const sourcesChanged = !previous || previous.source_version !== state.source_version;
    const conversationsChanged = !previous || previous.conversation_version !== state.conversation_version;
    const chatChanged = !previous || previous.chat_count !== state.chat_count || previous.chat_busy !== state.chat_busy || previous.assistant !== state.assistant;
    if (force || !previous || (ui.page === 'overview' && (sourcesChanged || conversationsChanged || chatChanged)) || (ui.page === 'conversations' && conversationsChanged && !ui.paused) || (['files', 'architecture', 'duplicates'].includes(ui.page) && sourcesChanged) || (ui.page === 'chat' && chatChanged)) await refreshPage(true);
  } catch (error) { $('connection').className = 'connection offline'; $('connection').replaceChildren(el('i', undefined, 'status-dot'), el('span', '连接已暂停')); notice(error.message + '。服务恢复后会自动重连。', true); }
  finally { polling = false; }
}
document.querySelectorAll('[data-page]').forEach(n => n.onclick = () => go(n.dataset.page));
$('ask-button').onclick = () => ask('');
$('knowledge-toggle').checked = ui.knowledge;
$('knowledge-toggle').onchange = () => { ui.knowledge = $('knowledge-toggle').checked; localStorage.setItem('agent-explain-knowledge', ui.knowledge ? 'on' : 'off'); refreshPage(true); };
$('settings-button').onclick = () => $('settings').showModal();
$('assistant-choice').onchange = () => setAssistant($('assistant-choice').value);
$('analysis-button').onclick = async () => { try { await api('/api/analysis', {}); await poll(true); } catch (e) { $('analysis-status').textContent = e.message; } };
$('stop-button').onclick = async () => { try { await api('/api/stop', {}); ui.stopped = true; $('settings').close(); $('connection').textContent = '阅读器已停止'; notice('本项目阅读器已停止。Codex / Claude 主窗口继续运行。'); } catch (e) { notice(e.message, true); } };
go(ui.page); poll(true); setInterval(poll, 1800);
