import {icon} from './icons.js';
import {highlightReviewText} from './document.js';
import {openKnowledgePicker} from './knowledge.js';
import {isRepeatField, mutateRepeatField, renderRepeatField, repeatReviewText, updateRepeatField} from './word-repeat.js';

const language = () => /^en/i.test(document.documentElement.lang);
const t = (zh, en) => language() ? en : zh;
const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);
const blank = {value: '', status: 'pending'};
const previewFormats = [
  ['docx', 'Word (.docx)'],
  ['pdf', 'PDF (.pdf)'],
];
const extraFormats = [
  ['html', 'HTML (.html)'],
  ['md', 'Markdown (.md)'],
  ['txt', 'TXT (.txt)'],
];
const fieldStatus = status => ({
  pending: t('待填写', 'To fill'), review: t('待核对', 'To review'), confirmed: t('已确认', 'Confirmed'),
})[status] || t('待填写', 'To fill');
const kindLabel = kind => ({
  short: t('短文本', 'Short text'), paragraph: t('段落', 'Paragraph'),
  date: t('日期', 'Date'), amount: t('金额', 'Amount'),
  rows: t('动态表格', 'Repeating table'), list: t('嵌套列表', 'Nested list'),
})[kind] || kind;
const button = (action, label, symbol = '', primary = false, disabled = false, fieldKey = null) =>
  '<button type="button" class="btn'+(primary ? ' primary' : '')+'" data-fxw="'+action+'"'+
  (fieldKey === null ? '' : ' data-field-key="'+escape(fieldKey)+'"')+(disabled ? ' disabled' : '')+'>'+
  (symbol ? icon(symbol, 15) : '')+escape(label)+'</button>';

let unsavedWord = () => false;
const unsavedDocument = window.formalexHasUnsavedChanges;
window.formalexHasUnsavedChanges = () => Boolean(unsavedDocument?.() || unsavedWord());

function proof(source, sources = []) {
  if (!source) return '';
  if (typeof source === 'string') {
    return '<details class="fxw-proof"><summary>'+t('查看资料依据', 'View evidence')+'</summary><p>'+escape(source)+'</p></details>';
  }
  if (/^K[0-9a-f]{32}$/.test(source.ref || '')) {
    return '<details class="fxw-proof" data-knowledge="'+source.ref.slice(1)+'"><summary>'+
      t('打开加密资料依据','Open encrypted evidence')+'</summary><div aria-live="polite"></div></details>';
  }
  const original = sources.find(item => item.ref === source.ref || (source.id && item.id === source.id));
  const name = [source.ref, source.name || original?.name].filter(Boolean).join(' · ');
  return '<details class="fxw-proof"><summary>'+t('资料依据', 'Evidence')+
    (name ? ' · '+escape(name) : '')+'</summary>'+
    (source.excerpt ? '<blockquote>'+escape(source.excerpt)+'</blockquote>' : '')+
    (original?.text ? '<details data-source="'+escape(original.id)+'"><summary>'+t('查看资料全文', 'Read full source')+'</summary></details>' : '')+
    '</details>';
}

