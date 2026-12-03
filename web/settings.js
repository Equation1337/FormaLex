import {openKnowledge} from './knowledge.js';

const paths = {
  settings: '<path d="M3 7h7m6 0h5M3 17h3m6 0h9"/><rect x="10" y="4.5" width="6" height="5" rx="1.4"/><rect x="6" y="14.5" width="6" height="5" rx="1.4"/>',
  download: '<path d="M12 3v11m-4-4 4 4 4-4M4 16v4h16v-4"/>',
  upload: '<path d="M12 16V5m-4 4 4-4 4 4M4 16v4h16v-4"/>',
  account: '<circle cx="12" cy="8" r="3.5"/><path d="M5 20v-1a7 7 0 0 1 14 0v1"/>',
  data: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v7c0 4 16 4 16 0V5M4 12v7c0 4 16 4 16 0v-7"/>',
  model: '<rect x="5" y="5" width="14" height="14" rx="3"/><path d="M9 2v3m6-3v3m4 4h3m-3 6h3M9 19v3m6-3v3M2 9h3m-3 6h3"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
  appearance: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
  language: '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
  voice: '<path d="M3 9h4l5-4v14l-5-4H3zM16 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/>',
  about: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v.1"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 4.1 2c-1.2 1-1.6 1.5-1.6 3m0 3v.1"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
};
const names = {
  account: ['账号管理', 'Accounts'], data: ['数据管理', 'Data'],
  model: ['模型设置', 'Models'], appearance: ['外观与个性化', 'Appearance'],
  language: ['语言', 'Language'], voice: ['朗读音色', 'Reading voice'],
  about: ['版本与服务协议', 'Version & terms'], help: ['帮助与反馈', 'Help & feedback'],
};
const sections = [
  [['工作区', 'Workspace'], ['account', 'data', 'model']],
  [['偏好设置', 'Preferences'], ['appearance', 'language', 'voice']],
  [['关于', 'About'], ['about', 'help']],
];
const aliases = { accounts: 'account', backup: 'data', models: 'model', quota: 'model', theme: 'appearance', personalization: 'appearance', font: 'appearance', update: 'about', terms: 'about', feedback: 'help' };
let view;

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
}
function icon(name) { return '<svg class="fls-icon" viewBox="0 0 24 24" aria-hidden="true">' + paths[name] + '</svg>'; }
function tr(zh, en) { return view?.settings?.prefs?.language === 'en' || view?.settings?.prefs?.language === 'en-US' ? en : zh; }
function button(action, label, options = {}) {
  return '<button type="button" class="fls-btn' + (options.primary ? ' fls-primary' : '') + '" data-action="' + action + '"' +
    (options.value != null ? ' data-value="' + escapeHtml(options.value) + '"' : '') + (options.disabled ? ' disabled' : '') + '>' + escapeHtml(label) + '</button>';
}
function field(label, control) { return '<label class="fls-field"><span>' + label + '</span>' + control + '</label>'; }
function form(action, fields, label) { return '<form autocomplete="off" data-form="' + action + '">' + fields + '<button class="fls-btn fls-primary" type="submit">' + label + '</button></form>'; }
function row(title, description, control = '', symbol = '') {
  const emblem = symbol && paths[symbol] ? '<span aria-hidden="true" class="fls-row-icon">' + icon(symbol) + '</span>' : '';
  return '<div class="fls-row">' + emblem + '<div class="fls-row-text"><span class="fls-row-title">' + escapeHtml(title) + '</span>' +
    (description ? '<p class="fls-note">' + escapeHtml(description) + '</p>' : '') + '</div>' + control + '</div>';
}
function list(items) { return '<div class="fls-list">' + items + '</div>'; }
function note(content) { return '<p class="fls-lead">' + escapeHtml(content) + '</p>'; }
function heading(content) { return '<h3>' + content + '</h3>'; }
function option(value, label, active) {
  return '<option value="' + escapeHtml(value) + '"' + (value === active ? ' selected' : '') + '>' + escapeHtml(label) + '</option>';
}
function choices(fieldName, selected, items) {
  return '<div class="fls-choices fls-choices-' + fieldName + '">' + items.map(([value, label, color]) =>
    '<button class="fls-btn fls-choice" type="button" data-action="preference" data-field="' + fieldName + '" data-value="' + value + '" aria-pressed="' +
    (String(selected) === value) + '">' +
    (fieldName === 'theme' ? '<span class="fls-theme-thumb" aria-hidden="true"><i></i><b></b></span>' : '') +
    (color ? '<span class="fls-dot" aria-hidden="true" style="--fs-preview:' + color + '"></span>' : '') +
    '<span>' + escapeHtml(label) + '</span></button>').join('') + '</div>';
}
async function api(path, body) {
  const options = {method: body === undefined ? 'GET' : 'POST', cache: 'no-store', credentials: 'same-origin', headers:{}};
  if (view?.settings && (body !== undefined || path === 'backup' || path.startsWith('quota'))) {
    options.headers['X-FormaLex-Account'] = view.settings.account?.id || '';
  }
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch('/api/' + path, options);
  const result = await response.json().catch(() => null);
  if (!response.ok) throw new Error(String(result?.error || result?.message || ('HTTP ' + response.status)));
  if (result === null) throw new Error(tr('服务返回了无法读取的响应。', 'The service returned an unreadable response.'));
  return result;
}
function announce(reason, extra) {
  window.dispatchEvent(new CustomEvent('formalex-settings', {detail: {...view.settings, ...extra, reason}}));
}
function status(message, isError = false) {
  if (!view) return;
  const node = view.dialog.querySelector('.fls-status');
  node.textContent = message || '';
  node.dataset.error = String(isError);
}
function applyTheme() {
  const p = view.settings?.prefs || {};
  const d = view.dialog;
  d.dataset.dark = String(p.theme === 'dark' || (p.theme === 'system' && view.media.matches));
  d.dataset.accent = p.accent || 'teal';
  d.style.setProperty('--fs-size', Math.min(24, Math.max(12, Number(p.fontSize || 16) - 1)) + 'px');
  d.lang = p.language || 'zh-CN';
}
function buildNav() {
  const dialog = view.dialog;
  const label = tr('设置', 'Settings');
  dialog.querySelector('.fls-sidebar h2').textContent = label;
  dialog.setAttribute('aria-label', label);
  const nav = dialog.querySelector('nav');
  nav.setAttribute('aria-label', label);
  const groups = view.settings && !view.settings.account ? [[sections[0][0], ['account']]] : sections;
  nav.innerHTML = groups.map(([group, ids]) =>
    '<div class="fls-nav-group">' + tr(...group) + '</div>' + ids.map(id =>
      '<button type="button" data-section="' + id + '" class="fls-nav-btn"' + (view.section === id ? ' aria-current="page"' : '') + '>' +
      icon(id) + tr(...names[id]) + '</button>').join('')).join('');
  dialog.querySelector('.fls-close').setAttribute('aria-label', tr('关闭设置', 'Close settings'));
  dialog.querySelector('.fls-topbar h2').textContent = tr(...names[view.section]);
  if (window.matchMedia('(max-width: 680px)').matches) {
    const active = nav.querySelector('[aria-current="page"]');
    if (active) {
      const itemBounds = active.getBoundingClientRect();
      const bounds = nav.getBoundingClientRect();
      if (itemBounds.left < bounds.left) nav.scrollLeft -= bounds.left - itemBounds.left;
      if (itemBounds.right > bounds.right) nav.scrollLeft += itemBounds.right - bounds.right;
    }
  }
}
function accountPanel(s) {
  const current = s.account;
  let content = current ? '<div class="fls-profile"><div class="fls-row"><div class="fls-identity"><span aria-hidden="true" class="fls-avatar">' +
    escapeHtml(Array.from(current.name || '?')[0]) + '</span><div><strong>' + escapeHtml(current.name) +
    '</strong><p class="fls-note">' + tr('当前本机账号', 'Current local profile') + '</p></div></div>' +
    button('logout', tr('退出登录', 'Sign out')) + '</div></div>' : note(tr('选择本机账号以进入对应的项目工作区。', 'Choose a local profile to open its projects.'));
  const others = (s.accounts || []).filter(a => a.id !== current?.id);
  if (current) content += '<details class="fls-detail"><summary>' + tr('修改当前账号名称','Rename this profile') + '</summary>' +
    form('rename-account', field(tr('显示名称','Display name'), '<input type="text" name="name" maxlength="60" value="' +
    escapeHtml(current.name) + '" required>'), tr('保存名称','Save name')) + '</details>';
  if (others.length) content += heading(tr('切换账号', 'Switch profile')) + list(others.map(a => row(a.name, '', button('switch-account', tr('进入', 'Open'), {value:a.id}))).join(''));
  return content + heading(tr('创建本机账号', 'Create local profile')) + note(tr('每个账号独立保存项目和模型设置。同一系统用户可切换这些账号。', 'Each profile keeps its own projects and model settings. Anyone using this system account can switch profiles.')) +
    form('create-account', field(tr('显示名称', 'Display name'), '<input type="text" name="name" maxlength="60" required autocomplete="off">'), tr('创建并进入', 'Create and open'));
}
function dataPanel() {
  return list(row(tr('本地加密知识库', 'Encrypted local library'), tr('整理可跨项目复用的文档、说明、数据和表格。', 'Organize documents, notes, data, and tables for use across projects.'), button('knowledge', tr('打开知识库', 'Open library')), 'data') +
    row(tr('导出项目备份', 'Back up projects'), tr('下载当前账号的项目数据。', 'Download project data for the current profile.'), button('backup', tr('下载备份', 'Download')), 'download') +
    row(tr('导入项目备份', 'Restore projects'), tr('导入的项目将另存为新项目，保留现有项目。', 'Imported projects are added as new projects. Existing projects are kept.'), button('pick-backup', tr('选择文件', 'Choose file')), 'upload')) +
    '<input type="file" accept=".json,application/json" name="backup-file" hidden>';
}
function modelDraft(s = view.settings) {
  if (!view.modelDraft) {
    const providers = (s.modelProviders || []).map(p => ({...p,models:p.models.map(m => ({...m}))}));
    const selection = s.modelSelection || {};
    view.modelDraft = {providers, selection:{...selection}, providerId:selection.providerId || providers[0]?.id};
  }
  return view.modelDraft;
}
function currentProvider(draft = modelDraft()) {
  return draft.providers.find(p => p.id === draft.providerId);
}
function isDefault(draft, provider, modelId) {
  return draft.selection?.providerId === provider.id && draft.selection.modelId === modelId;
}
function normalizeDefault(draft) {
  const selected = draft.providers.find(p => p.id === draft.selection?.providerId);
  if (selected?.baseUrl && selected.models.some(m => m.id === draft.selection.modelId)) return;
  const first = draft.providers.find(p => p.baseUrl && p.models.length);
  draft.selection = first ? {providerId:first.id,modelId:first.models[0].id} : {providerId:'',modelId:''};
}
function readActiveProvider() {
  const draft = modelDraft();
  const provider = currentProvider(draft);
  const formNode = view.dialog.querySelector('[data-form="model"]');
  if (!provider || !formNode) return draft;
  const data = new FormData(formNode);
  for (const name of ['name','baseUrl','balanceUrl','apiKey']) provider[name] = String(data.get(name) || '').trim();
  provider.removeKey = data.has('removeKey');
  for (const [index, node] of [...formNode.querySelectorAll('[data-model-row]')].entries()) {
    const model = provider.models[index];
    model.name = node.querySelector('[name="modelName"]').value.trim();
    model.label = node.querySelector('[name="modelLabel"]').value.trim();
    model.reasoning = node.querySelector('[name="modelReasoning"]').checked;
  }
  return draft;
}
function savedQuotaSelection() {
  const id = view.modelDraft?.providerId;
  const provider = (view.settings?.modelProviders || []).find(p => p.id === id);
  if (!provider?.models.length) return null;
  const selection = view.settings.modelSelection;
  const model = (selection?.providerId === id && provider.models.find(m => m.id === selection.modelId)) || provider.models[0];
  return {providerId:provider.id,modelId:model.id};
}
function valueInput(name, value, type = 'text', attributes = '') {
  return '<input type="' + type + '" name="' + name + '" value="' + escapeHtml(value) + '" ' + attributes + '>';
}
function modelPanel(s) {
  const draft = modelDraft(s);
  const provider = currentProvider(draft);
  const listLabel = tr('供应商', 'Provider');
  const picker = provider ? field(listLabel, '<select name="providerPicker">' +
    draft.providers.map((p,i) => option(p.id,p.name || tr('供应商 ', 'Provider ') + (i+1),provider.id)).join('') + '</select>') : '';
  const addProvider = button('add-provider', tr('添加供应商','Add provider'), {primary:!provider});
  const intro = note(tr('为每个供应商填写接口和模型。保存后，可在对话中选择使用的模型。', 'Set up the endpoint and models for each provider. Once saved, choose a model in the conversation.'));
  const toolbar = '<div class="fls-model-toolbar">' + picker + addProvider + '</div>';
  if (!provider) return intro + toolbar + (s.modelProviders?.length ? form('model','',tr('保存模型设置','Save model settings')) : '');
  const modelRows = provider.models.map((m,i) => {
    const defaultModel = isDefault(draft,provider,m.id);
    return '<div class="fls-model-card" data-model-row="' + escapeHtml(m.id) + '">' +
      '<div class="fls-model-card-title"><strong>' + tr('模型 ','Model ') + (i+1) + '</strong>' +
      (defaultModel ? '<span>' + tr('默认模型','Default model') + '</span>' : '') + '</div>' +
      '<div class="fls-model-fields">' +
      field(tr('模型 ID', 'Model ID'), valueInput('modelName',m.name,'text','placeholder="model-id" maxlength="160" required')) +
      field(tr('显示名称（可选）', 'Display name (optional)'), valueInput('modelLabel',m.label,'text','maxlength="160"')) + '</div>' +
      '<div class="fls-actions"><label class="fls-check"><input type="checkbox" name="modelReasoning"' +
      (m.reasoning !== false ? ' checked' : '') + '>' + tr('支持思考强度','Supports reasoning effort') + '</label>' +
      (defaultModel ? '' : button('default-model',tr('设为默认','Set as default'),{value:m.id})) +
      button('remove-model',tr('移除模型','Remove model'),{value:m.id}) + '</div></div>';
  }).join('');
  const saved = s.modelProviders.find(p => p.id === provider.id);
  const addressRequired = !saved || saved.baseUrl;
  const providerFields =
    field(tr('供应商名称','Provider name'),valueInput('name',provider.name,'text','maxlength="120" required')) +
    field(tr('接口地址（OpenAI 兼容）','OpenAI-compatible API base URL'),
      valueInput('baseUrl',provider.baseUrl,'url','placeholder="https://api.example.com/v1" maxlength="2048"' + (addressRequired ? ' required' : ''))) +
    field('API Key', '<input type="password" name="apiKey" spellcheck="false" autocomplete="new-password" maxlength="4096" placeholder="' +
      (provider.hasKey ? tr('已保存，留空沿用', 'Saved, leave blank to keep') : tr('输入密钥', 'Enter an API key')) + '">') +
    (provider.keyStorage === 'session' ? note(tr('密钥仅在本次运行中有效，重启后需重新填写。','The key is available for this session. Enter it again after restarting the app.')) : '') +
    (provider.keyStorage === 'file' ? note(tr('密钥保存在仅当前系统用户可读写的本地文件中。','The key is stored in a local file readable and writable only by your system user.')) : '') +
    (provider.hasKey ? '<label class="fls-check"><input type="checkbox" name="removeKey"' +
      (provider.removeKey ? ' checked' : '') + '>' + tr('清除已保存的密钥', 'Remove the saved API key') + '</label>' : '') +
    field(tr('同源额度接口（可选）', 'Same-origin balance URL (optional)'),
      valueInput('balanceUrl',provider.balanceUrl,'url','placeholder="https://api.example.com/balance" maxlength="2048"'));
  const addModel = button('add-model',tr('添加模型','Add model'));
  const removeProvider = button('remove-provider',tr('移除供应商','Remove provider'));
  const fields = providerFields + heading(tr('模型列表','Models')) + modelRows +
    '<div class="fls-actions fls-model-actions">' + addModel + removeProvider + '</div>';
  const quota = savedQuotaSelection() ? heading(tr('可用额度', 'Available credit')) +
    '<div class="fls-model-quota">' +
    list(row(tr('已保存连接的额度', 'Balance for the saved connection'),
      view.quotaText || tr('正在查询额度…', 'Checking balance…'), button('quota', tr('刷新额度', 'Refresh balance')))) + '</div>' : '';
  return intro + toolbar + form('model',fields,tr('保存模型设置','Save model settings')) + quota;
}
const providerMessages = {
  '尚未接入模型服务。': 'Connect a model provider to view its balance.',
  '供应商未配置余额接口，可在模型设置中填写。': 'Add a provider balance URL in the model settings.',
  '余额接口须与模型接口同源。': 'The balance URL must share the model endpoint’s origin.',
  '供应商未返回余额。': 'The provider did not return a balance.',
  '当前密钥未设置预算上限，供应商未返回账户余额。': 'This key has no spending limit. The provider did not report an account balance.',
  '余额接口未提供计量单位。': 'The provider did not specify a balance unit.',
  '余额接口未返回支持的余额字段。': 'The response contained no supported balance field.',
  '请先选择本机账号。': 'Open a local profile first.',
  '无法连接余额接口，请检查网络或稍后刷新。': 'Could not reach the balance endpoint. Check the connection and refresh.',
  '供应商响应格式不受支持。': 'The provider returned an unsupported response.',
  '当前设置已更改，请刷新额度。': 'The settings have changed. Refresh the balance.',
};
function quotaMessage(quota) {
  if (quota.available ?? (quota.status === 'ok')) {
    const values = quota.balances?.length ? quota.balances : [{amount:quota.balance ?? quota.amount,unit:quota.unit || quota.currency}];
    const amount = values.filter(v => v.amount != null).map(v => [v.amount,v.unit].filter(x => x != null && x !== '').join(' ')).join(' · ');
    if (amount) {
      if (quota.message === '当前 API 密钥的剩余预算。') return tr('密钥剩余预算','Remaining key budget') + ' · ' + amount;
      return amount;
    }
  }
  const message = quota.message || tr('供应商未返回可用额度。','The provider did not return a balance.');
  const http = message.match(/HTTP (\d{3})/);
  return tr(message, providerMessages[message] || (http ? 'Provider returned HTTP ' + http[1] + '. Check the endpoint and key permissions.' : message));
}
async function readQuota(force = false) {
  const current = view;
  if (!current || current.section !== 'model' || !current.settings?.account) return;
  const account = current.settings.account.id;
  const sequence = ++current.quotaSequence;
  clearTimeout(current.quotaTimer);
  const selection = savedQuotaSelection();
  if (!selection) return;
  try {
    const query = new URLSearchParams(selection);
    if (force) query.set('refresh','1');
    const quota = await api('quota?' + query);
    if (view !== current || current.section !== 'model' || current.settings?.account?.id !== account || current.quotaSequence !== sequence) return;
    current.quotaText = quotaMessage(quota);
    const label = current.dialog.querySelector('.fls-model-quota .fls-note');
    if (label) label.textContent = current.quotaText;
    if (force) {
      announce('quota',{quota});
      status(quota.available ? tr('额度已更新。','Balance updated.') : '');
    }
  } catch (error) {
    if (view !== current || current.quotaSequence !== sequence || current.section !== 'model') return;
    const label = current.dialog.querySelector('.fls-model-quota .fls-note');
    if (label) label.textContent = error.message;
    if (force) status('',false);
  } finally {
    if (view === current && current.quotaSequence === sequence && current.section === 'model') {
      current.quotaTimer = setTimeout(() => readQuota(),60000);
    }
  }
}
function appearancePanel(p) {
  return heading(tr('日夜间模式', 'Theme')) + choices('theme', p.theme || 'light', [
    ['light',tr('浅色','Light')], ['dark',tr('深色','Dark')], ['system',tr('跟随系统','System')]]) +
    heading(tr('字体大小', 'Font size')) + choices('fontSize', p.fontSize || 16, [
      ['14',tr('小 · 14','Small · 14')], ['16',tr('标准 · 16','Default · 16')], ['18',tr('大 · 18','Large · 18')], ['20',tr('特大 · 20','Larger · 20')]]) +
    heading(tr('强调色', 'Accent color')) + choices('accent', p.accent || 'teal', [
      ['teal',tr('墨绿','Forest'),'#28654e'], ['blue',tr('靛蓝','Indigo'),'#476a9d'], ['plum',tr('梅紫','Plum'),'#875d7d']]) +
    heading(tr('个性化', 'Personalization')) +
    form('personalization', field(tr('默认写作偏好', 'Writing preferences'), '<textarea name="personalization" maxlength="2000" placeholder="' +
      tr('例如，使用简短句子，并在摘要中说明研究局限。','For example, use short sentences and mention study limitations in the abstract.') + '">' +
      escapeHtml(p.personalization) + '</textarea>'), tr('保存偏好', 'Save preferences'));
}
function languagePanel(p) {
  return field(tr('界面语言', 'Interface language'), '<select name="language">' +
    option('zh-CN','简体中文',p.language || 'zh-CN') + option('en','English',p.language) + '</select>');
}
function getVoices() {
  try { return window.speechSynthesis?.getVoices() || []; } catch { return []; }
}
function voiceOptions(p) {
  const voices = getVoices();
  const active = p.voice || '';
  let options = option('',tr('系统默认', 'System default'),active);
  if (active && !voices.some(v => v.voiceURI === active)) options += option(active, tr('已保存的音色（暂不可用）','Saved voice (unavailable)'),active);
  return options + voices.map(v => option(v.voiceURI, v.name + ' · ' + v.lang, active)).join('');
}
function voicePanel(s) {
  const supported = 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window;
  const enabled = (s.plugins || []).find(p => p.id === 'readAloud')?.enabled !== false;
  const details = !supported ? tr('此浏览器未提供朗读服务。', 'This browser does not provide a speech service.') : !enabled ?
    tr('在「模板与扩展」开启语音朗读后即可试听。', 'Enable Read aloud in Templates & extensions to preview voices.') :
    tr('可用音色取决于浏览器和系统安装的语音包。', 'Voices depend on your browser and the speech packs installed on this device.');
  return note(details) + field(tr('朗读音色', 'Reading voice'), '<select name="voice"' + (!supported ? ' disabled' : '') + '>' + voiceOptions(s.prefs) + '</select>') +
    button('preview-voice', tr('试听音色', 'Preview voice'), {disabled: !supported || !enabled});
}
function aboutPanel(s) {
  return list(row('FormaLex ' + (s.version || ''), view.updateText || tr('当前安装版本', 'Installed version'), button('update', tr('检查更新', 'Check for updates')))) +
    heading(tr('服务协议', 'Terms of use')) +
    '<div class="fls-block">' + note(tr('FormaLex 提供本机写作、审阅和导出工具。请使用有权处理的资料，并在发布前核对正文和引用。', 'FormaLex provides tools for local writing, review and export. Import material you are entitled to use and verify the text and citations before publishing.')) +
    note(tr('启用外部模型后，任务要求、选用的资料片段及草稿可能发送至你配置的模型供应商。模型费用与数据处理遵循该供应商的条款。', 'When an external model is enabled, task instructions, selected source excerpts and drafts may be sent to your configured provider. That provider’s terms govern billing and data handling.')) + '</div>';
}
function helpPanel() {
  const topics = [
    [tr('如何从资料开始写作？','How do I start with source material?'),tr('在项目中导入来源和参考文献，填写写作要求后启动任务。生成的草稿会进入审核。','Import your sources and references into a project, enter a writing brief and start the task. The generated draft goes to review.')],
    [tr('如何修改和导出稿件？','How do I revise and export a draft?'),tr('在审核时填写修改意见并退回重改。可在版本记录中比较或恢复稿件，通过审核后即可选择格式导出。','Return a draft with revision notes during review. Compare or restore drafts in version history, then select an export format after approval.')],
    [tr('为什么看不到模型余额？','Why is the model balance unavailable?'),tr('额度取决于供应商提供的查询接口。请检查接口地址、密钥权限以及额度接口是否与模型接口同源。','Balance reports depend on your provider. Check the API URL, key permissions, and that the balance endpoint shares the model endpoint’s origin.')],
  ];
  return topics.map(([title,body]) => '<details class="fls-detail"><summary>' + title + '</summary><p class="fls-note">' + body + '</p></details>').join('') +
    heading(tr('反馈', 'Feedback')) + note(tr('反馈保存在本机，便于后续排查。请勿填写密钥。', 'Feedback is saved on this device for troubleshooting. Leave out API keys.')) +
    form('feedback', field(tr('问题或建议', 'Issue or suggestion'), '<textarea name="message" maxlength="4000" required></textarea>'), tr('保存反馈', 'Save feedback'));
}
const panels = {
  account:accountPanel, data:dataPanel, model:modelPanel,
  appearance:s => appearancePanel(s.prefs || {}), language:s => languagePanel(s.prefs || {}), voice:voicePanel, about:aboutPanel, help:helpPanel,
};
function render(preserveScroll = false) {
  if (view.settings && !view.settings.account) view.section = 'account';
  applyTheme();
  buildNav();
  const content = view.dialog.querySelector('.fls-content');
  const scroll = preserveScroll ? content.scrollTop : 0;
  if (view.settings) {
    content.innerHTML = panels[view.section](view.settings);
    if (view.section === 'model') {
      const secret = content.querySelector('[name="apiKey"]');
      if (secret) secret.value = currentProvider()?.apiKey || '';
    }
  } else {
    content.innerHTML = note(tr('正在读取设置…','Loading settings…'));
  }
  content.scrollTop = scroll;
}
async function refresh(reason, result, extra) {
  const current = view;
  const settings = result?.prefs && Array.isArray(result?.accounts) ? result : await api('settings');
  if (!current || view !== current) {
    if (reason) window.dispatchEvent(new CustomEvent('formalex-settings',{detail:{...settings,...extra,reason}}));
    return;
  }
  current.settings = settings;
  if (reason === 'account' || reason === 'model') current.quotaText = '';
  if (reason === 'model') {
    const previous = current.modelDraft?.providerId;
    current.modelDraft = null;
    const draft = modelDraft(settings);
    if (draft.providers.some(p => p.id === previous)) draft.providerId = previous;
  }
  if (reason === 'account') {
    current.modelDraft = null;
    current.updateText = '';
    window.speechSynthesis?.cancel();
  }
  render(true);
  if (reason) announce(reason, extra);
  if (current.section === 'model') readQuota();
}
function openSection(section) {
  if (view.section === 'model' && view.settings?.account) readActiveProvider();
  clearTimeout(view.quotaTimer);
  view.section = names[section] ? section : (aliases[section] || 'account');
  status('');
  render();
  if (view.section === 'model') readQuota();
}
async function changePreference(key, value) {
  const result = await api('settings', {prefs:{[key]:value}});
  await refresh('prefs', result);
  status(tr('偏好已保存。','Preferences saved.'));
}
function downloadBackup(backup) {
  const blob = new Blob([JSON.stringify(backup,null,2)], {type:'application/json;charset=utf-8'});
  const a = document.createElement('a');
  const url = URL.createObjectURL(blob);
  a.href = url;
  a.download = 'FormaLex-backup-' + new Date().toISOString().slice(0,10) + '.json';
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
async function perform(node, operation) {
  const current = view;
  if (current.working) return;
  current.working = true;
  const oldDisabled = node?.disabled;
  if (node && 'disabled' in node) node.disabled = true;
  try { status(tr('处理中…','Working…')); await operation(); }
  catch (error) { if (view === current) status(error.message || String(error),true); }
  finally {
    current.working = false;
    if (node?.isConnected && 'disabled' in node) node.disabled = !!oldDisabled;
  }
}
function previewVoice() {
  const synthesizer = window.speechSynthesis;
  const line = tr('你好，这是 FormaLex 的朗读音色。','Hello. This is the FormaLex reading voice.');
  const utterance = new SpeechSynthesisUtterance(line);
  const voice = getVoices().find(v => v.voiceURI === view.settings.prefs.voice);
  if (voice) utterance.voice = voice;
  utterance.lang = voice?.lang || view.settings.prefs.language || 'zh-CN';
  const current = view;
  utterance.onerror = event => {
    if (view === current && current.section === 'voice' && !['interrupted','canceled'].includes(event.error)) {
      status(tr('系统无法播放此音色。','The system could not play this voice.'),true);
    }
  };
  synthesizer.cancel();
  synthesizer.speak(utterance);
  status(tr('正在试听。','Playing preview.'));
}
function newModel() {
  return {id:crypto.randomUUID(),name:'',label:'',reasoning:true};
}
function editModelDraft(action, id) {
  const draft = readActiveProvider();
  const provider = currentProvider(draft);
  if (action === 'add-provider') {
    draft.providerId = crypto.randomUUID();
    draft.providers.push({id:draft.providerId,name:'',baseUrl:'',balanceUrl:'',models:[newModel()]});
  } else if (action === 'remove-provider') {
    draft.providers = draft.providers.filter(p => p.id !== provider.id);
    draft.providerId = draft.providers[0]?.id;
  } else if (action === 'add-model') {
    provider.models.push(newModel());
  } else if (action === 'remove-model') {
    provider.models = provider.models.filter(m => m.id !== id);
  } else if (action === 'default-model') {
    draft.selection = {providerId:provider.id,modelId:id};
  }
  normalizeDefault(draft);
  if (provider?.id !== draft.providerId) view.quotaText = '';
  render(true);
  if (action === 'add-provider') view.dialog.querySelector('[data-form="model"] [name="name"]')?.focus();
  if (action === 'add-model') [...view.dialog.querySelectorAll('[name="modelName"]')].at(-1)?.focus();
  status('');
  readQuota();
}
async function clickAction(action, node) {
  const current = view;
  switch (action) {
    case 'retry': await refresh(); status(''); return;
    case 'logout':
    case 'switch-account': {
      const result = await api('accounts', action === 'logout' ? {action:'logout'} : {action:'switch',id:node.dataset.value});
      await refresh('account', result);
      if (current === view) status(action === 'logout' ? tr('已退出本机账号。','Signed out of the local profile.') : tr('已切换账号。','Profile switched.'));
      return;
    }
    case 'knowledge': openKnowledge({accountId:current.settings.account?.id}); return;
    case 'backup': downloadBackup(await api('backup')); status(tr('备份已准备下载。','Backup is ready to download.')); return;
    case 'pick-backup': status(''); current.dialog.querySelector('[name="backup-file"]').click(); return;
    case 'add-provider':
    case 'remove-provider':
    case 'add-model':
    case 'remove-model':
    case 'default-model': editModelDraft(action,node.dataset.value); return;
    case 'quota': await readQuota(true); return;
    case 'preference': await changePreference(node.dataset.field,node.dataset.field === 'fontSize' ? Number(node.dataset.value) : node.dataset.value); return;
    case 'preview-voice': previewVoice(); return;
    case 'update': {
      const info = await api('update');
      if (view !== current) return;
      const latest = info.latest ? ' · ' + info.latest : '';
      const messages = {unconfigured:'This installation has no configured update channel.',current:'This version is up to date.',error:'Could not read the update channel.',update:'Update available'};
      current.updateText = tr(info.message || '当前版本',(messages[info.status] || info.message || 'Current version') + latest);
      render(true);
      if (info.available && info.url) {
        let url;
        try { url = new URL(info.url); } catch { url = null; }
        if (url?.protocol === 'https:') {
          const a = document.createElement('a');
          a.className = 'fls-link';
          a.textContent = tr('查看发布版本','View release');
          a.href = url.href;
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          current.dialog.querySelector('.fls-content .fls-list')?.after(a);
        }
      }
      status('');
      return;
    }
  }
}
async function submitForm(formNode) {
  const data = new FormData(formNode);
  const value = name => String(data.get(name) || '').trim();
  switch (formNode.dataset.form) {
    case 'create-account': {
      if (!value('name')) throw new Error(tr('请输入账号名称。','Enter a profile name.'));
      const result = await api('accounts',{action:'create',name:value('name')});
      await refresh('account',result);
      status(tr('已创建并进入账号。','Profile created and opened.'));
      return;
    }
    case 'rename-account': {
      if (!value('name')) throw new Error(tr('请输入账号名称。','Enter a profile name.'));
      const result = await api('settings',{account:{name:value('name')}});
      await refresh('account',result);
      status(tr('名称已保存。','Profile name saved.'));
      return;
    }
    case 'model': {
      const draft = readActiveProvider();
      normalizeDefault(draft);
      const modelProviders = draft.providers.map(p => {
        const {id,name,baseUrl,balanceUrl,models,apiKey,removeKey} = p;
        const saved = view.settings.modelProviders.find(p => p.id === id);
        if (!name || (!baseUrl && (!saved || saved.baseUrl)) || models.some(m => !m.name) || (apiKey && removeKey)) {
          draft.providerId = id;
          render(true);
          throw new Error(apiKey && removeKey ?
            tr('请在填写新密钥和清除原密钥之间选择一项。','Choose either a new key or removal of the saved key.') :
            tr('请填写供应商名称、接口地址和模型 ID。','Enter the provider name, API base URL, and model IDs.'));
        }
        const provider = {id,name,baseUrl,balanceUrl,models};
        if (removeKey || apiKey) provider.apiKey = removeKey ? '' : apiKey;
        return provider;
      });
      const result = await api('settings',{modelProviders,modelSelection:draft.selection});
      await refresh('model',result);
      status(tr('模型设置已保存。','Model settings saved.'));
      return;
    }
    case 'personalization': await changePreference('personalization',value('personalization')); return;
    case 'feedback': {
      if (!value('message')) throw new Error(tr('请填写反馈内容。','Enter your feedback.'));
      const feedback = await api('feedback',{message:value('message')});
      formNode.reset();
      status(tr('反馈已保存到本机。','Feedback saved on this device.') + (feedback.id ? ' #' + feedback.id : ''));
      return;
    }
  }
}
async function importBackup(input) {
  const file = input.files?.[0];
  if (!file) return;
  try {
    let backup;
    try { backup = JSON.parse(await file.text()); }
    catch { throw new Error(tr('无法读取该 JSON 备份文件。','The selected file is not a readable JSON backup.')); }
    if (!window.confirm(tr('将此备份导入为新项目？现有项目会保留。','Import this backup as new projects? Your existing projects will be kept.'))) { status(''); return; }
    const result = await api('backup',{backup});
    await refresh('data', undefined, {imported:result});
    status(tr('备份已导入。','Backup imported.'));
  } finally { input.value = ''; }
}
function bind(current) {
  const d = current.dialog;
  d.addEventListener('click', event => {
    const btn = event.target.closest('button');
    if (btn?.classList.contains('fls-close')) { d.close(); return; }
    if (btn?.dataset.section) { openSection(btn.dataset.section); return; }
    if (btn?.dataset.action) perform(btn,() => clickAction(btn.dataset.action,btn));
  });
  d.addEventListener('submit', event => {
    event.preventDefault();
    const formNode = event.target;
    if (formNode.dataset.form) perform(event.submitter || formNode.querySelector('[type="submit"]'),() => submitForm(formNode));
  });
  d.addEventListener('change', event => {
    const input = event.target;
    if (input.name === 'providerPicker') {
      const draft = readActiveProvider();
      draft.providerId = input.value;
      current.quotaText = '';
      render(true);
      current.dialog.querySelector('[name="providerPicker"]')?.focus();
      readQuota();
    }
    if (input.name === 'language' || input.name === 'voice') {
      perform(input, async () => {
        try { await changePreference(input.name,input.value); }
        catch (error) { input.value = current.settings.prefs[input.name] || ''; throw error; }
      });
    }
    if (input.name === 'backup-file') perform(null,() => importBackup(input));
  });
  const repaint = () => { if (view === current) applyTheme(); };
  const voicesChanged = () => {
    const select = d.querySelector('select[name="voice"]');
    if (select) select.innerHTML = voiceOptions(current.settings.prefs);
  };
  current.media.addEventListener?.('change',repaint);
  window.speechSynthesis?.addEventListener('voiceschanged',voicesChanged);
  d.addEventListener('close',() => {
    clearTimeout(current.quotaTimer);
    current.media.removeEventListener?.('change',repaint);
    window.speechSynthesis?.removeEventListener('voiceschanged',voicesChanged);
    if (current.section === 'voice') window.speechSynthesis?.cancel();
    if (view === current) view = null;
    d.remove();
  },{once:true});
}
export async function openSettings(section = 'account') {
  if (view) { openSection(section); return; }
  const cssUrl = new URL('./settings.css',import.meta.url).href;
  if (![...document.querySelectorAll('link[rel="stylesheet"]')].some(link => link.href === cssUrl)) {
    const link = document.createElement('link');
    link.id = 'formalex-settings-css';
    link.rel = 'stylesheet';
    link.href = cssUrl;
    document.head.append(link);
  }
  const dialog = document.createElement('dialog');
  dialog.className = 'fls-dialog';
  dialog.innerHTML = '<div class="fls-shell"><aside class="fls-sidebar"><div class="fls-sidebar-heading"><span class="fls-heading-icon">' + icon('settings') + '</span><h2></h2></div><nav class="fls-side-scroll"></nav></aside><section class="fls-panel"><div class="fls-topbar"><h2></h2><button type="button" class="fls-close">' + icon('close') + '</button></div><div class="fls-content"></div><div class="fls-status" role="status" aria-live="polite"></div></section></div>';
  document.body.append(dialog);
  const current = {dialog,settings:null,section:'account',media:window.matchMedia('(prefers-color-scheme: dark)'),quotaSequence:0,working:false};
  view = current;
  bind(current);
  openSection(section);
  dialog.showModal();
  try { await refresh(); }
  catch (error) {
    if (view !== current) return;
    current.dialog.querySelector('.fls-content').innerHTML = note(tr('无法加载设置。','Could not load settings.')) + button('retry',tr('重试','Retry'));
    status(error.message,true);
  }
}
