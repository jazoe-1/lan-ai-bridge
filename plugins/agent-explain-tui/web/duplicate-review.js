'use strict';

const duplicateReviewPage = (() => {
  const labels = {
    'identical-file': '文件内容相同',
    'same-implementation': '函数实现相同',
    'renamed-implementation': '局部改名后的相同实现',
    'role-overlap': '职责重叠线索',
    'copied-block': '跨文件重复代码段',
    'normalized-file': '格式不同的相同源码',
    'similar-implementation': '实现相似',
    'ai-feature-overlap': 'AI 功能对照'
  };
  const decisions = {
    pending: '待核对', intentional: '有意保留', merge: '待合并',
    false_positive: '误报', defer: '稍后判断'
  };
  const scopes = {
    all: '全部候选', static: '静态候选',
    ...labels, unreferenced: '无已解析调用的线索'
  };
  const state = {scope: 'all', status: 'pending', query: '', offset: 0, recentOnly: false, candidate: null};
  const pageSize = 12;

  function selectOptions(id, label, values, value, change) {
    const select = el('select', undefined, 'compact-select');
    select.id = id;
    select.setAttribute('aria-label', label);
    for (const [key, text] of Object.entries(values)) {
      const option = el('option', text);
      option.value = key;
      option.selected = key === value;
      select.append(option);
    }
    select.onchange = () => change(select.value);
    return select;
  }

  function choose(key, value) {
    state[key] = value;
    state.offset = 0;
    state.candidate = null;
    refreshPage(true);
  }

  function open(id, recentOnly, query) {
    Object.assign(state, {scope: 'all', status: id ? 'all' : 'pending', query, offset: 0, recentOnly,
      candidate: id ? {id, left: 0, right: 1} : null});
    go('duplicates');
  }

  function priorityLine(priority, recentLabel) {
    const summary = body('duplicate-priority');
    if (priority.recent_paths.length) summary.append(tag(recentLabel || '涉及近期变动', 'blue'));
    if (priority.entry) {
      const title = priority.entry.depth ? '静态关联到入口' : priority.entry.documented ? '文档启动入口' : '入口文件';
      const hint = tag(title, 'green');
      hint.title = priority.entry.path + ' → ' + priority.entry.target;
      summary.append(hint);
    } else if (!priority.non_test_path) {
      summary.append(tag('测试或示例路径'));
    }
    return summary;
  }

  function candidateCard(group, recentLabel) {
    const card = body('duplicate-card');
    card.dataset.candidateId = group.id;
    const heading = body('duplicate-top');
    const title = body('duplicate-card-title');
    title.append(el('h3', labels[group.kind] || group.kind));
    title.append(tag(group.priority.strength === 3 ? '相同证据' : '相似候选', group.priority.strength === 3 ? 'blue' : 'amber'));
    if (group.review) title.append(tag(decisions[group.review.decision], 'green'));
    heading.append(title, btn('并排对照', async () => {
      state.candidate = {id: group.id, left: 0, right: 1};
      await refreshPage(true);
      $('duplicate-compare-heading')?.focus();
    }, 'button small'));
    card.append(heading, priorityLine(group.priority, recentLabel), el('p', group.reason));
    const locations = body('duplicate-review-locations');
    for (const member of group.members.slice(0, 3)) {
      const location = pathButton(member.path, member.line);
      location.title = [member.path, member.symbol, 'L' + member.line].filter(Boolean).join(' · ');
      locations.append(location, el('span', 'L' + member.line, 'helper'));
    }
    if (group.members.length > 3) locations.append(el('span', `另有 ${group.members.length - 3} 处`, 'helper'));
    card.append(locations);
    return card;
  }

  function relationshipList(edges, total, title, key) {
    const rows = body('duplicate-review-locations');
    if (!edges.length) rows.append(el('p', '暂无可解析证据。', 'helper'));
    for (const edge of edges) {
      const row = body('duplicate-review-reference');
      row.append(pathButton(edge.from, edge.line));
      row.append(el('span', ['L' + edge.line, edge.owner, edge.symbol].filter(Boolean).join(' · '), 'helper'));
      rows.append(row);
    }
    if (total > edges.length) rows.append(el('p', `显示前 ${edges.length} / ${total} 处`, 'helper'));
    return disclosure(`${title} · ${total}`, key, [rows]);
  }

  function evidenceSide(side, members, selection, slot) {
    const view = el('article', undefined, 'duplicate-review-side');
    const header = body('duplicate-review-side-header');
    const title = slot === 'left' ? '左侧实现' : '右侧实现';
    header.append(el('h3', title));
    if (members.length > 2) {
      const values = {};
      members.forEach((member, i) => {
        values[i] = `${member.path} · ${member.symbol || '代码'} · L${member.line}`;
      });
      const select = selectOptions('duplicate-review-' + slot, title, values, String(selection[slot]), async value => {
        if (state.candidate !== selection) return;
        const next = Number(value);
        const other = slot === 'left' ? 'right' : 'left';
        if (next === selection[other]) {
          state.candidate = {...selection, [slot]: next, [other]: selection[slot]};
        } else {
          state.candidate = {...selection, [slot]: next};
        }
        await refreshPage(true);
      });
      header.append(select);
    }
    header.append(pathButton(side.path, side.line));
    header.append(el('span', `L${side.line}–${side.end}`, 'helper'));
    view.append(header);
    const code = body('code-view duplicate-review-code');
    code.dataset.scroll = 'duplicate-review-' + slot;
    for (const line of side.lines) {
      const lineView = body('code-line' + (line.candidate ? ' candidate-line' : ''));
      lineView.append(el('span', String(line.line), 'line-no'), el('code', line.text));
      code.append(lineView);
    }
    view.append(code);
    if (side.truncated) view.append(el('p', '当前片段有省略。点文件路径可查看完整内容。', 'helper'));
    const key = `${selection.id}:${slot}:${selection[slot]}`;
    view.append(relationshipList(side.calls, side.call_total, '调用这个片段中的定义', key + ':calls'));
    view.append(relationshipList(side.imports, side.import_total, '导入这个文件', key + ':imports'));
    if (side.entry_route) {
      const route = side.entry_route;
      const evidence = body('duplicate-review-route');
      evidence.append(pathButton(route.entry, route.entry_line));
      if (route.document) {
        const row = body('duplicate-review-reference');
        row.append(el('span', '启动文档', 'helper'), pathButton(route.document.path, route.document.line));
        evidence.append(row);
      }
      const missing = route.distance - route.steps.length;
      if (missing > 0) evidence.append(el('p', `省略前 ${missing} 步静态关系`, 'helper'));
      for (const step of route.steps) {
        const row = body('duplicate-review-reference');
        row.append(pathButton(step.from, step.line), el('span', '→', 'helper'), pathButton(step.to, step.definition_line));
        evidence.append(row);
      }
      view.append(disclosure('静态入口路径', key + ':entry', [evidence]));
    }
    return view;
  }

  function saveControls(comparison) {
    const controls = body('duplicate-review-actions');
    const status = comparison.review?.decision || 'pending';
    controls.append(el('span', '审查结果', 'helper'));
    for (const [decision, label] of Object.entries(decisions)) {
      if (decision === 'pending' && status === 'pending') continue;
      const button = btn(decision === 'pending' ? '恢复待核对' : label, async () => {
        controls.querySelectorAll('button').forEach(item => { item.disabled = true; });
        try {
          await api('/api/duplicate-review', {id: comparison.id, decision});
          await refreshPage(true);
          notice('审查结果已保存');
        } catch (error) {
          notice(error.message, true);
          controls.querySelectorAll('button').forEach(item => { item.disabled = false; });
        }
      }, decision === status ? 'button small primary' : 'button small');
      button.dataset.decision = decision;
      button.setAttribute('aria-pressed', String(decision === status));
      controls.append(button);
    }
    return controls;
  }

  async function comparisonPanel(selection) {
    const close = btn('收起对照', () => {
      state.candidate = null;
      refreshPage(true);
    }, 'button small ghost');
    const contents = body('card-body');
    let comparison;
    try {
      comparison = await api(queryURL('/api/duplicate-review/compare', selection));
    } catch (error) {
      contents.append(el('p', error.message, 'helper'));
      return panel('代码与调用对照', contents, close);
    }
    contents.append(el('p', comparison.group.reason, 'coverage-line'));
    const grid = body('duplicate-review-grid');
    grid.append(evidenceSide(comparison.left, comparison.group.members, selection, 'left'));
    grid.append(evidenceSide(comparison.right, comparison.group.members, selection, 'right'));
    contents.append(grid, saveControls(comparison));
    const area = panel('代码与调用对照', contents, close);
    area.classList.add('duplicate-review-compare');
    const heading = area.querySelector('h2');
    heading.id = 'duplicate-compare-heading';
    heading.tabIndex = -1;
    return area;
  }

  function coveragePanel(data) {
    const coverage = data.coverage || {};
    const contents = body('card-body');
    contents.append(el('p', `${formatNumber(data.static_total)} 组静态候选 · ${formatNumber(data.ai_total)} 组带引用的 AI 对照`, 'coverage-line'));
    const limits = body('duplicate-limits');
    limits.append(el('p', `纳入 ${formatNumber(coverage.nonempty_sources)} 个非空源码文件。词法比较覆盖 ${formatNumber(coverage.tokenized_sources)} 个文件，结构相似比较覆盖 ${formatNumber(coverage.similarity_pairs)} 对函数。`, 'coverage-line'));
    limits.append(el('p', `未读源码 ${formatNumber(coverage.unread_sources)} 个，排除目录 ${formatNumber(coverage.excluded_directories)} 个。过密候选组 ${formatNumber((coverage.similarity_skipped_buckets || 0) + (coverage.statement_skipped_buckets || 0))} 组，超长函数 ${formatNumber(coverage.similarity_oversize_functions)} 个。`, 'coverage-line'));
    limits.append(el('p', data.script_pairs == null
      ? '本范围的功能等价尚未经过 AI 对照。'
      : `功能对照已核验 ${formatNumber(data.compared_pairs)} / ${formatNumber(data.script_pairs)} 对脚本。`, 'coverage-line'));
    contents.append(disclosure('扫描覆盖范围', 'duplicate-coverage', [limits]));
    return panel('重复审查', contents);
  }

  async function render() {
    const selection = state.candidate;
    const data = await api(queryURL('/api/duplicate-review', {q: state.query, scope: state.scope,
      status: state.status, offset: state.offset, limit: pageSize, recent_only: state.recentOnly ? 1 : 0}));
    const root = body('duplicate-review-page');
    root.append(coveragePanel(data));
    const toolbar = body('toolbar duplicate-toolbar');
    toolbar.append(input('duplicate-search', '筛选文件路径或函数名…', state.query, value => {
      state.query = value;
      state.offset = 0;
    }));
    const scope = selectOptions('duplicate-review-scope', '候选类型', scopes, state.scope, value => choose('scope', value));
    toolbar.append(scope);
    if (state.scope !== 'unreferenced') {
      const labelsWithCounts = {all: '所有审查结果'};
      for (const [status, label] of Object.entries(decisions)) labelsWithCounts[status] = `${label} · ${formatNumber(data.counts[status])}`;
      toolbar.append(selectOptions('duplicate-review-status', '审查结果筛选', labelsWithCounts, state.status, value => choose('status', value)));
    }
    const recent = el('label', undefined, 'toggle-label');
    const checkbox = el('input');
    checkbox.type = 'checkbox';
    checkbox.checked = state.recentOnly;
    checkbox.onchange = () => choose('recentOnly', checkbox.checked);
    recent.append(checkbox, el('span', '只看近期相关'));
    toolbar.append(recent, el('span', `${formatNumber(data.total)} 项`, 'counter'));
    root.append(toolbar);
    if (state.recentOnly && !data.recent_label) root.append(el('p', '当前还没有可关联的近期改动证据。可以关闭「只看近期相关」查看全部。', 'helper'));
    if (!data.complete) root.append(el('p', '首轮扫描尚未结束。', 'helper'));
    if (selection) root.append(await comparisonPanel(selection));
    for (const item of data.items) {
      if (state.scope === 'unreferenced') {
        const card = body('duplicate-card');
        card.append(el('h3', item.symbol), el('p', item.reason), pathButton(item.path, item.line));
        root.append(card);
      } else {
        root.append(candidateCard(item, data.recent_label));
      }
    }
    if (!data.items.length) root.append(empty(data.complete ? '当前范围没有匹配记录。' : '正在生成重复候选。'));
    if (data.total > pageSize) root.append(pager(data.total, data.offset, pageSize, offset => {
      state.offset = offset;
      state.candidate = null;
      refreshPage(true);
    }));
    return root;
  }

  return {open, render};
})();

function openDuplicateReview(candidateId = null, {recentOnly = false, query = ''} = {}) {
  duplicateReviewPage.open(candidateId, recentOnly, query);
}

function renderDuplicateReview() {
  return duplicateReviewPage.render();
}
