import {icon} from './icons.js';

const kinds = ['template', 'skill', 'plugin'];
const extensionGroups = ['skills', 'plugins'];
const stages = {
  research: ['资料分析', 'Research'], outline: ['提纲规划', 'Outlining'],
  draft: ['正文撰写', 'Drafting'], review: ['内容审校', 'Review'],
  revision: ['修订', 'Revision'], all: ['全部阶段', 'All stages'],
  both: ['撰写与修订', 'Drafting and revision'],
};
const stageOptions = {
  skill: ['all', 'research', 'outline', 'draft', 'review', 'revision'],
  plugin: ['both', 'draft', 'revision'],
};
const symbols = {template: 'file', skill: 'layers', plugin: 'plug'};
const wordKinds = {short: ['短文本','Short text'], paragraph: ['段落','Paragraph'],
  date: ['日期','Date'], amount: ['金额','Amount'], rows: ['动态表格','Repeating table'], list: ['嵌套列表','Nested list']};
const repeatKind = kind => kind === 'rows' || kind === 'list';
const scalarKinds = Object.keys(wordKinds).filter(kind => !repeatKind(kind));
const maxWordBytes = 8 * 1024 * 1024;
const sampleExtensions = ['docx', 'pdf', 'md', 'markdown', 'txt', 'html', 'htm', 'csv', 'tsv'];
const sampleAccept = sampleExtensions.map(extension => '.'+extension).join(',');
const sampleExtension = name => /\.([^.]+)$/.exec(name.toLowerCase())?.[1] || '';
const sampleLabels = {docx: 'Word', pdf: 'PDF', md: 'Markdown', markdown: 'Markdown', txt: 'TXT',
  text: 'TXT', html: 'HTML', htm: 'HTML', csv: 'CSV', tsv: 'TSV'};
const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);

function wordFileData(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1]);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

