'use strict';

const businessFlowSelections = new Map();
const businessFlowLabels = {
  documented: '文档流程',
  static: '静态推断',
  observed: '运行记录'
};

function businessFlowEvidence(rows) {
  const list = body('journey-evidence');
  for (const item of rows.filter(Boolean)) {
    const row = body('journey-source');
    row.append(pathButton(item.path, item.line));
    if (item.line) row.append(el('span', `第 ${item.line} 行`, 'muted'));
    if (item.quote) row.append(el('blockquote', item.quote));
    list.append(row);
  }
  return list;
}

function businessFlowModule(module) {
  if (module.kind === 'directory') {
    return btn(module.path, () => {
      resetMap('module', module.path);
      refreshPage();
    }, 'path-link');
  }
  return pathButton(module.path, module.line);
}

function businessFlowIO(step) {
  const list = el('dl', undefined, 'journey-io');
  const inputs = step.inputs.length ? step.inputs : step.code_io?.inputs || [];
  const outputs = step.outputs.length ? step.outputs : step.code_io?.outputs || [];
  for (const [title, values, fromCode] of [
    ['输入', inputs, !step.inputs.length && inputs.length],
    ['输出', outputs, !step.outputs.length && outputs.length]
  ]) {
    const item = body('journey-io-item');
    item.append(el('dt', title));
    item.append(el('dd', values.length ? values.join('、') : '当前证据未注明', values.length ? '' : 'muted'));
    if (fromCode) item.append(el('span', '函数签名', 'muted journey-io-basis'));
    list.append(item);
  }
  return list;
}

function businessFlowStep(step, index) {
  const li = el('li', undefined, 'journey-step');
  li.dataset.journeyStep = String(index + 1);
  const article = el('article', undefined, 'journey-step-card');
  const heading = body('journey-step-heading');
  heading.append(el('h3', step.label), el('span', businessFlowLabels[step.basis], `journey-basis ${step.basis}`));
  article.append(heading);
  if (step.role && step.label !== step.role) article.append(el('p', step.role, 'journey-role'));
  article.append(businessFlowIO(step));
  if (step.entry) {
    const entry = body('journey-entry');
    const label = step.entry.launch ? '模块启动入口' : step.entry.basis === 'documented' ? '文档指向的源码' : '静态源码入口';
    entry.append(el('span', label, 'muted'), pathButton(step.entry.path, step.entry.line));
    if (step.entry.symbol) entry.append(el('code', step.entry.symbol));
    article.append(entry);
  }
  const peers = step.modules.filter(item => item.path !== step.entry?.path);
  if (peers.length) {
    const links = body('journey-entry');
    links.append(el('span', '相关模块', 'muted'));
    for (const peer of peers) links.append(businessFlowModule(peer));
    article.append(links);
  }
  if (step.unresolved_modules.length) {
    article.append(el('p', `未定位到当前台账的引用 · ${step.unresolved_modules.join('、')}`, 'helper journey-unresolved'));
  }
  const evidence = step.evidence.filter(Boolean);
  if (evidence.length) article.append(disclosure(`查阅依据 · ${evidence.length}`, `journey-step:${index}:${step.label}`, [businessFlowEvidence(evidence)]));
  if (step.connection) {
    const link = body('journey-call');
    link.append(el('span', '从上一步的静态调用', 'journey-basis static'), el('span', step.connection.label));
    if (step.connection.evidence.length) link.append(businessFlowEvidence(step.connection.evidence));
    li.append(link);
  }
  li.append(article);
  return li;
}

async function businessFlowsView(root, directory) {
  const data = await api(queryURL('/api/business-flows', {directory, flow: businessFlowSelections.get(directory) || ''}));
  const selected = data.selected;
  const wrap = body('card-body business-journeys');
  const heading = selected ? selected.title : '选择一条业务流程';
  if (data.flows.length) {
    const label = el('label', '查看流程', 'journey-picker-label');
    const picker = el('select', undefined, 'compact-select journey-picker');
    picker.setAttribute('aria-label', '选择业务流程');
    for (const [kind, name] of Object.entries(businessFlowLabels)) {
      const options = data.flows.filter(item => item.basis === kind);
      if (!options.length) continue;
      const group = el('optgroup');
      group.label = name;
      for (const item of options) {
        const option = el('option', `${item.title} · ${item.step_count} 步`);
        option.value = item.id;
        option.selected = item.id === selected?.id;
        group.append(option);
      }
      picker.append(group);
    }
    picker.onchange = () => {
      businessFlowSelections.set(directory, picker.value);
      refreshPage(true);
    };
    label.append(picker);
    wrap.append(label);
  }
  if (selected) {
    const source = body('journey-flow-source');
    source.append(el('h3', heading), el('span', businessFlowLabels[selected.basis], `journey-basis ${selected.basis}`));
    if (selected.trace_id) source.append(el('code', selected.trace_id));
    wrap.append(source);
    const explanation = {
      documented: '步骤顺序来自项目文档。源码入口和静态调用可以点开核对。',
      static: '按可解析的源码调用展开，参数和返回类型来自函数签名。',
      observed: '展示扫描范围内的已保存观测。时间和事件只对应这次记录。'
    };
    wrap.append(el('p', explanation[selected.basis], 'helper journey-context'));
    const list = el('ol', undefined, 'journey-steps');
    selected.steps.forEach((step, index) => list.append(businessFlowStep(step, index)));
    const navigation = el('nav', undefined, 'journey-step-index');
    navigation.setAttribute('aria-label', '跳到流程步骤');
    selected.steps.forEach((step, index) => {
      const target = list.children[index];
      target.tabIndex = -1;
      const link = btn(step.label, () => {
        target.scrollIntoView({block: 'start'});
        target.focus({preventScroll: true});
      }, 'journey-step-link');
      if (index && selected.basis !== 'observed') {
        const arrow = el('span', '→', 'journey-step-arrow');
        arrow.setAttribute('aria-hidden', 'true');
        navigation.append(arrow);
      }
      navigation.append(link);
    });
    wrap.append(navigation);
    wrap.append(list);
  } else {
    const message = data.complete ? '当前范围还没有找到成组的文档步骤、静态调用链或运行记录。' : '项目正在扫描，完成后会补充可用流程。';
    wrap.append(el('p', message, 'helper'));
  }
  if (!data.totals.observed) wrap.append(el('p', '当前范围没有可解析的运行观测记录。', 'helper journey-context'));
  root.append(panel('业务流程', wrap));
  return root;
}
