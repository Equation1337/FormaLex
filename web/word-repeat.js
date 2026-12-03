const maximumRows = 100;
const maximumItems = 200;
const maximumText = 4000;

export const isRepeatField = field => field?.kind === 'rows' || field?.kind === 'list';

function fieldsFrom(value) {
  try {
    const parsed = JSON.parse(value);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function listNodes(value) {
  return (Array.isArray(value) ? value : []).map(node => ({
    text: typeof node === 'string' ? node : String(node?.text ?? ''),
    children: listNodes(node?.children),
  }));
}

function repeatEntries(field, value) {
  const parsed = fieldsFrom(value);
  if (field.kind === 'list') return listNodes(parsed);
  return parsed.map(row => Object.fromEntries((field.columns || []).map(column =>
    [column, String(row?.[column] ?? '')])));
}

function pack(entries) {
  return entries.length ? JSON.stringify(entries) : '';
}

function countItems(entries) {
  return entries.reduce((count, node) => count + 1 + countItems(node.children), 0);
}

function maxDepth(field) {
  return Math.max(1, Math.min(9, field.levels?.length || 1));
}

function loc(entries, path) {
  if (!/^\d+(?:\.\d+)*$/.test(path || '')) return null;
  const route = path.split('.').map(Number);
  let siblings = entries;
  for (const index of route.slice(0, -1)) {
    siblings = siblings[index]?.children;
    if (!siblings) return null;
  }
  const index = route.at(-1);
  return siblings[index] ? {siblings, index, node: siblings[index], depth: route.length} : null;
}

export function mutateRepeatField(field, value, action, path = '') {
  const entries = repeatEntries(field, value);
  const limit = field.kind === 'rows' ? maximumRows : maximumItems;
  const count = field.kind === 'rows' ? entries.length : countItems(entries);
  const position = loc(entries, path);
  let focus = '';
  if (action === 'repeat-add' && count < limit) {
    focus = String(entries.length);
    entries.push(field.kind === 'rows' ? Object.fromEntries(field.columns.map(column => [column, ''])) :
      {text: '', children: []});
  } else if (action === 'repeat-remove' && position) {
    position.siblings.splice(position.index, 1);
  } else if (action === 'repeat-child' && field.kind === 'list' && position &&
      count < limit && position.depth < maxDepth(field)) {
    focus = path+'.'+position.node.children.length;
    position.node.children.push({text: '', children: []});
  } else {
    return {value, focus};
  }
  return {value: pack(entries), focus};
}

export function updateRepeatField(field, value, path, column, text) {
  const entries = repeatEntries(field, value);
  const position = loc(entries, path);
  if (!position) return value;
  if (field.kind === 'rows') {
    const key = field.columns[Number(column)];
    if (key === undefined) return value;
    position.node[key] = text;
  } else {
    position.node.text = text;
  }
  return pack(entries);
}

export function repeatReviewText(field, value) {
  if (!isRepeatField(field) || !value) return value;
  const entries = repeatEntries(field, value);
  if (field.kind === 'rows') return entries.map(row => field.columns.map(column => column+': '+row[column]).join(' · ')).join('\n');
  function nested(nodes, level = 0) {
    return nodes.flatMap((node, index) => ['  '.repeat(level)+(index+1)+'. '+node.text, ...nested(node.children, level+1)]);
  }
  return nested(entries).join('\n');
}

export function renderRepeatField(field, value, readonly, {t, escape, button}) {
  const entries = repeatEntries(field, value);
  const itemLimit = field.kind === 'rows' ? entries.length >= maximumRows : countItems(entries) >= maximumItems;
  const attribute = readonly ? ' readonly' : '';
  const input = (path, column, content, title) => '<input aria-label="'+escape(title)+'" data-repeat-path="'+path+
    '" data-repeat-column="'+column+'" maxlength="'+maximumText+'" value="'+escape(content)+'"'+attribute+'>';
  function renderList(nodes, parent = '', depth = 0) {
    return '<ol class="fxw-repeat-list">'+nodes.map((node, index) => {
      const path = parent ? parent+'.'+index : String(index);
      return '<li><div class="fxw-repeat-line">'+input(path, 0, node.text,
        t('列表项 '+path.split('.').map(value => Number(value)+1).join('.'), 'List item '+path.split('.').map(value => Number(value)+1).join('.')))+
        (readonly ? '' : '<div class="fxw-repeat-buttons">'+(depth+1 < maxDepth(field) ?
          button('repeat-child', t('添加子项','Add child'), 'plus', false, itemLimit, path) : '')+
          button('repeat-remove', t('移除此项','Remove item'), '', false, false, path)+'</div>')+'</div>'+
        (node.children.length ? renderList(node.children, path, depth+1) : '')+'</li>';
    }).join('')+'</ol>';
  }
  const records = field.kind === 'rows' ? entries.map((row, index) =>
    '<fieldset class="fxw-repeat-row"><legend>'+t('第 '+(index+1)+' 行','Row '+(index+1))+'</legend><div class="fxw-repeat-columns">'+
    field.columns.map((column, columnIndex) => '<label><span>'+escape(column)+'</span>'+
      input(String(index), columnIndex, row[column], column)+'</label>').join('')+'</div>'+
    (readonly ? '' : button('repeat-remove', t('移除此行','Remove row'), '', false, false, String(index)))+'</fieldset>').join('') :
    renderList(entries);
  return '<section class="fxw-repeat" id="fxw-repeat" aria-label="'+t('填写内容','Field value')+'">'+
    (!entries.length ? '<p>'+t('此处为空白。','This field is empty.')+'</p>' : records)+
    (readonly ? '' : button('repeat-add', field.kind === 'rows' ? t('添加表格行','Add table row') : t('添加列表项','Add list item'),
      'plus', false, itemLimit))+'</section>';
}
