const english = () => /^en/i.test(document.documentElement.lang);
const t = (zh, en) => english() ? en : zh;
const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]));
const shapes = {
  back: '<path d="m14 5-7 7 7 7"/>',
  text: '<path d="M4 5h16M4 10h16M4 15h12M4 20h8"/>',
  history: '<path d="M3 11a9 9 0 1 1 2 7M3 4v7h7m2-5v6l4 2"/>',
  review: '<path d="M20 11v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9m-7 7 3 3 9-9"/>',
  export: '<path d="M12 3v12m-4-4 4 4 4-4M4 15v5h16v-5"/>',
  pencil: '<path d="m15 5 4 4M5 15 16 4a2.8 2.8 0 0 1 4 4L9 19l-5 1z"/>',
  eye: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="2.6"/>',
  save: '<path d="M4 3h13l4 4v14H3V3zm3 0v7h10V3M7 21v-7h10v7"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
  file: '<path d="M5 3h10l4 4v14H5zM14 3v5h5M8 13h8m-8 4h6"/>',
  version: '<circle cx="6" cy="6" r="2"/><circle cx="6" cy="18" r="2"/><circle cx="18" cy="7" r="2"/><path d="M6 8v8m0-3h5a7 7 0 0 0 7-4"/>',
  reset: '<path d="M3 11a9 9 0 1 1 2 7M3 4v7h7"/>',
  note: '<path d="M4 4h16v13H9l-5 4zM8 8h8m-8 4h5"/>',
  speaker: '<path d="m3 9 4 0 5-4v14l-5-4H3zm13-1a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/>'
};
const icon = name => '<svg class="fxd-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + shapes[name] + '</svg>';
const stageName = stage => ({sources:t('资料准备','Sources'), writing:t('写作中','Writing'), review:t('待审核','In review'), approved:t('已定稿','Approved')})[stage] || stage;
const charCount = text => String(text || '').replace(/\s/gu,'').length.toLocaleString();
function date(value) {
  if (!value) return '';
  const stamp = new Date(typeof value === 'number' && value < 1e12 ? value * 1000 : value);
  return Number.isNaN(stamp.getTime()) ? '' : stamp.toLocaleString(english() ? 'en-US' : 'zh-CN',{month:'short', day:'numeric',hour:'2-digit',minute:'2-digit'});
}
function inline(value) {
  const tokens=/`([^`\n]+)`|\*\*([^*\n]+)\*\*|\*([^*\n]+)\*|\[([^\]\n]+)\]\((https?:\/\/[^\s<>)]+)\)/gi;
  const plain = text => esc(text).replace(/\[(S[1-9]\d*)\]/g,'<span class="fxd-cite">[$1]</span>');
  let html='', at=0;
  for(const match of value.matchAll(tokens)) {
    html+=plain(value.slice(at,match.index));
    if(match[1]) html+='<code>'+esc(match[1])+'</code>';
    else if(match[2]) html+='<strong>'+esc(match[2])+'</strong>';
    else if(match[3]) html+='<em>'+esc(match[3])+'</em>';
    else html+='<a href="'+esc(match[5])+'" target="_blank" rel="noopener noreferrer">'+esc(match[4])+'</a>';
    at=match.index+match[0].length;
  }
  return html+plain(value.slice(at));
}
export function markdown(content) {
  const lines = String(content || '').replace(/\r\n?/g,'\n').split('\n');
  const parts = [];
  const isBlock = s => /^(?:\s*$|#{1,6}\s|\s*(?:[-*+]\s|\d+[.)]\s)|>\s?|```|\s*---+\s*$)/.test(s);
  for (let i=0; i<lines.length;) {
    const line = lines[i++];
    if (!line.trim()) continue;
    if (line.startsWith('```')) {
      const block = [];
      while (i<lines.length && !lines[i].startsWith('```')) block.push(lines[i++]);
      if (i<lines.length) i++;
      parts.push('<pre><code>'+esc(block.join('\n'))+'</code></pre>'); continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.+)/);
    if (heading) { const level = heading[1].length; parts.push('<h'+level+'>'+inline(heading[2])+'</h'+level+'>'); continue; }
    if (/^\s*---+\s*$/.test(line)) { parts.push('<hr>'); continue; }
    if (/^>/.test(line)) { parts.push('<blockquote>'+inline(line.replace(/^>\s?/,''))+'</blockquote>'); continue; }
    const match = line.match(/^\s*([-*+]|\d+[.)])\s+(.+)/);
    if (match) {
      const ordered = /^\d/.test(match[1]), tag = ordered ? 'ol' : 'ul';
      const pattern = ordered ? /^\s*\d+[.)]\s+(.+)/ : /^\s*[-*+]\s+(.+)/;
      const items = [match[2]];
      while (i<lines.length && pattern.test(lines[i])) items.push(lines[i++].match(pattern)[1]);
      parts.push('<'+tag+'>'+items.map(item=>'<li>'+inline(item)+'</li>').join('')+'</'+tag+'>'); continue;
    }
    if (line.includes('|') && i<lines.length && /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(lines[i])) {
      const cells = row=>row.trim().replace(/^\||\|$/g,'').split('|').map(c=>inline(c.trim()));
      i++; const rows = [];
      while (i<lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(cells(lines[i++]));
      parts.push('<div class="fxd-table-wrap"><table><thead><tr>'+cells(line).map(c=>'<th>'+c+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(c=>'<td>'+c+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'); continue;
    }
    const paragraph = [line];
    while (i<lines.length && !isBlock(lines[i])) paragraph.push(lines[i++]);
    parts.push('<p>'+paragraph.map(inline).join('<br>')+'</p>');
  }
  return parts.join('');
}
// Trim unchanged boundaries and use unique shared tokens as anchors for large blocks.
function alignedDiff(a, b, add, matrixLimit) {
  function section(p,q,r,s,allowAnchors) {
    while (p<q && r<s && a[p]===b[r]) { add(' ',a[p++]); r++; }
    let suffix=0;
    while (p<q && r<s && a[q-1]===b[s-1]) { suffix++; q--; s--; }
    const width=s-r, height=q-p;
    if (width && height && width*height<=matrixLimit) {
      const stride=width+1, matrix=new Uint32Array((height+1)*stride);
      for (let i=height-1; i>=0; i--) {
        for (let j=width-1; j>=0; j--) {
          const k=i*stride+j;
          matrix[k]=a[p+i]===b[r+j] ? matrix[k+stride+1]+1 : Math.max(matrix[k+stride],matrix[k+1]);
        }
      }
      let i=0, j=0;
      while (i<height || j<width) {
        if (i<height && j<width && a[p+i]===b[r+j]) { add(' ',a[p+i++]); j++; }
        else if (i<height && (j===width || matrix[(i+1)*stride+j]>=matrix[i*stride+j+1])) add('-',a[p+i++]);
        else add('+',b[r+j++]);
      }
    } else if (width && height && allowAnchors) {
      const unique = new Map();
      for (let j=r;j<s;j++) unique.set(b[j],unique.has(b[j]) ? -1 : j);
      const seen=new Set(), duplicates=new Set();
      for(let i=p;i<q;i++) { if (seen.has(a[i])) duplicates.add(a[i]); seen.add(a[i]); }
      let x=p,y=r;
      for(let i=p;i<q;i++) {
        const j=unique.get(a[i]);
        if (j===undefined || j<y || duplicates.has(a[i])) continue;
        section(x,i,y,j,false); add(' ',a[i]); x=i+1; y=j+1;
      }
      section(x,q,y,s,false);
    } else {
      for(let i=p;i<q;i++) add('-',a[i]);
      for(let j=r;j<s;j++) add('+',b[j]);
    }
    for(let i=0;i<suffix;i++) add(' ',a[q+i]);
  }
  section(0,a.length,0,b.length,true);
}

function compareText(before, after) {
  const split = text => text ? text.replace(/\r\n?/g,'\n').split('\n') : [];
  const rows = [];
  let left = 0, right = 0;
  alignedDiff(split(before), split(after), (mark, text) => {
    if (mark !== '+') left++;
    if (mark !== '-') right++;
    rows.push({mark,text,a:mark === '+' ? '' : left,b:mark === '-' ? '' : right});
  }, 300000);
  return rows;
}

export function highlightReviewText(before, after) {
  if (before === after) return {beforeHtml:esc(before), afterHtml:esc(after)};
  const tokenize = text => String(text ?? '').match(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]|[\p{Script=Latin}\p{M}\p{N}_]+|[^\S\r\n]+|[\s\S]/gu) || [];
  const beforeChunks = [], afterChunks = [];
  const append = (chunks, changed, text) => {
    const last = chunks.at(-1);
    if (last?.changed === changed) last.text += text;
    else chunks.push({changed,text});
  };
  alignedDiff(tokenize(before), tokenize(after), (mark, text) => {
    if (mark !== '+') append(beforeChunks, mark === '-', text);
    if (mark !== '-') append(afterChunks, mark === '+', text);
  }, 46000);
  const render = (chunks, tag) => chunks.map(chunk => chunk.changed ?
    '<'+tag+'>'+esc(chunk.text)+'</'+tag+'>' : esc(chunk.text)).join('');
  return {beforeHtml:render(beforeChunks,'del'), afterHtml:render(afterChunks,'ins')};
}
const formats = [
  ['docx','Word','DOCX',()=>t('继续编辑或协作审阅','Edit and collaborate')],
  ['pdf','PDF','PDF',()=>t('固定版式，适合传阅与打印','Fixed layout for sharing and print')],
  ['tex','LaTeX','TEX',()=>t('排版源文件','Typesetting source')],
  ['md','Markdown','MD',()=>t('保留标题与文本标记','Portable structured text')],
  ['html','HTML','HTML',()=>t('可在浏览器中打开','Open in a web browser')],
  ['txt',()=>t('纯文本','Plain text'),'TXT',()=>t('通用文本文件','Universal text format')]
];
const tabItems = () => [['edit','text',t('文稿','Manuscript')], ['history','history',t('版本记录','Versions')], ['review','review',t('审核','Review')], ['export','export',t('导出','Export')]];
let openSession=null;
const interruptedEdits=new Map();
// The desktop host queries this before closing the WebView2 window.
window.formalexHasUnsavedChanges=()=>Boolean(openSession?.hasUnsavedChanges() || interruptedEdits.size);
export function openDocument(project,options={}) {
  if (!project?.id) return;
  const accountId=options.accountId || options.settings?.account?.id;
  if(!accountId) {
    // Callers outside the main workspace must resolve their local profile first.
    return fetch('/api/settings',{cache:'no-store'}).then(r=>r.ok?r.json():null).then(settings=>{
      if(!settings?.account?.id)return;
      const headers={'X-FormaLex-Account':settings.account.id};
      return fetch('/api/projects/'+encodeURIComponent(project.id),{cache:'no-store',headers})
        .then(r=>r.ok?r.json():null).then(fresh=>fresh&&openDocument(fresh,{...options,settings}));
    });
  }
  if (openSession && !openSession.close()) return;
  const initialTab = options.tab === 'versions' ? 'history' : options.tab;
  const state = { p:project, tab:tabItems().some(v=>v[0]===initialTab) ? initialTab : 'edit',
    mode:options.mode === 'edit' || !project.content ? 'edit' : 'read', text:project.content||'', base:project.content||'',
    busy:false, error:'', pollError:'', notice:'', conflict:false, timer:0, pollSerial:0, note:'', format:'docx',
    left:'', right:'', limit:240, changesOnly:false, config:options.settings||null, speaking:false, speechRun:0,
    baseVersion:project.versions?.at(-1)?.id||'', reviewedVersion:'',
    reviewBase:'', reviewComparison:null, reviewLimit:18, reviewFullOpen:null,
    cursorJob:project.job?.status==='running'?'':project.job?.id||'', cursorOffset:0 };
  const cacheKey=accountId+'/'+project.id;
  const pending=interruptedEdits.get(cacheKey);
  if(pending) {
    interruptedEdits.delete(cacheKey);
    state.note=pending.note;
    if(pending.text!==pending.base && pending.text!==state.text) {
      Object.assign(state,{text:pending.text,base:pending.base,baseVersion:pending.version,mode:'edit',tab:'edit'});
      state.conflict=project.content!==pending.base;
    }
    state.notice=t('已恢复此账号上次切换时留下的编辑。','Your edits from the previous account session have been recovered.');
  }
  const abort=new AbortController();
  const href = '/api/projects/'+encodeURIComponent(project.id);
  const dialog=document.createElement('dialog');
  dialog.className='fxd-dialog';
  dialog.setAttribute('aria-label',t('文稿与版本','Manuscript workspace'));
  document.body.append(dialog);
  const $=selector=>dialog.querySelector(selector);
  const versions=()=>Array.isArray(state.p.versions)?state.p.versions:[];
  const active=()=>state.p.job?.status==='running';
  const dirty=()=>state.text!==state.base;
  const hasUnsavedChanges=()=>dirty() || Boolean(state.note.trim());
  const selectedModel=()=>typeof options.modelOptions==='function' ? options.modelOptions() :
    state.config?.model?.baseUrl && state.config?.model?.model ? {} : null;
  const pluginOn=id=>(state.p.extension_ids?.plugins?.includes(id) ?? true)
    &&state.config?.plugins?.find(plugin=>plugin.id===id)?.enabled!==false;
  const button=(id,label,symbol,css='',disabled=false)=>'<button type="button" data-action="'+id+'" class="fxd-btn '+css+'"'+(disabled?' disabled':'')+'>'+(symbol?icon(symbol):'')+label+'</button>';
  const status=()=>active()?t('正在写作','Writing live'):dirty()?t('有未保存修改','Unsaved changes'):stageName(state.p.stage);
  function currentStatus() {
    if ($('.fxd-status')) $('.fxd-status').textContent=status();
    const marker=$('.fxd-state');
    if (marker) marker.dataset.stage=active()?'writing':dirty()?'unsaved':state.p.stage;
    const save=$('[data-action="save"]');
    if (save) save.disabled=state.busy || active() || !dirty() || !state.text.trim();
    if ($('.fxd-char')) $('.fxd-char').textContent=charCount(state.text)+' '+t('字','characters');
  }
  function makeShell() {
    const tabs=tabItems().map(([id,sym,label])=>
      '<button type="button" data-tab="'+id+'" aria-current="'+(state.tab===id?'page':'false')+'" class="'+
      (state.tab===id?'selected':'')+'">'+icon(sym)+label+'</button>').join('');
    dialog.innerHTML='<header class="fxd-header"><div class="fxd-crumb">'+
      button('close',t('返回项目','Back to project'),'back','fxd-back')+
      '<i aria-hidden="true"></i><span title="'+esc(state.p.title)+'">'+esc(state.p.title)+'</span></div>'+
      '<nav class="fxd-nav" aria-label="'+t('文稿工具','Document tools')+'">'+tabs+'</nav>'+
      '<div class="fxd-state"><i aria-hidden="true"></i><span class="fxd-status"></span></div></header>'+
      '<div class="fxd-banner" role="status" hidden></div><div class="fxd-scroll"><main class="fxd-main"></main></div>';
    currentStatus(); renderBody();
  }
  function banner() {
    const el=$('.fxd-banner');
    if (!el) return;
    const conflict=state.conflict?t('项目已有较新的文稿。可以先阅读最新稿，再决定是否另存当前修改。','The project has a newer draft. Review it before saving your changes.'):'';
    const failed=state.p.job?.status==='error' ? state.p.job.detail : '';
    el.hidden=!(state.error||state.pollError||state.notice||conflict||failed);
    el.className='fxd-banner '+(state.error||state.pollError||conflict||failed?'fxd-warn':'');
    el.textContent=state.error||state.pollError||conflict||failed||state.notice;
    if (conflict && !state.error) el.insertAdjacentHTML('beforeend', button('reload',t('读取最新稿','Load latest'),'reset','fxd-link'));
  }
  function meta() {
    const vs=versions();
    return '<div class="fxd-meta"><span class="fxd-char">'+charCount(state.text)+' '+t('字','characters')+'</span><i></i><span>'+t('版本 ','Version ')+(vs.length||'—')+'</span>'+(state.p.updated_at?'<i></i><span>'+esc(date(state.p.updated_at))+'</span>':'')+'</div>';
  }
  function h1(title,detail,actions='') {
    return '<div class="fxd-heading"><div><h1>'+esc(title)+'</h1>'+detail+'</div><div class="fxd-actions">'+actions+'</div></div>';
  }
  function empty(label,summary,symbol='file') {
    return '<div class="fxd-empty">'+icon(symbol)+'<h3>'+label+'</h3><p>'+summary+'</p></div>';
  }
  function article() {
    return state.text.trim()?'<article class="fxd-article">'+markdown(state.text)+'</article>':empty(t('文稿尚未开始','Your manuscript is empty'),t('切换到编辑模式，或回到项目向写作助手提出要求。','Start editing here or give the writing agent a brief in the project.'));
  }
  function editView() {
    const toggles='<div class="fxd-toggle"><button type="button" data-mode="read" aria-pressed="'+(state.mode==='read')+'">'+icon('eye')+t('阅读','Read')+'</button><button type="button" data-mode="edit" aria-pressed="'+(state.mode==='edit')+'"'+(active()?' disabled':'')+'>'+icon('pencil')+t('编辑','Edit')+'</button></div>';
    const listen=pluginOn('readAloud')&&state.mode==='read'&&state.text.trim()&&!active() ? button('speak',state.speaking?t('停止朗读','Stop reading'):t('朗读','Read aloud'),'speaker') : '';
    const controls=toggles+listen+button('save',t('保存版本','Save version'),'save','fxd-primary',state.busy||active()||!dirty()||!state.text.trim());
    const isEditing=state.mode==='edit'&&!active();
    const sectionTitle=isEditing?t('编辑文稿','Edit manuscript'):t('阅读文稿','Read manuscript');
    return h1(sectionTitle,meta(),controls)+'<div class="fxd-paper">'+(isEditing?'<textarea class="fxd-editor" spellcheck="true" aria-label="'+t('文稿正文','Manuscript text')+'" placeholder="'+t('从标题或第一段开始写作，支持 Markdown。','Start with a heading or a paragraph. Markdown is supported.')+'">'+esc(state.text)+'</textarea>':article())+'</div>';
  }
  function chooseVersions() {
    const vs=versions();
    if (!vs.some(v=>v.id===state.right)) state.right=vs.at(-1)?.id||'';
    if (!vs.some(v=>v.id===state.left) && state.left!=='@empty') state.left=vs.at(-2)?.id||'@empty';
  }
  function vLabel(v,index) { return 'v'+(index+1)+' · '+(v.label||t('保存版本','Saved version')); }
  function historyView() {
    const vs=versions(); chooseVersions();
    let head=h1(t('版本记录','Version history'),'<p>'+t('选择两个版本，逐行查看文稿变化。','Choose two revisions to compare their text line by line.')+'</p>');
    if(!vs.length) return head+'<div class="fxd-card">'+empty(t('还没有保存版本','No saved versions'),t('保存第一稿后，每次修订都会在这里留下可恢复的记录。','Save your first draft to start a recoverable revision history.'),'version')+'</div>';
    const left=vs.find(v=>v.id===state.left), right=vs.find(v=>v.id===state.right);
    const rows=compareText(left?.content||'',right.content||'');
    const additions=rows.filter(r=>r.mark==='+').length, removals=rows.filter(r=>r.mark==='-').length;
    const viewRows=state.changesOnly?rows.filter(r=>r.mark!==' '):rows;
    const select=(side,hash,first)=>'<label>'+ (side==='left'?t('对比基准','Base version'):t('目标版本','Compared version'))+'<select data-side="'+side+'">'+(first?'<option value="@empty" '+(hash==='@empty'?'selected':'')+'>'+t('空白文稿','Empty document')+'</option>':'')+vs.map((v,i)=>'<option value="'+esc(v.id)+'" '+(v.id===hash?'selected':'')+'>'+esc(vLabel(v,i))+'</option>').join('')+'</select></label>';
    const cards=vs.map((v,i)=>({v,i})).reverse().map(({v,i})=>'<button type="button" data-version="'+esc(v.id)+'" class="fxd-commit '+(state.right===v.id?'selected':'')+'"><span class="fxd-commit-dot"></span><div><small>v'+(i+1)+' · '+esc(date(v.created_at))+'</small><strong>'+esc(v.label||t('保存版本','Saved version'))+'</strong></div></button>').join('');
    const diff=rows.length?'<div class="fxd-diff">'+viewRows.slice(0,state.limit).map(row=>'<div class="fxd-line '+(row.mark==='+'?'added':row.mark==='-'?'removed':'')+'"><span>'+row.a+'</span><span>'+row.b+'</span><b>'+row.mark+'</b><code>'+esc(row.text||' ')+'</code></div>').join('')+'</div>':'';
    return head+'<div class="fxd-history"><aside class="fxd-commits"><h2>'+t('全部版本','All revisions')+' <span>'+vs.length+'</span></h2>'+cards+'</aside><section class="fxd-card fxd-comparison"><div class="fxd-selects">'+select('left',state.left,true)+icon('arrow')+select('right',state.right,false)+'</div><div class="fxd-difftools"><div class="fxd-stats"><span>+'+additions+'</span><span>−'+removals+'</span></div><label><input type="checkbox" data-field="changes" '+(state.changesOnly?'checked':'')+'> '+t('只看改动','Changes only')+'</label></div>'+(!viewRows.length?'<p class="fxd-nochange">'+t('两个版本的正文一致。','Both versions contain the same text.')+'</p>':diff)+(viewRows.length>state.limit?button('more',t('显示更多行','Show more lines'),null,'fxd-more'):'')+'<div class="fxd-cardfooter">'+button('restore',t('恢复为新版本','Restore as new version'),'reset','',active()||state.busy)+'</div></section></div>';
  }
  function reviewBaseline() {
    const earlier=versions().slice(0,-1);
    return earlier.find(v=>v.id===state.reviewBase) || earlier.at(-1);
  }
  function currentComparison() {
    const comparison=state.reviewComparison;
    return comparison && comparison.base===reviewBaseline()?.id && comparison.head===versions().at(-1)?.id ?
      comparison : null;
  }
  function canReviewCurrent() {
    return Boolean(state.text.trim()) && !active() && !state.busy && !state.p.archived;
  }
  function canApproveCurrent() {
    return canReviewCurrent() && (dirty() || !reviewBaseline() || Boolean(currentComparison()?.result));
  }
  function reviewChangeCard(part) {
    const labels={
      added:t('新增','Added'), removed:t('移除','Removed'), modified:t('修改','Modified'), review:t('审核状态','Review status'),
    };
    const {beforeHtml,afterHtml}=highlightReviewText(part.before,part.after);
    const preview=(side,title,html)=>'<section class="fxd-review-side '+side+'"><h3>'+title+'</h3>'+
      (html?'<div class="fxd-review-preview" tabindex="0">'+html+'</div>':
        '<p class="fxd-review-absent">'+t('没有这部分内容','No content here')+'</p>')+'</section>';
    const useLabel=part.change==='added'?t('移除此处新增内容','Remove this addition'):
      part.change==='removed'?t('恢复旧版此处','Restore this passage'):t('替换为旧版此处','Use the earlier text');
    const label=esc(part.label || t('正文片段','Manuscript passage'));
    const tag=Object.hasOwn(labels,part.change)?part.change:'modified';
    const apply=part.can_apply?'<button type="button" class="fxd-btn fxd-use-earlier" data-action="apply-review" data-review-part="'+esc(part.id)+
      '" aria-label="'+esc(useLabel+' · '+(part.label||''))+'"'+(dirty()||active()||state.busy||state.p.archived?' disabled':'')+
      '>'+icon('reset')+useLabel+'</button>':'';
    return '<article class="fxd-review-change"><header><strong>'+label+'</strong><span class="fxd-delta-badge" data-change="'+tag+'">'+
      labels[tag]+'</span>'+apply+'</header><div class="fxd-review-sides">'+preview('before',t('− 旧版','− Earlier'),beforeHtml)+
      preview('after',t('+ 当前稿','+ Current'),afterHtml)+'</div></article>';
  }
  function reviewComparisonView() {
    const title='<h2 id="fxd-review-diff-title">'+t('版本差异','Version changes')+'</h2>';
    const base=reviewBaseline(), comparison=currentComparison();
    const status=(message,role='status')=>'<p class="fxd-review-status" role="'+role+'">'+message+'</p>';
    if (!base) return title+status(t('当前是首稿，可直接阅读下方全文。','This is the first draft. Review the full manuscript below.'));
    const vs=versions();
    const options=vs.slice(0,-1).map((v,i)=>'<option value="'+esc(v.id)+'"'+(v.id===base.id?' selected':'')+'>'+
      esc(vLabel(v,i))+'</option>').reverse().join('');
    const bar='<div class="fxd-review-comparehead">'+title+
      '<label>'+t('与旧版对比','Compare with')+'<select data-review-base'+(state.busy?' disabled':'')+'>'+options+'</select></label></div>';
    const current='<p class="fxd-review-version">'+esc(t('当前稿','Current draft')+' · '+vLabel(vs.at(-1),vs.length-1))+'</p>';
    if (active()) return bar+current+status(t('新版正在生成，完成后显示差异。','Changes will appear when this draft finishes.'));
    if (dirty()) return bar+current+status(t('先保存手动编辑，再对比或替换其中一处。','Save your edits to compare or replace a passage.'));
    if (comparison?.error) return bar+current+status(esc(comparison.error),'alert')+
      button('retry-review',t('重试对比','Retry comparison'),'reset');
    const parts=comparison?.result?.parts;
    if (!parts) return bar+current+status(t('正在对比版本…','Comparing versions…'));
    if (!parts.length) return bar+current+status(t('这两个版本的正文一致。','The manuscript text is identical in both versions.'));
    return bar+current+status(t('发现 '+parts.length+' 处差异','Changes in '+parts.length+' passages'))+
      '<div class="fxd-review-changes">'+parts.slice(0,state.reviewLimit).map(reviewChangeCard).join('')+'</div>'+
      (parts.length>state.reviewLimit?button('more-review',t('显示更多差异','Show more changes'),null,'fxd-more'):'');
  }
  function redrawReviewComparison() {
    const panel=$('.fxd-review-comparison');
    if (!panel) return;
    const focused=document.activeElement?.matches('[data-review-base]');
    const scroller=$('.fxd-scroll'), scroll=scroller.scrollTop;
    panel.innerHTML=reviewComparisonView();
    if (focused) panel.querySelector('[data-review-base]')?.focus({preventScroll:true});
    scroller.scrollTop=scroll;
    const approval=$('[data-action="approve"]');
    if (approval) approval.disabled=!canApproveCurrent();
  }
  function loadReviewComparison() {
    const base=reviewBaseline();
    if (state.tab!=='review'||!base||active()||dirty()||currentComparison()) return;
    const head=versions().at(-1).id;
    const loading={base:base.id,head};
    state.reviewComparison=loading;
    const query=new URLSearchParams({base:base.id,expected_version:head});
    void request('/review?'+query).then(result=>{
      if (result?.current_version!==head || result.base_version!==base.id || !Array.isArray(result.parts)) {
        throw new Error(t('文稿版本已变化，请重新对比。','The manuscript changed. Compare again.'));
      }
      loading.result=result;
    }).catch(error=>{loading.error=error.message||String(error);}).finally(()=>{
      if (dialog.isConnected && state.tab==='review' && currentComparison()===loading) redrawReviewComparison();
    });
  }
  function reviewView() {
    state.reviewedVersion=versions().at(-1)?.id||'';
    const approved=state.p.stage==='approved'&&!dirty();
    const header=h1(t('审核文稿','Review manuscript'),meta(),button('jump-review',t('审核决定','Review decision'),'arrow','fxd-review-jump'));
    const modelHint=!selectedModel() ? '<p class="fxd-rulehint">'+
      t('请先添加或选择一个模型。','Add or select a model first.')+'</p>'+
      (options.onModelSettings?button('model-settings',t('模型设置','Model settings'),'settings'):'') : '';
    const sources=state.p.sources||[];
    const refs=sources.length?'<details class="fxd-refpanel"><summary>'+t('核对参考资料','Check sources')+' ('+sources.length+')</summary>'+sources.map((s,i)=>'<details data-ref-index="'+i+'"><summary>'+esc((s.ref?'['+s.ref+'] ':'')+s.name)+'</summary><pre></pre></details>').join('')+'</details>':'';
    const decision=approved ? button('toexport',t('导出终稿','Export final'),'export','fxd-primary') : button('approve',t('通过并定稿','Approve manuscript'),'check','fxd-primary',!canApproveCurrent());
    const help=approved?t('此版本可导出为终稿。下一次修改会重新进入审核。','This version is ready to export. Further edits will start a new review.'):t('核对正文与引用后确认定稿，或写下修改意见交回写作助手。','Check the text and citations, then approve it or send specific revision feedback.');
    const tools='<aside class="fxd-card fxd-reviewtools" tabindex="-1"><h2>'+icon(approved?'check':'review')+(approved?t('终稿已通过','Finalized'):t('审核决定','Review decision'))+'</h2><p>'+help+'</p>'+decision
      +'<hr><label for="fxd-note">'+t('修改意见','Revision feedback')+'</label><textarea id="fxd-note" class="fxd-feedback" rows="5" placeholder="'+t('指出需要修改的段落、原因或具体要求…','Identify passages to change and explain your requirements…')+'">'+esc(state.note)+'</textarea>'
      +modelHint+button('revise',t('退回重改','Request revision'),'reset','',!canReviewCurrent()||!state.note.trim())+refs+'</aside>';
    const showFull=state.reviewFullOpen ?? !reviewBaseline();
    return header+'<div class="fxd-review"><div class="fxd-review-main"><section class="fxd-card fxd-review-comparison" aria-labelledby="fxd-review-diff-title">'+
      reviewComparisonView()+'</section><details class="fxd-paper fxd-review-full"'+(showFull?' open':'')+'><summary>'+
      t('查看全文','Read full manuscript')+'</summary>'+article()+'</details></div>'+tools+'</div>';
  }
  function exportView() {
    const ready=state.p.stage==='approved'&&!dirty()&&!active();
    const formatsList=formats.filter(([id])=>id!=='tex'||pluginOn('latex')).map(([id,name,ext,describe])=>
      '<label class="fxd-format" data-format="'+id+'"><input type="radio" name="fxd-format" value="'+id+'" '+
      (id===state.format?'checked':'')+'><span class="fxd-formatmark" aria-hidden="true">'+ext+'</span>'+
      '<span><strong>'+esc(typeof name==='function'?name():name)+'</strong><small>'+describe()+'</small></span></label>').join('');
    const hint=ready?'':'<div class="fxd-exporthint">'+icon('review')+t('定稿后即可导出。','Approve this manuscript to export it.')+
      button('toreview',t('前往审核','Open review'),null,'fxd-link')+'</div>';
    const sample=state.text.trim().slice(0,1400);
    const preview='<div class="fxd-sample" inert aria-hidden="true"><div class="fxd-minipaper">'+
      (sample?markdown(sample):'<h1>'+esc(state.p.title)+'</h1>')+'</div></div>';
    return h1(t('导出终稿','Export final manuscript'),'<p>'+t('选择交付格式，下载当前审核通过的版本。','Choose a file format to download the approved revision.')+'</p>')+
      '<section class="fxd-card fxd-exports">'+preview+'<div class="fxd-delivery"><div class="fxd-exporthead"><h2>'+
      esc(state.p.title)+'</h2>'+meta()+'</div>'+hint+'<fieldset><legend>'+t('文件格式','File format')+
      '</legend><div class="fxd-formatgrid">'+formatsList+'</div></fieldset><div class="fxd-cardfooter">'+
      button('download',t('下载终稿','Download final'),'export','fxd-primary',!ready||state.busy)+'</div></div></section>';
  }
  function renderBody() {
    const main=$('.fxd-main');
    main.className='fxd-main fxd-section-'+state.tab;
    main.innerHTML=({edit:editView, history:historyView, review:reviewView, export:exportView})[state.tab]();
    currentStatus(); banner(); loadReviewComparison();
  }
  function go(tab) {
    stopReading();state.tab=tab; state.error=''; state.notice=''; makeShell();
    $('.fxd-nav button.selected')?.focus({preventScroll:true});
  }
  function update(data,broadcast=false,force=false) {
    const p=data?.project||data;
    if (!dialog.isConnected || !p?.id || p.id!==state.p.id) return;
    const original=state.p;
    const changed=p.content!==original.content || p.stage!==original.stage || p.updated_at!==original.updated_at || p.job?.status!==original.job?.status || p.versions?.length!==original.versions?.length;
    const hadChanges=dirty();
    state.p=p;
    if (force || !hadChanges) { state.base=p.content||''; state.text=state.base; state.baseVersion=versions().at(-1)?.id||''; state.conflict=false; }
    else if (p.content!==state.base) state.conflict=true;
    if (active()) state.mode='read';
    if (!active()) {state.cursorJob=p.job?.id||'';state.cursorOffset=0;}
    else if(force) {state.cursorJob='';state.cursorOffset=0;}
    if (broadcast) window.dispatchEvent(new CustomEvent('formalex-project',{detail:p}));
    if (!changed && !force) return;
    const editingFocus=$('.fxd-editor')===document.activeElement;
    if (!force && editingFocus && !active() && hadChanges) {currentStatus();banner();}
    else {
      const scroll=$('.fxd-scroll').scrollTop;
      const note=$('#fxd-note');
      const selection=note===document.activeElement?[note.selectionStart,note.selectionEnd]:null;
      renderBody();
      if (selection && $('#fxd-note')) {
        $('#fxd-note').focus({preventScroll:true}); $('#fxd-note').setSelectionRange(...selection);
      }
      $('.fxd-scroll').scrollTop=scroll;
    }
  }
  async function accountFetch(url,body) {
    const headers={'X-FormaLex-Account':accountId};
    const init={cache:'no-store',headers,signal:abort.signal};
    if(body!==undefined) {
      headers['Content-Type']='application/json';
      Object.assign(init,{method:'POST',body:JSON.stringify(body)});
    }
    const response=await fetch(url,init);
    if(response.ok)return response;
    let value={};
    try{value=await response.json();}catch{}
    if(value.code==='account_changed' && dialog.isConnected) {
      close(true);
      window.dispatchEvent(new CustomEvent('formalex-settings',{detail:{reason:'account-external'}}));
    }
    throw new Error(value.error?.message||value.error||value.detail||('HTTP '+response.status));
  }
  async function request(path='',body) {
    const response=await accountFetch(href+path,body);
    return response.json();
  }
  async function save() {
    if (!dirty()) return;
    if (state.conflict && !window.confirm(t('服务器上已有更新。将当前编辑内容另存为新版本？','A newer draft exists. Save your edits as another version?'))) throw new Error(t('已保留当前编辑内容。','Your current edits are preserved.'));
    const expected=state.conflict ? versions().at(-1)?.id||'' : state.baseVersion;
    update(await request('/draft',{content:state.text,label:t('手动修订','Manual edit'),expected_version:expected}),true,true);
  }
  function commitNotice(zh,en) {state.notice=t(zh,en);state.error='';}
  function stopReading() {
    if(!state.speaking) return;
    state.speechRun++;state.speaking=false;
    window.speechSynthesis?.cancel();
  }
  function speak() {
    if(state.speaking) {stopReading();renderBody();return;}
    if(!window.speechSynthesis || !window.SpeechSynthesisUtterance) {
      state.error=t('此浏览器没有可用的系统朗读服务。','This browser does not provide speech synthesis.');banner();return;
    }
    const text=$('.fxd-article')?.innerText || state.text;
    const chunks=text.match(/[^。！？.!?\n]{1,220}[。！？.!?]*|[。！？.!?]+/gu)||[];
    const synth=window.speechSynthesis;
    const voice=synth.getVoices().find(v=>v.voiceURI===state.config?.prefs?.voice);
    const run=++state.speechRun;
    state.speaking=true;state.error='';renderBody();
    let index=0;
    function next() {
      if(run!==state.speechRun || !dialog.isConnected) return;
      if(index===chunks.length) {state.speaking=false;if(state.tab==='edit')renderBody();return;}
      const utterance=new SpeechSynthesisUtterance(chunks[index++]);
      utterance.lang=voice?.lang || state.config?.prefs?.language || document.documentElement.lang;
      if(voice)utterance.voice=voice;
      utterance.onend=next;
      utterance.onerror=e=>{
        if(run!==state.speechRun)return;
        state.speaking=false;
        if(!['interrupted','canceled'].includes(e.error)) state.error=t('系统无法朗读当前文稿。请在设置中试听其他音色。','The system could not read this manuscript. Try another voice in Settings.');
        if(dialog.isConnected)renderBody();
      };
      synth.speak(utterance);
    }
    next();
  }
  async function download() {
    const query=new URLSearchParams({format:state.format,version:state.p.approved_version||versions().at(-1)?.id||''});
    const response=await accountFetch(href+'/export?'+query);
    const blob=await response.blob();
    if(!dialog.isConnected)return;
    const url=URL.createObjectURL(blob);
    const link=document.createElement('a');
    const disposition=response.headers.get('Content-Disposition')||'';
    const encoded=disposition.match(/filename\*=UTF-8''([^;]+)/i);
    let name=(state.p.title||'FormaLex')+'.'+state.format;
    if(encoded) { try{name=decodeURIComponent(encoded[1]);}catch{} }
    link.href=url;link.download=name.replace(/[\\/:*?"<>|]/g,'_');dialog.append(link);link.click();link.remove();
    setTimeout(()=>URL.revokeObjectURL(url),60000);
    commitNotice('终稿文件已生成。','Your final document is ready.');
  }
  async function act(action,partId) {
    if(state.busy)return;
    if(action==='close') { close();return; }
    if(action==='model-settings') {options.onModelSettings?.();return;}
    if(action==='speak') {speak();return;}
    if(action==='toexport') {go('export');return;}
    if(action==='toreview') {go('review');return;}
    if(action==='jump-review') {$('.fxd-reviewtools')?.focus();return;}
    if(action==='more') {state.limit+=360;renderBody();return;}
    if(action==='more-review') {state.reviewLimit+=18;redrawReviewComparison();return;}
    if(action==='retry-review') {state.reviewComparison=null;redrawReviewComparison();loadReviewComparison();return;}
    if(action==='reload') {
      if(window.confirm(t('读取项目中的最新文稿？当前未保存的编辑将被替换。','Load the latest manuscript and replace your unsaved edits?'))) update(state.p,false,true);
      return;
    }
    if(action==='restore'&&!window.confirm(dirty()?t('恢复所选版本并替换未保存的修改？','Restore the selected revision and replace unsaved edits?'):t('将所选文稿恢复为新版本并重新审核？','Restore the selected manuscript as a new revision for review?')))return;
    const comparison=currentComparison()?.result;
    if (action==='apply-review' && (dirty()||active()||state.p.archived||
        !comparison?.parts.some(part=>part.id===partId && part.can_apply))) return;
    state.busy=true;state.pollSerial++;state.error='';state.notice='';
    dialog.setAttribute('aria-busy','true');
    dialog.querySelectorAll('[data-action]').forEach(b=>b.disabled=true);
    try {
      if(action==='save') {await save();commitNotice('已保存为新版本。','Saved as a new version.');}
      else if(action==='approve') {
        const fromEdits=dirty(), reviewed=state.reviewedVersion;
        await save();
        const expected=fromEdits?state.baseVersion:reviewed;
        update(await request('/approve',{expected_version:expected}),true,true);
        commitNotice('审核已通过，可导出终稿。','Approved and ready to export.');
      }
      else if(action==='revise') {
        const instruction=state.note.trim(); if(!instruction) return;
        const chosen=selectedModel();
        if(!chosen) throw new Error(t('请先添加或选择一个模型。','Add or select a model first.'));
        await save();
        update(await request('/run',{instruction,revision:true,mode:'full',...chosen}),true,true);
        state.note='';state.mode='read';go('edit');commitNotice('已提交修改意见。','Revision feedback submitted.');
      } else if(action==='apply-review') {
        const revised=await request('/review/apply',{version_id:comparison.base_version,part_id:partId,expected_version:comparison.current_version});
        state.reviewBase=comparison.base_version;
        update(revised,true,true);
        commitNotice('已替换这处内容并保存为待审新版本。','This passage was replaced and saved as a new review draft.');
      } else if(action==='restore') {
        update(await request('/restore',{version_id:state.right}),true,true);
        state.right=versions().at(-1)?.id||'';state.left=versions().at(-2)?.id||'@empty';commitNotice('已恢复为新版本，原有记录可继续查看。','Restored as a new version. Your revision history is available.');
      } else if(action==='download') await download();
    } catch(error) {state.error=error.message||String(error);}
    finally {state.busy=false;dialog.removeAttribute('aria-busy');if(dialog.isConnected){makeShell();schedulePoll(active()?120:4500);}}
  }
  dialog.addEventListener('click',e=>{
    const el=e.target.closest('button'); if(!el||el.disabled||state.busy)return;
    if(el.dataset.tab) go(el.dataset.tab);
    else if(el.dataset.mode) {stopReading();state.mode=el.dataset.mode;renderBody();if(state.mode==='edit')$('.fxd-editor')?.focus();}
    else if(el.dataset.version) {
      state.right=el.dataset.version;
      const vs=versions(), i=vs.findIndex(v=>v.id===state.right);
      state.left=vs[i]?.parent||vs[i-1]?.id||'@empty';state.limit=240;renderBody();
    } else if(el.dataset.action) void act(el.dataset.action,el.dataset.reviewPart);
  });
  dialog.addEventListener('input',e=>{
    if(e.target.matches('.fxd-editor')) {state.text=e.target.value;state.notice='';currentStatus();banner();}
    if(e.target.matches('#fxd-note')) {state.note=e.target.value;$('[data-action="revise"]').disabled=!canReviewCurrent()||!state.note.trim();}
  });
  dialog.addEventListener('change',e=>{
    if(e.target.dataset.side) {state[e.target.dataset.side]=e.target.value;state.limit=240;renderBody();}
    if(Object.hasOwn(e.target.dataset,'reviewBase')) {
      state.reviewBase=e.target.value;state.reviewLimit=18;
      redrawReviewComparison();loadReviewComparison();
    }
    if(e.target.dataset.field==='changes') {state.changesOnly=e.target.checked;state.limit=240;renderBody();}
    if(e.target.name==='fxd-format') state.format=e.target.value;
  });
  dialog.addEventListener('toggle',e=>{
    const item=e.target;
    if(item.matches('details.fxd-review-full')) {state.reviewFullOpen=item.open;return;}
    if(!item.open || !item.matches('details[data-ref-index]')) return;
    const source=state.p.sources[Number(item.dataset.refIndex)], pre=item.querySelector('pre');
    if(source && !pre.textContent) pre.textContent=source.text||source.summary||'';
  },true);
  dialog.addEventListener('keydown',e=>{
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();if(dirty()&&state.text.trim()&&!active())void act('save');}
  });
  function unload(e) {if(hasUnsavedChanges()){e.preventDefault();e.returnValue='';}}
  function close(accountChanged=false) {
    if(!accountChanged && state.busy)return false;
    if(hasUnsavedChanges()) {
      if(accountChanged) interruptedEdits.set(cacheKey,{text:state.text,base:state.base,version:state.baseVersion,note:state.note});
      else if(!window.confirm(t('关闭工作台并放弃未保存的修改或审核意见？','Close the workspace and discard unsaved edits or feedback?'))) return false;
    }
    abort.abort();stopReading();clearTimeout(state.timer);state.pollSerial++;window.removeEventListener('beforeunload',unload);
    window.removeEventListener('formalex-settings',settingsChanged);
    dialog.close();dialog.remove();openSession=null;
    if(!accountChanged && typeof options.onClose==='function')options.onClose(state.p);
    return true;
  }
  function settingsChanged(e) {
    const config=e.detail;
    if(!config || !('account' in config))return;
    if(config.account?.id!==accountId) {close(true);return;}
    state.config=config;
    if(!pluginOn('readAloud')) stopReading();
    if(state.format==='tex' && !pluginOn('latex')) state.format='docx';
    if(!dialog.querySelector('textarea:focus')) makeShell();
  }
  function schedulePoll(delay) {
    clearTimeout(state.timer);
    if(dialog.isConnected) state.timer=setTimeout(poll,delay);
  }
  async function poll() {
    if(!dialog.isConnected)return;
    const mark=state.busy||document.hidden?state.pollSerial:++state.pollSerial;
    if(!state.busy&&!document.hidden) {
      const current=()=>dialog.isConnected && mark===state.pollSerial && !state.busy;
      try {
        const query=new URLSearchParams({job:state.cursorJob,offset:String(state.cursorOffset)});
        const live=await request('/live?'+query);
        if(current()) {
          if(state.pollError){state.pollError='';banner();}
          const head=versions().at(-1)?.id||'';
          const running=live.job?.status==='running';
          const needsFull=live.head!==head || (!running && (active() || live.job?.id!==state.p.job?.id ||
            live.stage!==state.p.stage || live.updated_at!==state.p.updated_at));
          if(needsFull) {
            const fresh=await request();
            if(current()) {state.cursorJob='';state.cursorOffset=0;update(fresh);}
          } else {
            state.cursorJob=live.job?.id||'';
            state.cursorOffset=live.offset;
            if(running) {
              const content=live.reset ? live.delta : (state.p.content||'')+(live.delta||'');
              update({...state.p,content,stage:live.stage,job:live.job,agents:live.agents,updated_at:live.updated_at});
            }
          }
        }
      }
      catch(error) {if(current()){state.pollError=error.message;banner();}}
    }
    if(mark===state.pollSerial) schedulePoll(active()?900:4500);
  }
  dialog.addEventListener('cancel',e=>{e.preventDefault();close();});
  window.addEventListener('beforeunload',unload);
  window.addEventListener('formalex-settings',settingsChanged);
  openSession={close,hasUnsavedChanges};
  makeShell();dialog.showModal();void poll();
  if(!state.config) accountFetch('/api/settings').then(r=>r.json()).then(config=>{
    if(!config || !dialog.isConnected)return;
    state.config=config;
    if(state.format==='tex' && !pluginOn('latex')) state.format='docx';
    if(!dialog.querySelector('textarea:focus')) renderBody();
  }).catch(()=>{});
  return openSession;
}