function outlinePreview(text) {
  const lines = (text || '').trim().split(/\r?\n/);
  const blocks = [];
  for (let index = 0; index < lines.length;) {
    const line = lines[index++];
    if (!line.trim()) continue;
    const heading = /^(#{1,6})\s+(.+)$/.exec(line);
    if (heading) {
      const level = Math.min(6, heading[1].length + 2);
      blocks.push('<h'+level+'>'+esc(heading[2])+'</h'+level+'>');
      continue;
    }
    const bullet = /^\s*[-*+]\s+(.+)$/;
    const first = line.match(bullet);
    if (first) {
      const items = [first[1]];
      while (index < lines.length && bullet.test(lines[index])) items.push(lines[index++].match(bullet)[1]);
      blocks.push('<ul>'+items.map(value => '<li>'+esc(value)+'</li>').join('')+'</ul>');
      continue;
    }
    blocks.push('<p>'+esc(line)+'</p>');
  }
  return blocks.join('');
}

export async function openStudio({
  api, lang = 'zh-CN', section = 'template', project = null,
  onProjectChange = null, onTemplateSelect = null, initialAction = '', requirements = '',
  modelOptions, onModelSettings,
} = {}) {
  const opened = document.querySelector('dialog.fxs-dialog[open]');
  if (opened) {
    opened.focus();
    return;
  }
  if (typeof api !== 'function') throw new TypeError('A workspace API is required');
  const English = /^en/i.test(lang);
  const t = (zh, en) => English ? en : zh;
  const names = {
    template: t('模板', 'Templates'), skill: t('技能', 'Skills'), plugin: t('插件', 'Plugins'),
    extensions: t('项目扩展', 'Project extensions'),
  };
  const sections = project ? [...kinds, 'extensions'] : kinds;
  const stageLabel = stage => stages[stage] ? t(...stages[stage]) : stage;
  const dialog = document.createElement('dialog');
  const previousFocus = document.activeElement;
  const savedChoice = Object.fromEntries(extensionGroups.map(group => [group, new Set(project?.extension_ids?.[group] || [])]));
  const projectChoice = Object.fromEntries(extensionGroups.map(group => [group, new Set(savedChoice[group])]));
  let kind = kinds.includes(section) ? section : 'template';
  let page = project && section === 'extensions' ? 'extensions' : 'browse';
  let catalog = null;
  let selected = {};
  let filter = 'all';
  let edited = null;
  let reverseSample = null;
  let reverseConsent = null;
  let generatedMode = null;
  let deleteItem = null;
  let busy = false;
  let loadError = false;
  let brief = String(requirements || '').slice(0, 8000);
  let latex = null;
  let latexTimer = 0;
  let latexRequest = 0;
  let latexPending = false;
  let latexPollUntil = 0;

  const control = (action, label, symbol, primary = false, extra = '') =>
    '<button class="btn'+(primary ? ' primary' : '')+'" type="button" data-fxs="'+action+'" '+extra+'>'+
    (symbol ? icon(symbol, 15) : '')+esc(label)+'</button>';
  const modelHint = () => '<div class="fxs-sample-note" data-fxs-model-hint'+
    (modelOptions?.() === null ? '' : ' hidden')+'>'+t('请先添加或选择一个模型。','Add or select a model first.')+
    (onModelSettings ? ' '+control('model-settings',t('模型设置','Model settings'),'settings') : '')+'</div>';
  function requireModel() {
    const chosen = typeof modelOptions === 'function' ? modelOptions() : {};
    if (!chosen) throw new Error(t('请先添加或选择一个模型。','Add or select a model first.'));
    return chosen;
  }
  const field = (label, content, extra = '') =>
    '<label class="fxs-field" '+extra+'><span>'+esc(label)+'</span>'+content+'</label>';
  const input = (name, value, max, required = false) =>
    '<input name="'+name+'" value="'+esc(value)+'" maxlength="'+max+'"'+(required ? ' required' : '')+'>';
  const area = (name, value, lines, max, required = false) =>
    '<textarea name="'+name+'" rows="'+lines+'" maxlength="'+max+'"'+(required ? ' required' : '')+'>'+esc(value)+'</textarea>';
  const stageInput = item => '<select name="stage">'+stageOptions[kind].map(stage =>
    '<option value="'+stage+'"'+(stage === item?.stage ? ' selected' : '')+'>'+esc(stageLabel(stage))+'</option>'
  ).join('')+'</select>';
  const heading = (name, detail) => '<div class="fxs-heading"><h3>'+esc(name)+'</h3>'+
    (detail ? '<p>'+esc(detail)+'</p>' : '')+'</div>';
  const currentTemplateId = () => project?.word_template?.id || project?.template?.id || project?.template_id || '';
  const rows = () => catalog?.[kind+'s'] || [];
  const filteredRows = () => kind !== 'template' || filter === 'all' ? rows() :
    rows().filter(item => Boolean(item.builtin) === (filter === 'builtin'));
  const active = () => {
    const items = filteredRows();
    return items.find(item => item.id === selected[kind]) || items[0] || null;
  };
  const showLatex = () => dialog.open && page === 'browse' && kind === 'plugin' &&
    active()?.builtin && active().id === 'latex';
  const mutedTag = label => '<span class="fxs-tag fxs-tag-muted">'+esc(label)+'</span>';

  dialog.className = project ? 'fxs-dialog fxs-dialog-project' : 'fxs-dialog';
  dialog.lang = English ? 'en' : 'zh-CN';
  dialog.setAttribute('aria-labelledby', 'fxs-title');
  dialog.innerHTML =
    '<header class="fxs-header">'+
    '<h2 id="fxs-title">'+t('模板与扩展','Templates & extensions')+'</h2>'+
    '<button type="button" class="fxs-close" data-fxs="close" aria-label="'+t('关闭','Close')+'">×</button></header>'+
    '<nav class="fxs-nav" aria-label="'+t('资源类型','Resource type')+'"></nav>'+
    '<div class="fxs-content"></div>'+
    '<div class="fxs-feedback" role="status" aria-live="polite"></div>';
  const nav = dialog.querySelector('.fxs-nav');
  const main = dialog.querySelector('.fxs-content');
  const feedback = dialog.querySelector('.fxs-feedback');

  function report(message = '', error = false) {
    feedback.textContent = message;
    feedback.classList.toggle('fxs-error', error);
  }

  function close() {
    stopLatex();
    reverseSample = null;
    reverseConsent = null;
    dialog.close();
    dialog.remove();
    if (previousFocus?.isConnected) previousFocus.focus();
  }

  function render() {
    const listScroll = main.querySelector('.fxs-entries')?.scrollTop || 0;
    const activeSection = page === 'extensions' ? page : kind;
    nav.innerHTML = sections.map(value =>
      '<button type="button" data-fxs="section" data-value="'+value+'"'+
      (value === activeSection ? ' aria-current="page"' : '')+'>'+esc(names[value])+'</button>'
    ).join('');
    if (!catalog) {
      main.innerHTML = '<div class="fxs-empty">'+(loadError ?
        control('retry', t('重试', 'Retry')) : '<p>'+t('正在加载工作区资源…','Loading workspace resources…')+'</p>')+'</div>';
    } else if (page === 'browse') {
      main.innerHTML = browse();
      main.querySelector('.fxs-entries').scrollTop = listScroll;
    } else if (page === 'extensions') {
      main.innerHTML = projectExtensions();
      refreshSelection();
    } else {
      main.innerHTML = '<div class="fxs-work">'+control('back', t('返回列表', 'Back to list'), 'chevron')+
        (page === 'generate' ? generator() : page === 'import' ? importer() :
          page === 'delete' ? deleter() : page === 'word-import' ? wordImporter() :
          page === 'word-edit' ? wordEditor() : page === 'reverse-import' ? reverseImporter() :
          page === 'reverse-review' ? reverseEditor() : page === 'reverse-consent' ? reversePreview() : editor())+'</div>';
    }
    if (showLatex()) {
      paintLatex();
      if (!latex) void readLatex();
    } else {
      stopLatex();
    }
  }

  function browse() {
    const list = filteredRows();
    const item = active();
    const template = kind === 'template';
    const boundId = currentTemplateId();
    const context = template && project && boundId ?
      '<div class="fxs-context"><span>'+t('项目模板', 'Current template')+
      ' <b>'+esc(project.word_template?.name || project.template?.name || project.template?.title || catalog.templates.find(entry => entry.id === boundId)?.name || boundId)+'</b></span>'+
      (project.word_template ? '' : control('unbind', t('解除绑定', 'Remove template'), null, false, projectReadOnly() ? 'disabled' : ''))+'</div>' : '';
    const toolbar = '<div class="fxs-toolbar">'+
      (template ? control('reverse-import', t('从样例提取', 'Create from sample'), 'files', true)+
        control('word-import', t('导入 Word', 'Import Word'), 'upload')+
        control('generate', t('根据需求生成', 'Generate from brief'), 'pen') : '')+
      control('create', t('新建', 'New'), 'plus', !template)+control('import', t('导入', 'Import'), 'upload')+'</div>';
    const filters = template ?
      '<div class="fxs-filters" aria-label="'+t('模板范围', 'Template scope')+'">'+
      [['all', t('全部', 'All')], ['builtin', t('预设', 'Presets')], ['custom', t('我的模板', 'My templates')]].map(([key, name]) =>
        '<button class="fxs-filter" type="button" data-fxs="filter" data-value="'+key+'" aria-pressed="'+(key === filter)+'">'+esc(name)+'</button>'
      ).join('')+'</div>' : '';
    const listBody = list.length ? list.map(row => {
      const label = row.word ? mutedTag('Word') : row.builtin ? mutedTag(template ? t('预设', 'Preset') : t('内置', 'Built in')) : '';
      const disabled = !template && !row.enabled ? mutedTag(t('停用', 'Paused')) : '';
      return '<button class="fxs-entry" type="button" data-fxs="select" data-value="'+esc(row.id)+'"'+
        (row.id === item?.id ? ' aria-current="true"' : '')+'>'+
        '<span class="fxs-entry-name">'+esc(row.name)+'</span>'+
        (label || disabled ? '<span class="fxs-entry-tags">'+label+disabled+'</span>' : '')+
        (template && row.description ? '<span class="fxs-entry-summary">'+esc(row.description)+'</span>' : '')+'</button>';
    }).join('') : '<p class="fxs-list-empty">'+(template ? t('这里还没有模板。','No templates here yet.') :
      kind === 'skill' ? t('暂无技能。','No skills available.') : t('暂无插件。','No plugins available.'))+'</p>';
    return context+'<div class="fxs-browser"><div class="fxs-list">'+toolbar+filters+
      '<div class="fxs-entries">'+listBody+'</div></div>'+
      '<section class="fxs-detail" aria-label="'+t('详情', 'Details')+'">'+
      (item ? details(item) : '<div class="fxs-empty">'+icon(symbols[kind],32)+'<p>'+
        (template ? t('可从已有样例提取模板。','Create a template from an existing sample.') :
          t('新建或导入后，可在这里查看详情。','Create or import an item to view it here.'))+'</p></div>')+'</section></div>';
  }

  function projectReadOnly() {
    return project.archived || project.job?.status === 'running';
  }

  function projectExtensions() {
    const readOnly = projectReadOnly();
    const options = extensionGroups.map(group => {
      const kind = group === 'skills' ? 'skill' : 'plugin';
      const items = catalog[group];
      const installedIds = new Set(items.map(item => item.id));
      const missing = [...savedChoice[group]].filter(id => !installedIds.has(id));
      const row = (entry, status = '') =>
        '<label class="fxs-extension-row"><input type="checkbox" name="'+group+'" data-extension-group="'+group+'" value="'+esc(entry.id)+'"'+
        (projectChoice[group].has(entry.id) ? ' checked' : '')+(readOnly ? ' disabled' : '')+'>'+
        '<span class="fxs-extension-item"'+(entry.description ? ' title="'+esc(entry.description)+'"' : '')+'>'+esc(entry.name)+'</span>'+
        '<span class="fxs-entry-tags">'+(entry.builtin ? mutedTag(t('内置', 'Built in')) : '')+
        (status ? mutedTag(status) : '')+'</span></label>';
      return '<fieldset class="fxs-extension-group"><legend>'+esc(names[kind])+'</legend>'+
        (items.length || missing.length ? items.map(item => row(item,
          item.enabled ? '' : t('全局停用', 'Paused globally'))).join('')+
          missing.map(id => row({id, name: t('已删除的扩展 ', 'Removed extension ')+id.slice(0,8)},
            t('已失效', 'Unavailable'))).join('') :
          '<p class="fxs-extension-empty">'+t('还没有安装。', 'Nothing installed yet.')+'</p>')+'</fieldset>';
    }).join('');
    const message = project.archived ? t('恢复项目后可修改勾选。', 'Restore this project to edit its selections.') :
      readOnly ? t('写作流程结束后可修改勾选。', 'Edit selections after the writing workflow finishes.') :
      t('此项目使用已勾选且全局启用的扩展。', 'This project uses selected extensions that are enabled globally.');
    return '<div class="fxs-work fxs-extension-work">'+heading(project.title, message)+
      '<form data-fxs-form="extensions">'+options+
      '<div class="fxs-extension-footer"><output aria-live="polite" class="fxs-extension-count"></output>'+
      '<button class="btn primary" type="submit" disabled>'+t('保存勾选', 'Save selections')+'</button></div></form></div>';
  }

  function refreshSelection() {
    const form = main.querySelector('[data-fxs-form="extensions"]');
    if (!form) return;
    const count = projectChoice.skills.size + projectChoice.plugins.size;
    const dirty = extensionGroups.some(group => projectChoice[group].size !== savedChoice[group].size ||
      [...projectChoice[group]].some(id => !savedChoice[group].has(id)));
    form.querySelector('.fxs-extension-count').textContent = t('已选 '+count+' 项', count+' selected');
    form.querySelector('[type="submit"]').disabled = projectReadOnly() || !dirty;
  }

  function details(item) {
    if (item.word) return wordDetails(item);
    const template = kind === 'template';
    const bound = item.id === currentTemplateId();
    const use = !template ? control('toggle', item.enabled ? t('全局停用', 'Pause globally') : t('全局启用', 'Enable globally'), 'check', !item.enabled) :
      onTemplateSelect ? control('pick', t('使用此模板', 'Use template'), 'check', true) :
      project && !project.word_template && !bound ? control('apply', t('应用到项目', 'Apply to project'), 'check', true, projectReadOnly() ? 'disabled' : '') : '';
    const edit = item.builtin ? (template ? control('duplicate', t('另存为模板', 'Save a copy'), 'pen') : '') :
      control('edit', t('编辑', 'Edit'), 'pen');
    const share = !item.builtin || template ? control('export', t('导出 JSON', 'Export JSON'), 'download') : '';
    const remove = item.builtin ? '' :
      '<button class="fxs-text-danger" type="button" data-fxs="delete">'+t('删除', 'Delete')+'</button>';
    let body = '';
    if (template) {
      body = '<div class="fxs-paper" aria-label="'+t('模板结构预览','Outline preview')+'">'+outlinePreview(item.outline)+'</div>';
      if (project && !onTemplateSelect) body += '<p class="fxs-hint">'+
        t('套用模板会影响下一次起草，已保存的文稿和版本会保留。',
          'The template applies to the next draft. Saved documents and revisions are kept.')+'</p>';
    }
    if (!template && !item.builtin && item.stage) body = '<p class="fxs-stage">'+t('作用阶段', 'Stage')+
      ' <b>'+esc(stageLabel(item.stage))+'</b></p>';
    if (item.instructions) body += '<details class="fxs-instructions"'+(kind === 'skill' ? ' open' : '')+
      '><summary>'+t('写作指令','Writing instructions')+'</summary><pre>'+esc(item.instructions)+'</pre></details>';
    if (kind === 'plugin' && !item.builtin) body += '<ol class="fxs-operations">'+item.operations.map(operation =>
      '<li><b>'+(operation.op === 'replace' ? t('替换文字', 'Replace text') : t('文末追加', 'Append text'))+'</b>'+
      (operation.op === 'replace' ? '<div class="fxs-replace"><code>'+esc(operation.find)+'</code><span aria-hidden="true">→</span><code>'+
        esc(operation.replace || t('（空）', '(empty)'))+'</code></div>' : '<pre>'+esc(operation.text)+'</pre>')+'</li>'
    ).join('')+'</ol>';
    if (kind === 'plugin' && item.builtin && item.id === 'latex') {
      body += '<section class="fxs-latex" data-fxs-latex aria-label="'+t('排版引擎','Typesetting engine')+'"></section>';
    }
    const menu = share || remove ? '<details class="fxs-more"><summary class="btn">'+t('更多','More')+'</summary>'+
      '<div>'+share+remove+'</div></details>' : '';
    return heading(item.name, item.description)+'<div class="fxs-actions">'+use+edit+menu+'</div>'+body;
  }

  function stopLatex() {
    clearTimeout(latexTimer);
    latexTimer = 0;
    latexRequest++;
    latexPending = false;
    latexPollUntil = 0;
    latex = null;
  }

  function paintLatex() {
    const host = main.querySelector('[data-fxs-latex]');
    if (!host) return;
    const pollingExpired = latex?.installing && latexPollUntil && Date.now() >= latexPollUntil;
    const waiting = latexPending || latex?.installing && !pollingExpired;
    const title = latex?.available ? t('已就绪','Ready')+(latex.engine ? ' · '+latex.engine : '') :
      latex?.installing && !pollingExpired ? t('正在安装引擎…','Installing the engine…') :
      waiting ? t('正在检查排版引擎…','Checking the typesetting engine…') :
        t('排版引擎','Typesetting engine');
    const note = pollingExpired ? t('点击重新检测可刷新安装状态。','Check again to refresh installation status.') :
      latex?.message || '';
    const canInstall = !waiting && latex?.installSupported && !latex.available && !latex.installing && active()?.enabled;
    host.innerHTML = '<div role="status"><strong>'+esc(title)+'</strong>'+
      (note ? '<p>'+esc(note)+'</p>' : '')+'</div>'+
      (waiting ? '' : canInstall ? control('latex-install', t('安装引擎','Install engine')) :
        control('latex-check', t('重新检测','Check again')));
  }

  async function readLatex({install = false, polling = false} = {}) {
    if (!showLatex() || latexPending) return;
    clearTimeout(latexTimer);
    latexTimer = 0;
    if (!polling) latexPollUntil = Date.now() + 10 * 60 * 1000;
    const request = ++latexRequest;
    latexPending = true;
    paintLatex();
    try {
      const status = install ? await api('/api/latex/install', {}) : await api('/api/latex');
      if (request === latexRequest) latex = status;
    } catch (error) {
      if (request === latexRequest) latex = {message: error.message};
    } finally {
      if (request === latexRequest && showLatex()) {
        latexPending = false;
        paintLatex();
        if (latex?.installing && Date.now() < latexPollUntil) {
          latexTimer = setTimeout(() => void readLatex({polling: true}), 1800);
        }
      }
    }
  }

  function generator() {
    const prompt = t('写清用途、目标读者、想要的章节或版式。', 'Describe the purpose, readers and desired sections or layout.');
    return heading(t('根据需求生成模板','Generate a template'), prompt)+
      '<form data-fxs-form="generate">'+field(t('模板需求','Template brief'), area('requirements', brief, 7, 8000, true))+
      modelHint()+'<p class="fxs-hint">'+
      t('当前模型只会收到这里填写的需求。','Only this brief is sent to the selected model.')+'</p>'+
      '<div class="fxs-actions"><button class="btn primary" type="submit">'+icon('pen',15)+t('生成模板草稿','Generate outline')+'</button></div></form>';
  }

  function editor() {
    const item = edited || {};
    const name = item.id ? t('编辑', 'Edit') :
      kind === 'template' ? t('保存模板', 'Save template') : t('添加', 'Add');
    const title = generatedMode ? t('检查生成的模板', 'Review generated template') : name+' · '+names[kind];
    const note = generatedMode ? t('来自当前模型的草稿。保存前可以修改。','Generated by the selected model. Edit before saving.') : '';
    let fields = field(t('名称', 'Name'), input('name', item.name, 120, true))+
      field(t('说明（可选）', 'Description (optional)'), input('description', item.description, 1000));
    if (kind !== 'template') fields += field(t('作用阶段', 'Stage'), stageInput(item));
    if (kind === 'template') {
      fields += field(t('Markdown 模板结构', 'Markdown outline'), area('outline', item.outline, 9, 24000, true))+
        '<p class="fxs-hint">'+t('可用占位符','Available placeholders')+
        ' <code>{{title}}</code> <code>{{description}}</code> <code>{{brief}}</code> <code>{{sources}}</code> <code>{{notes}}</code></p>';
    }
    if (kind !== 'plugin') fields += field(t('写作指令', 'Writing instructions'), area('instructions', item.instructions, 4, 12000, kind === 'skill'));
    if (kind === 'plugin') {
      fields += field(t('规则（JSON 数组）', 'Rules (JSON array)'), area('operations',
        JSON.stringify(item.operations || [{op: 'append', text: ''}], null, 2), 9, 240000, true))+
        '<p class="fxs-hint">'+t('replace 依次执行文字替换，append 在文末追加内容。',
          'Use replace for literal substitutions and append to add text at the end.')+'</p>';
    }
    if (kind !== 'template') fields += '<label class="fxs-check"><input type="checkbox" name="enabled"'+
      (item.enabled ? ' checked' : '')+'>'+t('全局可用', 'Available globally')+'</label>';
    return heading(title, note)+'<form data-fxs-form="save">'+fields+
      '<div class="fxs-actions"><button class="btn primary" type="submit">'+t('保存','Save')+'</button></div></form>';
  }

  function importer() {
    const template = kind === 'template';
    const skill = kind === 'skill';
    const format = template ? 'Markdown / JSON' : skill ? 'SKILL.md / JSON' : 'JSON';
    const sample = template ? '# '+t('读书笔记', 'Reading notes')+'\n\n## '+t('核心观点', 'Main points')+'\n\n- '+t('待补充', 'Add notes') :
      skill ? '---\nname: argument-review\ndescription: Check evidence in the draft\nstage: review\n---\n\n'+
        t('指出缺少资料支撑的论点，并列出需补证的内容。','Flag unsupported claims and list what needs evidence.') :
        JSON.stringify({
          name: t('术语统一', 'Terminology'),
          stage: 'both',
          enabled: false,
          operations: [{op: 'replace', find: t('使用者', 'End user'), replace: t('用户', 'User')}],
        }, null, 2);
    const detail = template ? t('选择文件或粘贴包内容。','Choose a file or paste package contents.') :
      t('选择文件或粘贴包内容。导入后可在各项目内勾选。','Choose a file or paste package contents. After import, select it in each project.');
    return heading(t('导入','Import')+' · '+names[kind], detail+' '+format)+
      '<form data-fxs-form="import"><label class="fxs-file"><span>'+t('选择文件','Choose file')+
      '</span><input type="file" name="file" accept="'+(kind === 'plugin' ? '.json' : '.md,.markdown,.json')+
      '"><span class="fxs-file-name"></span></label>'+
      field(t('包内容','Package contents'), area('content', '', 9, 256000, true))+
      '<details class="fxs-instructions"><summary>'+t('格式示例','Package example')+'</summary><pre>'+esc(sample)+'</pre></details>'+
      '<div class="fxs-actions"><button class="btn primary" type="submit">'+t('导入','Import')+'</button></div></form>';
  }

  function wordDetails(item) {
    const emptyProject = project && !project.word_template && !project.content && !project.versions?.length;
    const use = onTemplateSelect ? control('pick', t('使用此模板', 'Use template'), 'check', true) :
      emptyProject ? control('apply', t('应用到项目', 'Apply to project'), 'check', true, projectReadOnly() ? 'disabled' : '') : '';
    const note = project?.word_template?.id === item.id ? t('此项目正在使用这份模板。','This project uses this template.') :
      project && !emptyProject ? t('此模板可用于新项目。','Use this template in a new project.') : '';
    const list = item.fields.map(field => '<li><b>'+esc(field.label || field.key)+'</b> · '+
      t(...wordKinds[field.kind])+'</li>').join('');
    return heading(item.name, note)+'<div class="fxs-paper"><h4>'+t('填写字段','Fields to fill')+'</h4><ul>'+list+'</ul></div>'+
      '<div class="fxs-actions">'+use+control('word-edit', t('设置字段', 'Configure fields'), 'pen')+
      '<button class="fxs-text-danger" type="button" data-fxs="delete">'+t('删除','Delete')+'</button></div>';
  }

  function wordImporter() {
    return heading(t('导入 Word 模板','Import Word template'),
      t('在 Word 里把可修改的位置写成 {{字段名}}，保存为 .docx 后导入。重复写同一个字段名，填写时会一起更新。',
        'In Word, mark editable places as {{field name}}, save as .docx, and import it. Repeated fields update together.'))+
      '<form data-fxs-form="word-import">'+field(t('Word 文件','Word document'),
        '<input type="file" name="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" required>')+
      '<div class="fxs-actions">'+control('word-example', t('添加示例模板','Add sample template'), 'file')+
      '<button class="btn primary" type="submit">'+t('导入','Import')+'</button></div></form>'+
      '<details class="fxs-instructions"><summary>'+t('动态表格和嵌套列表标记','Markers for repeating tables and nested lists')+
      '</summary><p>'+t('表格：在一行 Word 示例行中放置 {{rows:报价明细}}，各单元格放置 {{item:名称}}、{{item:金额}} 等标记。',
        'Table: Put {{rows:Quote}} in one styled Word example row, with {{item:Name}} and {{item:Price}} in its cells.')+'</p><p>'+
      t('列表：在 Word 中为每个列表级别创建相邻的编号或项目符号示例，在每一级放置同名标记 {{list:实施阶段}}{{item:text}}。',
        'List: Add consecutive numbered or bulleted Word examples for each level. Put {{list:Phases}}{{item:text}} in each level.')+'</p></details>';
  }

  function reverseImporter() {
    return heading(t('从样例提取模板', 'Create a template from a sample'),
      t('选择 Word、PDF、Markdown、TXT、HTML 或 CSV/TSV 样例，由当前模型识别可填写的字段。',
        'Choose a Word, PDF, Markdown, TXT, HTML or CSV/TSV sample so the selected model can identify reusable fields.'))+
      '<form data-fxs-form="reverse-import">'+field(t('样例文件','Sample file'),
        '<input name="file" type="file" accept="'+sampleAccept+'" aria-describedby="fxs-sample-help" required>')+
      '<p id="fxs-sample-help" class="fxs-sample-note">'+
      t('Word 样例沿用原版式。其他格式按可提取的内容生成可编辑模板，扫描 PDF 请先识别文字。',
        'Word samples retain the original layout. Other formats produce editable templates from readable content. Run OCR on scanned PDFs first.')+'</p>'+
      modelHint()+'<div class="fxs-actions"><button type="submit" class="btn primary">'+t('分析样例','Analyze sample')+'</button></div></form>';
  }

  function scalarKindSelect(name, selectedKind) {
    return '<select name="'+name+'">'+scalarKinds.map(kind =>
      '<option value="'+kind+'"'+(kind === selectedKind ? ' selected' : '')+'>'+t(...wordKinds[kind])+'</option>').join('')+'</select>';
  }

  function reverseDefaults(candidate) {
    const {id, key, label, kind, description, suggested} = candidate;
    return {id, key, label, kind, description: description || '', selected: Boolean(suggested), required: true};
  }

  function reverseEditor() {
    const {candidates, name, filename, source_format: sourceFormat, layout} = reverseSample;
    const format = (sourceFormat || sampleExtension(filename)).toLowerCase();
    const original = layout === 'original' || (!layout && format === 'docx');
    const sourceNote = '<p class="fxs-sample-note"><strong>'+esc(sampleLabels[format] || format.toUpperCase())+
      '</strong> · '+(original ? t('沿用原样例版式','Original layout retained') :
        t('从内容重建可编辑模板','Editable template rebuilt from the sample content'))+'</p>';
    const suggested = [], other = [];
    candidates.forEach((candidate, index) => {
      const prefix = 'candidate-'+index+'-';
      const settings = candidate.edits || reverseDefaults(candidate);
      const location = candidate.location ? '<small>'+esc(candidate.location)+'</small>' : '';
      const context = candidate.context && candidate.context !== candidate.text ?
        '<details class="fxs-instructions"><summary>'+t('查看上下文','View context')+'</summary><pre>'+esc(candidate.context)+'</pre></details>' : '';
      const row = '<article class="fxs-reverse-candidate"><label class="fxs-check"><input type="checkbox" name="'+prefix+'selected"'+
        (settings.selected ? ' checked' : '')+'><strong>'+esc(candidate.label || candidate.key)+'</strong>'+location+'</label>'+
        '<blockquote>'+esc(candidate.text)+'</blockquote><div class="fxs-reverse-edit">'+
        '<div class="fxs-word-settings">'+field(t('字段标识','Field key'), input(prefix+'key', settings.key, 96))+
        field(t('显示名称','Display name'), input(prefix+'label', settings.label, 120))+
        field(t('内容类型','Field type'), scalarKindSelect(prefix+'kind', settings.kind))+
        '<label class="fxs-check"><input type="checkbox" name="'+prefix+'required"'+(settings.required ? ' checked' : '')+'>'+t('必填','Required')+'</label></div>'+
        field(t('填写提示','Filling prompt'), area(prefix+'description', settings.description, 2, 600))+context+'</div></article>';
      (candidate.suggested || settings.selected ? suggested : other).push(row);
    });
    const groups = suggested.join('')+(other.length ? '<details class="fxs-reverse-more"><summary>'+t('查看更多可标记的文字','Show more passages')+
      ' · '+other.length+'</summary>'+other.join('')+'</details>' : '');
    return heading(t('核对可填写字段','Review reusable fields'),
      t('勾选要替换的文字，调整名称或填写提示。相同字段标识可对应多处原文。',
        'Select passages to replace and edit their labels or prompts. Reuse a field key to fill several places together.'))+
      '<form data-fxs-form="reverse-review">'+sourceNote+field(t('模板名称','Template name'), input('name', name, 160, true))+
      (candidates.length ? groups : '<p>'+t('没有找到可标记的文字。请换一份包含可识别正文的样例。',
        'No editable passages were found. Try a sample containing readable text.')+'</p>')+
      '<div class="fxs-actions">'+control('reverse-import',t('换一个样例','Choose another sample'),'upload')+
      (candidates.length ? control('reverse-suggest',t('让模型补充建议','Ask the model for more suggestions'),'pen') : '')+
      '<button class="btn primary" type="submit"'+(candidates.length ? '' : ' disabled')+'>'+t('保存为 Word 模板','Save Word template')+'</button></div></form>';
  }

  function reversePreview() {
    const {preview} = reverseConsent;
    return heading(t('确认发送样例片段','Confirm sending sample excerpts'),
      t('核对要交给当前模型的内容。','Review what will be sent to the selected model.'))+
      '<p class="fxs-sample-note"><strong>'+esc(preview.model || '')+'</strong> <code>'+esc(preview.endpoint || '')+'</code></p>'+
      '<details class="fxs-instructions" open><summary>'+t('待发送内容','Payload to send')+'</summary><pre>'+
      esc(JSON.stringify(preview.payload ?? {}, null, 2))+'</pre></details>'+
      '<div class="fxs-actions">'+control('reverse-return',t('返回','Go back'),'chevron')+
      control('reverse-send',t('确认并分析','Confirm and analyze'),'send',true)+'</div>';
  }

  async function requestReverse(path, body, sample, edits = new Map()) {
    const result = await api(path,{...body,preview:true});
    if (!result.preview?.token) throw new Error(t('未能取得发送预览。','Could not load the outgoing preview.'));
    reverseConsent = {path,body,sample,edits,preview:result.preview};
    openPage('reverse-consent');
  }

  function reverseSelections(form) {
    return reverseSample.candidates.map((candidate, index) => {
      const name = key => 'candidate-'+index+'-'+key;
      const read = key => String(form.get(name(key)) || '').trim();
      return {id:candidate.id, key:read('key'), label:read('label'), kind:read('kind'), description:read('description'),
        selected:form.has(name('selected')), required:form.has(name('required'))};
    });
  }

  function wordEditor() {
    const item = edited;
    const rows = item.fields.map((slot, index) => {
      const name = key => 'slot-'+index+'-'+key;
      const structured = repeatKind(slot.kind);
      const select = structured ? '<input type="hidden" name="'+name('kind')+'" value="'+slot.kind+'"><strong>'+t(...wordKinds[slot.kind])+'</strong>' :
        scalarKindSelect(name('kind'), slot.kind);
      const levels = slot.levels?.length || 1;
      const structure = slot.kind === 'rows' ? (slot.columns || []).join('、') : slot.kind === 'list' ?
        t('级别数量 '+levels, levels+' levels') : '';
      return '<details class="fxs-word-row"><summary>'+esc(slot.label || slot.key)+'</summary><article>'+
        '<div class="fxs-word-settings">'+field(t('显示名称','Display name'), input(name('label'), slot.label, 120, true))+
        field(t('内容类型','Field type'), select)+
        field(t('长度上限','Maximum length'), '<input type="number" name="'+name('max_length')+'" min="1" max="'+(structured ? 20000 : 8000)+'" value="'+
          Number(slot.max_length || 160)+'" required>')+
        '<label class="fxs-check"><input type="checkbox" name="'+name('required')+'"'+
        (slot.required ? ' checked' : '')+'>'+t('必填','Required')+'</label></div>'+
        (structure ? '<p class="fxs-hint">'+esc(structure)+'</p>' : '')+
        field(t('填写说明（可选）','Filling instructions (optional)'), area(name('description'), slot.description, 2, 600))+
        '</article></details>';
    }).join('');
    return heading(t('Word 模板字段','Word template fields'),
      t('确认识别出的字段。点开字段可设置类型、是否必填和填写说明。','Check the detected fields. Expand one to set its type, requirement, and instructions.'))+
      '<form data-fxs-form="word-save">'+field(t('模板名称','Template name'), input('name', item.name, 160, true))+
      rows+'<div class="fxs-actions"><button class="btn primary" type="submit">'+t('保存设置','Save settings')+'</button></div></form>';
  }

  function deleter() {
    return heading(t('删除','Delete')+' · '+deleteItem.name,
      kind === 'template' ? t('请确认从当前账号的资源库中移除。','Remove this item from the current account’s library.') :
        t('从全局库删除后，所有项目均无法继续使用此扩展。','Removing this item from the global library makes it unavailable in every project.'))+
      '<div class="fxs-actions">'+control('confirm-delete', t('确认删除', 'Delete item'), null, true)+' '+
      control('back', t('取消','Cancel'))+'</div>';
  }

  function openPage(next, item = null) {
    if (next !== 'reverse-review' && next !== 'reverse-consent') reverseSample = null;
    if (next !== 'reverse-consent') reverseConsent = null;
    page = next;
    edited = item;
    generatedMode = null;
    report();
    render();
    focusPage();
  }

  function focusPage() {
    (main.querySelector('form textarea[name="requirements"], form input[name="name"]') ||
      main.querySelector('form textarea[name="content"], button[data-fxs="back"], button[data-fxs="select"]') ||
      nav.querySelector('[aria-current]'))?.focus();
  }

  async function load() {
    const [standard, word] = await Promise.allSettled([api('/api/studio'), api('/api/word/templates')]);
    if (standard.status === 'rejected') throw standard.reason;
    catalog = standard.value;
    if (word.status === 'fulfilled') {
      catalog.templates.unshift(...word.value.items.map(item => ({...item, word: true})));
    } else if (kind === 'template') {
      report(word.reason.message || t('无法加载 Word 模板。','Could not load Word templates.'), true);
    }
    loadError = false;
    render();
  }

  function updateRows(id, saved = null) {
    const items = rows();
    const index = items.findIndex(item => item.id === id);
    if (saved) {
      if (index >= 0) items[index] = saved;
      else if (saved.word) items.unshift(saved);
      else items.push(saved);
      selected[kind] = id;
      if (kind === 'template' && !saved.builtin && filter === 'builtin') filter = 'custom';
    } else if (index >= 0) {
      items.splice(index, 1);
      const group = kind+'s';
      if (extensionGroups.includes(group) && !savedChoice[group].has(id)) projectChoice[group].delete(id);
    }
    page = 'browse';
    render();
  }

  async function perform(callback, pending = '') {
    if (busy) return;
    const focused = document.activeElement;
    busy = true;
    main.inert = true;
    nav.inert = true;
    main.setAttribute('aria-busy', 'true');
    report(pending);
    try {
      await callback();
    } catch (error) {
      if (!catalog) {
        loadError = true;
        render();
      }
      report(error.message || t('操作失败', 'Operation failed'), true);
    } finally {
      busy = false;
      main.inert = false;
      nav.inert = false;
      main.removeAttribute('aria-busy');
      if (dialog.open) {
        if (dialog.contains(focused) && focused.isConnected) focused.focus();
        else focusPage();
      }
    }
  }

  async function bind(item) {
    const projectUrl = '/api/projects/'+encodeURIComponent(project.id);
    const updated = item?.word ? await api(projectUrl+'/word-template', {id: item.id}) :
      await api(projectUrl+'/template', {template_id: item?.id || ''});
    project = updated;
    close();
    onProjectChange?.(updated);
  }

  function download(item) {
    const {id, builtin, ...payload} = item;
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)+'\n'], {type: 'application/json'}));
    const anchor = document.createElement('a');
    anchor.download = (item.name.replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_') || kind)+'.json';
    anchor.href = url;
    dialog.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    if (!busy) close();
  });
  dialog.addEventListener('focusin', () => {
    const hint = main.querySelector('[data-fxs-model-hint]');
    if (hint) hint.hidden = modelOptions?.() !== null;
  });
  dialog.addEventListener('click', event => {
    const button = event.target.closest('button[data-fxs]');
    if (!button || button.disabled || busy) return;
    const {fxs: action, value} = button.dataset;
    const item = active();
    switch (action) {
      case 'close': close(); break;
      case 'retry': void perform(() => load(), t('正在加载…','Loading…')); break;
      case 'section':
        if (value === 'extensions') openPage('extensions');
        else { kind = value; openPage('browse'); }
        break;
      case 'select':
        selected[kind] = value;
        render();
        main.querySelector('.fxs-entry[aria-current="true"]')?.focus();
        if (matchMedia('(max-width: 700px)').matches) main.querySelector('.fxs-detail')?.scrollIntoView({block: 'nearest'});
        break;
      case 'filter': filter = value; render(); main.querySelector('[aria-pressed="true"]')?.focus(); break;
      case 'generate': openPage('generate'); break;
      case 'model-settings': onModelSettings?.(); break;
      case 'create': openPage('edit'); break;
      case 'import': openPage('import'); break;
      case 'word-import': openPage('word-import'); break;
      case 'reverse-import': openPage('reverse-import'); break;
      case 'reverse-suggest': {
        const form = new FormData(main.querySelector('[data-fxs-form="reverse-review"]'));
        const defaults = new Map(reverseSample.candidates.map(candidate => [candidate.id, reverseDefaults(candidate)]));
        const edits = new Map(reverseSelections(form).filter(selection =>
          Object.keys(selection).some(key => selection[key] !== defaults.get(selection.id)?.[key])).map(selection => [selection.id, selection]));
        void perform(async () => {
          const {data, sha256, filename} = reverseSample;
          await requestReverse('/api/word/reverse/suggest', {data,sha256,filename,...requireModel()},
            {...reverseSample,name:form.get('name').trim()},edits);
        }, t('正在准备发送预览…','Preparing the outgoing preview…'));
        break;
      }
      case 'reverse-return': {
        const pending = reverseConsent;
        if (pending.path.endsWith('/suggest')) {
          reverseSample = {...pending.sample,
            candidates:pending.sample.candidates.map(candidate=>({...candidate,edits:pending.edits.get(candidate.id)}))};
          openPage('reverse-review');
        } else openPage('reverse-import');
        break;
      }
      case 'reverse-send': {
        const {path,body,sample,edits,preview} = reverseConsent;
        void perform(async () => {
          const result = await api(path,{...body,confirmed:true,preview_token:preview.token});
          reverseSample = {...sample,...result,
            candidates:result.candidates.map(candidate=>({...candidate,edits:edits.get(candidate.id)}))};
          openPage('reverse-review');
        },t('模型正在分析样例…','The model is analyzing the sample…'));
        break;
      }
      case 'word-edit': openPage('word-edit', item); break;
      case 'word-example':
        void perform(async () => {
          const {item: sample} = await api('/api/word/example', {});
          const entry = {...sample, word: true};
          updateRows(sample.id, entry);
          openPage('word-edit', entry);
          report(t('示例模板已添加。','Sample template added.'));
        }, t('正在添加…','Adding…'));
        break;
      case 'back': openPage('browse'); break;
      case 'edit': openPage('edit', item); break;
      case 'duplicate': openPage('edit', {...item, id: undefined, builtin: false}); break;
      case 'delete': deleteItem = item; openPage('delete'); break;
      case 'confirm-delete':
        void perform(async () => {
          const payload = {id: deleteItem.id};
          if (deleteItem.word) await api('/api/word/templates/delete', payload);
          else await api('/api/studio/delete', {...payload, kind});
          updateRows(deleteItem.id);
          report(t('已删除。','Item deleted.'));
        }, t('正在删除…','Deleting…'));
        break;
      case 'toggle':
        void perform(async () => {
          const {item: saved} = await api('/api/studio/toggle', {kind, id: item.id, enabled: !item.enabled});
          updateRows(saved.id, saved.builtin ? {...saved, name: item.name, description: item.description} : saved);
          report(saved.enabled ? t('已全局启用。','Enabled globally.') : t('已全局停用。','Paused globally.'));
          if (saved.builtin) {
            let settings;
            try { settings = await api('/api/settings'); } catch { /* The toggle succeeded. */ }
            window.dispatchEvent(new CustomEvent('formalex-settings', {detail: {...settings, reason: 'capabilities'}}));
          }
        }, t('正在保存…','Saving…'));
        break;
      case 'latex-check': void readLatex(); break;
      case 'latex-install': void readLatex({install: true}); break;
      case 'export': download(item); break;
      case 'pick': close(); onTemplateSelect?.(item); break;
      case 'apply': void perform(() => bind(item), t('正在应用…','Applying…')); break;
      case 'unbind': void perform(() => bind(null), t('正在解除绑定…','Removing template…')); break;
    }
  });

  dialog.addEventListener('change', event => {
    const group = event.target.dataset.extensionGroup;
    if (extensionGroups.includes(group)) {
      if (event.target.checked) projectChoice[group].add(event.target.value);
      else projectChoice[group].delete(event.target.value);
      refreshSelection();
      return;
    }
    const file = event.target.files?.[0];
    if (!event.target.matches('.fxs-file input')) return;
    const form = event.target.form;
    const button = form.querySelector('button[type="submit"]');
    if (!file) {
      button.disabled = false;
      form.querySelector('.fxs-file-name').textContent = '';
      return;
    }
    if (file.size > 1024 * 1024) {
      event.target.value = '';
      form.querySelector('.fxs-file-name').textContent = '';
      button.disabled = false;
      report(t('文件不能超过 1 MiB。','The file must be 1 MiB or smaller.'), true);
      return;
    }
    button.disabled = true;
    const selectedFile = event.target;
    void file.text().then(content => {
      if (!form.isConnected || selectedFile.files?.[0] !== file) return;
      if (content.length > 256000) throw new Error(t('文件内容太长。','The package text is too long.'));
      form.elements.content.value = content;
      form.querySelector('.fxs-file-name').textContent = file.name;
      report();
    }).catch(error => {
      if (form.isConnected) report(error.message, true);
    }).finally(() => {
      if (form.isConnected && selectedFile.files?.[0] === file) button.disabled = false;
    });
  });

  dialog.addEventListener('submit', event => {
    const form = event.target;
    const operation = form.dataset.fxsForm;
    if (!operation) return;
    event.preventDefault();
    if (form.querySelector('button[type="submit"]')?.disabled) return;
    if (operation === 'extensions') {
      const payload = Object.fromEntries(extensionGroups.map(group => [group, [...projectChoice[group]]]));
      void perform(async () => {
        const updated = await api('/api/projects/'+encodeURIComponent(project.id)+'/extensions', payload);
        close();
        onProjectChange?.(updated);
      }, t('正在保存…','Saving…'));
      return;
    }
    const fields = new FormData(form);
    if (operation === 'reverse-import') {
      const file = form.elements.file.files?.[0];
      if (!file) return;
      void perform(async () => {
        if (!sampleExtensions.includes(sampleExtension(file.name)) || !file.size || file.size > maxWordBytes) {
          throw new Error(t('请选择支持的样例格式，文件大小上限为 8 MiB。',
            'Choose a supported sample format up to 8 MiB.'));
        }
        const chosen = requireModel();
        const data = await wordFileData(file);
        const name = Array.from(file.name.replace(/\.[^.]+$/, '').trim()).slice(0,160).join('');
        await requestReverse('/api/word/reverse/analyze',{filename:file.name,data,...chosen},{data,filename:file.name,name});
      }, t('正在准备发送预览…','Preparing the outgoing preview…'));
      return;
    }
    if (operation === 'reverse-review') {
      const selected = reverseSelections(fields).filter(field => field.selected);
      void perform(async () => {
        if (!selected.length) throw new Error(t('至少选择一处作为字段。','Select at least one passage.'));
        if (selected.some(field => !field.key || !field.label)) {
          throw new Error(t('请为每个选中的字段填写标识和显示名称。','Give every selected field a key and a display name.'));
        }
        const {filename, data, sha256} = reverseSample;
        const {item} = await api('/api/word/reverse/save', {filename, data, sha256, name: fields.get('name').trim(),
          fields: selected.map(({selected, ...field}) => field)});
        reverseSample = null;
        updateRows(item.id, {...item, word: true});
        report(t('Word 模板已保存。','Word template saved.'));
      }, t('正在保存 Word 模板…','Saving the Word template…'));
      return;
    }
    if (operation === 'word-import') {
      const file = form.elements.file.files?.[0];
      if (!file) return;
      void perform(async () => {
        const {item: imported} = await api('/api/word/templates/import', {
          name: file.name.replace(/\.docx$/i, ''), filename: file.name, data: await wordFileData(file),
        });
        const item = {...imported, word: true};
        updateRows(item.id, item);
        openPage('word-edit', item);
      }, t('正在检查 Word 模板…','Checking Word template…'));
      return;
    }
    if (operation === 'word-save') {
      const slots = edited.fields.map((field, index) => {
        const get = key => fields.get('slot-'+index+'-'+key);
        return {...field, label: get('label').trim(), kind: get('kind'),
          required: fields.has('slot-'+index+'-required'), max_length: Number(get('max_length')),
          description: get('description').trim()};
      });
      void perform(async () => {
        const {item: saved} = await api('/api/word/templates/save', {id: edited.id, name: fields.get('name').trim(), fields: slots});
        updateRows(saved.id, {...saved, word: true});
        report(t('模板已保存。','Template saved.'));
      }, t('正在保存…','Saving…'));
      return;
    }
    if (operation === 'generate') {
      brief = fields.get('requirements').trim();
      void perform(async () => {
        const {template} = await api('/api/studio/generate', {requirements:brief,...requireModel()});
        page = 'edit';
        edited = template;
        generatedMode = 'model';
        render();
        report();
      }, t('正在生成模板草稿…','Generating your template…')).then(() => {
        if (page === 'edit') focusPage();
      });
      return;
    }
    void perform(async () => {
      let result;
      if (operation === 'import') {
        const file = form.elements.file.files?.[0];
        result = await api('/api/studio/import', {kind, content: fields.get('content'), filename: file?.name || ''});
      } else {
        const item = {name: fields.get('name').trim(), description: fields.get('description').trim()};
        if (edited?.id) item.id = edited.id;
        for (const key of ['outline', 'instructions', 'stage']) {
          if (fields.has(key)) item[key] = fields.get(key).trim();
        }
        if (kind !== 'template') item.enabled = fields.has('enabled');
        if (kind === 'plugin') {
          try {
            item.operations = JSON.parse(fields.get('operations'));
          } catch {
            throw new Error(t('规则需要有效的 JSON 数组。','Rules must be a valid JSON array.'));
          }
          if (!Array.isArray(item.operations)) throw new Error(t('规则需要有效的 JSON 数组。','Rules must be a valid JSON array.'));
        }
        result = await api('/api/studio/save', {kind, item});
      }
      updateRows(result.item.id, result.item);
      report(operation === 'import' ? t('已导入。','Imported.') : t('已保存。','Saved.'));
    }, t('正在保存…','Saving…')).then(() => {
      if (page === 'browse') focusPage();
    });
  });

  document.body.append(dialog);
  render();
  dialog.showModal();
  await perform(() => load(), t('正在加载…','Loading…'));
  if (catalog && initialAction === 'generate') {
    kind = 'template';
    openPage('generate');
  } else if (catalog) report();
}
