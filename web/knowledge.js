import {icon} from './icons.js';

const t = (zh, en) => /^en/i.test(document.documentElement.lang) ? en : zh;
const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);
const kinds = {
  folder: ['文件夹', 'Folder', 'folder'],
  document: ['文档', 'Document', 'file'],
  description: ['说明', 'Note', 'pen'],
  data: ['数据记录', 'Data record', 'layers'],
  table: ['表格', 'Table', 'grid'],
};
const kindName = kind => t(...(kinds[kind] || kinds.document));
const button = (action, label, {symbol, primary = false, id, disabled = false} = {}) =>
  '<button type="button" class="btn'+(primary ? ' primary' : '')+'" data-fxk="'+action+'"'+
  (id == null ? '' : ' data-id="'+escape(id)+'"')+(disabled ? ' disabled' : '')+'>'+
  (symbol ? icon(symbol, 15) : '')+escape(label)+'</button>';
const input = (name, value, attributes = '') =>
  '<input name="'+name+'" value="'+escape(value)+'" '+attributes+'>';
const field = (label, control) => '<label class="fxk-field"><span>'+label+'</span>'+control+'</label>';
const submit = label => '<button type="submit" class="btn primary">'+label+'</button>';
const blankContent = kind => kind === 'folder' ? null : kind === 'data' ? {} :
  kind === 'table' ? {columns:[''], rows:[['']]} : '';

function fileData(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',', 2)[1]);
    reader.onerror = () => reject(new Error(t('无法读取文档。', 'The document could not be read.')));
    reader.readAsDataURL(file);
  });
}

export function openKnowledgePicker({accountId, selected = [], onSelect} = {}) {
  return openKnowledge({accountId, selected, onSelect, initiallyPick:true});
}

