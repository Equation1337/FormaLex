import {icon as I} from './icons.js';
import {openSettings} from './settings.js';
import {openDocument} from './document.js';

const $=s=>document.querySelector(s);
const searchShortcut=/Mac/i.test(navigator.userAgentData?.platform||navigator.platform||'')?'⌘ K':'Ctrl K';
const escapeHTML=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const E=escapeHTML;
const state={settings:{},projects:[],current:null,view:'home',tab:'chat',quota:null,search:'',scope:'active',busy:false};
const T=(zh,en)=>state.settings.prefs?.language==='en'?en:zh;
const stages=()=>({sources:T('整理资料','Gathering sources'),writing:T('撰写中','Writing'),review:T('待审核','In review'),approved:T('已定稿','Approved')});
const stageName=p=>stages()[p?.stage]||stages().sources;
const stagesOrder=['sources','writing','review','approved'];
const versions=p=>p.versions?.length??p.version_count??0;
const sourceCount=p=>p.sources?.length??p.source_count??0;
const isRunning=p=>p?.job?.status==='running';
const isDemo=p=>Array.isArray(p?.sources)&&p.sources.some(s=>s.text?.startsWith('示例')||s.text?.startsWith('这是示例'));
const purl=(action='',id=state.current?.id)=>'/api/projects/'+encodeURIComponent(id)+(action?'/'+action:'');
const b=(action,text,icon='',cls='btn',more='')=>'<button type="button" class="'+cls+'" data-act="'+action+'" '+more+'>'+(icon?I(icon,16):'')+text+'</button>';
const ib=(action,name,label)=>'<button class="iconbtn" title="'+E(label)+'" aria-label="'+E(label)+'" data-act="'+action+'">'+I(name,17)+'</button>';
const badge=p=>'<span class="status '+E(p.stage)+'">'+E(stageName(p))+'</span>';
const strip=s=>String(s??'').replace(/[#*_]/g,'');
let toastTimer, pollTimer, quotaTimer, refreshToken=0, modalClose=null;
function toast(s){const el=$('#toast');el.textContent=s;el.classList.add('on');clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.classList.remove('on'),3700)}
async function api(url,data){
 const headers={};
 if(state.settings.account?.id&&url!='/api/settings')headers['X-FormaLex-Account']=state.settings.account.id;
 if(data!==undefined)headers['Content-Type']='application/json';
 const resp=await fetch(url,{method:data===undefined?'GET':'POST',headers,body:data===undefined?undefined:JSON.stringify(data)});
 const out=await resp.json();
 if(!resp.ok)throw Object.assign(new Error(out.error||T('操作失败','Request failed')),{code:out.code,path:out.path});
 return out;
}
function prefs(){
 const p=state.settings.prefs||{};const dark=p.theme==='dark'||p.theme==='system'&&matchMedia('(prefers-color-scheme: dark)').matches;
 document.documentElement.dataset.theme=dark?'dark':'light';document.documentElement.dataset.accent=p.accent||'teal';
 document.documentElement.lang=p.language==='en'?'en':'zh-CN';document.documentElement.style.setProperty('--scale',String((Number(p.fontSize)||16)/16));
 document.title='FormaLex · '+T('写作工作台','Writing studio');
}
function nav(action,ico,title,active=false,count=''){return '<button class="navitem '+(active?'active':'')+'" data-act="'+action+'">'+I(ico,18)+'<span>'+title+'</span>'+(count!==''?'<span class="num">'+count+'</span>':'')+'</button>'}
function viewName(){return ({home:T('工作台','Overview'),projects:T('全部项目','All projects'),archive:T('项目归档','Archive'),history:T('版本历史','Version history'),project:state.current?.title})[state.view]||T('工作台','Overview')}
function sidebar() {
  const account = state.settings.account;
  const name = account?.name || T('未登录','Signed out');
  const model = state.settings.model;
  const quota = state.quota;
  const quotaLabel = quota?.available
    ? (quota.balances || [{amount:quota.balance,unit:quota.unit}]).map(v=>[v.amount,v.unit].join(' ')).join(' / ')
    : model?.baseUrl ? T('暂无额度数据','Unavailable') : T('未连接','Disconnected');
  const quotaDetail = [model?.model,quota?.message,quota?.updated_at ? new Date(quota.updated_at).toLocaleTimeString() : ''].filter(Boolean).join(' · ');
  $('#sidebar').innerHTML = `
    <button class="brand" data-act="home" aria-label="FormaLex">
      <img src="mark.svg" alt=""><span>FormaLex</span>
    </button>
    <nav aria-label="${T('工作空间','Workspace')}">
      <div class="navgroup">
        <p class="navlabel">${T('工作空间','Workspace')}</p>
        ${nav('home','grid',T('工作台','Overview'),state.view==='home')}
        ${nav('projects','folder',T('全部项目','All projects'),state.view==='projects'||state.view==='project',state.projects.filter(p=>!p.archived).length)}
        ${nav('archive','archive',T('项目归档','Archive'),state.view==='archive')}
      </div>
      <div class="navgroup">
        <p class="navlabel">${T('写作工具','Writing tools')}</p>
        ${nav('history','branch',T('版本历史','Version history'),state.view==='history')}
        ${nav('skills','layers',T('技能与插件','Skills & plugins'))}
        ${nav('settings','sliders',T('设置','Settings'))}
      </div>
    </nav>
    <div class="sidebottom">
      <div class="quota">
        <div class="quota-head"><span>${I('chip',16)}${T('模型额度','Model balance')}</span>${ib('quota','refresh',T('刷新额度','Refresh balance'))}</div>
        <div class="quota-val"><strong title="${E(quotaDetail)}">${E(quotaLabel)}</strong>
        <button class="quota-link" data-act="model" title="${E(model?.model||'')}">${model?.model?T('配置','Configure'):T('连接模型','Connect')}${I('arrowUp',12)}</button></div>
      </div>
      <div class="account"><button class="avatar" data-act="account" aria-label="${T('账号设置','Account settings')}">${I('feather',18)}</button><button class="identity" data-act="account"><strong>${E(name)}</strong><small>${T('个人工作空间','Personal workspace')}</small></button>${ib('account','down',T('切换账号','Switch account'))}</div>
    </div>`;
  $('#bar').innerHTML = `
    <div class="crumb"><button class="mobile-toggle iconbtn" aria-label="${T('菜单','Menu')}" data-act="menu">${I('menu')}</button>
      ${I('panel',15)}<span>${T('我的空间','Workspace')}</span><span class="slash">/</span><b>${E(viewName())}</b>
    </div>
    <div class="bar-end">
      <button class="quick-find" data-act="find" aria-label="${T('查找项目','Find project')}">${I('search',15)}<span>${T('查找项目','Find project')}</span><kbd>${searchShortcut}</kbd></button>
      <span class="local-dot"><i class="dot"></i>${T('本地运行','Local')}</span>
      ${ib('help','help',T('帮助与反馈','Help & feedback'))}
    </div>`;
}
const date=s=>{const d=new Date(s);if(!Number.isFinite(d.valueOf()))return '—';return new Intl.DateTimeFormat(state.settings.prefs?.language==='en'?'en-US':'zh-CN',{month:'short',day:'numeric'}).format(d)};
function head(title,sub,actions=''){return '<section class="pagehead"><div><h1>'+E(title)+'</h1><p>'+E(sub)+'</p></div>'+actions+'</section>'}
function empty(label,btn=''){return '<div class="empty">'+I('folder',26)+E(label)+(btn?'<div style="margin-top:12px">'+btn+'</div>':'')+'</div>'}
function typeText(k){return ({'研究综述':T('研究综述','Research review'),'设计研究':T('设计研究','Design research'),'访谈提纲':T('访谈提纲','Interview guide'),'写作项目':T('写作项目','Writing project'),'文章':T('文章','Article'),'研究报告':T('研究报告','Research report'),'论文':T('论文','Paper'),'其他':T('其他','Other')})[k]||k}
function projectStyle(p){return p.kind==='研究综述'?['book',0]:p.kind==='设计研究'?['box',2]:p.kind==='访谈提纲'?['mic',1]:['file',3]}
function table(rows,opts={}){
 if(!rows.length)return '<div class="card">'+empty(T('这里还没有项目','No projects here yet'),opts.new?b('new',T('新建项目','New project'),'plus'):'')+'</div>';
 const cols=[T('项目名称','Project'),T('项目类型','Type'),T('当前状态','Status'),T('最近修改','Last edited'),''];
 return '<div class="card tablecard"><table class="projecttable"><thead><tr>'+cols.map(t=>'<th>'+t+'</th>').join('')+'</tr></thead><tbody>'+rows.map(p=>{const [ico,c]=projectStyle(p);return '<tr class="item" data-project="'+E(p.id)+'"><td><button class="projecttitle" data-act="row" data-id="'+E(p.id)+'"><span class="tileico c'+c+'">'+I(ico,17)+'</span>'+E(p.title)+'</button></td><td>'+E(typeText(p.kind))+'</td><td>'+badge(p)+'</td><td>'+E(date(p.updated_at))+'</td><td class="last"><button class="iconbtn" data-act="row-menu" data-id="'+E(p.id)+'" aria-label="'+T('项目操作','Project actions')+'">'+I('more',16)+'</button></td></tr>'}).join('')+'</tbody></table></div>';
}
function hero(p) {
  if(!p) return `<section class="hero empty-hero"><img class="hero-art" src="folio-engraving.png" alt="">
    <div class="hero-copy"><h2>${T('开始一份新文稿','Start a manuscript')}</h2>
    <p>${T('建立项目后，即可导入资料和参考文献。','Create a project to import your sources and references.')}</p>
    <div class="hero-actions">${b('new',T('新建项目','New project'),'plus','btn paper-button')}</div></div></section>`;
  const cta = p.stage==='review'?T('继续审阅','Review draft'):p.stage==='approved'?T('导出终稿','Export final'):T('进入项目','Open project');
  return `<section class="hero">
    <img class="hero-art" src="folio-engraving.png" alt="" draggable="false">
    <div class="hero-copy"><div class="hero-kicker">${I('book',15)}${T('当前文稿','Current manuscript')}${isDemo(p)?`<span>${T('示例','Example')}</span>`:''}</div>
      <h2>${E(p.title)}</h2>
      <div class="meta"><span>${E(typeText(p.kind))}</span><i></i><span>${sourceCount(p)} ${T('份资料','sources')}</span>${versions(p)?`<i></i><span>${T('版本','Version')} ${versions(p)}</span>`:''}</div>
      <div class="hero-actions">${b('resume',cta+I('right',15),'','btn paper-button')}${b('open-project',T('项目详情','Project details')+I('chevron',13),'','hero-link')}</div>
    </div></section>`;
}
function workflow(p) {
  const idx = Math.max(0,stagesOrder.indexOf(p.stage));
  const steps = [[T('资料导入','Sources'),'files'],[T('协同撰写','Drafting'),'feather'],[T('内容审核','Review'),'scan'],[T('终稿导出','Export'),'download']];
  const phaseText = [sourceCount(p)?T('已收集','Collected'):T('待导入','Ready'),T('撰写中','Writing'),T('待审阅','In review'),T('可导出','Ready')];
  return `<section class="card workflow"><div class="card-head"><h2>${T('项目进度','Workflow')}</h2><span class="tally">${idx+1}<em>/</em>4</span></div>
    <div class="phase-list">${steps.map(([label,icon],i)=>{
      const done=i<idx, current=i===idx;
      const status=done?T('已完成','Complete'):current?phaseText[i]:T('待开始','Pending');
      return `<button class="phase ${done?'done':current?'current':''}" data-act="phase" data-index="${i}" ${current?'aria-current="step"':''}>
        <span class="phaseicon">${I(done?'check':icon,13)}</span><span class="phase-name">${label}</span><small>${status}</small></button>`;
    }).join('')}</div></section>`;
}
const roles=()=>[[T('资料分析','Source analyst'),'search',T('整理资料与文献','Sources and citations')],[T('大纲规划','Outliner'),'outline',T('组织文稿结构','Manuscript structure')],[T('正文撰写','Writer'),'feather',T('起草与修订','Drafting and revision')],[T('内容校审','Reviewer'),'shield',T('核对内容与引用','Content and references')]];
function usageText(p) {
  const input=p.usage?.prompt_tokens||0,output=p.usage?.completion_tokens||0;
  if(!input&&!output)return '';
  return `<div>${T('供应商累计用量','Reported token usage')} · ${T('输入','Input')} ${Number(input).toLocaleString()} / ${T('输出','Output')} ${Number(output).toLocaleString()} tokens</div>`;
}
function agents(p,full=false) {
  const states={idle:T('待命','Ready'),running:T('执行中','Working'),done:T('已完成','Done'),skipped:T('已跳过','Skipped'),error:T('需检查','Check')};
  return `<section class="team-card card ${full?'team-detail':'team-overview'}"><div class="card-head"><h2>${T('协作团队','Writing team')}</h2>
    ${full?`<span class="tally">${T('4 位成员','4 agents')}</span>`:b('skills',T('管理技能','Manage skills')+I('chevron',12),'','textbtn')}</div>
    <div class="agents">${roles().map(([name,icon,desc],i)=>{
      const agent=p?.agents?.[i];
      return `<div class="agent" title="${E(agent?.detail||desc)}"><span class="agent-icon c${i}">${I(icon,19)}</span>
        <div><strong>${name}</strong><small>${full||agent?.status==='running'?(states[agent?.status]||states.idle):desc}</small></div></div>`;
    }).join('')}</div>${full?`<div class="footnote">${E(p.job?.detail||'')}${usageText(p)}</div>`:''}</section>`;
}
function cover(p) {
  const name = p.kind==='设计研究'?'form':p.kind==='访谈提纲'?'voice':['研究综述','论文','研究报告'].includes(p.kind)?'garden':
    ['garden','form','voice'][[...p.id].reduce((sum,ch)=>sum+ch.charCodeAt(0),0)%3];
  return 'cover-'+name+'.png';
}
function projectShelf(rows) {
  if(!rows.length)return '';
  return `<div class="shelf">${rows.map(p=>`<article class="shelf-card">
    <button class="shelf-open" data-act="row" data-id="${E(p.id)}">
      <span class="jacket"><img src="${cover(p)}" alt="" draggable="false"></span>
      <span class="shelf-info"><small>${E(typeText(p.kind))}</small><strong>${E(p.title)}</strong>${badge(p)}</span>
    </button>
    <button class="shelf-menu iconbtn" data-act="row-menu" data-id="${E(p.id)}" aria-label="${T('项目操作','Project actions')}">${I('more',16)}</button>
    </article>`).join('')}</div>`;
}
function home() {
  const p=state.current, active=state.projects.filter(x=>!x.archived);
  const pending=active.filter(x=>x.stage==='review').length;
  const summary=T(`${active.length} 个在写项目，${pending} 篇文稿待审阅。`,`${active.length} active projects · ${pending} awaiting review`);
  return head(T('写作工作台','Writing studio'),summary,b('new',T('新建项目','New project'),'plus','btn primary'))+
    `<div class="desk-top ${p?'':'solo'}">${hero(p)}${p?workflow(p):''}</div>`+
    (active.length?`<div class="sectionhead"><h2>${T('最近项目','Recent projects')}</h2>${b('projects',T('查看全部','View all')+I('right',14),'','textbtn')}</div>${projectShelf(active.slice(0,3))}`:'')+
    agents(p);
}
function projectList(){
 const archive=state.view==='archive', history=state.view==='history';
 const rows=state.projects.filter(p=>(archive?p.archived:state.scope==='all'?true:!p.archived)&&(!history||versions(p)>0)&&p.title.toLowerCase().includes(state.search.toLowerCase()));
 return head(viewName(),archive?T('查看已归档项目，随时恢复到工作空间。','Restore archived projects to your workspace.'):history?T('选择项目，比较文稿快照或恢复历史版本。','Select a project to compare or restore manuscript versions.'):T('打开项目，继续对话、整理资料或审阅文稿。','Open a project to continue the discussion, manage sources, or review a draft.'),!archive&&!history?b('new',T('新建项目','New project'),'plus','btn primary'):'')+
 '<div class="toolbar"><label class="searchbox">'+I('search',16)+'<input id="list-search" value="'+E(state.search)+'" placeholder="'+T('搜索项目名称','Search projects')+'"></label>'+(!archive?'<select id="scope" style="width:auto"><option value="active">'+T('活动项目','Active projects')+'</option><option value="all" '+(state.scope==='all'?'selected':'')+'>'+T('包含已归档项目','Include archived')+'</option></select>':'')+'</div><div id="project-matches">'+table(rows,{new:!archive&&!history})+'</div>';
}
function sourceList(p){const ls=p.sources||[];return '<div class="card card-in"><div class="card-head"><h2>'+I('files')+T('项目资料','Project sources')+' <span class="tally">'+ls.length+'</span></h2>'+b('import',T('导入资料','Import sources'),'upload')+'</div>'+(!ls.length?empty(T('可导入资料文件、文献条目或粘贴文本。','Import documents and citations, or paste a note.')):ls.map(s=>'<div class="source"><span class="tileico c0">'+I('file',17)+'</span><div class="grow"><strong>'+E(s.name)+'</strong><small>'+E(s.ref||'')+' · '+E((s.summary||s.text||'').slice(0,90))+'</small></div><div class="source-actions">'+b('see-source',T('查看','View'),'','textbtn','data-id="'+E(s.id)+'"')+ib('delete-source','x',T('移除资料','Remove source')).replace('data-act=', 'data-id="'+E(s.id)+'" data-act=')+'</div></div>').join(''))+'</div>'}
function conversation(p){
 const run=isRunning(p),arch=p.archived;
 const msgs='<div class="msgs" id="messages">'+(p.messages.length?p.messages.map(m=>'<div class="msg '+(m.role==='user'?'user':'assistant')+'"><b>'+E(m.role==='user'?(state.settings.account?.name||T('我','You')):'FormaLex')+'</b>'+E(m.content)+'</div>').join(''):'<p class="info">'+T('写下文章目标、读者和篇幅，或先添加一条项目备注。','Describe the audience, goal, and length, or save a project note.')+'</p>')+'</div>';
 return '<div class="card card-in"><div class="card-head"><h2>'+I('chat')+T('项目对话','Project conversation')+'</h2><span class="tally">'+(state.settings.model?.model&&state.settings.model?.baseUrl?T('模型工作流','Model workflow'):T('本地起稿','Local drafting'))+'</span></div>'+msgs+(arch?'<div class="banner">'+T('恢复项目后可继续写作。','Restore this project to continue writing.')+'</div>':'<textarea id="brief" class="formarea" rows="4" maxlength="8000" placeholder="'+T('输入写作要求或本轮修改意见…','Enter your writing brief or revision instructions…')+'" '+(run?'disabled':'')+'>'+E(readBrief(p.id))+'</textarea><div class="actions">'+b('note',T('保存备注','Save note'),'chat','btn',' '+(run?'disabled':''))+b('run',run?T('执行中…','Working…'):p.content?T('按要求修改','Revise draft'):T('开始撰写','Start drafting'),'send','btn primary',' '+(run?'disabled':''))+'</div>')+'</div>';
}
function draftWidget(p){const speakable=state.settings.plugins?.find(q=>q.id==='readAloud')?.enabled!==false;return '<div class="card card-in"><div class="card-head"><h2>'+I('file')+T('实时文稿','Live manuscript')+'</h2><span class="tally">v'+versions(p)+'</span></div><div class="draftpreview" id="draft-live">'+(E(strip(p.content).slice(0,1750))||'<p class="info">'+T('开始撰写后，正文会在这里逐步显示。','The manuscript will appear here as it is written.')+'</p>')+'</div><div class="actions">'+(speakable&&p.content?ib('speak','sound',T('朗读 / 停止','Read aloud / stop')):'')+b('edit-doc',T('打开文稿','Open editor'), 'arrowUp','btn')+'</div></div>'}
function projectView(){
 const p=state.current;if(!p)return empty(T('项目不可用','Project unavailable'));
 const tabs=[['chat',T('项目工作区','Workspace')],['sources',T('资料与文献','Sources & references')+' ('+sourceCount(p)+')'],['history',T('版本比对','Version comparison')]];
 return head(p.title,p.description||T('项目工作区','Project workspace'),b('new',T('新建项目','New project'),'plus','btn'))+
 '<div class="banner"><span>'+badge(p)+' &nbsp;'+E(typeText(p.kind))+' &nbsp;·&nbsp; v'+versions(p)+(p.archived?' &nbsp;·&nbsp; '+T('已归档','Archived'):'')+'</span><div>'+b('toggle-archive',p.archived?T('恢复项目','Restore project'):T('归档项目','Archive project'),'archive','textbtn')+'</div></div>'+
 '<div class="tabs">'+tabs.map(([key,text])=>b('tab',text,'',state.tab===key?'sel':'','data-key="'+key+'"')).join('')+'</div>'+
 (state.tab==='sources'?sourceList(p):'<div class="projgrid"><div class="stack">'+conversation(p)+draftWidget(p)+'</div><div class="stack">'+workflow(p)+agents(p,true)+'<div class="card card-in"><div class="card-head"><h2>'+I('files')+T('资料与文献','Sources')+'</h2>'+b('import',T('导入','Import')+I('plus',13),'','textbtn')+'</div><div class="footnote">'+sourceCount(p)+' '+T('份资料 · 限此项目使用','sources · private to this project')+'</div></div></div></div>');
}
function render(){
 prefs();sidebar();document.body.classList.remove('navopen');$('.sidebackdrop')?.remove();
 if(!state.settings.account){$('#main').innerHTML='<section class="card card-in loginbox"><img src="mark.svg" alt=""><h1>FormaLex</h1><p class="info">'+T('选择本地账号，进入独立写作空间。','Choose a local account to enter your workspace.')+'</p><div class="actions" style="justify-content:center">'+b('account',T('选择账号','Choose account'),'','btn primary')+'</div></section>';return}
 $('#main').innerHTML=state.view==='home'?home():state.view==='project'?projectView():projectList();
}
function remember(p){if(p&&state.settings.account)localStorage.setItem('formalex-current-'+state.settings.account.id,p.id)}
function readBrief(id){return sessionStorage.getItem('formalex-brief-'+id)||''}
async function reload(preferred=null){
 const ticket=++refreshToken;
 if(!state.settings.account){state.projects=[];state.current=null;render();return}
 const projects=await api('/api/projects');if(ticket!==refreshToken)return;
 const saved=localStorage.getItem('formalex-current-'+state.settings.account.id);
 const valid=(id,allowArchived=false)=>projects.find(x=>x.id===id&&(allowArchived||!x.archived));
 const p=valid(preferred,state.view==='project')||valid(saved)||projects.find(x=>!x.archived);
 const current=p?await api(purl('',p.id)):null;if(ticket!==refreshToken)return;
 state.projects=projects;state.current=current;render();
}
async function move(view,id){
 if(view!=='project'){state.search='';state.scope='active'}state.view=view;
 if(view==='project')state.tab='chat';
 await reload(id);scrollTo(0,0);
}
function dialog(title,body,setup,wide=false){
 if(modalClose)modalClose();
 const root=$('#modal-root');const previous=document.activeElement;
 root.innerHTML='<div class="ov"><section class="dialog '+(wide?'wide':'')+'" role="dialog" aria-modal="true" aria-labelledby="dlgtitle"><header><h2 id="dlgtitle">'+E(title)+'</h2><button class="iconbtn dlgclose" aria-label="'+T('关闭','Close')+'">'+I('x')+'</button></header>'+body+'<div class="errornote" role="alert" id="dlgerror"></div></section></div>';
 const close=()=>{root.innerHTML='';window.removeEventListener('keydown',keys);modalClose=null;previous?.focus?.()};
 const keys=e=>{if(e.key==='Escape')close();else if(e.key==='Tab'){const els=[...root.querySelectorAll('button:not([disabled]),input:not([type=hidden]),select,textarea')].filter(el=>el.offsetWidth);if(!els.length)return;if(e.shiftKey&&document.activeElement===els[0]){e.preventDefault();els.at(-1).focus()}else if(!e.shiftKey&&document.activeElement===els.at(-1)){e.preventDefault();els[0].focus()}}};
 modalClose=close;root.querySelector('.dlgclose').onclick=close;root.querySelector('.ov').onclick=e=>{if(e.target===e.currentTarget)close()};
 window.addEventListener('keydown',keys);
 const run=async(fn,button)=>{if(button)button.disabled=true;try{await fn()}catch(e){if($('#dlgerror'))$('#dlgerror').textContent=e.message;else toast(e.message)}finally{if(button?.isConnected)button.disabled=false}};
 setup?.(root,close,run);
 (root.querySelector('input:not([type=file]),textarea,select')||root.querySelector('.dlgclose'))?.focus();
}
function createDialog(existing=null){dialog(existing?T('编辑项目信息','Edit project details'):T('新建写作项目','New writing project'),
 '<form id="project-form"><label>'+T('项目名称','Project name')+'<input id="title" required maxlength="240" placeholder="'+T('例如：街区公共空间研究','e.g. A study of public space')+'"></label><label>'+T('项目类型','Project type')+'<select id="kind">'+['文章','研究综述','研究报告','论文','访谈提纲','其他'].map(v=>'<option value="'+v+'">'+typeText(v)+'</option>').join('')+'</select></label><label>'+T('项目说明（可选）','Description (optional)')+'<textarea rows="3" id="desc" maxlength="8000" placeholder="'+T('记录研究主题与写作目标','Describe your topic and goals')+'"></textarea></label><div class="actions"><button class="btn primary" type="submit">'+(existing?T('保存修改','Save changes'):T('创建项目','Create project'))+'</button></div></form>',(root,close,run)=>{
 if(existing){
  $('#title').value=existing.title;
  $('#desc').value=existing.description||'';
  if(!Array.from($('#kind').options).some(option=>option.value===existing.kind))$('#kind').add(new Option(typeText(existing.kind),existing.kind));
  $('#kind').value=existing.kind;
 }
 root.querySelector('form').onsubmit=e=>{e.preventDefault();run(async()=>{const p=await api(existing?purl('update',existing.id):'/api/projects',{title:$('#title').value.trim(),description:$('#desc').value.trim(),kind:$('#kind').value});close();if(!existing){remember(p);state.view='project';state.tab='sources'}await reload(existing?state.current?.id:p.id);scrollTo(0,0)},e.submitter)}
})}
const fileData=f=>new Promise((ok,fail)=>{const r=new FileReader;r.onerror=()=>fail(new Error(T('文件读取失败','File read failed')));r.onload=()=>ok(String(r.result).split(',')[1]);r.readAsDataURL(f)});
function importDialog(){
 const pid=state.current?.id;if(!pid)return;let files=[];
 dialog(T('导入资料与文献','Import sources and references'),
 '<div class="drop" id="dropbox" role="button" tabindex="0">'+I('upload',28)+'<b>'+T('选择文件或拖放到这里','Choose files or drop them here')+'</b><small class="info">PDF · DOCX · BibTeX · RIS · Markdown · TXT</small><input type="file" id="pick" hidden multiple accept=".txt,.md,.markdown,.tex,.bib,.bibtex,.ris,.json,.csv,.docx,.pdf,.html,.htm"></div><div id="picked" class="info"></div><label>'+T('或粘贴资料','Or paste a source')+'<input id="sname" maxlength="240" placeholder="'+T('资料名称','Source name')+'"><textarea rows="4" id="stext" placeholder="'+T('粘贴正文、笔记或参考文献条目…','Paste text, notes, or references…')+'"></textarea></label><div class="actions"><button id="imp-ok" class="btn primary">'+T('添加到项目','Add to project')+'</button></div>',(root,close,run)=>{
 const drop=$('#dropbox'),pick=$('#pick'),show=()=>$('#picked').textContent=files.map(f=>f.name).join(' · ');
 drop.onclick=e=>{if(e.target!==pick)pick.click()};drop.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();pick.click()}};pick.onchange=()=>{files=[...pick.files];show()};
 drop.ondragover=e=>{e.preventDefault();drop.classList.add('drag')};drop.ondragleave=()=>drop.classList.remove('drag');drop.ondrop=e=>{e.preventDefault();drop.classList.remove('drag');files=[...e.dataTransfer.files];show()};
 $('#imp-ok').onclick=e=>run(async()=>{const text=$('#stext').value.trim(),name=$('#sname').value.trim();if(!files.length&&!text)throw Error(T('请选择一个文件或粘贴资料。','Choose a file or paste a source.'));if(text&&!name)throw Error(T('请为粘贴的资料填写名称。','Enter a title for the pasted source.'));
 while(files.length){const f=files[0];if(f.size>20*1024*1024)throw Error(T('单个文件上限为 20 MiB。','Each file must be 20 MiB or smaller.'));await api(purl('sources',pid),{name:f.name,data:await fileData(f)});files.shift();show()}
 if(text)await api(purl('sources',pid),{name,text});close();state.view='project';state.tab='sources';await reload(pid);toast(T('资料已加入项目','Sources added'))},e.currentTarget)
 },true);
}
function confirmBox(title,message,perform){dialog(title,'<p class="docintro">'+E(message)+'</p><div class="actions"><button class="btn" id="cancel">'+T('取消','Cancel')+'</button><button class="btn primary" id="yes">'+T('确认','Confirm')+'</button></div>',(root,close,run)=>{$('#cancel').onclick=close;$('#yes').onclick=e=>run(async()=>{await perform();close()},e.currentTarget)})}
function openEditor(p,tab){if(!p)return;openDocument(p,{tab,settings:state.settings,accountId:state.settings.account?.id})}
async function getProject(id){return id===state.current?.id?state.current:await api(purl('',id))}
async function pickProject(id){const p=await getProject(id);remember(p);await move('project',p.id)}
async function refreshQuota(force=false){
 if(!state.settings.account)return;
 const account=state.settings.account.id;try{const q=await api('/api/quota'+(force?'?refresh=1':''));if(state.settings.account?.id!==account)return;state.quota=q;sidebar();if(force)toast(q.message||T('额度已刷新','Balance refreshed'))}catch(e){if(force)toast(e.message)}
}
async function changeArch(p){if(!p)return;const x=await api(purl('update',p.id),{archived:!p.archived});if(state.view==='project'&&x.archived)state.view='archive';await reload(!x.archived?x.id:null);toast(x.archived?T('项目已归档','Project archived'):T('项目已恢复','Project restored'))}
function rowMenu(button,id){document.querySelector('.menupop')?.remove();const m=document.createElement('div');m.className='menupop';const p=state.projects.find(x=>x.id===id);m.innerHTML=[['m-open',T('项目详情','Open project')],['m-vers',T('版本历史','Version history')],['m-edit',T('编辑项目信息','Edit project details')],['m-archive',p.archived?T('恢复项目','Restore project'):T('归档项目','Archive project')],...(p.archived?[['m-delete',T('删除项目','Delete project')]]:[])].map(([k,s])=>b(k,s,'','','data-id="'+E(id)+'"')).join('');document.body.append(m);const r=button.getBoundingClientRect();m.style.left=Math.max(5,Math.min(innerWidth-m.offsetWidth-5,r.right-m.offsetWidth))+'px';m.style.top=Math.min(innerHeight-m.offsetHeight-5,r.bottom)+'px';}
function formSpeak(){if(!window.speechSynthesis)return toast(T('浏览器未提供朗读功能。','Speech synthesis is unavailable.'));if(speechSynthesis.speaking){speechSynthesis.cancel();return}const utter=new SpeechSynthesisUtterance(strip(state.current.content));utter.lang=document.documentElement.lang;const voice=state.settings.prefs?.voice;utter.voice=speechSynthesis.getVoices().find(x=>x.name===voice||x.voiceURI===voice)||null;speechSynthesis.speak(utter)}
async function act(action,el){
 const p=state.current,id=el.dataset.id;
 if(['settings','skills','plugins','model','account','help'].includes(action)){openSettings(action==='settings'?undefined:action);return}
 if(action==='menu'){document.body.classList.toggle('navopen');if(document.body.classList.contains('navopen')){const backdrop=document.createElement('button');backdrop.className='sidebackdrop';backdrop.setAttribute('aria-label',T('收起菜单','Close menu'));backdrop.onclick=()=>{document.body.classList.remove('navopen');backdrop.remove()};document.body.append(backdrop)}return}
 if(!state.settings.account){openSettings('account');return}
 if(action==='find'){
  await move('projects');state.scope='all';render();$('#list-search')?.focus();return
 }
 if(['home','projects','history','archive'].includes(action))return move(action);
 if(action==='new')return createDialog();
 if(action==='quota')return refreshQuota(true);
 if(action==='row-menu')return rowMenu(el,id);
 if(action==='row'){if(state.view==='history')return openEditor(await getProject(id),'history');return pickProject(id)}
 if(action==='m-open')return pickProject(id);
 if(action==='m-edit')return createDialog(await getProject(id));
 if(action==='m-delete'){
  const item=await getProject(id);
  return confirmBox(T('删除归档项目','Delete archived project'),T('永久删除「','Permanently delete “')+item.title+T('」的资料、对话和全部版本？','” and all its sources, messages and versions?'),async()=>{
   await api(purl('delete',id),{});sessionStorage.removeItem('formalex-brief-'+id);await reload();toast(T('项目已删除','Project deleted'))
  })
 }
 if(action==='m-vers')return openEditor(await getProject(id),'history');
 if(action==='m-archive')return changeArch(await getProject(id));
 if(!p)return;
 if(action==='open-project')return pickProject(p.id);
 if(action==='resume'){if(p.stage==='review'||p.stage==='approved')return openEditor(p,p.stage==='review'?'review':'export');return pickProject(p.id)}
 if(action==='edit-doc')return openEditor(p,'edit');
 if(action==='toggle-archive')return changeArch(p);
 if(action==='import')return importDialog();
 if(action==='tab'){if(el.dataset.key==='history')return openEditor(p,'history');state.tab=el.dataset.key;render();return}
 if(action==='phase'){
  const i=Number(el.dataset.index);if(i===0||i===1){state.view='project';state.tab=i===0?'sources':'chat';render();if(i===1)$('#brief')?.focus();return}
  if(i===2&&!p.content)return toast(T('请先生成或编辑一份文稿。','Create a draft first.'));
  if(i===3&&p.stage!=='approved')return toast(T('内容审核通过后即可导出终稿。','Approve the manuscript to export the final version.'));
  return openEditor(p,i===2?'review':'export')
 }
 if(action==='see-source'){const s=p.sources.find(x=>x.id===id);if(s)dialog(s.name,'<pre>'+E(s.text)+'</pre>',null,true);return}
 if(action==='delete-source'){const s=p.sources.find(x=>x.id===id);return confirmBox(T('移除资料','Remove source'),T('从本项目移除 ','Remove from this project: ')+(s?.name||'')+'？',async()=>{await api(purl('remove-source'),{id});await reload(p.id)})}
 if(action==='note'||action==='run')return submitBrief(action==='run',el);
 if(action==='speak')return formSpeak();
}
function startPolling(){
 if(pollTimer)return;
 let cursor=null;
 pollTimer=setInterval(async()=>{
  const old=state.current;if(!old||!isRunning(old)||state.busy||document.hidden)return;
  state.busy=true;try{
   if(cursor?.pid!==old.id||cursor?.job!==old.job.id)cursor={pid:old.id,job:'',offset:0,text:''};
   const query=new URLSearchParams({job:cursor.job,offset:cursor.offset});
   const live=await api(purl('live',old.id)+'?'+query);
   if(state.current?.id!==old.id)return;
   if(live.job.status!=='running'){cursor=null;await reload(old.id);toast(live.job.status==='error'?live.job.detail:T('新版本已保存，可以开始审核。','New version saved and ready for review.'));return}
   cursor={pid:old.id,job:live.job.id,offset:live.offset,text:(live.reset?'':cursor.text)+live.delta};
   const p={...old,job:live.job,stage:live.stage,agents:live.agents,updated_at:live.updated_at,content:cursor.text};
   state.current=p;
   if(state.view==='home'&&JSON.stringify(old.agents)!==JSON.stringify(p.agents)){
    const team=document.querySelector('.team-overview');
    if(team)team.outerHTML=agents(p);
   }
   if(state.view==='project'&&state.tab==='chat'){
    const pre=$('#draft-live');if(pre&&old.content!==p.content)pre.textContent=strip(p.content).slice(-1750);
    const panel=document.querySelector('.team-detail');if(panel&&JSON.stringify(old.agents)!==JSON.stringify(p.agents))panel.outerHTML=agents(p,true);
   }
  }catch(e){toast(e.message)}finally{state.busy=false}
 },650)
}
document.addEventListener('click',e=>{
 const btn=e.target.closest('[data-act]');if(!btn&&e.target.closest('.item')){const row=e.target.closest('.item');act('row',{dataset:{id:row.dataset.project}}).catch(e=>toast(e.message))}
 if(btn&&!btn.disabled)act(btn.dataset.act,btn).catch(err=>toast(err.message));
 if(btn?.dataset.act!=='row-menu')document.querySelector('.menupop')?.remove();
});
document.addEventListener('input',e=>{
 if(e.target.id==='brief'&&state.current)sessionStorage.setItem('formalex-brief-'+state.current.id,e.target.value);
 if(e.target.id==='list-search'){state.search=e.target.value;const tmp=document.createElement('div');tmp.innerHTML=projectList();$('#project-matches').innerHTML=tmp.querySelector('#project-matches').innerHTML}
});
document.addEventListener('change',e=>{if(e.target.id==='scope'){state.scope=e.target.value;render()}});
window.addEventListener('formalex-project',e=>{
 const p=e.detail?.project||e.detail;if(!p?.id)return;
 const i=state.projects.findIndex(x=>x.id===p.id);if(i>=0)state.projects[i]={...state.projects[i],...p};
 if(state.current?.id===p.id){state.current=p;if(state.view==='home'||state.view==='project')render()}startPolling()
});
window.addEventListener('formalex-settings',async e=>{
 try{const before=state.settings.account?.id;state.settings=await api('/api/settings');if(before!==state.settings.account?.id){state.current=null;state.view='home';state.tab='chat';state.quota=null;window.speechSynthesis?.cancel()}
   await reload(state.current?.id);monitorWorkspace();if(!e.detail?.reason||!['prefs','capabilities'].includes(e.detail.reason))refreshQuota();
  }catch(err){if(err.code==='workspace_access_denied')showConnectionError(err);else toast(err.message)}
});
matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change',prefs);
document.addEventListener('keydown',e=>{if(e.key==='Escape'){document.querySelector('.menupop')?.remove();document.body.classList.remove('navopen');$('.sidebackdrop')?.remove()}});
document.addEventListener('keydown',e=>{
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&!e.altKey&&!modalClose&&!document.querySelector('dialog[open]')){
  e.preventDefault();
  act('find',{dataset:{}}).catch(err=>toast(err.message));
 }
});
function showConnectionError(error){
 const blocked=error.code==='workspace_access_denied';
 state.projects=[];state.current=null;
 prefs();sidebar();
 const title=blocked?T('无法访问项目目录','Project folder unavailable'):T('连接工作区失败','Workspace unavailable');
 const msg=blocked?T('当前系统账号需要此目录的读取与修改权限。恢复权限后可继续打开原项目。','Your system account needs read and write access to this folder. Retry after access is restored.'):error.message;
 $('#main').innerHTML='<section class="card card-in connection-error" role="alert"><h2>'+E(title)+'</h2><p>'+E(msg)+'</p>'+
  (blocked&&error.path?'<code>'+E(error.path)+'</code>':'')+
  '<div class="actions"><button class="btn primary" id="retry">'+T('重新连接','Reconnect')+'</button>'+
  (blocked&&state.settings.account?b('account',T('选择账号','Choose account')):'')+'</div></section>';
 $('#retry').onclick=async e=>{e.currentTarget.disabled=true;await init()};
}
function monitorWorkspace(){
 startPolling();
 if(!quotaTimer)quotaTimer=setInterval(()=>{if(!document.hidden)refreshQuota()},60000);
}
async function init(){
 try{
  state.settings=await api('/api/settings');
  await reload();
  refreshQuota();monitorWorkspace();
 }catch(error){showConnectionError(error)}
}
init();
async function submitBrief(doRun,button){
 const input=$('#brief'),instruction=input?.value.trim(),p=state.current;
 if(!instruction){input?.focus();return toast(T('请先填写写作要求或备注。','Enter a brief or note first.'))}if(button.disabled)return;button.disabled=true;
 try{const project=await api(purl(doRun?'run':'messages'),doRun?{instruction,revision:!!p.content}:{content:instruction});sessionStorage.removeItem('formalex-brief-'+p.id);state.current=project;render();if(doRun)startPolling();else toast(T('备注已保存到项目对话','Note saved to the project conversation'))}finally{if(button.isConnected)button.disabled=false}
}
