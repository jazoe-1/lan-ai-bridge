'use strict';

let projectSessionPins;

async function setSessionPinProject(root) {
  if (projectSessionPins?.root !== root) {
    projectSessionPins = {root, items: [], loaded: false, loading: null};
  }
  const pins = projectSessionPins;
  if (!pins.loaded && !pins.loading) {
    pins.loading = api('/api/session-pins').then(data => {
      pins.items = data.items;
      pins.loaded = true;
    }).catch(() => {
      // A transient pin error must not prevent opening the transcript list.
    }).finally(() => { pins.loading = null; });
  }
  await pins.loading;
}

function getSessionPins() {
  return [...(projectSessionPins?.items || [])];
}

function isSessionPinned(sessionId) {
  return projectSessionPins?.items.includes(sessionId) || false;
}

async function toggleSessionPin(sessionId) {
  const pins = projectSessionPins;
  if (!pins) return;
  await pins.loading;
  const pending = pins.pending || Promise.resolve();
  pins.pending = pending.catch(() => {}).then(async () => {
    const data = await api('/api/session-pins', {session_id: sessionId, pinned: !pins.items.includes(sessionId)});
    pins.items = data.items;
    pins.loaded = true;
  });
  await pins.pending;
}

function prioritizePinnedSessions(items) {
  const ranks = new Map(getSessionPins().map((id, index) => [id, index]));
  return [...items].sort((a, b) => (ranks.get(a.id) ?? ranks.size) - (ranks.get(b.id) ?? ranks.size));
}

function sessionSearchSnippet(item) {
  const snippet = el('p', undefined, 'session-search-snippet');
  snippet.append(document.createTextNode(item.before), el('mark', item.match), document.createTextNode(item.after));
  return snippet;
}

async function renderSessionSearch({value, onQuery, offset, onPage, onJump}) {
  const root = body('session-search-panel');
  const search = input('message-search', '搜索本项目的对话正文…', value, onQuery);
  search.maxLength = 200;
  root.append(search);
  if (!value.trim()) return root;

  const data = await api(queryURL('/api/session-search', {q: value, offset, limit: 20}));
  const results = body('session-search-results');
  results.dataset.scroll = 'session-search-results';
  results.append(el('p', `${formatNumber(data.total)} 条正文命中`, 'helper session-search-count'));
  for (const item of data.items) {
    const label = item.title || '未命名会话';
    const tile = el('article', undefined, 'session-search-result');
    const location = body('session-search-location');
    const timestamp = item.timestamp ? new Date(item.timestamp) : null;
    const meta = [item.role === 'user' ? '用户' : item.agent, `第 ${item.message_id + 1} 条消息`];
    if (timestamp && Number.isFinite(timestamp.getTime())) meta.push(timestamp.toLocaleString('zh-CN'));
    location.append(el('strong', label), el('span', meta.join(' · '), 'helper'));
    const jump = btn('打开原文 →', () => onJump(item), 'reading-link');
    jump.title = `${item.source} · 第 ${item.message_id + 1} 条消息`;
    tile.append(location, sessionSearchSnippet(item), jump);
    results.append(tile);
  }
  if (!data.total) results.append(empty('这次搜索没有正文命中。可以试一个更短的关键词。'));
  if (data.total > data.limit || data.offset > 0) results.append(pager(data.total, data.offset, data.limit, onPage));
  root.append(results);
  return root;
}
