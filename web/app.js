import {icon as I} from './icons.js';
import {openSettings} from './settings.js';
import {markdown,openDocument} from './document.js';
import {openStudio} from './studio.js';
import {openWordDocument} from './word.js';
import {openResearch,researchSourceLink} from './research.js';

const $=s=>document.querySelector(s);
const searchShortcut=/Mac/i.test(navigator.userAgentData?.platform||navigator.platform||'')?'⌘ K':'Ctrl K';
const escapeHTML=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const E=escapeHTML;
const state={settings:{},projects:[],current:null,view:'home',tab:'chat',quota:null,quotaContext:'',search:'',scope:'active',busy:false};
const T=(zh,en)=>state.settings.prefs?.language==='en'?en:zh;
const stages=()=>({sources:T('整理资料','Gathering sources'),writing:T('撰写中','Writing'),review:T('待审核','In review'),approved:T('已定稿','Approved')});
const stageName=p=>stages()[p?.stage]||stages().sources;
const stagesOrder=['sources','writing','review','approved'];
const versions=p=>p.versions?.length??p.version_count??0;
const sourceCount=p=>p.sources?.length??p.source_count??0;
const isRunning=p=>p?.job?.status==='running';
const isAwaiting=p=>p?.job?.status==='awaiting_confirmation';
const purl=(action='',id=state.current?.id)=>'/api/projects/'+encodeURIComponent(id)+(action?'/'+action:'');
const b=(action,text,icon='',cls='btn',more='')=>'<button type="button" class="'+cls+'" data-act="'+action+'" '+more+'>'+(icon?I(icon,16):'')+text+'</button>';
const ib=(action,name,label)=>'<button class="iconbtn" title="'+E(label)+'" aria-label="'+E(label)+'" data-act="'+action+'">'+I(name,17)+'</button>';
const badge=p=>'<span class="status '+E(p.stage)+'">'+E(stageName(p))+'</span>';
const strip=s=>String(s??'').replace(/[#*_]/g,'');
const pendingBriefs=new Set();
let toastTimer, pollTimer, quotaTimer, refreshToken=0, quotaToken=0, modalClose=null;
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
function nav(action,ico,title,active=false){return '<button class="navitem'+(active?' active':'')+'" data-act="'+action+'"'+(active?' aria-current="page"':'')+'>'+I(ico,18)+'<span>'+title+'</span></button>'}
function viewName(){return ({home:T('工作台','Overview'),projects:T('全部项目','All projects'),archive:T('项目归档','Archive'),history:T('版本历史','Version history'),project:state.current?.title})[state.view]||T('工作台','Overview')}
function sidebar() {
  const account = state.settings.account;
  const name = account?.name || T('未登录','Signed out');
  const selected = runPreferences(state.view==='project'?state.current:null);
  const model = selected.model;
  const quota = state.quotaContext===quotaContext(selected)?state.quota:null;
  const quotaLabel = quota?.available
    ? (quota.balances || [{amount:quota.balance,unit:quota.unit}]).map(v=>[v.amount,v.unit].join(' ')).join(' / ')
    : model ? T('暂无额度数据','Unavailable') : T('未连接','Disconnected');
  const quotaDetail = [model?.label||model?.name,quota?.message,quota?.updated_at ? new Date(quota.updated_at).toLocaleTimeString() : ''].filter(Boolean).join(' · ');
  $('#sidebar').innerHTML = `
    <button class="brand" data-act="home" aria-label="FormaLex">
      <img src="mark.svg" alt=""><span>FormaLex</span>
    </button>
    <nav aria-label="${T('工作空间','Workspace')}">
      <div class="navgroup">
        ${nav('home','grid',T('工作台','Overview'),state.view==='home')}
        ${nav('projects','folder',T('项目','Projects'),state.view!=='home')}
      </div>
      <div class="navgroup">
        ${nav('studio','layers',T('模板与扩展','Templates & extensions'))}
        ${nav('settings','sliders',T('设置','Settings'))}
      </div>
    </nav>
    <div class="sidebottom">
      ${model?`<div class="quota">
        <button class="quota-link" data-act="model" title="${E(quotaDetail||quotaLabel)}" aria-label="${E(T('模型额度','Model balance')+' '+quotaLabel)}">${I('chip',15)}<span>${E(quotaLabel)}</span></button>
        ${ib('quota','refresh',T('刷新额度','Refresh balance'))}</div>`:''}
      <button class="account" data-act="account" aria-label="${E(T('账号设置','Account settings')+' · '+name)}"><span class="avatar">${I('feather',18)}</span><strong>${E(name)}</strong>${I('down',14)}</button>
    </div>`;
  $('#bar').innerHTML = `
    <div class="crumb"><button class="mobile-toggle iconbtn" aria-label="${T('菜单','Menu')}" data-act="menu">${I('menu')}</button>
      ${state.view==='project'?`<button class="back-link" data-act="projects">${I('folder',15)}${T('全部项目','All projects')}</button>`:''}
    </div>
    <div class="bar-end">
      <button class="quick-find" data-act="find" aria-label="${T('查找项目','Find project')}">${I('search',15)}<span>${T('查找项目','Find project')}</span><kbd>${searchShortcut}</kbd></button>
    </div>`;
}
const date=s=>{const d=new Date(s);if(!Number.isFinite(d.valueOf()))return '—';return new Intl.DateTimeFormat(state.settings.prefs?.language==='en'?'en-US':'zh-CN',{month:'short',day:'numeric'}).format(d)};
function head(title,sub,actions=''){return '<section class="pagehead"><div><h1>'+E(title)+'</h1>'+(sub?'<p>'+E(sub)+'</p>':'')+'</div>'+actions+'</section>'}
function empty(label,btn=''){return '<div class="empty">'+I('folder',26)+E(label)+(btn?'<div style="margin-top:12px">'+btn+'</div>':'')+'</div>'}
function typeText(k){return ({'研究综述':T('研究综述','Research review'),'设计研究':T('设计研究','Design research'),'访谈提纲':T('访谈提纲','Interview guide'),'写作项目':T('写作项目','Writing project'),'文章':T('文章','Article'),'研究报告':T('研究报告','Research report'),'论文':T('论文','Paper'),'其他':T('其他','Other')})[k]||k}
function projectStyle(p){return p.kind==='研究综述'?['book',0]:p.kind==='设计研究'?['box',2]:p.kind==='访谈提纲'?['mic',1]:['file',3]}
function table(rows,opts={}){
 if(!rows.length)return '<div class="card">'+empty(T('这里还没有项目','No projects here yet'),opts.new?b('new',T('新建项目','New project'),'plus'):'')+'</div>';
 const cols=[T('项目名称','Project'),T('项目类型','Type'),T('当前状态','Status'),T('最近修改','Last edited'),''];
 return '<div class="card tablecard"><table class="projecttable"><thead><tr>'+cols.map(t=>'<th>'+t+'</th>').join('')+'</tr></thead><tbody>'+rows.map(p=>{const [ico,c]=projectStyle(p);return '<tr class="item" data-project="'+E(p.id)+'"><td><button class="projecttitle" data-act="row" data-id="'+E(p.id)+'"><span class="tileico c'+c+'">'+I(ico,17)+'</span>'+E(p.title)+'</button></td><td>'+E(typeText(p.kind))+'</td><td>'+badge(p)+'</td><td>'+E(date(p.updated_at))+'</td><td class="last"><button class="iconbtn" data-act="row-menu" data-id="'+E(p.id)+'" aria-label="'+T('项目操作','Project actions')+'">'+I('more',16)+'</button></td></tr>'}).join('')+'</tbody></table></div>';
}
function currentProject(p) {
  return `<section class="current-project">
    <div class="current-project-copy"><p>${T('继续写作','Continue writing')}</p><h2>${E(p.title)}</h2>${badge(p)}</div>
    ${b('open-project',T('进入项目','Open project')+I('right',15),'','btn')}
    </section>`;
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
function agents(p) {
  const states={idle:T('待命','Ready'),running:T('执行中','Working'),done:T('已完成','Done'),skipped:T('已跳过','Skipped'),error:T('需检查','Check')};
  return `<section class="team-detail"><div class="card-head"><h2>${T('协作团队','Writing team')}</h2></div>
    <div class="agents">${roles().map(([name,icon,desc],i)=>{
      const agent=p?.agents?.[i];
      return `<div class="agent" title="${E(agent?.detail||desc)}"><span class="agent-icon c${i}">${I(icon,19)}</span>
        <div><strong>${name}</strong><small>${states[agent?.status]||states.idle}</small></div></div>`;
    }).join('')}</div><div class="footnote">${E(p.job?.detail||'')}${usageText(p)}</div></section>`;
}
function home() {
  const p=state.current, active=state.projects.filter(x=>!x.archived);
  const recent=active.filter(row=>row.id!==p?.id).slice(0,5);
  return head(T('工作台','Overview'),'',b('new',T('新建项目','New project'),'plus','btn primary'))+
    (p?currentProject(p):'<div class="card">'+empty(T('创建项目后就可以开始写作。','Create a project to start writing.'))+'</div>')+
    (recent.length?`<div class="sectionhead"><h2>${T('最近项目','Recent projects')}</h2>${b('projects',T('查看全部','View all')+I('right',14),'','textbtn')}</div>
      <div class="recent-projects">${recent.map(row=>`<button type="button" class="recent-project" data-act="row" data-id="${E(row.id)}">
      ${I('file',16)}<strong>${E(row.title)}</strong><time datetime="${E(row.updated_at)}">${E(date(row.updated_at))}</time></button>`).join('')}</div>`:'');
}
function projectList(){
 const archive=state.view==='archive', history=state.view==='history';
 const rows=state.projects.filter(p=>(archive?p.archived:state.scope==='all'?true:!p.archived)&&(!history||versions(p)>0)&&p.title.toLowerCase().includes(state.search.toLowerCase()));
 return head(viewName(),'',!archive&&!history?b('new',T('新建项目','New project'),'plus','btn primary'):'')+
 '<nav class="list-views" aria-label="'+T('项目列表视图','Project list views')+'">'+
 b('projects',T('当前项目','Current'),'folder',archive||history?'':'sel',!archive&&!history?'aria-current="page"':'')+
 b('archive',T('已归档','Archived'),'archive',archive?'sel':'',archive?'aria-current="page"':'')+'</nav>'+
 '<div class="toolbar"><label class="searchbox">'+I('search',16)+'<input id="list-search" value="'+E(state.search)+'" placeholder="'+T('搜索项目名称','Search projects')+'"></label>'+(!archive?'<select id="scope" style="width:auto"><option value="active">'+T('活动项目','Active projects')+'</option><option value="all" '+(state.scope==='all'?'selected':'')+'>'+T('包含已归档项目','Include archived')+'</option></select>':'')+'</div><div id="project-matches">'+table(rows,{new:!archive&&!history})+'</div>';
}
function sourceList(p){
 const sources=p.sources||[], selected=Array.isArray(p.source_selection)?new Set(p.source_selection):null;
 const locked=p.archived||isRunning(p)||isAwaiting(p), restricted=locked?'disabled':'';
 const range=selected?'<div class="source-range"><span>'+T('新任务使用 '+selected.size+' / '+sources.length+' 份资料',
  'New tasks use '+selected.size+' of '+sources.length+' sources')+'</span>'+
  b('research-reset',T('使用全部资料','Use all sources'),'','textbtn',restricted)+'</div>':'';
 return '<div class="card card-in"><div class="card-head source-header"><h2>'+I('files')+T('项目资料','Project sources')+
  ' <span class="tally">'+sources.length+'</span></h2><div class="source-header-actions">'+
  b('research-select',T('AI 选资料','AI source selection'),'check','btn',restricted)+
  b('import',T('导入资料','Import sources'),'upload','btn primary',restricted)+'</div></div>'+range+
  (!sources.length?empty(T('可联网查找、导入文件或粘贴文字。','Find sources online, import a file, or paste text.')):sources.map(s=>
  '<div class="source"><span class="tileico c0">'+I('file',17)+'</span><div class="grow"><strong>'+E(s.name)+'</strong>'+
  (selected?.has(s.id)?'<span class="source-included">'+T('已选','Selected')+'</span>':'')+
  '<small>'+E([s.ref,s.provider,(s.summary||s.text||'').slice(0,90)].filter(Boolean).join(' · '))+'</small></div>'+
  '<div class="source-actions">'+b('see-source',T('查看','View'),'','textbtn','data-id="'+E(s.id)+'"')+
  b('delete-source',I('x',17),'','iconbtn','data-id="'+E(s.id)+'" aria-label="'+T('移除资料','Remove source')+'" '+restricted)+'</div></div>'
  ).join(''))+'</div>';
}
const briefKey=(p)=>state.settings.account?.id+'/'+p.id;
const briefModeKey=p=>'formalex-mode-'+briefKey(p);
const draftingMode=p=>p.versions?.length&&sessionStorage.getItem(briefModeKey(p))!=='draft'?'revision':'draft';
const efforts=()=>({auto:T('自动','Auto'),low:T('低','Low'),medium:T('中','Medium'),high:T('高','High')});
const runModes=()=>({
 plan:[T('计划模式','Plan mode'),T('只生成计划，文稿不变。','Produce a plan and leave the manuscript unchanged.')],
 ask:[T('请求询问','Ask first'),T('先查看计划，确认后使用当前项目资料。','Review the plan before using the current project’s sources.')],
 full:[T('完全访问','Full access'),T('直接使用当前项目资料执行。','Run directly using sources in the current project.')]
});
const preferenceKey=p=>'formalex-run-'+briefKey(p);
const modelKey=(provider,model)=>JSON.stringify([provider.id,model.id]);
function storedRunPreferences(p){
 if(!p)return {};
 try{
  const saved=JSON.parse(localStorage.getItem(preferenceKey(p))||'{}');
  return saved&&typeof saved==='object'&&!Array.isArray(saved)?saved:{};
 }catch{return {}}
}
function runPreferences(p){
 const providers=Array.isArray(state.settings.modelProviders)?state.settings.modelProviders:[];
 const entries=providers.flatMap(provider=>(provider.models||[]).map(model=>({provider,model})));
 const saved=storedRunPreferences(p);
 const match=choice=>entries.find(({provider,model})=>provider.id===choice?.providerId&&model.id===choice?.modelId);
 const selected=match(saved)||match(state.settings.modelSelection)||entries[0];
 return {...selected,
  effort:selected?.model.reasoning!==false&&Object.hasOwn(efforts(),saved.effort)?saved.effort:'auto',
  mode:Object.hasOwn(runModes(),saved.mode)?saved.mode:'ask'};
}
function runModelParams(p){
 const {provider,model,effort}=runPreferences(p);
 return model?{provider_id:provider.id,model_id:model.id,reasoning_effort:effort}:null;
}
function quotaContext({provider,model}){
 return model?JSON.stringify([state.settings.account?.id,provider.id,model.id]):'';
}
function runControls(p,busy,includeMode=true){
 const {provider,model,mode,effort}=runPreferences(p);
 const modes=runModes();
 const options=(dictionary,selected)=>Object.entries(dictionary).map(([id,label])=>
  '<option value="'+E(id)+'" '+(id===selected?'selected':'')+'>'+E(label)+'</option>').join('');
 const select=(id,label,contents,description=label,off=false)=>'<label class="chat-run-control" title="'+E(description)+'"><span>'+
  E(label)+'</span><select id="'+id+'" aria-label="'+E(label)+'" '+(busy||off?'disabled':'')+'>'+contents+'</select></label>';
 const modelOptions=state.settings.modelProviders?.filter(vendor=>vendor.models?.length).map(vendor=>
  '<optgroup label="'+E(vendor.name)+'">'+vendor.models.map(item=>{
   const key=modelKey(vendor,item);
   return '<option value="'+E(key)+'" '+(vendor.id===provider?.id&&item.id===model?.id?'selected':'')+'>'+E(item.label||item.name)+'</option>';
  }).join('')+'</optgroup>').join('')||'';
 return '<div class="chat-run-controls'+(includeMode?'':' chat-word-models')+'">'+
  (model?select('run-model',T('模型','Model'),modelOptions,provider.name+' · '+(model.label||model.name)):
    b('model',E(T('配置模型','Set up a model')),'chip','chat-model-link'))+
  select('run-effort',T('思考强度','Thinking effort'),options(efforts(),effort),
   model?.reasoning===false?T('此模型使用供应商的默认强度','This model uses the provider default'):T('思考强度','Thinking effort'),
   !model||model.reasoning===false)+
  (includeMode?select('run-mode',T('工作模式','Work mode'),options(Object.fromEntries(Object.entries(modes).map(([id,[name]])=>[id,name])),mode),modes[mode][1]):'')+
  '</div>';
}
function confirmationPanel(p){
 if(!isAwaiting(p))return '';
 const busy=pendingBriefs.has(briefKey(p));
 const sourceNumber=Array.isArray(p.job.source_ids)?p.job.source_ids.length:null;
 const detail=sourceNumber===null?T('确认后执行上方计划。','Approve to run the plan above.'):
  T('确认后使用 '+sourceNumber+' 份项目资料执行。','Approve to use '+sourceNumber+' project sources.');
 return '<section class="chat-confirmation" aria-label="'+T('执行确认','Run confirmation')+'"><div><strong>'+T('等待确认','Awaiting approval')+
  '</strong><span>'+E(detail)+'</span></div><div class="chat-confirm-actions">'+
  b('decline-run',T('取消','Cancel'),'','btn',busy?'disabled':'')+
  b('confirm-run',T('确认执行','Approve and run'),'check','btn primary',busy?'disabled':'')+'</div></section>';
}
const modeCopy=mode=>mode==='revision'
 ?[T('发送修订要求','Send revision request'),T('继续写作，或提出修改…','Continue writing or request a revision…')]
 :[T('发送写作要求','Send writing request'),T('写下你想完成的文稿…','Describe the manuscript you want to write…')];
function composerCopy(p){
 const mode=runPreferences(p).mode;
 if(mode==='plan')return [T('生成计划','Create a plan'),T('描述你想规划的写作任务…','Describe the writing task to plan…')];
 if(mode==='ask')return [T('发送请求，先查看计划','Send request and review the plan first'),modeCopy(draftingMode(p))[1]];
 return modeCopy(draftingMode(p));
}
function messageTurn(m,latest,p){
 const user=m.role==='user';
 if(m.role==='system')return '<li class="chat-event">'+I('checkCircle',15)+'<span>'+E(m.content)+'</span></li>';
 const label=user?(state.settings.account?.name||T('你','You')):'FormaLex';
 const purpose=m.intent==='plan'?T('计划','Plan'):user?(m.intent==='revision'?T('修订','Revision'):m.intent==='draft'?T('起草','Draft'):T('备注','Note')):'';
 const stamp=Date.parse(m.created_at);
 const time=Number.isFinite(stamp)?new Date(stamp).toLocaleTimeString(document.documentElement.lang,{hour:'2-digit',minute:'2-digit'}):'';
 const written=!user&&p.versions?.find(version=>version.id===m.version_id);
 const result=written?'<details class="chat-result" data-version="'+E(written.id)+'" '+(latest?'open':'')+'>'+
  '<summary>'+I('file',17)+'<strong>'+E(written.label||T('文稿版本','Manuscript version'))+'</strong>'+I('down',14)+'</summary>'+
  '<div class="chat-markdown chat-result-content">'+(latest?markdown(written.content):'')+'</div></details>':'';
 return '<li class="chat-turn '+(user?'chat-user':'chat-assistant')+'">'+(user?'':'<img class="chat-avatar" src="mark.svg" alt="">')+
  '<div class="chat-bubble"><div class="chat-author"><b>'+E(label)+'</b>'+(purpose?'<span>'+E(purpose)+'</span>':'')+
  (time?'<time datetime="'+E(m.created_at)+'">'+E(time)+'</time>':'')+'</div>'+
  '<div class="chat-content'+(user?'':' chat-markdown')+'">'+(user?E(m.content):markdown(m.content))+result+'</div></div></li>';
}
function conversationStart(p){
 if(p.word_template)return '<div class="chat-empty"><img src="mark.svg" alt=""><h2>'+T('开始填写 Word 模板','Fill the Word template')+
  '</h2><p>'+T('打开文稿后，可以逐项填写、核对资料并导出。','Open the document to fill fields, review evidence and export it.')+'</p></div>';
 const prompts=p.versions?.length?[
  ['pen',T('补充一段','Add a paragraph'),T('追加：','Append: ')],
  ['file',T('替换表述','Replace wording'),T('将“原文”替换为“新文”','Replace “old” with “new”')]
 ]:[
  ['pen',T('起草文章','Draft an article'),T('围绕项目主题起草一篇文章。先明确读者与主要观点，再说明资料来源和局限。','Draft an article for this project. Identify the audience and main argument, then explain the sources and limitations.')],
  ['book',T('整理研究资料','Synthesize research'),T('整理项目资料中的主要观点，分别写出证据、分歧和待核实的问题，并保留引用编号。','Summarize the main findings, evidence, disagreements, and open questions. Keep the source references.')]
 ];
 return '<div class="chat-empty"><img src="mark.svg" alt=""><h2>'+T('这篇文稿从哪里开始？','Where should this manuscript begin?')+'</h2>'+
  '<p>'+T('描述写作目标，或选择一个模板组织正文。','Describe your writing goal or choose a template to structure the draft.')+'</p>'+
  (p.archived?'':'<div class="chat-suggestions">'+prompts.map(([icon,label,brief])=>b('chat-suggest',E(label),icon,'chat-suggest','data-brief="'+E(brief)+'"')).join('')+
    b('chat-generate',T('生成模板','Generate a template'),'layers','chat-suggest')+'</div>')+'</div>';
}
function liveTurn(p){
 const detail=p.job?.detail||T('正在准备工作流','Preparing workflow');
 const text=state.liveDraft?.job===p.job.id?state.liveDraft.text:'';
 return '<li class="chat-turn chat-assistant chat-live"><img class="chat-avatar" src="mark.svg" alt=""><div class="chat-bubble">'+
  '<div class="chat-author"><b>FormaLex</b></div><div class="chat-flow" role="status"><span class="chat-spinner" aria-hidden="true"></span><span id="chat-live-status">'+E(detail)+'</span></div>'+
  '<div id="chat-live-text" class="chat-markdown">'+markdown(text)+'</div></div></li>';
}
function extensionButton(p){
 const label=T('项目扩展','Project extensions');
 return b('project-extensions',label,'plug','project-extensions','aria-label="'+label+'" '+(pendingBriefs.has(briefKey(p))?'disabled':''));
}
function composer(p){
 if(p.archived)return '<p class="chat-archived">'+T('恢复项目后可继续写作。','Restore this project to continue writing.')+'</p>';
 if(p.word_template)return '<div class="fxw-chat-footer"><span>'+T('当前模板','Current template')+' · '+E(p.word_template.name)+'</span>'+
  runControls(p,isRunning(p),false)+'</div>';
 const value=readBrief(p.id), busy=isRunning(p)||pendingBriefs.has(briefKey(p))||isAwaiting(p);
 const mode=draftingMode(p);
 const [runLabel,placeholder]=composerCopy(p);
 const selected=runPreferences(p);
 const template=p.template?.name||T('选择模板','Choose a template');
 const modePicker=p.versions?.length?'<div class="chat-mode-row"><select id="brief-mode" aria-label="'+T('写作方式','Writing mode')+'" '+(busy?'disabled':'')+
  '><option value="revision" '+(mode==='revision'?'selected':'')+'>'+T('修订当前稿','Revise manuscript')+'</option>'+
  '<option value="draft" '+(mode==='draft'?'selected':'')+'>'+T('重新起草','Draft a new version')+'</option></select></div>':'';
 return '<div class="chat-compose-wrap">'+confirmationPanel(p)+'<form id="chat-composer" class="chat-composer">'+
  runControls(p,busy)+
  modePicker+'<textarea id="brief" rows="1" maxlength="24000" aria-label="'+T('写作要求或备注','Writing request or note')+'" placeholder="'+placeholder+'">'+E(value)+'</textarea>'+
  '<div class="chat-controls"><div class="chat-controls-group">'+
  b('chat-template','<span>'+E(template)+'</span>'+(p.template?I('down',12):''),'layers','chat-tool chat-template','title="'+E(template)+'" '+(busy?'disabled':''))+
  (Array.isArray(p.source_selection)?b('tab','<span>'+T('资料 '+p.source_selection.length,p.source_selection.length+' sources')+
   '</span>','files','chat-tool chat-source-scope','data-key="sources" title="'+T('查看当前资料筛选','View selected sources')+'"'):'')+
  '</div><div class="chat-controls-group">'+b('note',T('存为备注','Save note'),'','chat-tool chat-note',busy||!value.trim()?'disabled':'')+
  '<button class="chat-send" type="submit" data-role="send" aria-label="'+E(runLabel)+'" title="'+E(runLabel)+'" '+(busy||!value.trim()||!selected.model?'disabled':'')+
  '>'+I('send',18)+'</button></div></div></form>'+
  '<p class="chat-keyhint">'+T('Enter 发送 · Shift + Enter 换行','Enter to send · Shift + Enter for a new line')+'</p></div>';
}
function conversation(p){
 const messages=p.messages||[];
 return '<section class="chat-panel" data-chat="'+E(briefKey(p))+'" aria-label="'+T('项目对话','Project conversation')+'">'+
  '<div class="chat-body"><div class="chat-scroll" id="messages" tabindex="0" role="region" aria-label="'+T('对话记录','Conversation history')+'">'+
  '<div class="chat-lane">'+(messages.length||isRunning(p)?'<ol class="chat-thread">'+
    messages.map((m,i)=>messageTurn(m,i===messages.length-1,p)).join('')+(isRunning(p)?liveTurn(p):'')+'</ol>':conversationStart(p))+'</div></div>'+
  '<button type="button" class="chat-jump" data-act="chat-jump" hidden title="'+T('回到最新消息','Jump to latest')+'" aria-label="'+T('回到最新消息','Jump to latest')+'">'+I('down',18)+'</button></div>'+
  composer(p)+'</section>';
}
function projectPluginOn(p,id){
 return state.settings.plugins?.find(plugin=>plugin.id===id)?.enabled!==false&&
  (!p.extension_ids||p.extension_ids.plugins?.includes(id));
}
function projectDetails(p){
 const label=T('项目详情','Project details');
 return '<details class="project-progress" data-project="'+E(p.id)+'" '+(state.progressOpen===p.id?'open':'')+'>'+
  '<summary title="'+label+'" aria-label="'+label+'">'+I('more',19)+'</summary><div class="project-progress-content card">'+
  (p.description?'<p class="project-description">'+E(p.description)+'</p>':'')+workflow(p)+(p.word_template?'':agents(p))+
  '<div class="project-detail-actions">'+
  (!p.word_template&&projectPluginOn(p,'readAloud')&&p.content&&!isRunning(p)?b('speak',T('朗读','Read aloud'),'sound','chat-tool'):'')+
  b('m-edit',T('编辑项目信息','Edit project details'),'pen','chat-tool','data-id="'+E(p.id)+'"')+
  b('toggle-archive',p.archived?T('恢复项目','Restore project'):T('归档','Archive'),'archive','chat-tool')+'</div></div></details>';
}
function manuscriptAction(p){
 if(p.word_template){
  if(p.stage==='review'&&(p.versions?.length||0)>1)
   return b('review-doc',T('审阅 Word 文稿','Review Word document'),'scan','btn primary');
  return b('edit-doc',T('打开 Word 文稿','Open Word document'),'file','btn primary');
 }
 if(p.stage==='approved')return b('export-doc',T('导出文稿','Export manuscript'),'download','btn primary');
 if(p.stage==='review')return b('review-doc',T('审阅文稿','Review manuscript'),'scan','btn primary');
 return b('edit-doc',T('打开文稿','Open manuscript'),'file','btn');
}
function projectView(){
 const p=state.current;
 if(!p)return empty(T('项目不可用','Project unavailable'));
 const tabs=[['chat',T('对话','Chat'),'chat'],['sources',T('资料','Sources'),'files'],['history',T('版本','Versions'),'branch']];
 return '<header class="project-top"><div class="project-heading"><h1>'+E(p.title)+'</h1><div class="project-meta">'+badge(p)+
  (p.archived?'<span>'+T('已归档','Archived')+'</span>':'')+'</div></div><div class="project-top-actions">'+
  manuscriptAction(p)+projectDetails(p)+'</div></header>'+
  '<nav class="tabs project-tabs" aria-label="'+T('项目导航','Project navigation')+'">'+
  tabs.map(([key,label,ico])=>b('tab',label,ico,state.tab===key?'sel':'','data-key="'+key+'"'+(state.tab===key?' aria-current="page"':''))).join('')+
  extensionButton(p)+'</nav>'+
  (state.tab==='sources'?sourceList(p):'<div class="project-grid">'+conversation(p)+'</div>');
}
function render(){
 const previous=$('.chat-panel');
 const oldScroll=previous?.querySelector('.chat-scroll');
 const oldInput=previous?.querySelector('#brief');
 const focused=oldInput&&oldInput===document.activeElement;
 const position=oldScroll?{key:previous.dataset.chat,top:oldScroll.scrollTop,follow:atChatEnd(oldScroll),focused,
  start:oldInput?.selectionStart,end:oldInput?.selectionEnd,results:new Map([...oldScroll.querySelectorAll('.chat-result')].map(item=>[item.dataset.version,item.open]))}:null;
 prefs();sidebar();document.body.classList.remove('navopen');$('.sidebackdrop')?.remove();
 const main=$('#main');
 main.classList.toggle('home-view',state.view==='home');
 main.classList.toggle('project-view',state.view==='project');
 main.classList.toggle('conversation-view',!!state.settings.account&&state.view==='project'&&state.tab==='chat');
 if(!state.settings.account){main.innerHTML='<section class="card card-in loginbox"><img src="mark.svg" alt=""><h1>FormaLex</h1><p class="info">'+T('选择本地账号，进入独立写作空间。','Choose a local account to enter your workspace.')+'</p><div class="actions" style="justify-content:center">'+b('account',T('选择账号','Choose account'),'','btn primary')+'</div></section>';return}
 main.innerHTML=state.view==='home'?home():state.view==='project'?projectView():projectList();
 initConversation(position);
}
function atChatEnd(el){return el.scrollHeight-el.scrollTop-el.clientHeight<=45}
function updateChatJump(){
 const scroll=$('#messages'), jump=$('.chat-jump');
 if(scroll&&jump)jump.hidden=atChatEnd(scroll);
}
function scrollToLatest(){
 const scroll=$('#messages');if(!scroll)return;
 scroll.scrollTop=scroll.scrollHeight;updateChatJump();
}
function resizeBrief(input){
 input.style.height='auto';
 input.style.height=input.scrollHeight+'px';
}
function refreshComposer(){
 const input=$('#brief'),p=state.current;
 if(!input||!p)return;
 resizeBrief(input);
 const waiting=isAwaiting(p), sending=pendingBriefs.has(briefKey(p));
 const busy=isRunning(p)||sending||waiting;
 const disabled=busy||!input.value.trim();
 const selected=runPreferences(p);
 const [label,placeholder]=composerCopy(p);
 const send=$('#chat-composer [type="submit"]'),mode=$('#brief-mode');
 send.disabled=disabled||!selected.model;send.title=label;send.setAttribute('aria-label',label);
 input.placeholder=placeholder;
 if(mode)mode.disabled=busy;
 $('#chat-composer [data-act="note"]').disabled=disabled;
 $('#chat-composer [data-act="chat-template"]').disabled=busy;
 for(const control of document.querySelectorAll('#chat-composer .chat-run-controls select')){
  control.disabled=busy||(control.id==='run-effort'&&(!selected.model||selected.model.reasoning===false));
 }
 for(const control of document.querySelectorAll('.chat-confirm-actions button'))control.disabled=sending;
 const extensions=$('.project-tabs [data-act="project-extensions"]');
 if(extensions)extensions.disabled=sending||waiting;
}
function initConversation(position){
 const panel=$('.chat-panel');
 if(!panel)return;
 const scroller=panel.querySelector('.chat-scroll');
 const same=position?.key===panel.dataset.chat;
 const input=panel.querySelector('#brief');
 if(same){
  for(const item of scroller.querySelectorAll('.chat-result')){
   if(position.results.has(item.dataset.version))item.open=position.results.get(item.dataset.version);
   if(item.open)renderChatResult(item)
  }
 }
 refreshComposer();
 if(same&&!position.follow)scroller.scrollTop=position.top;
 else scrollToLatest();
 scroller.addEventListener('scroll',updateChatJump,{passive:true});updateChatJump();
 if(input&&same&&position.focused){input.focus({preventScroll:true});input.setSelectionRange(position.start,position.end)}
}
function renderChatResult(item){
 const content=item.querySelector('.chat-result-content');
 if(content?.hasChildNodes())return;
 const version=state.current?.versions?.find(row=>row.id===item.dataset.version);
 if(content&&version)content.innerHTML=markdown(version.content)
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
 await reload(id);scrollTo(0,0);void refreshQuota();
}
function dialog(title,body,setup,wide=false){
 if(modalClose)modalClose();
 const root=$('#modal-root');const previous=document.activeElement;
 root.innerHTML='<div class="ov"><section class="dialog '+(wide?'wide':'')+'" role="dialog" aria-modal="true" aria-labelledby="dlgtitle"><header><h2 id="dlgtitle">'+E(title)+'</h2><button class="iconbtn dlgclose" aria-label="'+T('关闭','Close')+'">'+I('x')+'</button></header>'+body+'<div class="errornote" role="alert" id="dlgerror"></div></section></div>';
 const close=()=>{root.innerHTML='';window.removeEventListener('keydown',keys);modalClose=null;previous?.focus?.()};
 const keys=e=>{if(document.querySelector('dialog[open]'))return;if(e.key==='Escape')close();else if(e.key==='Tab'){const els=[...root.querySelectorAll('button:not([disabled]),input:not([type=hidden]),select,textarea')].filter(el=>el.offsetWidth);if(!els.length)return;if(e.shiftKey&&document.activeElement===els[0]){e.preventDefault();els.at(-1).focus()}else if(!e.shiftKey&&document.activeElement===els.at(-1)){e.preventDefault();els[0].focus()}}};
 modalClose=close;root.querySelector('.dlgclose').onclick=close;root.querySelector('.ov').onclick=e=>{if(e.target===e.currentTarget)close()};
 window.addEventListener('keydown',keys);
 const run=async(fn,button)=>{if(button)button.disabled=true;try{await fn()}catch(e){if($('#dlgerror'))$('#dlgerror').textContent=e.message;else toast(e.message)}finally{if(button?.isConnected)button.disabled=false}};
 setup?.(root,close,run);
 (root.querySelector('input:not([type=file]),textarea,select')||root.querySelector('.dlgclose'))?.focus();
}
async function createDialog(existing=null){
 const account=state.settings.account?.id;
 let templates=[];
 if(!existing){
  const [standard, word]=await Promise.allSettled([api('/api/studio'),api('/api/word/templates')]);
  if(standard.status==='fulfilled')templates=standard.value.templates||[];
  else toast(standard.reason.message);
  if(word.status==='fulfilled')templates.unshift(...word.value.items.map(item=>({...item,word:true})));
  if(state.settings.account?.id!==account)return;
 }
 const templateField=existing?'':'<div class="project-template-field"><label>'+T('写作模板','Writing template')+
  '<select id="project-template"><option value="">'+T('不使用模板','No template')+'</option></select></label>'+
  '<button type="button" class="btn" id="project-browse-templates">'+I('layers',15)+T('浏览模板库','Browse library')+'</button></div>'+
  '<p class="info" id="project-template-info"></p>';
 dialog(existing?T('编辑项目信息','Edit project details'):T('新建写作项目','New writing project'),
 '<form id="project-form"><label>'+T('项目名称','Project name')+'<input id="title" required maxlength="240" placeholder="'+T('例如：街区公共空间研究','e.g. A study of public space')+'"></label><label>'+T('项目类型','Project type')+'<select id="kind">'+['文章','研究综述','研究报告','论文','访谈提纲','其他'].map(v=>'<option value="'+v+'">'+typeText(v)+'</option>').join('')+'</select></label>'+templateField+'<label>'+T('项目说明（可选）','Description (optional)')+'<textarea rows="3" id="desc" maxlength="8000" placeholder="'+T('记录研究主题与写作目标','Describe your topic and goals')+'"></textarea></label><div class="actions"><button class="btn primary" type="submit">'+(existing?T('保存修改','Save changes'):T('创建项目','Create project'))+'</button></div></form>',(root,close,run)=>{
 if(existing){
  $('#title').value=existing.title;
  $('#desc').value=existing.description||'';
  if(!Array.from($('#kind').options).some(option=>option.value===existing.kind))$('#kind').add(new Option(typeText(existing.kind),existing.kind));
  $('#kind').value=existing.kind;
  }else{
   const select=$('#project-template'),info=$('#project-template-info');
   const add=template=>{
    if(!templates.some(item=>item.id===template.id))templates.push(template);
    if(!Array.from(select.options).some(option=>option.value===template.id))select.add(new Option(template.word?template.name+' · Word':template.name,template.id));
   };
   const show=()=>{
    const template=templates.find(item=>item.id===select.value);
    info.textContent=template?.word?T('在文稿中填写模板字段，并选择导出格式。','Fill the template fields and choose an export format in the document workspace.'):template?.description||'';
   };
   templates.forEach(add);select.onchange=show;
   $('#project-browse-templates').onclick=e=>run(()=>openWorkspaceStudio({onTemplateSelect:template=>{
    if(!select.isConnected)return;
    add(template);select.value=template.id;show();
   }}),e.currentTarget);
 }
  root.querySelector('form').onsubmit=e=>{e.preventDefault();run(async()=>{
   const details={title:$('#title').value.trim(),description:$('#desc').value.trim(),kind:$('#kind').value};
   const templateId=$('#project-template')?.value;
   if(templateId){
    const parameter=templates.find(item=>item.id===templateId)?.word?'word_template_id':'template_id';
    details[parameter]=templateId;
   }
   const p=await api(existing?purl('update',existing.id):'/api/projects',details);
   if(state.settings.account?.id!==account)return;
   close();
   if(!existing){remember(p);state.view='project';state.tab='chat'}
   await reload(existing?state.current?.id:p.id);scrollTo(0,0);
   if(!existing&&p.word_template&&state.current?.id===p.id)openEditor(state.current,'edit');
  },e.submitter)}
})}
const fileData=f=>new Promise((ok,fail)=>{const r=new FileReader;r.onerror=()=>fail(new Error(T('文件读取失败','File read failed')));r.onload=()=>ok(String(r.result).split(',')[1]);r.readAsDataURL(f)});
function researchDialog(project,mode){
 const accountId=state.settings.account?.id;
 if(!project||!accountId||project.archived||isRunning(project)||isAwaiting(project))return;
 openResearch({project,mode,accountId,modelOptions:()=>runModelParams(project),onSettings:()=>openSettings('model'),
  requirement:readBrief(project.id)||project.description||'',
  api:(url,payload)=>{
   if(state.settings.account?.id!==accountId)throw new Error(T('已切换账号，请重新打开。','Account changed. Reopen the dialog.'));
   return api(url,payload);
  },
  onUpdate:async(response,destination)=>{
   if(state.settings.account?.id!==accountId)return;
   if(destination==='vault'){
    toast(T('已将勾选资料保存到加密知识库。','Selected sources saved to the encrypted library.'));
    return;
   }
   if(state.current?.id===project.id){state.view='project';state.tab='sources';await reload(project.id)}
   if(destination==='select')toast(T('后续任务会使用已选资料。','New tasks will use the selected sources.'));
   else if(response.added===0)toast(T('已选资料都已存在。','The selected sources are already in this project.'));
   else toast(T('已将勾选资料加入项目。','Selected sources added to the project.'));
  }
 });
}
function importDialog(){
 const project=state.current;if(!project||project.archived||isRunning(project)||isAwaiting(project))return;
 const pid=project.id, returnTab=state.tab;let files=[];
 dialog(T('导入资料与文献','Import sources and references'),
 '<div class="source-import-tools">'+
 b('research-web',T('联网查找','Find online'),'search','btn primary')+
 b('research-select',T('AI 选资料','AI source selection'),'check','btn')+'</div>'+
 '<div class="drop" id="dropbox" role="button" tabindex="0">'+I('upload',28)+'<b>'+T('选择文件或拖放到这里','Choose files or drop them here')+'</b><small class="info">PDF · DOCX · BibTeX · RIS · Markdown · TXT</small><input type="file" id="pick" hidden multiple accept=".txt,.md,.markdown,.tex,.bib,.bibtex,.ris,.json,.csv,.docx,.pdf,.html,.htm"></div><div id="picked" class="info"></div><label>'+T('或粘贴资料','Or paste a source')+'<input id="sname" maxlength="240" placeholder="'+T('资料名称','Source name')+'"><textarea rows="4" id="stext" placeholder="'+T('粘贴正文、笔记或参考文献条目…','Paste text, notes, or references…')+'"></textarea></label><div class="actions"><button id="imp-ok" class="btn primary">'+T('添加到项目','Add to project')+'</button></div>',(root,close,run)=>{
 const drop=$('#dropbox'),pick=$('#pick'),show=()=>$('#picked').textContent=files.map(f=>f.name).join(' · ');
 drop.onclick=e=>{if(e.target!==pick)pick.click()};drop.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();pick.click()}};pick.onchange=()=>{files=[...pick.files];show()};
 drop.ondragover=e=>{e.preventDefault();drop.classList.add('drag')};drop.ondragleave=()=>drop.classList.remove('drag');drop.ondrop=e=>{e.preventDefault();drop.classList.remove('drag');files=[...e.dataTransfer.files];show()};
 $('#imp-ok').onclick=e=>run(async()=>{const text=$('#stext').value.trim(),name=$('#sname').value.trim();if(!files.length&&!text)throw Error(T('请选择一个文件或粘贴资料。','Choose a file or paste a source.'));if(text&&!name)throw Error(T('请为粘贴的资料填写名称。','Enter a title for the pasted source.'));
 while(files.length){const f=files[0];if(f.size>20*1024*1024)throw Error(T('单个文件上限为 20 MiB。','Each file must be 20 MiB or smaller.'));await api(purl('sources',pid),{name:f.name,data:await fileData(f)});files.shift();show()}
  if(text)await api(purl('sources',pid),{name,text});close();state.view='project';state.tab=returnTab;await reload(pid);toast(T('资料已加入项目','Sources added'))},e.currentTarget)
 },true);
}
function confirmBox(title,message,perform){dialog(title,'<p class="docintro">'+E(message)+'</p><div class="actions"><button class="btn" id="cancel">'+T('取消','Cancel')+'</button><button class="btn primary" id="yes">'+T('确认','Confirm')+'</button></div>',(root,close,run)=>{$('#cancel').onclick=close;$('#yes').onclick=e=>run(async()=>{await perform();close()},e.currentTarget)})}
function openEditor(p,tab){
 if(!p)return;
 const accountId=state.settings.account?.id;
 const modelOptions=()=>runModelParams(p);
 const onModelSettings=()=>openSettings('model');
 if(p.word_template){
  return openWordDocument(p,{tab,accountId,modelOptions,onModelSettings,allowModel:Boolean(modelOptions()),allowTex:projectPluginOn(p,'latex'),onSources:()=>{
   state.view='project';state.tab='sources';render();void importDialog();
  }});
 }
 return openDocument(p,{tab,settings:state.settings,accountId,modelOptions,onModelSettings,interactionMode:()=>runPreferences(p).mode});
}
async function getProject(id){return id===state.current?.id?state.current:await api(purl('',id))}
async function pickProject(id){const p=await getProject(id);remember(p);await move('project',p.id)}
function openWorkspaceStudio(options={}){
 const account=state.settings.account?.id;
 const restoreExtensionsFocus=document.activeElement?.dataset.act==='project-extensions';
 return openStudio({...options,api,lang:state.settings.prefs?.language,modelOptions:()=>runModelParams(options.project),
  onModelSettings:()=>openSettings('model'),onProjectChange:project=>{
  if(state.settings.account?.id!==account||!project?.id)return;
  state.projects=state.projects.map(item=>item.id===project.id?{...item,...project}:item);
  if(state.current?.id===project.id){
   const freshWord=project.word_template&&!state.current.word_template;
   state.current=project;render();
   if(restoreExtensionsFocus)$('[data-act="project-extensions"]')?.focus()
   if(freshWord)openEditor(project,'edit');
  }
 }});
}
async function refreshQuota(force=false){
 const selected=runPreferences(state.view==='project'?state.current:null);
 const context=quotaContext(selected);
 if(!state.settings.account||!context)return;
 const ticket=++quotaToken;
 const query=new URLSearchParams({providerId:selected.provider.id,modelId:selected.model.id});
 if(force)query.set('refresh','1');
 try{
  const q=await api('/api/quota?'+query);
  if(ticket!==quotaToken||context!==quotaContext(runPreferences(state.view==='project'?state.current:null)))return;
  state.quota=q;state.quotaContext=context;sidebar();
  if(force)toast(q.message||T('额度已刷新','Balance refreshed'));
 }catch(e){if(force&&ticket===quotaToken)toast(e.message)}
}
async function changeArch(p){if(!p)return;const x=await api(purl('update',p.id),{archived:!p.archived});if(state.view==='project'&&x.archived)state.view='archive';await reload(!x.archived?x.id:null);toast(x.archived?T('项目已归档','Project archived'):T('项目已恢复','Project restored'))}
function rowMenu(button,id){document.querySelector('.menupop')?.remove();const m=document.createElement('div');m.className='menupop';const p=state.projects.find(x=>x.id===id);m.innerHTML=[['m-open',T('项目详情','Open project')],['m-vers',T('版本历史','Version history')],['m-edit',T('编辑项目信息','Edit project details')],['m-archive',p.archived?T('恢复项目','Restore project'):T('归档项目','Archive project')],...(p.archived?[['m-delete',T('删除项目','Delete project')]]:[])].map(([k,s])=>b(k,s,'','','data-id="'+E(id)+'"')).join('');document.body.append(m);const r=button.getBoundingClientRect();m.style.left=Math.max(5,Math.min(innerWidth-m.offsetWidth-5,r.right-m.offsetWidth))+'px';m.style.top=Math.min(innerHeight-m.offsetHeight-5,r.bottom)+'px';}
function formSpeak(){if(!projectPluginOn(state.current,'readAloud'))return;if(!window.speechSynthesis)return toast(T('浏览器未提供朗读功能。','Speech synthesis is unavailable.'));if(speechSynthesis.speaking){speechSynthesis.cancel();return}const utter=new SpeechSynthesisUtterance(strip(state.current.content));utter.lang=document.documentElement.lang;const voice=state.settings.prefs?.voice;utter.voice=speechSynthesis.getVoices().find(x=>x.name===voice||x.voiceURI===voice)||null;speechSynthesis.speak(utter)}
async function act(action,el){
 const p=state.current,id=el.dataset.id;
 if(['settings','model','account','help'].includes(action)){openSettings(action==='settings'?undefined:action);return}
 if(action==='menu'){document.body.classList.toggle('navopen');if(document.body.classList.contains('navopen')){const backdrop=document.createElement('button');backdrop.className='sidebackdrop';backdrop.setAttribute('aria-label',T('收起菜单','Close menu'));backdrop.onclick=()=>{document.body.classList.remove('navopen');backdrop.remove()};document.body.append(backdrop)}return}
 if(!state.settings.account){openSettings('account');return}
 if(action==='find'){
  await move('projects');state.scope='all';render();$('#list-search')?.focus();return
 }
 if(['home','projects','history','archive'].includes(action))return move(action);
 if(action==='studio')return openWorkspaceStudio();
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
 if(action==='edit-doc')return openEditor(p,'edit');
 if(action==='review-doc')return openEditor(p,'review');
 if(action==='export-doc')return openEditor(p,'export');
 if(action==='project-extensions')return openWorkspaceStudio({project:p,section:'extensions'});
 if(action==='chat-generate'||action==='chat-template'){
  let requirements=$('#brief')?.value.trim()||'';
  if(requirements.length>8000){
   requirements='';
   if(action==='chat-generate')toast(T('请在模板窗口填写 8,000 字以内的结构要求。','Enter a template brief of 8,000 characters or less.'));
  }
  return openWorkspaceStudio({project:p,initialAction:action==='chat-generate'?'generate':'',requirements})
 }
 if(action==='chat-jump')return scrollToLatest();
 if(action==='confirm-run'||action==='decline-run')return confirmRun(p,action==='confirm-run');
 if(action==='chat-suggest'){
  const input=$('#brief');if(!input)return;
  const next=[input.value.trimEnd(),el.dataset.brief].filter(Boolean).join('\n\n');
  if(next.length>input.maxLength){toast(T('写作要求已达到字数上限。','The writing brief has reached its length limit.'));return}
  input.value=next;
  input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();input.setSelectionRange(input.value.length,input.value.length);return
 }
 if(action==='toggle-archive')return changeArch(p);
 if(action==='import')return importDialog();
 if(action==='research-web'||action==='research-select'){
  modalClose?.();return researchDialog(p,action==='research-web'?'search':'recommend');
 }
 if(action==='research-reset'){
  await api(purl('source-selection',p.id),{ids:null});await reload(p.id);
  toast(T('后续任务将使用全部项目资料。','New tasks will use all project sources.'));
  return;
 }
 if(action==='tab'){if(el.dataset.key==='history')return openEditor(p,'history');state.tab=el.dataset.key;render();return}
 if(action==='phase'){
  if(p.word_template&&Number(el.dataset.index)>0)return openEditor(p,'edit');
  const i=Number(el.dataset.index);if(i===0||i===1){state.view='project';state.tab=i===0?'sources':'chat';render();if(i===1)$('#brief')?.focus();return}
  if(i===2&&!p.content)return toast(T('请先生成或编辑一份文稿。','Create a draft first.'));
  if(i===3&&p.stage!=='approved')return toast(T('内容审核通过后即可导出终稿。','Approve the manuscript to export the final version.'));
  return openEditor(p,i===2?'review':'export')
 }
 if(action==='see-source'){const s=p.sources.find(x=>x.id===id);if(s)dialog(s.name,researchSourceLink(s.url)+'<pre>'+E(s.text)+'</pre>',null,true);return}
 if(action==='delete-source'){const s=p.sources.find(x=>x.id===id);return confirmBox(T('移除资料','Remove source'),T('从本项目移除 ','Remove from this project: ')+(s?.name||'')+'？',async()=>{await api(purl('remove-source'),{id});await reload(p.id)})}
 if(action==='note')return submitBrief(false);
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
    if(live.job.status!=='running'){
     cursor=null;state.liveDraft=null;await reload(old.id);
     const job=live.job;
     toast(job.status==='error'?job.detail:job.status==='awaiting_confirmation'?T('计划已生成，等待你的确认。','Plan ready for your approval.'):
      job.interaction_mode==='plan'?T('计划已保存到项目对话。','Plan saved to the project conversation.'):
      T('新版本已保存，可以开始审核。','New version saved and ready for review.'));
     return;
    }
   cursor={pid:old.id,job:live.job.id,offset:live.offset,text:(live.reset?'':cursor.text)+live.delta};
    const p={...old,job:live.job,stage:live.stage,agents:live.agents,updated_at:live.updated_at,content:cursor.text};
    state.liveDraft={job:live.job.id,text:cursor.text};
   state.current=p;
   if(state.view==='project'){
    const panel=$('.project-progress[open] .team-detail');
    if(panel&&(old.job.detail!==p.job.detail||JSON.stringify(old.agents)!==JSON.stringify(p.agents)))panel.outerHTML=agents(p);
   }
   if(state.view==='project'&&state.tab==='chat'){
     const scroll=$('#messages'), follow=scroll&&atChatEnd(scroll);
     const preview=$('#chat-live-text');if(preview&&old.content!==p.content)preview.innerHTML=markdown(p.content);
     const status=$('#chat-live-status');if(status&&old.job.detail!==p.job.detail)status.textContent=p.job.detail;
     if(follow)scrollToLatest();else updateChatJump();
   }
  }catch(e){toast(e.message)}finally{state.busy=false}
 },650)
}
document.addEventListener('click',e=>{
 const progress=$('.project-progress[open]');
 if(progress&&!progress.contains(e.target))progress.open=false;
 const btn=e.target.closest('[data-act]');if(!btn&&e.target.closest('.item')){const row=e.target.closest('.item');act('row',{dataset:{id:row.dataset.project}}).catch(e=>toast(e.message))}
 if(btn&&!btn.disabled)act(btn.dataset.act,btn).catch(err=>toast(err.message));
 if(btn?.dataset.act!=='row-menu')document.querySelector('.menupop')?.remove();
});
document.addEventListener('input',e=>{
 if(e.target.id==='brief'&&state.current){
  sessionStorage.setItem('formalex-brief-'+state.current.id,e.target.value);
  refreshComposer()
 }
 if(e.target.id==='list-search'){state.search=e.target.value;const tmp=document.createElement('div');tmp.innerHTML=projectList();$('#project-matches').innerHTML=tmp.querySelector('#project-matches').innerHTML}
});
document.addEventListener('change',e=>{
 if(e.target.id==='scope'){state.scope=e.target.value;render()}
 if(e.target.id==='brief-mode'&&state.current){
  sessionStorage.setItem(briefModeKey(state.current),e.target.value);
  refreshComposer()
 }
 if(state.current)saveRunPreference(e.target,state.current);
});
document.addEventListener('toggle',e=>{
 if(e.target.matches?.('.chat-result')&&e.target.open)renderChatResult(e.target);
 if(e.target.matches?.('.project-progress')&&e.target.isConnected){
  state.progressOpen=e.target.open?e.target.dataset.project:null;
  if(e.target.open&&state.current?.id===e.target.dataset.project){
   const team=e.target.querySelector('.team-detail');
   if(team)team.outerHTML=agents(state.current);
  }
 }
},true);
document.addEventListener('submit',e=>{
 if(e.target.id!=='chat-composer')return;
 e.preventDefault();submitBrief(true).catch(error=>toast(error.message));
});
document.addEventListener('keydown',e=>{
 if(e.target.id!=='brief'||e.key!=='Enter'||e.shiftKey||e.isComposing||e.keyCode===229)return;
 e.preventDefault();
 if(!e.target.form.querySelector('[type="submit"]').disabled)e.target.form.requestSubmit();
});
window.addEventListener('formalex-project',e=>{
 const p=e.detail?.project||e.detail;if(!p?.id)return;
 const i=state.projects.findIndex(x=>x.id===p.id);if(i>=0)state.projects[i]={...state.projects[i],...p};
 if(state.current?.id===p.id){state.current=p;if(state.view==='home'||state.view==='project')render()}startPolling()
});
window.addEventListener('formalex-settings',async e=>{
 try{const before=state.settings.account?.id;state.settings=await api('/api/settings');if(before!==state.settings.account?.id){state.current=null;state.view='home';state.tab='chat';state.quota=null;window.speechSynthesis?.cancel()}
   await reload(state.current?.id);
   window.dispatchEvent(new Event('formalex-settings-ready'));
   if(!state.current||!projectPluginOn(state.current,'readAloud'))window.speechSynthesis?.cancel();
   monitorWorkspace();if(!e.detail?.reason||!['prefs','capabilities'].includes(e.detail.reason))refreshQuota();
  }catch(err){if(err.code==='workspace_access_denied')showConnectionError(err);else toast(err.message)}
});
matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change',prefs);
document.addEventListener('keydown',e=>{
 if(e.key!=='Escape')return;
 document.querySelector('.menupop')?.remove();document.body.classList.remove('navopen');$('.sidebackdrop')?.remove();
 const progress=$('.project-progress[open]');
 if(progress&&!modalClose&&!document.querySelector('dialog[open]')){
  progress.open=false;progress.querySelector('summary')?.focus();
 }
});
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
async function submitBrief(doRun){
 const input=$('#brief'),value=input?.value,p=state.current;
 const instruction=value?.trim();
 if(!p||p.archived||p.word_template||!instruction||isRunning(p)||isAwaiting(p))return;
 const model=runModelParams(p);
 if(doRun&&!model){openSettings('model');return}
 const key=briefKey(p),account=state.settings.account?.id;
 if(pendingBriefs.has(key))return;
 const mode=draftingMode(p);
 const modeKey=briefModeKey(p);
 pendingBriefs.add(key);refreshComposer();
 try{
  const project=await api(purl(doRun?'run':'messages',p.id),doRun?
   {instruction,revision:mode==='revision',...model,mode:runPreferences(p).mode}:{content:instruction});
  if(readBrief(p.id)===value)sessionStorage.removeItem('formalex-brief-'+p.id);
  if(doRun)sessionStorage.removeItem(modeKey);
  if(!applyRunUpdate(project,account))return;
  if(!doRun)toast(T('备注已保存到项目对话','Note saved to the project conversation'));
 }finally{
  pendingBriefs.delete(key);
  if(state.current?.id===p.id&&state.settings.account?.id===account)refreshComposer();
 }
}
function saveRunPreference(control,p){
 if(!['run-model','run-effort','run-mode'].includes(control.id))return;
 const preferences=storedRunPreferences(p);
 if(control.id==='run-model'){
  [preferences.providerId,preferences.modelId]=JSON.parse(control.value);
 }else if(control.id==='run-effort'){
  preferences.effort=control.value;
 }else{
  preferences.mode=control.value;
 }
 localStorage.setItem(preferenceKey(p),JSON.stringify(preferences));
 if(control.id==='run-model'){
  const selected=runPreferences(p);
  control.closest('label').title=selected.provider.name+' · '+(selected.model.label||selected.model.name);
  const effort=$('#run-effort');
  if(effort){
   const fixed=selected.model.reasoning===false;
   effort.value=selected.effort;
   effort.disabled=fixed;
   effort.closest('label').title=fixed?
    T('此模型使用供应商的默认强度','This model uses the provider default'):T('思考强度','Thinking effort');
  }
  sidebar();void refreshQuota();
 }else if(control.id==='run-mode'){
  control.closest('label').title=runModes()[preferences.mode][1];
 }
 refreshComposer();
}
function applyRunUpdate(project,account){
 if(state.settings.account?.id!==account)return false;
 state.projects=state.projects.map(item=>item.id===project.id?{...item,...project}:item);
 if(state.current?.id===project.id){
  state.liveDraft=isRunning(project)?{job:project.job.id,text:''}:null;
  state.current=project;render();
  if(state.view==='project'&&state.tab==='chat')scrollToLatest();
 }
 startPolling();return true;
}
async function confirmRun(p,confirm){
 if(!isAwaiting(p)||p.archived||!p.job.token)return;
 const key=briefKey(p),account=state.settings.account?.id;
 if(pendingBriefs.has(key))return;
 pendingBriefs.add(key);refreshComposer();
 try{
  const project=await api(purl('run/confirm',p.id),{token:p.job.token,confirm});
  if(applyRunUpdate(project,account)&&!confirm)toast(T('已取消执行。','Run canceled.'));
 }finally{
  pendingBriefs.delete(key);
  if(state.current?.id===p.id&&state.settings.account?.id===account)refreshComposer();
 }
}
