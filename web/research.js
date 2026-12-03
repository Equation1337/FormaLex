import {icon} from './icons.js';
import {openKnowledge} from './knowledge.js';

const t = (zh, en) => document.documentElement.lang === 'en' ? en : zh;
const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
}[char]));
const maxAllowed = 50;

function link(value) {
  try {
    const url = new URL(value);
    if (url.protocol === 'https:' && !url.username && !url.password) return url.href;
  } catch {}
  return '';
}

export function researchSourceLink(url) {
  const checked = link(url);
  return checked ? '<a href="'+escape(checked)+'" target="_blank" rel="noopener noreferrer">'+
    t('查看来源', 'Open source')+'</a>' : '';
}

function button(action, label, primary = false, disabled = false) {
  return '<button type="button" class="btn'+(primary?' primary':'')+'" data-research="'+action+'"'+
    (disabled?' disabled':'')+'>'+escape(label)+'</button>';
}

function providerName(provider) {
  if(provider==='crossref')return 'Crossref';
  if(provider==='wikimedia')return t('维基百科','Wikipedia');
  return provider||'';
}

export function openResearch({project, mode, api, accountId, modelOptions, onSettings, onUpdate, requirement = ''}) {
  const previous = document.querySelector('.research-dialog[open]');
  if (previous) { previous.focus(); return; }
  const before = document.activeElement;
  const dialog = document.createElement('dialog');
  dialog.className = 'dialog wide research-dialog';
  dialog.setAttribute('aria-labelledby', 'research-title');
  const online = mode === 'search';
  dialog.innerHTML = '<header><h2 id="research-title">'+(online?t('联网查找','Find sources online'):t('AI 选资料','AI source selection'))+'</h2>'+
    '<button type="button" class="iconbtn" data-research="close" aria-label="'+t('关闭','Close')+'">'+icon('x')+'</button></header>'+
    '<div data-research-body></div><p class="research-status" role="status" aria-live="polite"></p>';
  const body = dialog.querySelector('[data-research-body]');
  const status = dialog.querySelector('.research-status');
  document.body.append(dialog);

  const sources = Array.isArray(project.sources) ? project.sources : [];
  const initial = Array.isArray(project.source_selection) ? project.source_selection : sources.map(source=>source.id);
  const allowed = new Set(initial.slice(0,maxAllowed));
  const checked = new Set();
  const base = '/api/projects/'+encodeURIComponent(project.id)+'/research/';
  let stage = 'input', busy = false, scope = 'all', destination = 'project', result = null, disclosure = null;
  let request = null;
  requirement = requirement.trim().slice(0,2000);

  const canRecommend = () => allowed.size > 0 && allowed.size <= maxAllowed;
  const submit = label => '<button type="submit" class="btn primary"'+(busy||(!online&&!canRecommend())?' disabled':'')+'>'+
    escape(label)+'</button>';
  const option = (id, label, current) => '<option value="'+id+'"'+(id===current?' selected':'')+'>'+escape(label)+'</option>';
  const notice = (message='', error=false) => {
    status.textContent = message;
    status.classList.toggle('errornote',error);
  };
  function inputView() {
    const scopePicker = online ? '<label>'+t('搜索范围','Search scope')+'<select name="scope">'+
      option('all',t('综合','All sources'),scope)+option('papers',t('学术文献','Academic papers'),scope)+
      option('web',t('百科资料','Encyclopedia'),scope)+'</select></label>' :
      '<fieldset class="research-inputs"><legend>'+t('本次允许筛选的项目资料','Project sources allowed for this selection')+'</legend>'+
      (sources.length?sources.map(source=>'<label class="research-check">'+
      '<input name="allowed" type="checkbox" value="'+escape(source.id)+'"'+(allowed.has(source.id)?' checked':'')+'>'+
      '<span>'+escape([source.ref,source.name].filter(Boolean).join(' · '))+'</span></label>').join(''):
      '<p class="info">'+t('项目还没有资料。请先导入文件、文字或联网结果。','This project has no sources yet. Import files, text, or online results first.')+'</p>')+
      '</fieldset>'+(sources.length>maxAllowed?'<p class="info" data-research-limit>'+selectionHint()+'</p>':'');
    const model = modelOptions();
    return '<form data-research-form>'+ '<label>'+t('写作需求','Writing brief')+
      '<textarea name="requirement" rows="4" required maxlength="2000" placeholder="'+
      t('例如：找有关城市热岛缓解的近期综述和案例。','For example, find recent reviews and case studies on urban heat mitigation.')+'">'+
      escape(requirement)+'</textarea></label>'+scopePicker+
      '<p class="info">'+(online?
        t('模型会整理关键词，再查询公开索引。你可以逐条核对摘要与链接。','The model prepares queries for public indexes. Review each excerpt and link before saving.') :
        t('先预览将发送给模型的需求与资料摘录，再确认发送。','Preview the brief and source excerpts before sending them to the model.'))+'</p>'+
      '<div class="actions">'+(!model?button('settings',t('配置模型','Set up a model'),true):
        submit(online?t('开始查找','Find sources'):t('预览发送内容','Preview request')))+
      '</div></form>';
  }
  function selectionHint(){
    return t('已勾选 '+allowed.size+' 份，每次最多评估 '+maxAllowed+' 份。','Selected '+allowed.size+'. Review up to '+maxAllowed+' sources per request.');
  }
  function previewView() {
    const {requirement:brief, candidates = []} = disclosure.payload || {};
    const passages = candidates.map(item=>'<li><strong>'+escape(item.title||item.id)+'</strong>'+
      '<p>'+escape(item.excerpt||t('无可用摘录','No excerpt available'))+'</p></li>').join('');
    return '<section class="research-disclosure"><h3>'+t('确认发送范围','Confirm what to send')+'</h3>'+
      '<p class="info">'+escape([disclosure.endpoint,disclosure.model].filter(Boolean).join(' · '))+'</p>'+
      '<div class="research-preview" tabindex="0" aria-label="'+t('发送内容预览','Content to send')+'">'+
      '<h4>'+t('写作需求','Writing brief')+'</h4><p>'+escape(brief||requirement)+'</p>'+
      (passages?'<h4>'+t('资料摘录','Source excerpts')+'</h4><ul>'+passages+'</ul>':'')+'</div>'+
      '<details class="research-queries"><summary>'+t('查看完整请求','Show full request')+'</summary><pre tabindex="0">'+
      escape(JSON.stringify(disclosure.payload,null,2))+'</pre></details>'+
      '<div class="actions">'+button('edit',t('返回修改','Back to edit'),false,busy)+
      button('send',t('确认发送','Confirm and send'),true,busy)+'</div></section>';
  }
  function resultRows() {
    if (!result.items.length) return '<p class="research-empty">'+(online?
      t('没有找到符合需求的资料，可以调整关键词后再试。','No results found. Try adjusting the brief.') :
      t('模型没有推荐这批资料中的任何一项，可以调整范围或需求后再试。','The model did not recommend any of these sources. Adjust the scope or brief and try again.'))+'</p>';
    return '<div class="research-results">'+result.items.map(item=>{
      const known = sources.find(source=>source.id===item.id);
      const title = item.title||item.name||known?.name||item.id;
      const provenance = [known?.ref,providerName(item.provider),item.year].filter(Boolean).join(' · ');
      const sourceLink = researchSourceLink(item.url||known?.url);
      return '<article class="research-result"><label class="research-check">'+
        '<input name="picked" type="checkbox" value="'+escape(item.id)+'"'+(checked.has(item.id)?' checked':'')+
        (busy?' disabled':'')+'><strong>'+escape(title)+'</strong></label>'+
        (provenance||sourceLink?'<div class="research-meta">'+(provenance?'<span>'+escape(provenance)+'</span>':'')+sourceLink+'</div>':'')+
        (item.excerpt?'<p>'+escape(item.excerpt)+'</p>':'')+
        (item.reason?'<p class="research-reason"><strong>'+t('推荐理由','Why it fits')+'</strong> '+escape(item.reason)+'</p>':'')+
        '</article>';
    }).join('')+'</div>';
  }
  function resultView() {
    const summary = online?
      t('勾选审核通过的条目。保存内容包含来源链接及公开摘要。','Select the sources you approve. Saved entries contain the source link and any public excerpt.') :
      t('核对推荐结果。点击应用后，新任务会使用你选中的项目资料。','Review the recommendations. Once applied, new tasks will use the sources you select.');
    const hints = Array.isArray(result.warnings) && result.warnings.length ?
      '<ul class="research-warnings">'+result.warnings.map(warning=>'<li>'+escape(warning)+'</li>').join('')+'</ul>' : '';
    const queries = online && Array.isArray(result.queries) && result.queries.length ?
      '<details class="research-queries"><summary>'+t('检索关键词','Search terms')+'</summary><p>'+
      escape(result.queries.join(' · '))+'</p></details>' : '';
    const destinationPicker = online && result.items.length ? '<label>'+t('保存到','Save to')+'<select name="destination"'+
      (busy?' disabled':'')+'>'+option('project',t('当前项目资料','This project'),destination)+
      option('vault',t('加密知识库','Encrypted knowledge library'),destination)+'</select></label>'+
      (destination==='vault'?'<p class="info">'+t('可先打开知识库解锁。','Open the library to unlock it before saving.')+
        ' '+button('vault',t('打开知识库','Open library'),false,busy)+'</p>':''):'';
    return '<p class="info">'+summary+'</p>'+queries+hints+resultRows()+destinationPicker+
      '<div class="actions">'+button('edit',t('调整需求','Edit brief'),false,busy)+
      (result.items.length?button('apply',online?t('加入已选资料','Add selected sources'):t('应用资料筛选','Apply selection'),
        true,busy||!checked.size):'')+'</div>';
  }
  function render() {
    body.innerHTML = stage==='input'?inputView():stage==='preview'?previewView():resultView();
    if (busy) body.querySelectorAll('button,input,select,textarea').forEach(control=>control.disabled=true);
    dialog.querySelector('[data-research="close"]').disabled=busy;
  }
  async function run(message, action) {
    if (busy) return;
    busy = true;
    notice(message);
    render();
    try { await action(); if(dialog.open)notice(); }
    catch(error) { if(dialog.open)notice(error.message,true); }
    finally {
      busy = false;
      if(dialog.open)render();
    }
  }
  function showResults(response) {
    if (!dialog.open) return;
    if(!Array.isArray(response.items)||(response.items.length&&!response.token)){
      throw new Error(t('没有取得有效的资料结果，请重试。','No valid results were returned. Try again.'));
    }
    result = response;
    checked.clear();
    if (!online) response.items.forEach(item=>checked.add(item.id));
    stage = 'results';
  }
  dialog.addEventListener('input',event=>{
    if(event.target.name==='requirement')requirement=event.target.value;
  });
  dialog.addEventListener('change',event=>{
    const field = event.target;
    if(field.name==='scope')scope=field.value;
    if(field.name==='allowed'){
      if(field.checked)allowed.add(field.value);else allowed.delete(field.value);
      const send=body.querySelector('[type="submit"]'),limit=body.querySelector('[data-research-limit]');
      if(send)send.disabled=!canRecommend();
      if(limit)limit.textContent=selectionHint();
    }
    if(field.name==='picked'){
      if(field.checked)checked.add(field.value);else checked.delete(field.value);
      body.querySelector('[data-research="apply"]').disabled=!checked.size;
    }
    if(field.name==='destination'){destination=field.value;render();body.querySelector('[name="destination"]').focus()}
  });
  dialog.addEventListener('submit',event=>{
    if(!event.target.matches('[data-research-form]'))return;
    event.preventDefault();
    const model = modelOptions();
    if(!model){onSettings();return}
    const brief = requirement.trim();
    if(!brief){notice(t('请填写写作需求。','Enter your writing brief.'),true);return}
    if(online){
      void run(t('正在联网查找并筛选资料…','Searching public sources…'),async()=>{
        showResults(await api(base+'search',{requirement:brief,scope,...model}));
      });
      return;
    }
    if(!canRecommend())return;
    request={requirement:brief,source_ids:[...allowed],...model};
    void run(t('正在准备发送预览…','Preparing the request preview…'),async()=>{
      const response=await api(base+'recommend',{...request,preview:true});
      if(!dialog.open)return;
      if(!response.preview?.token)throw new Error(t('没有取得有效的发送预览。','No valid request preview was returned.'));
      disclosure=response.preview;
      stage='preview';
    });
  });
  dialog.addEventListener('click',event=>{
    const action=event.target.closest('[data-research]')?.dataset.research;
    if(action==='close'){if(!busy)dialog.close();return}
    if(busy)return;
    if(action==='settings')onSettings();
    if(action==='vault')openKnowledge({accountId});
    if(action==='edit'){stage='input';notice();render();body.querySelector('textarea').focus()}
    if(action==='send')void run(t('模型正在评估资料…','The model is reviewing your sources…'),async()=>{
      showResults(await api(base+'recommend',{...request,confirmed:true,preview_token:disclosure.token}));
    });
    if(action==='apply'&&checked.size)void run(t('正在保存选择…','Saving your selection…'),async()=>{
      const payload={token:result.token,ids:[...checked]};
      const response=await api(base+(online?'import':'select'),online?{...payload,destination}:payload);
      if(dialog.open)dialog.close();
      await onUpdate(response,online?destination:'select');
    });
  });
  dialog.addEventListener('cancel',event=>{if(busy)event.preventDefault()});
  const accountChanged=event=>{
    if(Object.hasOwn(event.detail||{},'account')&&event.detail.account?.id!==accountId){dialog.close();return}
  };
  const settingsReady=()=>{if(!busy&&stage==='input')render()};
  window.addEventListener('formalex-settings',accountChanged);
  window.addEventListener('formalex-settings-ready',settingsReady);
  dialog.addEventListener('close',()=>{
    window.removeEventListener('formalex-settings',accountChanged);
    window.removeEventListener('formalex-settings-ready',settingsReady);
    dialog.remove();
    if(before?.isConnected)before.focus();
  },{once:true});
  render();
  dialog.showModal();
  body.querySelector('textarea')?.focus();
}
