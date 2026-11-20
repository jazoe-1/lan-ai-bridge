'use strict';

function turnDiffButton(row, data) {
  const holder = body('turn-diff');
  const toggle = btn('差异', async () => {
    if (holder.childElementCount > 1) {
      holder.lastChild.remove();
      toggle.textContent = '差异';
      return;
    }
    toggle.disabled = true;
    try {
      const result = await api(queryURL('/api/turn-diff', {session: data.session, turn: data.turn?.id, path: row.path, basis: row.basis}));
      holder.append(el('pre', result.text || '没有可显示的文本差异。'));
      toggle.textContent = '收起差异';
    } catch (error) {
      holder.append(el('p', error.message, 'helper'));
      toggle.textContent = '收起';
    } finally { toggle.disabled = false; }
  }, 'button small ghost');
  holder.append(toggle);
  return holder;
}

function turnChangeList(rows, data, fallbackBasis) {
  const list = body('turn-list');
  const kinds = {added: '新增', modified: '修改', deleted: '删除', '??': '未跟踪', M: '修改', A: '新增', D: '删除'};
  for (const item of rows) {
    const row = body('turn-change');
    const basis = item.basis || fallbackBasis;
    const labels = body('turn-change-labels');
    labels.append(pathButton(item.path), tag(kinds[item.kind || item.status] || item.status || '修改'),
      tag({tool_record: '工具日志确认', observed: '同期观察', workspace: '当前 Git 工作区'}[basis]));
    row.append(labels);
    if (item.has_diff || basis === 'workspace') row.append(turnDiffButton({...item, basis}, data));
    list.append(row);
  }
  return list;
}

async function renderTurnWork(session, selected) {
  const data = await api(queryURL('/api/turn-work', {session, turn: selected}));
  const content = body('card-body turn-work-content');
  const turn = data.turn;
  const mainObjective = !session && !selected && data.session === ui.state.latest?.conversation ? ui.state.latest.objective : null;
  if (mainObjective) content.append(workObjective(mainObjective, data.session));
  if (session || data.turns?.length > 1) {
    const toolbar = body('turn-toolbar');
    if (data.turns?.length > 1) {
      const select = el('select', undefined, 'compact-select');
      select.setAttribute('aria-label', '选择会话轮次');
      for (const [index, item] of data.turns.entries()) {
        const time = item.start ? new Date(item.start) : null;
        const stamp = time && Number.isFinite(time.getTime()) ? time.toLocaleString('zh-CN') : `第 ${data.turns.length-index} 轮`;
        const option = el('option', stamp + (index === 0 ? ' · 最近一轮' : ''));
        option.value = item.id;
        option.selected = item.id === turn?.id;
        select.append(option);
      }
      select.onchange = () => { ui.workTurn = select.selectedIndex === 0 ? '' : select.value; refreshPage(true); };
      toolbar.append(select);
    }
    if (session) toolbar.append(btn('回到最近主会话', () => { ui.workSession = null; ui.workTurn = ''; refreshPage(true); }, 'button small ghost'));
    content.append(toolbar);
  }
  if (turn) {
    if (turn.request && !mainObjective) {
      const work = body('turn-request');
      work.append(el('h3', '本轮任务'), el('p', short(turn.request, 230)), btn('查看原消息 →', () => jumpToMessage({session_id: data.session, message_id: turn.message_id}), 'reading-link'));
      content.append(work);
    }
    const columns = body('turn-columns');
    const files = body('turn-section');
    files.append(el('h3', `文件改动 · ${formatNumber(data.change_total)}`));
    if (data.changes.length) {
      files.append(turnChangeList(data.changes.slice(0, 6), data));
      if (data.changes.length > 6) files.append(disclosure(`更多 · 展示 ${Math.min(100, data.change_total)} 项`, `${turn.id}:changes`, [turnChangeList(data.changes.slice(6), data)]));
    } else files.append(el('p', '本轮暂无能核对的改动记录。', 'helper'));
    if (data.affected.length) {
      const affected = body('turn-affected');
      for (const item of data.affected) {
        const row = body('turn-affected-row');
        row.append(el('strong', item.module), el('span', item.line ? `静态引用 → ${item.to}` : '改动所在模块', 'helper'), pathButton(item.from, item.line));
        affected.append(row);
      }
      files.append(disclosure(`涉及模块 · ${data.affected_total}`, `${turn.id}:affected`, [affected]));
    }
    const checks = body('turn-section');
    checks.append(el('h3', '验证及待核对'));
    if (turn.checks.length) {
      const evidence = body('turn-checks');
      for (const check of turn.checks) {
        const row = body('turn-check');
        row.append(tag(check.status === 'passed' ? '通过' : '失败', check.status === 'passed' ? 'green' : 'amber'), el('span', check.label));
        if (check.exit_code !== null) row.append(el('span', `退出码 ${check.exit_code}`, 'helper'));
        evidence.append(row);
      }
      checks.append(evidence);
    } else checks.append(el('p', '本轮日志中暂无可识别的测试返回结果。', 'helper'));
    if (turn.reported_pending.length) {
      const pending = el('ul', undefined, 'turn-pending');
      turn.reported_pending.forEach(item => pending.append(el('li', item)));
      checks.append(disclosure('助手报告的待办', `${turn.id}:pending`, [pending]));
    }
    if (turn.result) {
      const result = body('message-body');
      rich(result, turn.result);
      checks.append(disclosure('助手报告的结果', `${turn.id}:result`, [result]));
    }
    columns.append(files, checks);
    content.append(columns);
    const duplicate = body('turn-duplicate');
    duplicate.append(el('h3', '本轮观察到的新增重复候选'));
    if (!data.baseline) duplicate.append(el('p', '缺少本轮开始前的完整扫描，暂时无法判断哪些候选是新增的。', 'helper'));
    else if (!data.new_duplicate_total) duplicate.append(el('p', '前后两次扫描尚未发现新增候选。', 'helper'));
    else {
      duplicate.append(el('p', `${formatNumber(data.new_duplicate_total)} 组候选出现在观察区间内。`, 'helper'));
      for (const row of data.new_duplicates.slice(0, 4)) {
        const group = body('turn-candidate');
        for (const member of row.members.slice(0, 3)) group.append(pathButton(member.path, member.line));
        group.append(btn('并排核对', () => openDuplicateReview(row.id), 'button small ghost'));
        duplicate.append(group);
      }
      duplicate.append(btn('在重复审查看相关候选 →', () => openDuplicateReview(null, {recentOnly: true}), 'reading-link'));
    }
    content.append(duplicate);
  } else content.append(el('p', '这份会话没有可识别的原生工作轮次。', 'helper'));
  if (data.workspace_total) content.append(disclosure(`当前 Git 工作区 · ${data.workspace_total} 项未归属改动`, 'turn-work:git', [turnChangeList(data.workspace, data, 'workspace')]));
  return panel(session || selected ? '所选轮次的工作记录' : '本轮工作记录', content, turn ? tag(savedStatus(turn.status), turn.status === 'completed' ? 'green' : '') : undefined);
}