export function openWordDocument(initial, {tab = 'edit', accountId, allowModel = false, allowTex = false,
  onSources, modelOptions, onModelSettings} = {}) {
  const open = document.querySelector('.fxw-dialog[open]');
  if (open) { open.focus(); return; }
  const previousFocus = document.activeElement;
  const endpoint = '/api/projects/'+encodeURIComponent(initial.id);
  const fields = initial.word_template.fields;
  const editable = () => !project.archived && project.job?.status !== 'running';
  const entries = () => project.word_fields || {};
  const versions = () => project.versions || [];
  const head = () => versions().at(-1)?.id || '';
  const approved = () => project.stage === 'approved' && project.approved_version === head();
  const selected = () => fields.find(field => field.key === key) || fields[0];
  const current = () => entries()[selected()?.key] || blank;
  const canAutofill = (record = blank) => record.status === 'pending' && !record.value.trim();
  const blankFields = () => fields.filter(field => canAutofill(entries()[field.key]));
  const selectedModel = () => typeof modelOptions === 'function' ? modelOptions() : allowModel ? {} : null;
  let project = initial;
  let view = tab === 'history' || tab === 'review' ||
    (tab === 'edit' && initial.stage === 'review' && versions().length > 1) ? 'history' : 'edit';
  let key = (fields.find(field => entries()[field.key]?.status !== 'confirmed') || fields[0])?.key;
  let input = current().value;
  let busy = false;
  let notice = '';
  let error = '';
  let left = versions().at(-2)?.id || '';
  let right = head();
  let comparison = null;
  let restoredField = '';
  let versionTools = false;
  let manualBase = false;
  let helper = null;
  let outputFormat = 'docx';
  const evidenceLoads = new WeakMap();
  const dirty = () => input !== current().value;
  const dialog = document.createElement('dialog');
  dialog.className = 'fxw-dialog';
  dialog.setAttribute('aria-label', t('Word 文稿', 'Word document'));
  document.body.append(dialog);
  unsavedWord = dirty;

  async function request(path, data) {
    const headers = accountId ? {'X-FormaLex-Account': accountId} : {};
    if (data !== undefined) headers['Content-Type'] = 'application/json';
    const response = await fetch(endpoint+path, {
      method: data === undefined ? 'GET' : 'POST',
      headers, cache: 'no-store', body: data === undefined ? undefined : JSON.stringify(data),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      const failure = new Error(body.error || t('操作失败，请重试。', 'The request failed. Try again.'));
      failure.status = response.status;
      throw failure;
    }
    return response;
  }

  function setProject(updated, preserveBase = false) {
    if (!dialog.isConnected) return false;
    const oldHead = head();
    project = updated.project || updated;
    right = head();
    if (!preserveBase && !manualBase) left = versions().at(-2)?.id || '';
    comparison = null;
    input = current().value;
    helper = null;
    window.dispatchEvent(new CustomEvent('formalex-project', {detail: project}));
    return head() !== oldHead;
  }

  async function update(path, payload, preserveBase = false) {
    return setProject(await (await request(path, payload)).json(), preserveBase);
  }

  async function loadReview() {
    if (right !== head() || !head()) return;
    const url = '/review'+(left ? '?base='+encodeURIComponent(left) : '');
    const result = await (await request(url)).json();
    if (result.current_version !== head()) {
      const fresh = await (await request('')).json();
      setProject(fresh, true);
    }
    if (result.current_version !== head()) {
      throw new Error(t('文稿刚有更新，请刷新对比。', 'The document changed. Refresh the comparison.'));
    }
    comparison = result;
    left = result.base_version || '';
  }

  function fieldMenu() {
    return '<nav class="fxw-list" aria-label="'+t('字段列表', 'Fields')+'">'+fields.map((field, index) => {
      const state = entries()[field.key]?.status || 'pending';
      return '<button type="button" class="fxw-field" data-index="'+index+'"'+(field.key === key ? ' aria-current="true"' : '')+
        '><span>'+escape(field.label || field.key)+'</span><small class="fxw-tag" data-state="'+escape(state)+'">'+fieldStatus(state)+'</small></button>';
    }).join('')+'</nav>';
  }

  function entryInput(field, readonly) {
    if (isRepeatField(field)) return renderRepeatField(field, input, readonly, {t, escape, button});
    const attr = ' id="fxw-value" maxlength="'+Number(field.max_length || 4000)+'"'+(readonly ? ' readonly' : '');
    if (field.kind === 'paragraph') return '<textarea'+attr+' rows="8">'+escape(input)+'</textarea>';
    const extra = field.kind === 'date' ? ' placeholder="YYYY-MM-DD"' :
      field.kind === 'amount' ? ' inputmode="decimal" placeholder="0.00"' : '';
    return '<input'+attr+extra+' value="'+escape(input)+'">';
  }

  function newHelper() {
    return {sourceIds: (project.source_selection || []).slice(0, 12), knowledgeIds: [], instruction: ''};
  }

  function readHelper(form) {
    const data = new FormData(form);
    helper.sourceIds = data.getAll('source');
    helper.instruction = data.get('instruction') || '';
  }

  function evidencePicker() {
    if (!helper) return '';
    if (helper.preview) {
      const preview = helper.preview;
      const content = preview.payload || {};
      const outgoing = Object.values(content.fields || {});
      const passages = outgoing.map(field =>
        '<details class="fxw-outgoing-field"'+(outgoing.length === 1 ? ' open' : '')+'><summary>'+
        escape(field.label)+'</summary>'+
        (field.instructions ? '<p>'+escape(field.instructions)+'</p>' : '')+
        (field.references || []).map(ref => '<div class="fxw-outgoing-source"><strong>'+
          escape([ref.ref, ref.name].filter(Boolean).join(' · '))+'</strong><p>'+escape(ref.excerpt)+'</p></div>').join('')+
        '</details>'
      ).join('');
      const auto = helper.previewBody.auto === true;
      const skipped = preview.skipped?.length || 0;
      return '<section class="fxw-assist"><h3 class="fxw-preview-title" tabindex="-1">'+t('发送前预览', 'Review before sending')+'</h3>'+
        '<p>'+t('以下内容将发送到已配置的模型接口。', 'These details will be sent to the configured model endpoint.')+'</p>'+
        '<code class="fxw-destination">'+escape(preview.endpoint)+'</code>'+
        (preview.model ? '<p class="fxw-model-name">'+escape(preview.model)+'</p>' : '')+
        (content.project ? '<p><strong>'+escape(content.project.title)+'</strong></p>'+
          (content.project.description ? '<p>'+escape(content.project.description)+'</p>' : '') : '')+
        (content.instruction ? '<p>'+escape(content.instruction)+'</p>' : '')+
        (auto ? '<p>'+t('AI 将从下列资料中选取依据，尝试填写 '+outgoing.length+' 个字段。',
          'AI will choose evidence from the sources below and attempt to fill '+outgoing.length+' field(s).')+'</p>' : '')+
        (skipped ? '<p>'+t('还有 '+skipped+' 个字段目前没有可用资料，将留空。',
          skipped+' field(s) without evidence will stay blank.')+'</p>' : '')+passages+
        '<details><summary>'+t('查看完整请求内容', 'See the full request content')+'</summary><pre class="fxw-payload">'+
        escape(JSON.stringify(content, null, 2))+'</pre></details><div class="fxw-actions">'+
        button('preview-back', helper.previewOnly ? t('取消', 'Cancel') : t('返回修改', 'Go back'))+
        button('send-model', auto ? t('确认并填写', 'Confirm and fill') : t('确认发送', 'Confirm and send'), 'send', true)+'</div></section>';
    }
    const sources = project.sources || [];
    const automatic = canAutofill(current());
    const knowledgeCount = helper.knowledgeIds.length;
    const limitedScope = Array.isArray(project.source_selection) && project.source_selection.length > 12;
    return '<form class="fxw-assist" id="fxw-assist"><h3>'+t('为此字段查找资料', 'Find evidence for this field')+'</h3>'+
      '<fieldset><legend>'+t('本次可用的知识库范围', 'Knowledge scope for this request')+'</legend><div class="fxw-knowledge">'+
      button('choose-knowledge', t('选择知识库资料', 'Choose knowledge sources'), 'files')+
      (knowledgeCount ? '<small>'+t('已选 '+knowledgeCount+' 项', knowledgeCount+' selected')+'</small>'+
        button('clear-knowledge', t('清空', 'Clear')) : '')+'</div>'+
      (knowledgeCount ? '<p>'+t('知识库资料仅可交给本机模型。','Knowledge sources can only be used with a local model.')+'</p>' : '')+'</fieldset>'+
      (sources.length ? '<fieldset><legend>'+t('本次可用的项目资料', 'Project sources allowed for this request')+'</legend>'+
        '<div class="fxw-choices">'+sources.map(source =>
          '<label><input type="checkbox" name="source" value="'+escape(source.id)+'"'+
          (helper.sourceIds.includes(source.id) ? ' checked' : '')+'><span>'+escape(source.ref ? source.ref+' · ' : '')+
          escape(source.name)+'</span></label>').join('')+'</div></fieldset>' :
        '<p>'+t('项目还没有资料。', 'This project has no sources yet.')+'</p>'+
        (onSources ? button('sources', t('去导入资料', 'Import sources'), 'upload') : ''))+
      (limitedScope ? '<p>'+t('字段建议每次最多用 12 份项目资料，已预选范围中的前 12 份，可调整。','Field suggestions use up to 12 project sources at a time. The first 12 in scope are selected and can be changed.')+'</p>' : '')+
      '<p>'+(automatic ? t('手动生成建议使用本次勾选的资料。自动填写会在项目的资料范围内自行选材。',
        'Suggestions use the checked sources. Autofill chooses from the project’s source scope.') :
        t('当前模型会根据本次选中的资料提出建议。发送前可预览内容。','The selected model uses the sources chosen for this request. Review the payload before sending.'))+'</p>'+
      '<div data-fxw-model-hint'+(selectedModel() ? ' hidden' : '')+'><p>'+
      t('请先添加或选择一个模型。','Add or select a model first.')+'</p>'+
      (onModelSettings ? button('model-settings',t('模型设置','Model settings'),'settings') : '')+'</div>'+
      '<div class="fxw-model-instruction"><label for="fxw-instruction">'+
      t('告诉模型怎么写（可选）','Instructions for the model (optional)')+'</label>'+
      '<textarea id="fxw-instruction" name="instruction" rows="3" maxlength="2000">'+escape(helper.instruction)+'</textarea></div>'+
      '<div class="fxw-actions">'+button('cancel-helper', t('取消', 'Cancel'))+
      '<button class="btn'+(automatic ? '' : ' primary')+'" type="submit">'+t('生成建议', 'Generate suggestion')+'</button>'+
      (automatic ? button('autofill-one', t('AI 选资料并填写', 'Choose sources and fill with AI'), 'chip', true) : '')+
      '</div></form>';
  }

  function editor() {
    const field = selected();
    if (!field) return '<p class="fxw-empty">'+t('此模板没有字段。', 'This template has no fields.')+'</p>';
    const state = current();
    const locked = state.status === 'confirmed';
    const canEdit = editable() && !locked;
    return '<div class="fxw-work">'+fieldMenu()+'<section class="fxw-detail">'+
      '<h3 class="fxw-field-title" tabindex="-1">'+escape(field.label || field.key)+'</h3>'+
      '<p class="fxw-policy">'+escape(kindLabel(field.kind))+' · '+(field.required ? t('必填', 'Required') : t('选填', 'Optional'))+'</p>'+
      (field.description ? '<p class="fxw-description">'+escape(field.description)+'</p>' : '')+
      (isRepeatField(field) ? '' : '<label class="fxw-value-label" for="fxw-value">'+t('填写内容', 'Field value')+'</label>')+entryInput(field, !canEdit)+
      proof(state.source, project.sources)+
      (editable() ? '<div class="fxw-actions">'+(locked ?
        button('unlock', t('重新编辑', 'Edit again'), 'pen') :
        (!helper && canAutofill(state) ? button('autofill-one', t('AI 自动填', 'Fill with AI'), 'chip') : '')+
        button('assist', t('从资料建议', 'Suggest from sources'), 'search', false, Boolean(helper))+
        button('save', t('保存待核', 'Save for review'), '', false, !dirty())+
        button('confirm', t('确认字段', 'Confirm field'), 'check', true, field.required && !input.trim()))+'</div>' : '')+
      evidencePicker()+'</section></div>';
  }

  function versionLabel(version) {
    const number = versions().findIndex(item => item.id === version.id) + 1;
    return 'V'+number+' · '+(version.label || t('文稿版本', 'Document version'));
  }

  function versionMenu(versionsList, selectedId, side) {
    const label = side === 'left' ? t('往期对照版本', 'Earlier baseline') : t('第二个版本', 'Second version');
    const options = versionsList.map(version => '<option value="'+escape(version.id)+'"'+
      (version.id === selectedId ? ' selected' : '')+'>'+escape(versionLabel(version))+'</option>');
    return '<label>'+label+'<select data-side="'+side+'">'+options.join('')+'</select></label>';
  }

  function historicalParts() {
    const before = versions().find(version => version.id === left)?.word_fields || {};
    const after = versions().find(version => version.id === right)?.word_fields || {};
    return fields.flatMap(field => {
      const from = before[field.key] || blank;
      const to = after[field.key] || blank;
      if (from.value === to.value && from.status === to.status &&
          JSON.stringify(from.source) === JSON.stringify(to.source)) return [];
      return [{id: field.key, label: field.label || field.key, before: from.value, after: to.value,
        before_status: from.status, after_status: to.status, before_source: from.source, after_source: to.source}];
    });
  }

  function versionField(title, content, status, source, side) {
    return '<div class="fxw-review-value" data-review-side="'+side+'"><h4>'+title+'</h4>'+
      '<p class="fxw-review-text">'+(content || '<em>'+t('空白', 'Empty')+'</em>')+'</p>'+
      '<small class="fxw-review-status">'+t('核对状态', 'Verification')+' · '+fieldStatus(status)+'</small>'+
      proof(source, project.sources)+'</div>';
  }

  function reviewPart(part, isCurrent) {
    const textChanged = part.before !== part.after;
    const sourceChanged = JSON.stringify(part.before_source ?? null) !== JSON.stringify(part.after_source ?? null);
    const statusChanged = part.before_status !== part.after_status;
    const change = part.change || (!part.before ? 'added' : !part.after ? 'removed' : 'modified');
    const textBadge = ({added: t('新增内容', 'Added text'), removed: t('删除内容', 'Removed text'),
      modified: t('修改内容', 'Edited text')})[change];
    const badges = [textChanged && textBadge, sourceChanged && t('依据变化', 'Evidence changed'),
      statusChanged && t('核对状态变化', 'Verification changed')].filter(Boolean);
    const field = fields.find(item => item.key === part.id);
    const {beforeHtml, afterHtml} = highlightReviewText(repeatReviewText(field, part.before), repeatReviewText(field, part.after));
    const actions = editable() && isCurrent ? '<div class="fxw-actions">'+
      button('edit-part', t('核对此字段', 'Review this field'), 'pen', false, false, part.id)+
      (part.can_apply ? button('apply-part', t('用旧版替换此字段', 'Use earlier field'), 'branch', false, false, part.id) : '')+
      '</div>' : '';
    return '<article class="fxw-review-part"><header><h3>'+escape(part.label)+'</h3><div class="fxw-change-badges">'+
      badges.map(label => '<span>'+label+'</span>').join('')+'</div></header><div class="fxw-changes">'+
      versionField(t('往期字段', 'Earlier field'), beforeHtml, part.before_status, part.before_source, 'before')+
      versionField(isCurrent ? t('当前字段', 'Current field') : t('对比字段', 'Compared field'),
        afterHtml, part.after_status, part.after_source, 'after')+'</div>'+actions+'</article>';
  }

  function history() {
    const list = [...versions()].reverse();
    if (list.length <= 1) return '<p class="fxw-empty">'+
      t('有两个版本后，就能在此核对变化。', 'Changes will appear here once there are two versions.')+'</p>';
    const isCurrent = right === head();
    const reviewed = list.find(version => version.id === right) || list[0];
    const baselines = list.filter(version => version.id !== right);
    const changes = isCurrent ? comparison?.parts : historicalParts();
    const restored = fields.find(field => field.key === restoredField);
    const count = changes?.length || 0;
    const summary = count ? t('有 '+count+' 个字段发生变化', count+' changed '+(count === 1 ? 'field' : 'fields')) :
      t('这两个版本的字段没有变化。', 'There are no field changes between these versions.');
    return '<section class="fxw-history"><div class="fxw-version-choices">'+
      versionMenu(baselines, left, 'left')+'<div class="fxw-current-version"><span>'+
      (isCurrent ? t('正在审核', 'Under review') : t('查看历史版本', 'Historical version'))+'</span><strong>'+
      escape(versionLabel(reviewed))+'</strong></div></div>'+
      '<details class="fxw-version-tools"'+(versionTools ? ' open' : '')+'><summary>'+
      t('更多版本操作', 'More version actions')+'</summary><div class="fxw-version-choices">'+
      versionMenu(list, right, 'right')+(editable() && !isCurrent ? '<div class="fxw-actions">'+
      button('restore', t('恢复整个历史版本', 'Restore entire version'), 'branch')+'</div>' : '')+'</div></details>'+
      (restored ? '<div class="fxw-restored"><span>'+escape(t('「'+restored.label+'」已换成旧版内容，等待核对。',
        'Earlier content was restored to “'+restored.label+'” for verification.'))+'</span>'+
        button('edit-part', t('前往核对', 'Review now'), 'check', false, false, restored.key)+'</div>' : '')+
      (changes ? '<p class="fxw-review-summary">'+summary+'</p>'+changes.map(part => reviewPart(part, isCurrent)).join('') :
        '<p class="fxw-empty">'+(busy ? t('正在对比版本…', 'Comparing versions…') :
        button('reload-review', t('刷新对比', 'Refresh comparison'), 'refresh'))+'</p>')+
      '</section>';
  }

  function readyToApprove() {
    return fields.length > 0 && fields.every(field => {
      const item = entries()[field.key] || blank;
      return item.status === 'confirmed' || (!field.required && !item.value.trim());
    });
  }

  function outputFormats() {
    return approved() ? [...previewFormats, ...extraFormats, ...(allowTex ? [['tex', 'LaTeX (.tex)']] : [])] : previewFormats;
  }

  function currentFormat() {
    return outputFormats().some(([format]) => format === outputFormat) ? outputFormat : 'docx';
  }

  function outputControls() {
    const format = currentFormat();
    const label = approved() ? t('导出格式', 'Export format') : t('预览格式', 'Preview format');
    const options = outputFormats().map(([id, title]) =>
      '<option value="'+id+'"'+(id === format ? ' selected' : '')+'>'+title+'</option>').join('');
    const formatSelector = '<label class="fxw-output-format"><span>'+label+'</span><select data-fxw-format'+
      (format === 'pdf' ? ' aria-describedby="fxw-pdf-note"' : '')+'>'+options+'</select></label>';
    const preview = previewFormats.some(([id]) => id === format) ?
      button('preview', t('下载预览', 'Download preview'), 'download', false, dirty()) : '';
    const action = approved() ? button('export', t('导出终稿', 'Export final'), 'download', true, dirty()) :
      editable() ? button('approve', t('审核通过', 'Approve'), 'check', true, dirty() || !readyToApprove()) : '';
    return '<div class="fxw-actions fxw-output-actions">'+formatSelector+preview+action+'</div>';
  }

  function render() {
    const lastMain = dialog.querySelector('.fxw-main');
    const lastList = dialog.querySelector('.fxw-list');
    const top = lastMain?.scrollTop || 0;
    const listLeft = lastList?.scrollLeft || 0;
    const confirmed = fields.filter(field => entries()[field.key]?.status === 'confirmed').length;
    dialog.innerHTML = '<header class="fxw-header"><div><h2>'+escape(project.title)+'</h2><p>'+
      t('Word 模板', 'Word template')+' · '+escape(project.word_template.name)+'</p></div>'+
      '<button type="button" class="iconbtn" aria-label="'+t('关闭','Close')+'" data-fxw="close">'+icon('x',19)+'</button></header>'+
      '<nav class="fxw-tabs" aria-label="'+t('Word 工作区', 'Word workspace')+'"><button type="button" data-fxw="show-edit"'+
      (view === 'edit' ? ' aria-current="page"' : '')+'>'+t('填写字段', 'Fill fields')+'</button>'+
      '<button type="button" data-fxw="show-history"'+(view === 'history' ? ' aria-current="page"' : '')+'>'+t('版本审阅', 'Review changes')+
      '</button>'+(view === 'edit' && editable() && blankFields().length ?
        button('autofill-all', t('AI 填写空字段', 'Fill blanks with AI'), 'chip', false, Boolean(helper?.preview)) : '')+
      '</nav><div class="fxw-main">'+(view === 'history' ? history() : editor())+'</div>'+
      '<footer class="fxw-footer"><div><output class="fxw-feedback" role="status" aria-live="polite"'+(error ? ' data-error' : '')+'>'+
      escape(error || notice || (approved() ? t('已定稿', 'Approved') :
        t('已确认 '+confirmed+' / '+fields.length+' 个字段', confirmed+' / '+fields.length+' fields confirmed')))+'</output>'+
      (currentFormat() === 'pdf' ? '<p class="fxw-output-note" id="fxw-pdf-note">'+
        t('缺少本机排版工具时，PDF 会使用通用阅读版式，分页可能变化。', 'Without a local layout engine, PDF uses a reading layout and page breaks may change.')+
        '</p>' : '')+'</div>'+outputControls()+'</footer>';
    dialog.setAttribute('aria-busy', busy ? 'true' : 'false');
    if (busy) dialog.querySelectorAll('button, input, select, textarea').forEach(el => { el.disabled = true; });
    const main = dialog.querySelector('.fxw-main');
    const list = dialog.querySelector('.fxw-list');
    if (main) main.scrollTop = top;
    if (list) list.scrollLeft = listLeft;
  }

  function mayLeave() {
    return !dirty() || window.confirm(t('放弃当前字段未保存的修改？', 'Discard unsaved changes to this field?'));
  }

  function close(force = false) {
    if (!force && (busy || !mayLeave())) return false;
    dialog.close();
    dialog.remove();
    unsavedWord = () => false;
    window.removeEventListener('beforeunload', unload);
    window.removeEventListener('formalex-settings', onSettings);
    if (previousFocus?.isConnected) previousFocus.focus();
    return true;
  }

  function unload(event) {
    if (!dirty()) return;
    event.preventDefault();
    event.returnValue = '';
  }

  function onSettings(event) {
    if (Object.hasOwn(event.detail || {}, 'account') && event.detail.account?.id !== accountId) close(true);
  }

  async function perform(callback, message = '', confirmation = '') {
    if (busy) return;
    const active = document.activeElement;
    const side = active?.dataset.side;
    const applied = active?.dataset.fxw === 'apply-part';
    const action = active?.dataset.fxw;
    const downloadAction = ['preview', 'export'].includes(action) ? action : '';
    error = '';
    notice = message;
    busy = true;
    render();
    try {
      const result = await callback();
      notice = typeof confirmation === 'function' ? confirmation(result) : confirmation;
    } catch (failure) {
      error = failure.message;
    } finally {
      busy = false;
      if (dialog.isConnected) {
        render();
        if (downloadAction) {
          dialog.querySelector('[data-fxw="'+downloadAction+'"]')?.focus({preventScroll: true});
        } else if (view === 'history') {
          const successor = (side && dialog.querySelector('select[data-side="'+side+'"]')) ||
            (applied && dialog.querySelector('.fxw-restored button')) || dialog.querySelector('[aria-current="page"]');
          successor?.focus({preventScroll: true});
        } else if (helper?.preview) {
          dialog.querySelector('.fxw-preview-title')?.focus();
        } else if (action === 'send-model' && !error) {
          dialog.querySelector('.fxw-field-title')?.focus();
        } else if (action === 'autofill-one' || action === 'autofill-all') {
          dialog.querySelector('[data-fxw="'+action+'"]')?.focus({preventScroll:true});
        }
      }
    }
  }

  async function download(final) {
    const format = currentFormat();
    const query = new URLSearchParams({format});
    if (final) query.set('version', project.approved_version);
    const response = await request((final ? '/export?' : '/word-preview?')+query);
    const blob = await response.blob();
    if (!dialog.isConnected) return;
    const data = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = data;
    let name = (project.title || 'FormaLex')+(final ? '' : t('-预览', '-preview'))+'.'+format;
    const encoded = response.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''([^;]+)/i);
    if (encoded) {
      try { name = decodeURIComponent(encoded[1]); } catch {}
    }
    anchor.download = name.replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_');
    dialog.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(data), 60000);
  }

  function editStatus(status) {
    const field = selected();
    const changes = {[field.key]: {value: input, status}};
    return perform(async () => {
      await update('/word-fields', {changes, expected_version: head()});
      if (status === 'confirmed' && restoredField === field.key) restoredField = '';
    }, t('正在保存…', 'Saving…'),
      status === 'confirmed' ? t('字段已确认。', 'Field confirmed.') : t('字段已保存。', 'Field saved.'));
  }

  function suggestNotice(changed) {
    return changed ? t('请核对填写内容和资料依据。', 'Review the field and its evidence.') :
      t('没有找到可直接使用的内容，请检查资料或手动填写。', 'No usable value was found. Check the sources or fill the field yourself.');
  }

  function autofillNotice(result) {
    if (!result) return '';
    const filled = result.filled.length;
    const remaining = result.skipped.length;
    if (!filled) return t('没有资料能支持本次填写。可补充资料或手动填写。',
      'No usable evidence was found. Add more sources or fill the fields yourself.');
    return t(
      'AI 已填写 '+filled+' 个字段，待核对。'+(remaining ? '还有 '+remaining+' 个字段待填写。' : ''),
      'AI filled '+filled+' field(s) for review.'+(remaining ? ' '+remaining+' field(s) are still blank.' : '')
    );
  }

  async function prepareSuggestion(body) {
    const chosen = selectedModel();
    if (!chosen) {
      helper ||= newHelper();
      throw new Error(t('请先添加或选择一个模型。','Add or select a model first.'));
    }
    const payload = {...body,use_model:true,expected_version:head(),...chosen};
    const result = await (await request('/word-suggest', {...payload,preview:true})).json();
    if (!result.preview?.token) {
      if (body.auto && result.autofill) return result.autofill;
      throw new Error(t('未能取得发送预览。','Could not load the outgoing preview.'));
    }
    helper ||= {previewOnly:true};
    helper.preview = result.preview;
    helper.previewBody = payload;
    return null;
  }

  function autofill(all) {
    if (!mayLeave()) return;
    input = current().value;
    const form = dialog.querySelector('#fxw-assist');
    if (form && helper) readHelper(form);
    const body = {auto:true,instruction:helper?.instruction || '',knowledge_ids:helper?.knowledgeIds || []};
    if (!all) body.keys = [key];
    return perform(() => prepareSuggestion(body),
      t('正在为字段查找资料…','Finding evidence for the fields…'), autofillNotice);
  }

  function sendSuggestion() {
    const {previewBody, preview} = helper;
    const body = {...previewBody, confirmed:true, preview_token:preview.token};
    if (!body.auto) {
      return perform(() => update('/word-suggest', body),
        t('正在生成字段建议…', 'Generating field suggestion…'), suggestNotice);
    }
    return perform(async () => {
      const {autofill:fill, ...updated} = await (await request('/word-suggest', body)).json();
      if (!fill || !Array.isArray(fill.filled) || !Array.isArray(fill.skipped)) {
        throw new Error(t('未能读取自动填写结果。','Could not read the autofill results.'));
      }
      if (fill.filled.length && !fill.filled.includes(key)) key = fill.filled[0];
      setProject(updated);
      return fill;
    }, t('AI 正在选资料并填写…','AI is choosing evidence and filling fields…'), autofillNotice);
  }

  function selectField(fieldKey) {
    if (!mayLeave()) return;
    key = fieldKey;
    input = current().value;
    helper = null;
    error = notice = '';
    view = 'edit';
    render();
  }

  function refreshEditingActions() {
    const save = dialog.querySelector('[data-fxw="save"]');
    const confirm = dialog.querySelector('[data-fxw="confirm"]');
    if (save) save.disabled = !dirty();
    if (confirm) confirm.disabled = selected().required && !input.trim();
    for (const action of ['preview', 'export', 'approve']) {
      const control = dialog.querySelector('[data-fxw="'+action+'"]');
      if (control) control.disabled = dirty() || (action === 'approve' && !readyToApprove());
    }
  }

  async function showKnowledgeEvidence(details) {
    const contents = details.querySelector('div');
    if (!details.open) {
      evidenceLoads.delete(details);
      contents.replaceChildren();
      return;
    }
    const requestId = Symbol();
    evidenceLoads.set(details, requestId);
    const valid = () => details.isConnected && details.open && evidenceLoads.get(details) === requestId;
    contents.textContent = t('正在读取…','Reading…');
    try {
      const headers = accountId ? {'X-FormaLex-Account': accountId} : {};
      const response = await fetch('/api/knowledge/item?id='+encodeURIComponent(details.dataset.knowledge),
        {headers, cache:'no-store'});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || t('无法读取加密资料。','Could not read encrypted evidence.'));
      if (!valid()) return;
      const title = document.createElement('strong');
      title.textContent = data.node.title;
      const value = document.createElement('pre');
      value.textContent = typeof data.node.content === 'string' ? data.node.content : JSON.stringify(data.node.content, null, 2);
      contents.replaceChildren(title, value);
    } catch (failure) {
      if (valid()) contents.textContent = failure.message;
    }
  }

  async function applyPart(fieldKey) {
    if (!comparison?.parts.some(part => part.id === fieldKey && part.can_apply)) return;
    try {
      await update('/review/apply', {version_id: comparison.base_version, part_id: fieldKey,
        expected_version: comparison.current_version}, true);
    } catch (failure) {
      if (failure.status === 409) await loadReview();
      throw failure;
    }
    manualBase = true;
    restoredField = fieldKey;
    await loadReview();
  }

  dialog.addEventListener('click', event => {
    const clicked = event.target.closest('button');
    if (!clicked || clicked.disabled || busy) return;
    if (Object.hasOwn(clicked.dataset, 'index')) {
      selectField(fields[Number(clicked.dataset.index)].key);
      dialog.querySelector('.fxw-field[aria-current]')?.focus();
      return;
    }
    const action = clicked.dataset.fxw;
    switch (action) {
      case 'close': close(); break;
      case 'show-edit': view = 'edit'; render(); break;
      case 'show-history':
        if (mayLeave()) {
          input = current().value;
          helper = null;
          view = 'history';
          void perform(loadReview);
        }
        break;
      case 'reload-review': void perform(loadReview); break;
      case 'edit-part': {
        selectField(clicked.dataset.fieldKey);
        const target = current().status === 'confirmed' ? '[data-fxw="unlock"]' :
          '#fxw-value:not([readonly]), #fxw-repeat [data-repeat-path], [data-fxw="repeat-add"]';
        dialog.querySelector(target)?.focus();
        break;
      }
      case 'repeat-add':
      case 'repeat-remove':
      case 'repeat-child': {
        const mutation = mutateRepeatField(selected(), input, action, clicked.dataset.fieldKey);
        input = mutation.value;
        render();
        const nextFocus = mutation.focus && dialog.querySelector('[data-repeat-path="'+mutation.focus+'"]');
        (nextFocus || dialog.querySelector('[data-fxw="repeat-add"]'))?.focus({preventScroll: !nextFocus});
        break;
      }
      case 'apply-part':
        void perform(() => applyPart(clicked.dataset.fieldKey), t('正在替换字段…', 'Restoring field…'));
        break;
      case 'save': void editStatus(input.trim() ? 'review' : 'pending'); break;
      case 'confirm': void editStatus('confirmed'); break;
      case 'unlock': void editStatus(input.trim() ? 'review' : 'pending'); break;
      case 'preview':
        void perform(() => download(false), t('正在生成预览…', 'Rendering preview…'), t('预览文件已生成。', 'Preview file ready.'));
        break;
      case 'export':
        void perform(() => download(true), t('正在导出…', 'Exporting…'), t('终稿文件已生成。', 'Final file ready.'));
        break;
      case 'approve':
        void perform(async () => {
          await update('/approve', {expected_version: head()}, true);
          restoredField = '';
          if (view === 'history') await loadReview();
        }, t('正在审核…', 'Approving…'), t('已定稿，可以导出。', 'Approved and ready to export.'));
        break;
      case 'restore':
        if (window.confirm(t('从所选版本创建一份新的待审核文稿？', 'Create a new version from this revision for review?'))) {
          void perform(async () => {
            await update('/restore', {version_id: right});
            restoredField = '';
            await loadReview();
          }, t('正在恢复…', 'Restoring…'), t('已恢复为新版本。', 'Restored as a new version.'));
        }
        break;
      case 'autofill-one': void autofill(false); break;
      case 'autofill-all': void autofill(true); break;
      case 'assist':
        if (!mayLeave()) return;
        input = current().value;
        helper = newHelper();
        error = notice = '';
        render();
        dialog.querySelector('#fxw-assist')?.scrollIntoView({block: 'nearest'});
        dialog.querySelector('#fxw-assist input, #fxw-instruction')?.focus();
        break;
      case 'choose-knowledge': {
        if (!helper) break;
        const selection = helper;
        openKnowledgePicker({accountId, selected: selection.knowledgeIds, onSelect: ids => {
          if (!dialog.isConnected || helper !== selection) return;
          helper.knowledgeIds = ids;
          render();
          dialog.querySelector('[data-fxw="choose-knowledge"]')?.focus();
        }});
        break;
      }
      case 'clear-knowledge': helper.knowledgeIds = []; render(); break;
      case 'model-settings': onModelSettings?.(); break;
      case 'cancel-helper': helper = null; render(); break;
      case 'preview-back':
        if (helper.previewOnly) helper = null;
        else helper.preview = null;
        render();
        break;
      case 'send-model': void sendSuggestion(); break;
      case 'sources': if (close()) onSources?.(); break;
    }
  });

  dialog.addEventListener('input', event => {
    if (event.target.id === 'fxw-value') input = event.target.value;
    else if (event.target.matches('#fxw-repeat input[data-repeat-path]')) {
      input = updateRepeatField(selected(), input, event.target.dataset.repeatPath,
        event.target.dataset.repeatColumn, event.target.value);
    } else return;
    refreshEditingActions();
  });
  dialog.addEventListener('focusin', () => {
    const hint = dialog.querySelector('[data-fxw-model-hint]');
    if (hint) hint.hidden = Boolean(selectedModel());
  });
  dialog.addEventListener('toggle', event => {
    const details = event.target;
    if (details.matches('.fxw-version-tools')) versionTools = details.open;
    if (details.matches('details[data-knowledge]')) {
      void showKnowledgeEvidence(details);
      return;
    }
    if (!details.open || !details.matches('details[data-source]') || details.querySelector('pre')) return;
    const source = project.sources?.find(source => source.id === details.dataset.source);
    if (!source?.text) return;
    const text = document.createElement('pre');
    text.textContent = source.text;
    details.append(text);
  }, true);
  dialog.addEventListener('change', event => {
    if (event.target.matches('[data-fxw-format]')) {
      outputFormat = event.target.value;
      render();
      dialog.querySelector('[data-fxw-format]')?.focus({preventScroll: true});
      return;
    }
    if (event.target.dataset.side === 'left') {
      left = event.target.value;
      manualBase = true;
      comparison = null;
      void perform(loadReview);
    }
    if (event.target.dataset.side === 'right') {
      right = event.target.value;
      if (left === right) left = versions().findLast(item => item.id !== right)?.id || '';
      comparison = null;
      void perform(loadReview);
    }
    if (!helper || !event.target.form?.matches('#fxw-assist')) return;
    readHelper(event.target.form);
  });
  dialog.addEventListener('submit', event => {
    if (event.target.id !== 'fxw-assist') return;
    event.preventDefault();
    if (busy || !helper) return;
    readHelper(event.target);
    const body = {keys:[key],instruction:helper.instruction,source_ids:helper.sourceIds,
      knowledge_ids:helper.knowledgeIds};
    void perform(() => prepareSuggestion(body), t('正在准备发送预览…','Preparing the outgoing preview…'));
  });
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
  window.addEventListener('beforeunload', unload);
  window.addEventListener('formalex-settings', onSettings);
  render();
  dialog.showModal();
  if (view === 'history' && versions().length > 1) void perform(loadReview);
  else dialog.querySelector('[aria-current="page"]')?.focus();
}
