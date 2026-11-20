'use strict';
const $ = id => document.getElementById(id);
const route = new URLSearchParams(location.hash.slice(1));
const token = route.get('token') || sessionStorage.getItem('agent-explain-token') || '';
if (token) sessionStorage.setItem('agent-explain-token', token);
const initialView = route.get('view') || 'overview';
const ui = {page: initialView, state: null, session: null, sessionOffset: 0, sessionQuery: '', before: null, paused: false,
  directory: '', archDirectory: '', architectureOffset: 0, architectureFocus: null, file: null, query: '', scope: 'source', offset: 0, duplicateOffset: 0, duplicateQuery: '', duplicateScope: 'all',
  question: '', focusMessage: null, contextLabel: '', codeStart: 1, symbolOffset: 0, folderMore: false, expanded: new Set(), knowledge: localStorage.getItem('agent-explain-knowledge') !== 'off',
  graph: {mode: route.get('map') || 'module', scope: 'source', query: '', expanded: new Set(), offsets: new Map(), cache: new Map(), version: '', pan: {x: 0, y: 0, k: 1}, fit: true, selected: null, dependencies: false}};
let rendering = 0, polling = false, searchTimer;
let disposeMap = () => {};
const pages = {
  overview: ['让项目重新变得清楚', '工作概览', '先看 AI 正在做什么，再按需了解背后的设计。'],
  conversations: ['跟上进展，不必跟着读命令', '项目对话', '已有历史和正在写入的会话放在一起，准备、需求、结果清楚分开。'],
  architecture: ['从整体到局部', '项目架构与目录', '查看模块分工、运行主线和代码中的实际引用。'],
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
function pathButton(path, line) { const n = btn(path, () => { ui.file = path; ui.codeStart = line || 1; ui.symbolOffset = 0; ui.revealSource = Boolean(line); go('files'); }, 'path-link'); n.title = path; return n; }
function input(id, placeholder, value, change) { const n = el('input', undefined, 'search'); n.id = id; n.placeholder = placeholder; n.setAttribute('aria-label', placeholder); n.value = value; n.oninput = () => { change(n.value); clearTimeout(searchTimer); searchTimer = setTimeout(() => refreshPage(), 260); }; return n; }
function pager(total, offset, size, change) { const n = el('div', undefined, 'pager'), previous = btn('上一页', () => change(Math.max(0, offset-size)), 'button small ghost'), next = btn('下一页', () => change(offset+size), 'button small ghost'); previous.disabled = offset <= 0; next.disabled = offset+size >= total; n.append(previous, el('span', `${total ? offset+1 : 0}–${Math.min(offset+size, total)} / ${formatNumber(total)}`), next); return n; }
function breadcrumbs(path, change) { const n = el('div', undefined, 'folder-bar'); n.append(btn('项目根目录', () => change(''), 'folder-chip')); let acc = ''; for (const part of path.split('/').filter(Boolean)) { acc += (acc ? '/' : '') + part; const value = acc; n.append(el('span', '›', 'muted'), btn(part, () => change(value), 'folder-chip')); } return n; }
function ask(question, focus = null) { ui.question = question; ui.focusMessage = focus; ui.contextLabel = ui.file ? basename(ui.file) : focus !== null ? '选中的会话记录' : '当前项目与最近进展'; go('chat'); }
function go(page) {
  if (!pages[page]) page = 'overview';
  ui.page = page; updateRoute();
  document.querySelectorAll('[data-page]').forEach(b => b.classList.toggle('active', b.dataset.page === page));
  const names = pages[page]; $('page-eyebrow').textContent = names[0]; $('page-title').textContent = names[1]; $('page-subtitle').textContent = names[2];
  refreshPage();
}
function updateRoute() {
  const params = new URLSearchParams({token, view: ui.page});
  if (ui.page === 'architecture') params.set('map', ui.graph.mode);
  history.replaceState(null, '', '#' + params);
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
    disposeMap(); disposeMap = () => {};
    $('content').replaceChildren(content);
    content.mountMap?.();
    if (saved) restorePosition(saved);
    if (selectedPage === 'conversations' && ui.before === null && !ui.paused) {
      const transcript = $('transcript');
      const prior = saved?.scroll.find(([key]) => key === 'transcript');
      if (!prior || saved?.atBottom) transcript?.scrollTo({top: transcript.scrollHeight});
    }
  } catch (error) { if (request === rendering) notice(error.message, true); }
}
function workObjective(objective, key) {
  const box = body('work-objective');
  const request = objective?.request, goal = objective?.goal;
  if (goal) {
    const statuses = {active: '进行中', complete: '已完成', completed: '已完成', paused: '已暂停', blocked: '受阻', budget_limited: '达到预算上限', usage_limited: '达到用量上限'};
    box.append(el('h3', `Codex 工作目标 · ${statuses[goal.status] || goal.status || '已记录'}`));
    folded(box, goal.text, `${key}:goal:${goal.text}`, 300);
  }
  if (request && request.text !== goal?.text) {
    const labels = {current_turn: '本轮任务', previous_request: '沿用的任务', latest_saved: '最近任务'};
    box.append(el('h3', labels[objective.request_kind] || '用户任务'));
    folded(box, request.text, `${key}:request:${request.message_id}`, 380);
  }
  if (objective?.follow_up && objective.follow_up.text !== request?.text) {
    box.append(el('h3', '本轮补充'));
    folded(box, objective.follow_up.text, `${key}:follow:${objective.follow_up.message_id}`, 240);
  }
  if (!goal && !request) box.append(el('p', '这份记录还没有保存明确的任务。', 'helper'));
  return box;
}
function overview() {
  const s = ui.state, c = s.coverage, root = body('');
  const stats = el('div', undefined, 'stats');
  for (const [title, value, note] of [['项目会话', formatNumber(s.sessions), `${formatNumber(s.messages)} 条可读消息 · 自动跟随`], ['源码文件', `${formatNumber(c.source_read)} / ${formatNumber(c.source_files)}`, c.inventory_complete ? '本轮文件扫描完成' : '首轮扫描中，数量继续增加'], ['重复候选', c.inventory_complete ? formatNumber(s.duplicates) : '分析中', '候选供核对，不等于可删除']]) {
    const n = el('div', undefined, 'stat'); n.append(el('div', title, 'stat-title'), el('div', value, 'stat-value'), el('div', note, 'stat-note')); stats.append(n);
  }
  root.append(stats);
  const grid = el('div', undefined, 'overview-grid'), left = body('stack'), right = body('stack');
  const recent = body('activity'), latest = s.latest;
  if (latest) {
    const kicker = el('div', undefined, 'card-kicker'); kicker.append(tag(latest.agent === 'codex' ? 'Codex' : 'Claude', 'green'), el('span', savedStatus(latest.saved_turn))); recent.append(kicker);
    recent.append(workObjective(latest.objective, latest.conversation));
    recent.append(el('div', '最近的准备 / 进展', 'activity-label'));
    const prep = body('activity-block'); folded(prep, latest.preparation || '本轮尚无可读进展。', 'overview-prep-'+(latest.preparation || '').length, 330);
    recent.append(prep, el('div', undefined, 'activity-separator'), el('div', latest.result ? '本轮结果' : latest.previous_result ? '上一轮结果' : '结果', 'activity-label'));
    const result = body('activity-block'); folded(result, latest.result || latest.previous_result || '本轮尚无结果。', 'overview-result-'+(latest.result || latest.previous_result || '').length, 330); recent.append(result);
    recent.append(btn('进入这份对话，查看完整上下文 →', () => { ui.session = latest.conversation; ui.before = null; go('conversations'); }, 'reading-link'));
  } else recent.append(empty('正在寻找与这个项目关联的原生会话。\n你可以让 Codex / Claude 继续在原窗口工作。'));
  left.append(panel('现在在做什么', recent, tag('实时记录', 'green')));
  const maps = panel('项目架构');
  for (const [icon, title, text, mode] of [['◇', '模块协作与主流程', '看项目如何启动，模块之间怎样协作', 'module'], ['▤', '目录与文件职责', '展开目录，查看用途、脚本和重复候选', 'structure']]) {
    const n = btn('', () => { resetMap(mode); go('architecture'); }, 'map-entry'); n.append(el('span', icon, 'entry-icon')); const copy = body(''); copy.append(el('strong', title), el('small', text)); n.append(copy, el('span', '›', 'chevron')); maps.append(n);
  }
  right.append(maps);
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
    transcript.append(el('p', '工具命令与内部思考已过滤。更早记录按页读取，不会因为界面折叠而丢弃。', 'helper'));
    pane.append(workObjective(transcriptData.objective, ui.session), transcript); split.append(pane);
  } else split.append(panel('可读对话', empty('选择左侧会话，开始阅读。')));
  root.append(split); return root;
}
function disclosure(title, key, children) { const n = document.createElement('details'); n.dataset.key = key; n.append(el('summary', title)); for (const child of children) n.append(child); return n; }
function evidenceRows(evidence) {
  const rows = body('evidence-list');
  for (const item of evidence || []) {
    const row = body('evidence-row');
    const path = item.path || item.from;
    if (path) row.append(pathButton(path, item.line));
    if (item.line) row.append(el('span', `L${item.line}`, 'helper'));
    if (item.quote || item.symbol) row.append(el('p', item.quote || item.symbol, 'evidence-quote'));
    rows.append(row);
  }
  return rows;
}
function responsibilityText(responsibility, key) {
  const content = body('responsibility-block');
  if (!responsibility) return content;
  content.append(el('p', responsibility.summary, 'responsibility'));
  const basis = {documented: '项目文档', source: '源码线索', 'ai-reviewed': '已核验的 AI 分析'}[responsibility.basis];
  if (responsibility.evidence?.length) content.append(disclosure(basis ? `${basis} · 查看引用` : '查看引用', `responsibility:${key}`, [evidenceRows(responsibility.evidence)]));
  return content;
}
async function fileDetails(path) {
  const f = await api(queryURL('/api/file', {path, start: ui.codeStart, symbol_offset: ui.symbolOffset}));
  ui.codeStart = f.source_start;
  const root = body(''), head = body('detail-header'); head.append(el('h2', basename(path)), el('p', path, 'detail-path'));
  const meta = body('session-top'); meta.append(tag(statusName(f.status), f.status === 'read' ? 'green' : 'amber'), tag(`${formatNumber(f.lines)} 行`), tag(f.engine === 'python-ast' ? 'Python 语法分析' : f.engine === 'lexical' ? '词法线索' : f.kind)); head.append(meta); root.append(head);
  const detail = body('detail-content'); detail.dataset.scroll = 'file-detail';
  detail.append(responsibilityText(f.responsibility, path));
  if (f.review?.flow) detail.append(el('p', f.review.flow, 'responsibility'));
  if (ui.knowledge) detail.append(btn('✧ 追问设计和原理', () => { ui.file = path; ask('请结合当前职责和调用证据，简短解释设计原理、选型与能力边界。'); }, 'button small'));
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
  const sourceDetails = disclosure(`阅读源码证据 · ${formatNumber(f.source_total)} 行`, path+':source', [source]);
  sourceDetails.open = Boolean(ui.revealSource);
  detail.append(sourceDetails); root.append(detail); return root;
}
async function files() {
  const data = await api(queryURL('/api/files', {q: ui.query, directory: ui.directory, scope: ui.scope, offset: ui.offset, limit: 60})), root = body('');
  const toolbar = body('toolbar'); toolbar.append(input('file-search', '搜索文件名或路径…', ui.query, value => { ui.query = value; ui.offset = 0; }));
  const select = el('select', undefined, 'compact-select'); select.setAttribute('aria-label', '文件显示范围'); for (const [value, label] of [['source', '脚本 / 源码'], ['all', '全部文件台账']]) { const o = el('option', label); o.value = value; o.selected = ui.scope === value; select.append(o); } select.onchange = () => { ui.scope = select.value; ui.offset = 0; refreshPage(); }; toolbar.append(select, el('span', `${formatNumber(data.total)} 个文件`, 'counter')); root.append(toolbar, breadcrumbs(ui.directory, path => { ui.directory = path; ui.offset = 0; refreshPage(); }));
  toolbar.append(btn('在思维导图中看', () => { resetMap('files', ui.directory); go('architecture'); }, 'button small ghost'));
  const folders = body('folder-summaries');
  for (const f of data.folders.slice(0, ui.folderMore ? undefined : 6)) {
    const n = btn('', () => { ui.directory = f.path; ui.file = null; ui.offset = 0; ui.folderMore = false; refreshPage(); }, 'folder-summary');
    n.append(el('strong', f.name), el('span', f.responsibility?.summary || statusName(f.status)));
    folders.append(n);
  }
  if (data.folders.length > 6) folders.append(btn(ui.folderMore ? '收起目录' : `更多目录 · ${data.folders.length-6}`, () => { ui.folderMore = !ui.folderMore; refreshPage(true); }, 'folder-chip'));
  if (folders.children.length) root.append(folders);
  const split = body('split files-split'), list = body('scroll-panel'); list.dataset.scroll = 'file-list';
  for (const f of data.items) {
    const n = btn('', () => { ui.file = f.path; ui.codeStart = 1; ui.symbolOffset = 0; ui.revealSource = false; refreshPage(true); }, 'file-row' + (ui.file === f.path ? ' selected' : ''));
    const copy = body('file-copy');
    copy.append(el('div', basename(f.path), 'file-name'), el('div', short(f.responsibility?.summary, 135), 'file-role'), el('div', f.path, 'file-path'));
    n.append(copy);
    if (f.duplicates) n.append(tag('重叠候选', 'amber')); else if (f.entry) n.append(tag('入口', 'green'));
    n.title = f.responsibility?.summary || ''; list.append(n);
  }
  if (!data.items.length) list.append(empty(data.complete ? '没有匹配文件，或该目录已明确排除。' : '这部分还在扫描，文件会继续进入台账。'));
  const filePanel = panel('每个文件都有来处', list); filePanel.append(pager(data.total, ui.offset, 60, offset => { ui.offset = offset; refreshPage(); })); split.append(filePanel);
  if (ui.file) { try { const detail = await fileDetails(ui.file); const p = el('section', undefined, 'card'); p.append(detail); split.append(p); } catch (error) { ui.file = null; split.append(panel('文件台账已更新', empty('该文件已移出当前台账，或尚未读取。请在左侧重新选择。'))); } }
  else split.append(panel(ui.directory ? `${basename(ui.directory)} 的职责` : '项目职责', responsibilityText(data.responsibility, ui.directory)));
  root.append(split); return root;
}
function resetMap(mode = ui.graph.mode, directory = '') {
  Object.assign(ui.graph, {mode, query: '', selected: null, fit: true, pan: {x: 0, y: 0, k: 1}});
  delete ui.graph.pendingFocus;
  ui.graph.expanded.clear(); ui.graph.offsets.clear(); ui.archDirectory = directory;
  ui.architectureOffset = 0; ui.architectureFocus = null;
  updateRoute();
}
function svgElement(name, attrs = {}, text) {
  const n = document.createElementNS('http://www.w3.org/2000/svg', name);
  for (const [key, value] of Object.entries(attrs)) n.setAttribute(key, value);
  if (text !== undefined) n.textContent = text;
  return n;
}
function svgAction(node, label, action) {
  node.setAttribute('role', 'button'); node.setAttribute('tabindex', '0'); node.setAttribute('aria-label', label);
  node.addEventListener('click', event => { event.stopPropagation(); action(); });
  node.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); event.stopPropagation(); action(); } });
}
function moduleButton(node, action, selected = false) {
  const n = btn('', action, 'module-tile' + (selected ? ' selected' : ''));
  n.append(el('strong', node.name), el('span', short(node.responsibility?.summary, 90)));
  n.title = node.responsibility?.summary || node.path;
  return n;
}
async function moduleArchitecture(root) {
  const directory = ui.archDirectory, pageSize = 12;
  const data = await api(queryURL('/api/architecture', {directory, offset: ui.architectureOffset, limit: pageSize, focus: ui.architectureFocus}));
  const flows = body('card-body');
  for (const flow of data.documented_flows || []) {
    const chain = el('ol', undefined, 'architecture-chain');
    for (const stage of flow.stages) chain.append(el('li', stage));
    flows.append(chain, evidenceRows([flow.evidence]));
  }
  if (flows.children.length) root.append(panel('项目文档中的运行主线', flows));
  if (data.entries?.length) {
    const entries = body('card-body entry-list');
    const renderEntry = entry => {
      const item = body('architecture-entry');
      item.append(pathButton(entry.path, entry.line), el('p', entry.responsibility?.summary || entry.name, 'helper'));
      if (entry.evidence) item.append(evidenceRows([entry.evidence]));
      return item;
    };
    entries.append(renderEntry(data.entries[0]));
    const section = panel(data.entries[0].kind === 'documented' ? '文档中的启动入口' : '源码中的启动入口', entries);
    if (data.entries.length > 1) {
      const other = body('card-body entry-list');
      for (const entry of data.entries.slice(1)) other.append(renderEntry(entry));
      const more = disclosure(`本层检出 ${data.entry_total} 处 · 查看本页其他 ${data.entries.length-1} 处`, `entry:${directory}`, [other]);
      more.className = 'entry-more';
      section.append(more);
    }
    root.append(section);
  }
  const nodes = new Map([...data.nodes, ...data.related_nodes].map(n => [n.path, n]));
  const choose = path => { ui.architectureFocus = path; refreshPage(true); };
  const view = body('card-body module-architecture');
  const nodePicker = body('module-picker');
  const focal = nodes.get(data.focus);
  for (const node of data.nodes) nodePicker.append(moduleButton(node, () => choose(node.path), node.path === focal?.path));
  view.append(nodePicker);
  if (focal) {
    const graph = body('collaboration-diagram');
    const center = body('collaboration-center');
    center.append(el('h3', focal.name), responsibilityText(focal.responsibility, `module:${focal.path}`));
    const folder = ['folder', 'directory'].includes(focal.kind);
    center.append(btn(folder ? '查看模块内部 →' : '查看文件证据 →', () => {
      if (folder) { resetMap('module', focal.path); refreshPage(); }
      else { ui.file = focal.path; ui.codeStart = 1; ui.symbolOffset = 0; go('files'); }
    }, 'button small ghost'));
    for (const [direction, heading, arrow] of [['incoming', '引用本模块', '→'], ['outgoing', '本模块引用', '→']]) {
      if (direction === 'outgoing') graph.append(center);
      const column = body(`collaboration-side ${direction}`), inbound = direction === 'incoming';
      column.append(el('h3', heading));
      const edges = data.edges.filter(e => (inbound ? e.to : e.from) === focal.path);
      for (const edge of edges) {
        const peerPath = inbound ? edge.from : edge.to, peer = nodes.get(peerPath);
        if (!peer) continue;
        const row = body('collaboration-edge');
        const title = body('collaboration-link');
        const connector = el('span', arrow, 'edge-arrow'); connector.setAttribute('aria-hidden', 'true');
        const tile = moduleButton(peer, () => choose(peer.path));
        title.append(...(inbound ? [tile, connector] : [connector, tile]));
        row.append(title, disclosure(`${edge.imports || 0} 处导入 · ${edge.calls || 0} 处调用`, `edge:${edge.from}:${edge.to}`, [evidenceRows(edge.evidence)]));
        column.append(row);
      }
      if (!edges.length) column.append(el('p', '当前范围没有已解析的关系。', 'helper'));
      graph.append(column);
    }
    view.append(graph);
  } else view.append(empty(data.complete ? '当前目录没有可展示的模块。' : '正在读取模块和引用。'));
  view.append(el('p', `当前聚焦 ${formatNumber(data.focus_edge_total)} 组关系，全层 ${formatNumber(data.edge_total)} 组。箭头从引用方指向被引用方。`, 'helper'));
  const architecturePanel = panel('模块协作', view);
  if (data.total > pageSize) architecturePanel.append(pager(data.total, data.offset, pageSize, offset => { ui.architectureOffset = offset; ui.architectureFocus = null; refreshPage(); }));
  root.append(architecturePanel);
  return root;
}
async function architecture() {
  const g = ui.graph, version = `${ui.state.source_version}:${ui.state.semantic_version}`;
  if (g.version !== version) { g.cache.clear(); g.version = version; }
  const root = body('mindmap-page'), toolbar = body('mind-toolbar'), tabs = body('mind-tabs');
  for (const [mode, label] of [['module', '模块协作'], ['structure', '目录思维导图'], ['files', '逐文件图']]) {
    const tab = btn(label, () => { resetMap(mode); refreshPage(); }, 'mind-tab' + (g.mode === mode ? ' active' : ''));
    tab.dataset.mapMode = mode; tab.setAttribute('aria-pressed', String(g.mode === mode)); tabs.append(tab);
  }
  toolbar.append(tabs);
  if (g.mode === 'module') {
    root.append(toolbar, breadcrumbs(ui.archDirectory, path => { resetMap(g.mode, path); refreshPage(); }));
    return moduleArchitecture(root);
  }
  const tools = body('mind-options');
  if (g.mode === 'files') tools.append(input('map-search', '在全项目查找脚本…', g.query, value => { g.query = value; g.offsets.clear(); g.expanded.clear(); g.selected = null; g.fit = true; }));
  const scope = el('select', undefined, 'compact-select'); scope.setAttribute('aria-label', '思维导图范围');
  for (const [value, label] of [['source', g.mode === 'files' ? '脚本 / 源码' : '已展开的目录'], ['all', g.mode === 'files' ? '全部文件台账' : '含排除目录']]) { const o = el('option', label); o.value = value; o.selected = value === g.scope; scope.append(o); }
  scope.onchange = () => { g.scope = scope.value; g.offsets.clear(); g.expanded.clear(); g.selected = null; g.fit = true; refreshPage(); };
  tools.append(scope);
  const deps = el('label', undefined, 'toggle-label'), check = el('input'); check.type = 'checkbox'; check.checked = g.dependencies;
  check.onchange = () => { g.dependencies = check.checked; refreshPage(true); }; deps.append(check, el('span', '静态依赖')); tools.append(deps); toolbar.append(tools); root.append(toolbar);
  root.append(breadcrumbs(ui.archDirectory, path => { resetMap(g.mode, path); refreshPage(); }));
  const shell = body('mindmap-shell'), stage = body('mind-stage'); root.append(shell); shell.append(stage);
  const svg = svgElement('svg', {class: 'mind-canvas', role: 'group', 'aria-label': g.mode === 'files' ? '逐文件思维导图，选择节点查看职责与重复线索' : '项目目录思维导图，展开分支查看分工'});
  const plane = svgElement('g'); svg.append(plane); stage.append(svg);
  const load = async (path, isRoot = false) => {
    const q = isRoot && g.mode === 'files' ? g.query : '', offset = g.offsets.get(path) || 0;
    const key = JSON.stringify([path, g.mode, g.scope, q, offset]);
    if (!g.cache.has(key)) g.cache.set(key, api(queryURL('/api/tree', {directory: path, mode: g.mode, scope: g.scope, q, offset, limit: 8})));
    let data;
    try { data = await g.cache.get(key); } catch (error) { g.cache.delete(key); throw error; }
    const nodes = await Promise.all(data.nodes.map(async record => ({...record, children: g.expanded.has(record.path) && record.expandable ? (await load(record.path)).nodes : []})));
    const changePage = next => { g.offsets.set(path, next); g.selected = null; refreshPage(true); };
    if (offset > 0) nodes.unshift({name: '上一组', kind: 'pager', path: path+':previous', note: `回到第 ${Math.max(1, offset-7)} 项`, action: () => changePage(Math.max(0, offset-8)), children: []});
    if (data.has_more) nodes.push({name: `还有 ${formatNumber(data.total-offset-data.nodes.length)} 项`, kind: 'pager', path: path+':next', note: `下一组 · 共 ${formatNumber(data.total)} 项`, action: () => changePage(offset+8), children: []});
    return {nodes, responsibility: data.responsibility};
  };
  const top = await load(ui.archDirectory, true);
  const tree = {path: ui.archDirectory, name: g.query && g.mode === 'files' ? '搜索结果' : basename(ui.archDirectory) || ui.state.name, kind: 'root', children: top.nodes, responsibility: top.responsibility, x: 0, y: 0, width: 222, height: 104};
  const positioned = [tree], edges = [];
  function measure(node) { node.width = 244; node.height = node.kind === 'pager' ? 64 : 98; node.span = Math.max(node.height, node.children.reduce((sum, c) => sum+measure(c)+24, -24)); return node.span; }
  function place(nodes, side, depth, center, parent) {
    let y = center - nodes.reduce((sum, n) => sum+n.span+24, -24)/2;
    for (const node of nodes) {
      node.x = side * (338+(depth-1)*338); node.y = y+node.span/2; positioned.push(node); edges.push([parent, node]);
      place(node.children, side, depth+1, node.y, node); y += node.span+24;
    }
  }
  tree.children.forEach(measure);
  const mid = Math.ceil(tree.children.length/2);
  place(tree.children.slice(0, mid), 1, 1, 0, tree); place(tree.children.slice(mid), -1, 1, 0, tree);
  for (const [a, b] of edges) {
    const side = b.x > a.x ? 1 : -1, x1 = a.x+side*a.width/2, x2 = b.x-side*b.width/2, bend = (x1+x2)/2;
    plane.append(svgElement('path', {d: `M${x1},${a.y} C${bend},${a.y} ${bend},${b.y} ${x2},${b.y}`, class: 'mind-edge'}));
  }
  let dependencyCount = 0;
  if (g.dependencies) {
    const data = await api(queryURL('/api/architecture', {directory: ui.archDirectory})), byPath = new Map(positioned.map(n => [n.path, n]));
    const defs = svgElement('defs'), marker = svgElement('marker', {id: 'dependency-arrow', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 5, markerHeight: 5, orient: 'auto-start-reverse'});
    marker.append(svgElement('path', {d: 'M0 0 L10 5 L0 10 Z', fill: '#879cc0'})); defs.append(marker); svg.prepend(defs);
    for (const edge of data.edges) {
      const a = byPath.get(edge.from), b = byPath.get(edge.to); if (!a || !b) continue;
      const ay = a.y+(b.y > a.y ? a.height/2 : -a.height/2), by = b.y+(b.y > a.y ? -b.height/2 : b.height/2);
      const path = svgElement('path', {d: `M${a.x},${ay} C${a.x+70},${(ay+by)/2} ${b.x+70},${(ay+by)/2} ${b.x},${by}`, class: 'mind-dependency', 'marker-end': 'url(#dependency-arrow)'});
      path.append(svgElement('title', {}, `${edge.from} → ${edge.to} · ${edge.count} 处静态引用`)); plane.append(path); dependencyCount++;
    }
  }
  const selectNode = node => { g.selected = node.path; g.pendingFocus = node.path; ui.codeStart = 1; ui.symbolOffset = 0; ui.revealSource = false; refreshPage(true); };
  for (const node of positioned) {
    const selected = g.selected !== null && node.path === g.selected;
    const group = svgElement('g', {class: 'mind-node '+node.kind+(selected ? ' selected' : ''), transform: `translate(${node.x-node.width/2} ${node.y-node.height/2})`, 'data-path': node.path});
    group.append(svgElement('rect', {width: node.width, height: node.height, rx: 12}));
    const label = node.kind === 'root' ? (g.mode === 'files' ? '逐文件职责图' : '项目结构图') : node.kind === 'pager' ? '继续浏览' : node.kind === 'folder' ? '▤ 目录' : node.duplicates ? `相似候选 · ${node.duplicates} 组` : node.entries ? '脚本 · 含主入口' : '文件';
    group.append(svgElement('text', {x: 18, y: 22, class: 'mind-kicker'+(node.duplicates ? ' duplicate' : '')}, label));
    group.append(svgElement('text', {x: 18, y: 44, class: 'mind-name'}, short(node.name, node.kind === 'root' ? 20 : 24)));
    const note = node.kind === 'root' && g.query ? '全项目匹配 · 按组浏览' : node.responsibility?.summary || node.purpose || statusName(node.status);
    if (node.kind === 'pager') group.querySelector('.mind-kicker').textContent = node.note;
    else group.append(svgElement('text', {x: 18, y: 66, class: 'mind-note', 'data-wrap': ''}, short(note.replace(/\s+/g, ' '), 96)));
    group.append(svgElement('title', {}, `${node.path || ui.state.project}\n${note || ''}`));
    svgAction(group, node.kind === 'pager' ? node.name : `查看 ${node.name}`, () => node.action ? node.action() : selectNode(node));
    if (node.expandable) {
      const toggle = svgElement('g', {class: 'mind-expand', transform: `translate(${node.width-14} 14)`, 'data-expand': node.path});
      toggle.append(svgElement('circle', {r: 12}), svgElement('text', {'text-anchor': 'middle', y: 4}, g.expanded.has(node.path) ? '−' : '+'));
      svgAction(toggle, (g.expanded.has(node.path) ? '收起 ' : '展开 ')+node.name, () => { g.expanded.has(node.path) ? g.expanded.delete(node.path) : g.expanded.add(node.path); refreshPage(true); }); group.append(toggle);
      group.addEventListener('dblclick', () => { resetMap(g.mode, node.path); refreshPage(); });
    }
    plane.append(group);
  }
  if (!tree.children.length) stage.append(el('div', '这一层暂时没有匹配节点。可以更改范围，或返回上一级。', 'mind-empty'));
  const controls = body('mind-controls'), zoomLabel = el('span', '', 'mind-zoom'); let width = 0, height = 0;
  function transform() { plane.setAttribute('transform', `translate(${width/2+g.pan.x} ${height/2+g.pan.y}) scale(${g.pan.k})`); zoomLabel.textContent = Math.round(g.pan.k*100)+'%'; }
  function fit() {
    const minX = Math.min(...positioned.map(n => n.x-n.width/2)), maxX = Math.max(...positioned.map(n => n.x+n.width/2));
    const minY = Math.min(...positioned.map(n => n.y-n.height/2)), maxY = Math.max(...positioned.map(n => n.y+n.height/2));
    const k = Math.max(.12, Math.min(1, (width-90)/(maxX-minX), (height-120)/(maxY-minY)));
    g.pan = {x: -(minX+maxX)*k/2, y: -(minY+maxY)*k/2, k}; g.fit = false; transform();
  }
  function zoom(factor, x = width/2, y = height/2) {
    const previous = g.pan.k, next = Math.max(.12, Math.min(2.5, previous*factor));
    g.pan.x = x-width/2-(x-width/2-g.pan.x)*next/previous; g.pan.y = y-height/2-(y-height/2-g.pan.y)*next/previous; g.pan.k = next; transform();
  }
  const zoomOut = btn('−', () => zoom(1/1.2), 'mind-control'), zoomIn = btn('+', () => zoom(1.2), 'mind-control'); zoomOut.setAttribute('aria-label', '缩小思维导图'); zoomIn.setAttribute('aria-label', '放大思维导图');
  controls.append(zoomOut, zoomLabel, zoomIn, btn('适应画布', fit, 'mind-control'), btn('收起分支', () => { g.expanded.clear(); g.selected = null; g.fit = true; refreshPage(); }, 'mind-control'), btn('全屏', async () => { try { document.fullscreenElement ? await document.exitFullscreen() : await shell.requestFullscreen(); } catch (error) { notice(error.message, true); } }, 'mind-control'));
  stage.append(controls, el('div', '拖动画布平移 · 滚轮缩放 · + 展开分支', 'mind-hint'));
  const legend = body('mind-legend'); legend.append(el('span', '— 目录包含关系'), el('span', g.dependencies ? `⇢ 当前可见节点间 ${dependencyCount} 组静态依赖` : '静态依赖可按需开启'), el('span', '依赖是流程线索，运行顺序需进一步核实'));
  root.append(legend);
  if (!ui.state.coverage.inventory_complete) root.append(el('p', '正在实际读取文件，节点与数量会继续更新。', 'helper'));
  if (g.selected !== null) {
    const node = positioned.find(n => n.path === g.selected);
    if (node && node.kind !== 'pager') {
      const drawer = el('aside', undefined, 'mind-drawer'), heading = body('mind-drawer-top'); heading.append(el('span', '节点详情'), btn('×', () => { g.selected = null; refreshPage(true); }, 'icon-button')); drawer.append(heading); shell.append(drawer);
      if (node.kind === 'file') {
        const actions = body('mind-drawer-actions'); actions.append(btn('打开完整文件页 →', () => { ui.file = node.path; go('files'); }, 'reading-link')); drawer.append(actions, await fileDetails(node.path));
      } else {
        const copy = body('mind-folder-detail'); copy.append(el('h2', node.name), el('p', node.path || ui.state.project, 'detail-path'));
        copy.append(responsibilityText(node.responsibility, `map:${node.path}`));
        if (node.kind !== 'root') copy.append(el('p', `${formatNumber(node.source)} 个源码文件 · ${formatNumber(node.entries)} 个主入口线索`, 'coverage-line'));
        const actions = body('mind-folder-actions');
        if (node.expandable) actions.append(btn('聚焦这个分支', () => { resetMap(g.mode, node.path); refreshPage(); }, 'button small primary'));
        actions.append(btn('查看模块协作', () => { resetMap('module', node.path); refreshPage(); }, 'button small'));
        actions.append(btn('查看逐文件图', () => { resetMap('files', node.path); refreshPage(); }, 'button small'), btn('查看文件清单', () => { ui.directory = node.path; ui.file = null; ui.offset = 0; go('files'); }, 'button small ghost'));
        copy.append(actions); drawer.append(copy);
      }
    }
  }
  svg.addEventListener('wheel', event => { event.preventDefault(); const r = svg.getBoundingClientRect(); zoom(Math.exp(-event.deltaY*.0015), event.clientX-r.left, event.clientY-r.top); }, {passive: false});
  let dragging = null;
  svg.addEventListener('pointerdown', event => { if (event.button !== 0 || event.target.closest('.mind-node')) return; dragging = {x: event.clientX, y: event.clientY}; svg.setPointerCapture(event.pointerId); svg.classList.add('dragging'); });
  svg.addEventListener('pointermove', event => { if (!dragging) return; g.pan.x += event.clientX-dragging.x; g.pan.y += event.clientY-dragging.y; dragging = {x: event.clientX, y: event.clientY}; transform(); });
  const endDrag = () => { dragging = null; svg.classList.remove('dragging'); }; svg.addEventListener('pointerup', endDrag); svg.addEventListener('pointercancel', endDrag);
  root.mountMap = () => {
    for (const text of plane.querySelectorAll('.mind-name, .mind-note')) {
      const available = Number(text.parentNode.querySelector('rect').getAttribute('width'))-36;
      const full = text.textContent;
      let length = full.length;
      while (length > 1 && text.getComputedTextLength() > available) { length--; text.textContent = full.slice(0, length); }
      if (length < full.length && text.hasAttribute('data-wrap')) {
        const rest = full.slice(length).trim();
        const line = svgElement('tspan', {x: 18, dy: 16}, rest); text.append(line);
        let end = rest.length;
        while (end > 1 && line.getComputedTextLength() > available) { end--; line.textContent = rest.slice(0, end)+'…'; }
      } else if (length < full.length) text.textContent = full.slice(0, length-1)+'…';
    }
    const resize = () => {
      width = stage.clientWidth; height = stage.clientHeight; svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
      if (g.pendingFocus !== undefined) { const selected = positioned.find(n => n.path === g.pendingFocus); if (selected) { g.pan.x = -selected.x*g.pan.k; g.pan.y = -selected.y*g.pan.k; } delete g.pendingFocus; g.fit = false; }
      g.fit ? fit() : transform();
    };
    const observer = new ResizeObserver(resize); observer.observe(stage); resize(); disposeMap = () => observer.disconnect();
  };
  return root;
}