export function openKnowledge({accountId, initiallyPick = false, selected = [], onSelect} = {}) {
  const existing = document.querySelector('.fxk-dialog[open]');
  if (existing) { existing.focus(); return existing; }

  const before = document.activeElement;
  const dialog = document.createElement('dialog');
  const heading = initiallyPick ? t('选择知识库资料', 'Select library materials') : t('本地加密知识库', 'Encrypted local library');
  dialog.className = 'fxk-dialog';
  dialog.setAttribute('aria-labelledby', 'fxk-heading');
  dialog.innerHTML = '<header class="fxk-heading"><div><h2 id="fxk-heading">'+heading+'</h2><p class="fxk-state"></p></div>'+
    '<button type="button" class="iconbtn" data-fxk="close" aria-label="'+t('关闭', 'Close')+'">'+icon('x')+'</button></header>'+
    '<div class="fxk-main"></div><p class="fxk-status" role="status" aria-live="polite"></p>';
  document.body.append(dialog);

  const checks = new Set(selected);
  const expanded = new Set();
  let state = null;
  let nodes = [];
  let byId = new Map();
  let children = new Map();
  let view = initiallyPick ? 'pick' : 'library';
  let current = null;
  let editor = null;
  let result = null;
  let query = '';
  let busy = false;
  const main = dialog.querySelector('.fxk-main');
  const status = dialog.querySelector('.fxk-status');

  async function request(path = '', data) {
    const headers = accountId ? {'X-FormaLex-Account': accountId} : {};
    if (data !== undefined) headers['Content-Type'] = 'application/json';
    const response = await fetch('/api/knowledge'+path, {
      method: data === undefined ? 'GET' : 'POST',
      headers, cache:'no-store', credentials:'same-origin',
      body: data === undefined ? undefined : JSON.stringify(data),
    });
    const body = await response.json().catch(() => null);
    if (!response.ok || !body) throw new Error(body?.error || t('知识库请求失败。', 'The library request failed.'));
    return body;
  }

  async function refresh() {
    const next = await request();
    if (!dialog.open) return;
    state = next;
    nodes = state.unlocked && Array.isArray(state.entries) ? state.entries : [];
    byId = new Map(nodes.map(node => [node.id, node]));
    children = new Map();
    for (const node of nodes) {
      const parent = node.parent_id || null;
      if (!children.has(parent)) children.set(parent, []);
      children.get(parent).push(node);
    }
    for (const group of children.values()) group.sort((a, b) =>
      Number(b.kind === 'folder') - Number(a.kind === 'folder') || a.title.localeCompare(b.title));
    if (current && !byId.has(current.id)) current = null;
    if (!state.unlocked) {
      current = null;
      editor = null;
      result = null;
      if (!initiallyPick) checks.clear();
    }
    if (state.unlocked) {
      for (const id of checks) if (!byId.has(id)) checks.delete(id);
      for (const id of checks) reveal(byId.get(id)?.parent_id);
      reveal(current?.parent_id);
    }
  }

  function reveal(parent) {
    const visited = new Set();
    while (parent && !visited.has(parent)) {
      visited.add(parent);
      expanded.add(parent);
      parent = byId.get(parent)?.parent_id;
    }
  }

  function tell(message, failed = false) {
    status.textContent = message || '';
    status.dataset.error = String(failed);
  }

  async function run(operation, {repaint = true, message = ''} = {}) {
    if (busy) return;
    busy = true;
    tell(t('正在处理…', 'Working…'));
    main.inert = true;
    try {
      await operation();
      if (dialog.open) {
        if (repaint) render();
        tell(message);
      }
    } catch (error) {
      if (dialog.open) tell(error.message || String(error), true);
    } finally {
      busy = false;
      if (dialog.open) main.inert = false;
    }
  }

  function locked() {
    const create = !state.exists;
    const password = '<input type="password" name="password" required '+(create ? 'minlength="8" ' : '')+
      'autocomplete="'+(create ? 'new-password' : 'current-password')+'">';
    return '<section class="fxk-locked"><div class="fxk-shield">'+icon('shield', 31)+'</div>'+
      '<h3>'+t(create ? '创建知识库' : '解锁知识库', create ? 'Create the library' : 'Unlock the library')+'</h3>'+
      '<p>'+ (create ? t('设置独立密码（至少 8 个字符），用于加密此账号的资料。请妥善保存密码。',
        'Set a separate password of at least 8 characters to encrypt this profile’s materials. Keep it somewhere safe.') :
        t('输入资料库密码，解锁后再查看或选择资料。', 'Enter your library password to view or select materials.'))+'</p>'+
      '<form data-fxk-form="'+(create ? 'initialize' : 'unlock')+'">'+field(t('知识库密码', 'Library password'), password)+
      (create ? field(t('再次输入密码', 'Repeat password'),
        '<input type="password" name="confirm" required minlength="8" autocomplete="new-password">') : '')+
      submit(t(create ? '创建加密库' : '解锁', create ? 'Create encrypted library' : 'Unlock'))+'</form></section>';
  }

  function tree(group = null, depth = 0) {
    const picking = view === 'pick' || view === 'search';
    return (children.get(group) || []).map(node => {
      const folder = node.kind === 'folder';
      const open = folder && expanded.has(node.id);
      const details = kindName(node.kind);
      const id = escape(node.id);
      const title = escape(node.title);
      const symbol = icon((kinds[node.kind] || kinds.document)[2], 16);
      const arrow = folder ? '<button type="button" class="fxk-disclose" data-fxk="toggle" data-id="'+id+'"'+
        ' aria-expanded="'+open+'" aria-label="'+(open ? t('折叠', 'Collapse') : t('展开', 'Expand'))+' '+title+'">'+
        icon(open ? 'down' : 'chevron', 13)+'</button>' : '<span class="fxk-disclose" aria-hidden="true"></span>';
      const name = '<span class="fxk-node-name" title="'+title+'">'+title+'</span><small>'+details+'</small>';
      const select = picking ? '<label class="fxk-node-hit"><input type="checkbox" name="scope" value="'+id+'"'+
        (checks.has(node.id) ? ' checked' : '')+'>'+symbol+name+'</label>' :
        '<button type="button" class="fxk-node-hit" data-fxk="open" data-id="'+id+'"'+
        (current?.id === node.id ? ' aria-current="true"' : '')+'>'+symbol+name+'</button>';
      return '<div class="fxk-tree-row" style="--fxk-depth:'+Math.min(depth, 10)+'">'+arrow+select+'</div>'+
        (open ? tree(node.id, depth + 1) : '');
    }).join('');
  }

  function treePanel() {
    return '<div class="fxk-tree" aria-label="'+t('资料目录', 'Library folders')+'">'+
      (nodes.length ? tree() : '<p class="fxk-empty">'+t('知识库中还没有资料。', 'This library is empty.')+'</p>')+'</div>';
  }

  function parentChoices(item) {
    const options = ['<option value="">'+t('顶层', 'Top level')+'</option>'];
    for (const node of nodes) {
      if (node.kind !== 'folder' || node.id === item.id) continue;
      const path = [node.title];
      let parent = byId.get(node.parent_id);
      let inside = false;
      while (parent) {
        if (parent.id === item.id) { inside = true; break; }
        path.unshift(parent.title);
        parent = byId.get(parent.parent_id);
      }
      if (!inside) options.push('<option value="'+escape(node.id)+'"'+(node.id === item.parent_id ? ' selected' : '')+'>'+
        escape(path.join(' / '))+'</option>');
    }
    return '<select name="parent_id">'+options.join('')+'</select>';
  }

  function tableEditor(table) {
    const controls = (kind, title, id) => button(kind, title, {id});
    return '<div class="fxk-grid" aria-label="'+t('编辑表格', 'Edit table')+'"><table><thead><tr>'+
      table.columns.map((value, index) => '<th>'+
        input('column-'+index, value, 'required aria-label="'+t('列名', 'Column name')+' '+(index + 1)+'"')+
        (table.columns.length > 1 ? controls('remove-column', t('删除列', 'Remove column'), index) : '')+'</th>').join('')+
      '<th></th></tr></thead><tbody>'+table.rows.map((row, rowIndex) => '<tr>'+
        table.columns.map((_, columnIndex) => '<td><textarea rows="2" name="cell-'+rowIndex+'-'+columnIndex+
          '" aria-label="'+t('单元格', 'Cell')+' '+(rowIndex + 1)+', '+(columnIndex + 1)+'">'+
          escape(row[columnIndex])+'</textarea></td>').join('')+
        '<td>'+controls('remove-row', t('删除行', 'Remove row'), rowIndex)+'</td></tr>').join('')+
      '</tbody></table></div><div class="fxk-row">'+button('add-column', t('新增列', 'Add column'), {symbol:'plus'})+
      button('add-row', t('新增行', 'Add row'), {symbol:'plus'})+'</div>';
  }

  function itemEditor() {
    const kindOptions = Object.keys(kinds).map(kind => '<option value="'+kind+'"'+
      (editor.kind === kind ? ' selected' : '')+'>'+kindName(kind)+'</option>').join('');
    const heading = editor.id ? t('编辑'+kindName(editor.kind), 'Edit '+kindName(editor.kind).toLowerCase()) : t('新建资料', 'New material');
    let body = '';
    if (editor.kind === 'table') {
      body = tableEditor(editor.content);
    } else if (editor.kind !== 'folder') {
      const value = editor.kind === 'data' ? editor.rawContent ?? JSON.stringify(editor.content, null, 2) : editor.content;
      const label = editor.kind === 'data' ? t('数据对象（JSON）', 'Data object (JSON)') : t('内容', 'Contents');
      body = field(label, '<textarea name="content" rows="8" spellcheck="false">'+escape(value)+'</textarea>');
    }
    return '<h3>'+heading+'</h3><form data-fxk-form="save">'+
      (editor.id ? '' : field(t('资料类型', 'Material type'), '<select name="kind">'+kindOptions+'</select>'))+
      field(t('名称', 'Name'), input('title', editor.title, 'required maxlength="160"'))+
      field(t('所在文件夹', 'Folder'), parentChoices(editor))+body+
      '<div class="fxk-row">'+submit(t('保存资料', 'Save material'))+
      button('cancel', t('取消', 'Cancel'))+'</div></form>';
  }

  function itemPreview() {
    if (!current) return '<section class="fxk-empty"><h3>'+t('在项目之间复用资料', 'Reuse material across projects')+'</h3>'+
      '<p>'+t('整理常用文档、说明、数据和表格，然后在填写 Word 字段时勾选允许使用的资料。',
        'Organize documents, notes, data, and tables, then choose which materials a Word field may use.')+'</p></section>';
    const actions = '<div class="fxk-row">'+button('edit', t('编辑', 'Edit'), {symbol:'pen'})+
      button('delete', t('删除', 'Delete'))+'</div>';
    let body = '';
    if (current.kind === 'table') {
      body = '<div class="fxk-grid"><table><thead><tr>'+current.content.columns.map(cell => '<th>'+escape(cell)+'</th>').join('')+
        '</tr></thead><tbody>'+current.content.rows.map(row => '<tr>'+row.map(cell => '<td>'+escape(cell)+'</td>').join('')+
        '</tr>').join('')+'</tbody></table></div>';
    } else if (current.kind !== 'folder') {
      body = '<pre>'+escape(current.kind === 'data' ? JSON.stringify(current.content, null, 2) : current.content)+'</pre>';
    } else {
      const count = (children.get(current.id) || []).length;
      body = '<p class="fxk-muted">'+t('此文件夹有 '+count+' 项资料。', count+' items in this folder.')+'</p>';
    }
    return '<p class="fxk-type">'+kindName(current.kind)+'</p><h3>'+escape(current.title)+'</h3>'+body+actions;
  }

  function library() {
    const actions = '<div class="fxk-row fxk-toolbar">'+button('new', t('新建资料', 'New material'), {symbol:'plus', primary:true})+
      button('import', t('导入文档', 'Import document'), {symbol:'upload'})+
      '<input type="file" name="file" accept=".txt,.md,.markdown,.docx,.pdf,.html,.htm,.csv,.tsv,.json" hidden>'+
      button('search', t('检索', 'Search'), {symbol:'search'})+button('embedding', t('检索设置', 'Search settings'), {symbol:'sliders'})+
      button('lock', t('锁定知识库', 'Lock library'), {symbol:'shield'})+'</div>';
    return actions+'<div class="fxk-layout">'+treePanel()+'<section class="fxk-pane">'+
      (editor ? itemEditor() : itemPreview())+'</section></div>';
  }

  function picker() {
    const searching = view === 'search';
    const count = t('已选择 '+checks.size+' 项', checks.size+' selected');
    const footer = searching ? button('back', t('返回资料目录', 'Back to library')) :
      button('select', t('使用所选资料', 'Use selected materials'), {symbol:'check', primary:true});
    const results = result?.results || [];
    const search = '<form class="fxk-search" data-fxk-form="search">'+field(t('查找内容', 'Find content'),
      input('query', query, 'required maxlength="240"'))+submit(t('检索范围内的资料', 'Search selected materials'))+'</form>';
    const matches = result ? '<section class="fxk-matches"><h3>'+t('检索结果', 'Search results')+'</h3>'+
      '<p class="fxk-muted">'+(result.mode === 'semantic' ? t('本地嵌入检索', 'Local embedding search') :
        t('本地关键词检索', 'Local keyword search'))+'</p>'+
      (results.length ? results.map(match => '<article><h4>'+escape(match.name)+'</h4><p>'+escape(match.excerpt)+'</p></article>').join('') :
        '<p class="fxk-muted">'+t('没有找到匹配的片段。', 'No matching excerpts were found.')+'</p>')+'</section>' : '';
    return '<p class="fxk-scope-note">'+t('勾选单份资料或文件夹。选中文件夹会包含其内的资料。',
      'Choose individual materials or folders. Selecting a folder includes its contents.')+'</p>'+
      '<div class="fxk-layout fxk-pick-layout">'+treePanel()+(searching ? '<section class="fxk-pane">'+search+matches+'</section>' : '')+'</div>'+
      '<div class="fxk-row fxk-pick-footer"><span class="fxk-count" aria-live="polite">'+count+'</span>'+footer+'</div>';
  }

  function embedding() {
    const config = state.embedding || {};
    const protocol = '<select name="provider"><option value="openai"'+(config.provider !== 'ollama' ? ' selected' : '')+
      '>OpenAI '+t('兼容', 'compatible')+'</option><option value="ollama"'+(config.provider === 'ollama' ? ' selected' : '')+
      '>Ollama</option></select>';
    return '<section class="fxk-embedding"><h3>'+t('本地语义检索', 'Local semantic search')+'</h3>'+
      '<p>'+t('填写本机嵌入服务地址和模型。留空时使用本地关键词检索。',
        'Enter an embedding endpoint on this device and its model. Leave both empty to use local keyword search.')+'</p>'+
      '<form data-fxk-form="embedding">'+field(t('协议', 'Protocol'), protocol)+
      field(t('本机接口地址', 'Local API base URL'), input('base_url', config.base_url,
        'type="url" placeholder="http://127.0.0.1:11434'+(config.provider === 'ollama' ? '' : '/v1')+'"'))+
      field(t('嵌入模型', 'Embedding model'), input('model', config.model, 'maxlength="180" placeholder="bge-m3"'))+
      '<div class="fxk-row">'+submit(t('保存检索设置', 'Save search settings'))+button('back', t('返回', 'Back'))+'</div></form></section>';
  }

  function render() {
    const label = !state ? '' : state.unlocked ? t('已解锁', 'Unlocked') : state.exists ? t('已锁定', 'Locked') : '';
    dialog.querySelector('.fxk-state').textContent = label;
    main.innerHTML = !state ? '<div class="fxk-empty">'+button('retry', t('载入知识库', 'Load library'))+'</div>' :
      !state.unlocked ? locked() : view === 'library' ? library() : view === 'embedding' ? embedding() : picker();
  }

  function defaultParent() {
    return current?.kind === 'folder' ? current.id : current?.parent_id || null;
  }

  function readEditor(form) {
    const values = new FormData(form);
    editor.title = values.get('title');
    editor.parent_id = values.get('parent_id') || null;
    if (editor.kind === 'table') {
      const {columns, rows} = editor.content;
      editor.content = {
        columns:columns.map((_, column) => values.get('column-'+column)),
        rows:rows.map((row, rowIndex) => columns.map((_, columnIndex) => {
          const previous = row[columnIndex];
          const value = values.get('cell-'+rowIndex+'-'+columnIndex);
          return value === String(previous ?? '') ? previous : value;
        })),
      };
    } else if (editor.kind === 'data') {
      editor.rawContent = values.get('content');
    } else if (editor.kind !== 'folder') {
      editor.content = values.get('content');
    }
  }

  function moveInsertion(action, index) {
    readEditor(main.querySelector('[data-fxk-form="save"]'));
    const {columns, rows} = editor.content;
    switch (action) {
      case 'add-row': rows.push(columns.map(() => '')); break;
      case 'add-column': columns.push(''); for (const row of rows) row.push(''); break;
      case 'remove-row': rows.splice(index, 1); break;
      case 'remove-column': columns.splice(index, 1); for (const row of rows) row.splice(index, 1); break;
    }
    render();
  }

  dialog.addEventListener('click', event => {
    const control = event.target.closest('button[data-fxk]');
    if (!control) return;
    const {fxk:action, id} = control.dataset;
    if (action === 'close') { dialog.close(); return; }
    if (busy) return;
    tell('');
    switch (action) {
      case 'retry': void run(refresh); break;
      case 'toggle': {
        if (editor) readEditor(main.querySelector('[data-fxk-form="save"]'));
        if (expanded.has(id)) expanded.delete(id);
        else expanded.add(id);
        render();
        Array.from(main.querySelectorAll('[data-fxk="toggle"]')).find(node => node.dataset.id === id)?.focus();
        break;
      }
      case 'open':
        void run(async () => {
          const response = await request('/item?id='+encodeURIComponent(id));
          current = response.node;
          editor = null;
          if (current.kind === 'folder') expanded.add(id);
        });
        break;
      case 'new':
        editor = {title:'', kind:'document', content:'', parent_id:defaultParent()};
        render();
        main.querySelector('[name="title"]').focus();
        break;
      case 'import': main.querySelector('[name="file"]')?.click(); break;
      case 'edit':
        editor = structuredClone(current);
        render();
        main.querySelector('[name="title"]').focus();
        break;
      case 'cancel': editor = null; render(); break;
      case 'delete': {
        const recursive = current.kind === 'folder' && Boolean(children.get(current.id)?.length);
        const question = recursive ? t('删除此文件夹和其中的全部资料？', 'Delete this folder and all of its materials?') :
          t('删除这项资料？', 'Delete this material?');
        if (window.confirm(question)) void run(async () => {
          await request('/delete', {id:current.id, recursive});
          current = null;
          await refresh();
        }, {message:t('已删除资料。', 'Material deleted.')});
        break;
      }
      case 'lock':
        void run(async () => { await request('/lock', {}); await refresh(); });
        break;
      case 'embedding': editor = null; view = 'embedding'; render(); break;
      case 'search': checks.clear(); query = ''; result = null; editor = null; view = 'search'; render(); break;
      case 'back': view = 'library'; result = null; render(); break;
      case 'select': {
        const chosen = Array.from(checks).filter(id => byId.has(id));
        dialog.close();
        onSelect?.(chosen);
        break;
      }
      case 'add-row': case 'remove-row': case 'add-column': case 'remove-column':
        moveInsertion(action, Number(id));
        break;
    }
  });

  dialog.addEventListener('change', event => {
    const field = event.target;
    if (field.name === 'provider') {
      field.form.elements.base_url.placeholder = 'http://127.0.0.1:11434'+(field.value === 'ollama' ? '' : '/v1');
    }
    if (field.name === 'scope') {
      if (field.checked) checks.add(field.value);
      else checks.delete(field.value);
      result = null;
      main.querySelector('.fxk-matches')?.remove();
      main.querySelector('.fxk-count').textContent = t('已选择 '+checks.size+' 项', checks.size+' selected');
    }
    if (field.name === 'kind') {
      readEditor(field.form);
      editor.kind = field.value;
      editor.content = blankContent(editor.kind);
      delete editor.rawContent;
      render();
      main.querySelector('[name="kind"]').focus();
    }
    if (field.name === 'file' && field.files[0]) {
      const file = field.files[0];
      field.value = '';
      void run(async () => {
        if (file.size > 8 * 1024 * 1024) throw new Error(t('资料文件不能超过 8 MiB。', 'Material files may not exceed 8 MiB.'));
        const parent_id = defaultParent();
        const response = await request('/import', {filename:file.name, data:await fileData(file), parent_id});
        current = response.node;
        editor = null;
        if (parent_id) expanded.add(parent_id);
        await refresh();
      }, {message:t('已导入文档。', 'Document imported.')});
    }
  });

  dialog.addEventListener('input', event => {
    if (event.target.name === 'query') query = event.target.value;
  });

  dialog.addEventListener('submit', event => {
    event.preventDefault();
    const form = event.target;
    const values = new FormData(form);
    const operation = form.dataset.fxkForm;
    if (operation === 'initialize' || operation === 'unlock') {
      const password = values.get('password');
      if (operation === 'initialize' && password !== values.get('confirm')) {
        tell(t('两次输入的密码不一致。', 'The passwords do not match.'), true);
        return;
      }
      void run(async () => { await request('/'+operation, {password}); await refresh(); });
    }
    if (operation === 'save') {
      readEditor(form);
      void run(async () => {
        const {rawContent, ...node} = editor;
        if (node.kind === 'data') {
          try { node.content = JSON.parse(rawContent); }
          catch { throw new Error(t('数据内容需要是有效的 JSON 对象。', 'Enter a valid JSON object.')); }
          if (node.content === null || Array.isArray(node.content) || typeof node.content !== 'object') {
            throw new Error(t('数据内容需要是 JSON 对象。', 'Enter a JSON object.'));
          }
        }
        const response = await request('/save', {node});
        current = response.node;
        editor = null;
        if (node.parent_id) expanded.add(node.parent_id);
        await refresh();
      }, {message:t('已保存资料。', 'Material saved.')});
    }
    if (operation === 'embedding') {
      void run(async () => {
        await request('/embedding', {base_url:values.get('base_url').trim(),
          model:values.get('model').trim(), provider:values.get('provider')});
        await refresh();
        view = 'library';
      }, {message:t('已保存检索设置。', 'Search settings saved.')});
    }
    if (operation === 'search') {
      query = values.get('query').trim();
      if (!checks.size) { tell(t('请先勾选要检索的资料。', 'Select materials to search first.'), true); return; }
      void run(async () => { result = await request('/search', {query, ids:Array.from(checks)}); });
    }
  });

  const accountChanged = event => {
    if (Object.hasOwn(event.detail || {}, 'account') && event.detail.account?.id !== accountId) dialog.close();
  };
  window.addEventListener('formalex-settings', accountChanged);
  dialog.addEventListener('close', () => {
    window.removeEventListener('formalex-settings', accountChanged);
    dialog.remove();
    before?.focus();
  }, {once:true});
  render();
  dialog.showModal();
  void run(refresh).then(() => main.querySelector('[name="password"]')?.focus());
  return dialog;
}
