const paths = {
  settings: '<path d="M3 7h7m6 0h5M3 17h3m6 0h9"/><rect x="10" y="4.5" width="6" height="5" rx="1.4"/><rect x="6" y="14.5" width="6" height="5" rx="1.4"/>',
  download: '<path d="M12 3v11m-4-4 4 4 4-4M4 16v4h16v-4"/>',
  upload: '<path d="M12 16V5m-4 4 4-4 4 4M4 16v4h16v-4"/>',
  citations: '<path d="M9 16H5v-5a4 4 0 0 1 4-4m8 9h-4v-5a4 4 0 0 1 4-4"/><path d="M5 12h4v4m4-4h4v4"/>',
  outline: '<rect x="3" y="3" width="6" height="5" rx="1"/><path d="M6 8v11h5m-5-7h5"/><path d="M13 10h8v4h-8zm0 7h8v4h-8z"/>',
  proofread: '<path d="m7 16 2 2 5-5M4 6h15M4 10h10M16 18h4"/>',
  latex: '<path d="m7 8-4 4 4 4m10-8 4 4-4 4m-6 3 3-14"/>',
  account: '<circle cx="12" cy="8" r="3.5"/><path d="M5 20v-1a7 7 0 0 1 14 0v1"/>',
  data: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v7c0 4 16 4 16 0V5M4 12v7c0 4 16 4 16 0v-7"/>',
  model: '<rect x="5" y="5" width="14" height="14" rx="3"/><path d="M9 2v3m6-3v3m4 4h3m-3 6h3M9 19v3m6-3v3M2 9h3m-3 6h3"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
  skills: '<path d="m12 3 2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2zM19 16v4m-2-2h4"/>',
  plugins: '<path d="m8 8 8 8m-5-11 2-2m4 8 2-2M7 7l10 10-2 2a5 5 0 0 1-7-7l-3 3M7 18l-4 4"/>',
  appearance: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
  language: '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
  voice: '<path d="M3 9h4l5-4v14l-5-4H3zM16 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/>',
  about: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v.1"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 4.1 2c-1.2 1-1.6 1.5-1.6 3m0 3v.1"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
};
const names = {
  account: ['账号管理', 'Accounts'], data: ['数据管理', 'Data'],
  model: ['模型设置', 'Model connection'], skills: ['技能', 'Skills'],
  plugins: ['插件', 'Plugins'], appearance: ['外观与个性化', 'Appearance'],
  language: ['语言', 'Language'], voice: ['朗读音色', 'Reading voice'],
  about: ['版本与服务协议', 'Version & terms'], help: ['帮助与反馈', 'Help & feedback'],
};
const sections = [
  [['工作区', 'Workspace'], ['account', 'data']],
  [['智能工具', 'Tools'], ['model', 'skills', 'plugins']],
  [['偏好设置', 'Preferences'], ['appearance', 'language', 'voice']],
  [['关于', 'About'], ['about', 'help']],
];
const aliases = { accounts: 'account', backup: 'data', models: 'model', quota: 'model', latex: 'plugins', theme: 'appearance', personalization: 'appearance', font: 'appearance', update: 'about', terms: 'about', feedback: 'help' };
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
  return list(row(tr('导出项目备份', 'Back up projects'), tr('下载当前账号的项目数据。', 'Download project data for the current profile.'), button('backup', tr('下载备份', 'Download')), 'download') +
    row(tr('导入项目备份', 'Restore projects'), tr('导入的项目将另存为新项目，保留现有项目。', 'Imported projects are added as new projects. Existing projects are kept.'), button('pick-backup', tr('选择文件', 'Choose file')), 'upload')) +
    '<input type="file" accept=".json,application/json" name="backup-file" hidden>';
}
function modelPanel(s) {
  const m = s.model || {};
  return note(tr('写作任务使用此账号配置的 OpenAI 兼容接口。保存后，新任务会使用新的模型设置。', 'Writing tasks use the OpenAI-compatible endpoint configured for this profile. Changes apply to new tasks.')) +
    form('model',
      field(tr('接口地址', 'API base URL'), '<input type="url" name="baseUrl" placeholder="https://api.example.com/v1" value="' + escapeHtml(m.baseUrl) + '">') +
      field(tr('模型名称', 'Model name'), '<input type="text" name="model" placeholder="model-id" value="' + escapeHtml(m.model) + '">') +
      field('API Key', '<input type="password" name="apiKey" spellcheck="false" autocomplete="new-password" placeholder="' +
        (m.hasKey ? tr('已保存，留空沿用', 'Saved, leave blank to keep') : tr('输入密钥', 'Enter an API key')) + '">') +
      (m.keyStorage === 'session' ? note(tr('密钥仅在本次运行中有效，重启后需重新填写。','The key is available for this session. Enter it again after restarting the app.')) : '') +
      (m.keyStorage === 'file' ? note(tr('密钥保存在仅当前系统用户可读写的本地文件中。','The key is stored in a local file readable and writable only by your system user.')) : '') +
      (m.hasKey ? '<label class="fls-check"><input type="checkbox" name="removeKey">' + tr('清除已保存的密钥', 'Remove the saved API key') + '</label>' : '') +
      field(tr('同源额度接口（可选）', 'Same-origin balance URL (optional)'), '<input type="url" name="balanceUrl" placeholder="https://api.example.com/balance" value="' + escapeHtml(m.balanceUrl) + '">'),
      tr('保存模型设置', 'Save connection')) +
    heading(tr('可用额度', 'Available credit')) +
    list(row(tr('供应商返回的额度', 'Provider-reported balance'), view.quotaText || tr('正在查询额度…', 'Checking balance…'), button('quota', tr('刷新额度', 'Refresh balance'))));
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
  try {
    const quota = await api(force ? 'quota?refresh=1' : 'quota');
    if (view !== current || current.section !== 'model' || current.settings?.account?.id !== account || current.quotaSequence !== sequence) return;
    current.quotaText = quotaMessage(quota);
    const label = current.dialog.querySelector('.fls-content .fls-row .fls-note');
    if (label) label.textContent = current.quotaText;
    if (force) {
      announce('quota',{quota});
      status(quota.available ? tr('额度已更新。','Balance updated.') : '');
    }
  } catch (error) {
    if (view !== current || current.quotaSequence !== sequence || current.section !== 'model') return;
    const label = current.dialog.querySelector('.fls-content .fls-row .fls-note');
    if (label) label.textContent = error.message;
    if (force) status('',false);
  } finally {
    if (view === current && current.quotaSequence === sequence && current.section === 'model') {
      current.quotaTimer = setTimeout(() => readQuota(),60000);
    }
  }
}
const capabilities = {
  citations:[['引文追踪','Citation tracking'],['整理文中引用和导入的参考资料。','Relate citations in the draft to imported references.']],
  outline:[['提纲规划','Outline planning'],['根据写作要求规划章节结构。','Plan sections from the project brief.']],
  proofread:[['文字审校','Proofreading'],['检查草稿的表述和一致性。','Review draft wording and consistency.']],
  latex:[['LaTeX 排版','LaTeX typesetting'],['使用本机排版工具编译终稿。','Compile the manuscript with a local typesetting engine.']],
  readAloud:[['语音朗读','Read aloud'],['使用设备提供的音色朗读正文。','Read the manuscript with voices supplied by your device.']],
};
function capabilitiesPanel(s, group) {
  const items = s[group] || [];
  let html = list(items.map(item => {
    const metadata = capabilities[item.id];
    const name = metadata ? tr(...metadata[0]) : item.name;
    const desc = metadata ? tr(...metadata[1]) : item.description;
    return row(name, desc, '<button type="button" class="fls-toggle" data-action="capability" data-value="' + escapeHtml(item.id) +
      '" aria-label="' + escapeHtml(name) + '" role="switch" aria-checked="' + !!item.enabled + '"></button>', item.id === 'readAloud' ? 'voice' : item.id);
  }).join(''));
  if (group === 'plugins') {
    html += heading(tr('LaTeX 引擎', 'LaTeX engine')) + '<div class="fls-block" id="fls-latex"></div>';
  }
  return html;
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
    tr('在插件设置中开启语音朗读后即可试听。', 'Enable the Read aloud plugin to preview voices.') :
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
  account:accountPanel, data:dataPanel, model:modelPanel, skills:s => capabilitiesPanel(s,'skills'), plugins:s => capabilitiesPanel(s,'plugins'),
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
  } else {
    content.innerHTML = note(tr('正在读取设置…','Loading settings…'));
  }
  if (view.section === 'plugins' && view.settings?.account) paintLatex();
  content.scrollTop = scroll;
}
function paintLatex() {
  const host = view?.dialog.querySelector('#fls-latex');
  if (!host) return;
  const info = view.latex;
  if (!info) {
    host.innerHTML = note(tr('正在检测排版引擎…','Detecting the typesetting engine…'));
    return;
  }
  const title = info.available ? tr('已就绪','Ready') + (info.engine ? ' · ' + info.engine : '') : info.installing ?
    tr('正在安装…','Installing…') : tr('尚未就绪','Unavailable');
  const latexEnabled = view.settings?.plugins?.find(item => item.id === 'latex')?.enabled !== false;
  host.innerHTML = list(row(title, info.message || '', info.installSupported && !info.available ?
    button('install-latex', tr('安装 LaTeX', 'Install LaTeX'), {disabled: !!info.installing || !latexEnabled}) :
    button('detect-latex', tr('重新检测','Check again'), {disabled: !!info.installing}))) +
    (info.log?.length ? '<details class="fls-detail"><summary>' + tr('安装日志', 'Installation log') + '</summary><pre class="fls-log">' +
      escapeHtml(Array.isArray(info.log) ? info.log.slice(-20).join('\n') : String(info.log).slice(-4000)) + '</pre></details>' : '');
}
async function readLatex(initial) {
  const current = view;
  if (!current || current.section !== 'plugins' || !current.settings?.account) return;
  clearTimeout(current.poll);
  const sequence = ++current.latexSequence;
  try {
    const result = initial || await api('latex');
    if (current !== view || sequence !== current.latexSequence || current.section !== 'plugins') return;
    current.latex = result;
    paintLatex();
    if (result.installing) current.poll = setTimeout(() => readLatex(), 1800);
  } catch (error) {
    if (current !== view || sequence !== current.latexSequence) return;
    current.latex = {available:false, message:error.message};
    paintLatex();
  }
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
  if (reason === 'account') {
    current.updateText = '';
    current.latex = null;
    window.speechSynthesis?.cancel();
  }
  render(true);
  if (reason) announce(reason, extra);
  if (current.section === 'plugins') readLatex();
  if (current.section === 'model') readQuota();
}
function openSection(section) {
  clearTimeout(view.poll);
  clearTimeout(view.quotaTimer);
  view.section = names[section] ? section : (aliases[section] || 'account');
  status('');
  render();
  if (view.section === 'plugins') readLatex();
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
    case 'backup': downloadBackup(await api('backup')); status(tr('备份已准备下载。','Backup is ready to download.')); return;
    case 'pick-backup': status(''); current.dialog.querySelector('[name="backup-file"]').click(); return;
    case 'quota': await readQuota(true); return;
    case 'capability': {
      const group = current.section;
      const enabled = node.getAttribute('aria-checked') !== 'true';
      const result = await api('settings',{[group]:{[node.dataset.value]:enabled}});
      await refresh('capabilities',result);
      status(tr('设置已保存。','Settings saved.'));
      return;
    }
    case 'preference': await changePreference(node.dataset.field,node.dataset.field === 'fontSize' ? Number(node.dataset.value) : node.dataset.value); return;
    case 'preview-voice': previewVoice(); return;
    case 'detect-latex': await readLatex(); status(''); return;
    case 'install-latex': {
      const result = await api('latex/install',{});
      if (view !== current) return;
      await readLatex(result);
      status(result.message || tr('已提交安装请求。','Installation requested.'));
      return;
    }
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
      const model = {baseUrl:value('baseUrl'),model:value('model'),balanceUrl:value('balanceUrl')};
      if (value('apiKey') && data.has('removeKey')) throw new Error(tr('请在填写新密钥和清除原密钥之间选择一项。','Choose either a new key or removal of the saved key.'));
      if (data.has('removeKey')) model.apiKey = '';
      else if (value('apiKey')) model.apiKey = value('apiKey');
      const result = await api('settings',{model});
      await refresh('model',result);
      status(tr('模型连接设置已保存。','Model connection settings saved.'));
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
    clearTimeout(current.poll);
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
  const current = {dialog,settings:null,section:'account',media:window.matchMedia('(prefers-color-scheme: dark)'),latexSequence:0,quotaSequence:0,working:false};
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