function duplicateCard(g, key) {
  const labels = {'identical-file': '文件内容相同', 'same-file': '文件内容相同', 'same-implementation': '函数实现相同', 'renamed-implementation': '局部改名后的相同实现', 'role-overlap': '职责重叠线索', 'copied-block': '跨文件重复代码段', 'normalized-file': '格式不同的相同源码', 'similar-implementation': '实现相似', 'ai-feature-overlap': 'AI 功能对照'};
  const n = body('duplicate-card'), top = body('duplicate-top'); top.append(el('h3', labels[g.kind] || g.kind), tag(g.confidence === 'high' ? '较强证据' : '需要核对', g.confidence === 'high' ? 'blue' : 'amber')); n.append(top, el('p', g.reason));
  const evidence = g.evidence;
  if (evidence?.shared_calls?.length) n.append(el('p', `共同操作 · ${evidence.shared_calls.slice(0, 6).join('、')}`, 'helper'));
  if (g.relationship) top.append(tag({duplicate_candidate: '功能重叠候选', intentional_layers: '可能是必要分层', unknown: '待进一步确认'}[g.relationship] || 'AI 判断'));
  const members = body('duplicate-members'); const show = () => { members.replaceChildren(); const visible = ui.expanded.has(key) ? g.members : g.members.slice(0, 4); for (const m of visible) { const row = body('duplicate-member'); row.append(pathButton(m.path, m.line), el('small', `${m.symbol || ''} · L${m.line}${m.end ? '–'+m.end : ''}`)); if (m.quote) row.append(el('small', short(m.quote, 140))); members.append(row); } }; show(); n.append(members);
  if (g.members.length > 4) n.append(btn(`涉及 ${g.members.length} 个文件 / 定义，展开核对`, () => { ui.expanded.has(key) ? ui.expanded.delete(key) : ui.expanded.add(key); show(); }, 'expand-button')); return n;
}
async function duplicates() {
  const data = await api(queryURL('/api/duplicates', {q: ui.duplicateQuery, scope: ui.duplicateScope, offset: ui.duplicateOffset, limit: 20})), root = body('');
  const coverage = data.coverage || {};
  const detail = body('card-body');
  detail.append(el('p', `${formatNumber(data.static_total)} 组静态候选 · ${formatNumber(data.ai_total)} 组带引用的 AI 对照`, 'coverage-line'));
  const limits = body('duplicate-limits');
  limits.append(el('p', `已纳入 ${formatNumber(coverage.nonempty_sources)} 个非空源码，${formatNumber(coverage.tokenized_sources)} 个做过词法比较，${formatNumber(coverage.similarity_pairs)} 对函数做过结构相似比较。`, 'coverage-line'));
  limits.append(el('p', `未读源码 ${formatNumber(coverage.unread_sources)} 个，排除目录 ${formatNumber(coverage.excluded_directories)} 个，过密候选组 ${formatNumber((coverage.similarity_skipped_buckets || 0)+(coverage.statement_skipped_buckets || 0))} 组，超长函数 ${formatNumber(coverage.similarity_oversize_functions)} 个。`, 'coverage-line'));
  limits.append(el('p', data.script_pairs == null ? '功能等价尚未完成 AI 对照；不同写法和动态调用可能需要人工核对。' : `功能对照已核验 ${formatNumber(data.compared_pairs)} / ${formatNumber(data.script_pairs)} 对脚本。`, 'coverage-line'));
  detail.append(disclosure('扫描覆盖与遗漏范围', 'duplicate-coverage', [limits]));
  root.append(panel('重复扫描范围', detail));
  const toolbar = body('toolbar duplicate-toolbar');
  toolbar.append(input('duplicate-search', '筛选文件路径或函数名…', ui.duplicateQuery, value => { ui.duplicateQuery = value; ui.duplicateOffset = 0; }));
  const select = el('select', undefined, 'compact-select'); select.setAttribute('aria-label', '候选来源');
  const filters = [['all', '全部重复候选'], ['static', '全部静态候选'], ['identical-file', '全文相同'], ['normalized-file', '词元相同'],
    ['same-implementation', '函数实现相同'], ['renamed-implementation', '局部改名'], ['copied-block', '重复代码段'],
    ['similar-implementation', '实现相似'], ['role-overlap', '同名职责重叠'], ['ai', 'AI 功能对照'], ['unreferenced', '无已解析调用线索']];
  for (const [value, label] of filters) {
    const option = el('option', label); option.value = value; option.selected = value === ui.duplicateScope; select.append(option);
  }
  select.onchange = () => { ui.duplicateScope = select.value; ui.duplicateOffset = 0; refreshPage(); };
  toolbar.append(select, el('span', `${formatNumber(data.total)} 项`, 'counter')); root.append(toolbar);
  if (!data.complete) root.append(el('p', '首轮扫描尚未结束，完整重复分析仍在生成。', 'helper'));
  for (let i = 0; i < data.items.length; i++) {
    const item = data.items[i];
    if (ui.duplicateScope === 'unreferenced') {
      const note = body('duplicate-card'); note.append(el('h3', item.symbol), el('p', item.reason), pathButton(item.path, item.line)); root.append(note);
    } else root.append(duplicateCard(item, `duplicate:${ui.duplicateScope}:${i+ui.duplicateOffset}`));
  }
  if (!data.items.length) root.append(empty(data.complete ? '当前范围没有匹配记录。' : '正在生成重复候选。'));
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
    const state = await api(queryURL('/api/state', {session: ui.page === 'conversations' ? ui.session : null})), previous = ui.state; ui.state = state;
    $('project-name').textContent = state.name; $('project-path').textContent = state.project; $('project-path').title = state.project; $('breadcrumb-project').textContent = state.name; $('session-count').textContent = state.sessions;
    document.title = state.name + ' · 项目阅读器'; $('connection').className = 'connection'; $('connection').replaceChildren(el('i', undefined, 'status-dot'), el('span', '实时连接正常'));
    const c = state.coverage; $('scan-label').textContent = c.inventory_complete ? `本轮已扫描 · ${formatNumber(c.inventoried_files)} 个文件 · ${formatNumber(c.source_read)} 个源码已读` : `正在读取 · ${formatNumber(c.inventoried_files)} 个文件已进入台账`;
    $('scan-label').title = state.scan_status; $('assistant-choice').value = ['local', 'codex', 'claude'].includes(state.assistant) ? state.assistant : 'local';
    $('analysis-status').textContent = state.semantic ? `${state.semantic.status} · ${state.semantic.validated}/${state.semantic.total} 段通过引用核验` : '尚未开启 AI 分段探索。';
    if (state.watch_error) notice('部分会话暂时无法读取：'+state.watch_error, true);
    const sourcesChanged = !previous || previous.source_version !== state.source_version || previous.semantic_version !== state.semantic_version;
    const conversationsChanged = !previous || previous.conversation_version !== state.conversation_version || JSON.stringify(previous.latest?.objective) !== JSON.stringify(state.latest?.objective) || JSON.stringify(previous.selected_objective) !== JSON.stringify(state.selected_objective);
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
