'use strict';
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="session-token"]').content;
let jobs = [], filter = 'all', view = 'queue', busy = false, toastTimer, online = false;
const activeStates = new Set(['queued', 'analyzing', 'downloading', 'processing']);
const labels = {queued:'排队中',analyzing:'解析中',downloading:'下载中',processing:'合并 / 转换中',completed:'已完成',failed:'失败',cancelled:'已取消',ready:'已解析，待下载'};
const icon = name => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const safeLink = value => {try { const u = new URL(value); return ['http:', 'https:'].includes(u.protocol) ? escape(u.href) : '#'; } catch { return '#'; }};
const bytes = n => {if (!Number.isFinite(n) || n <= 0) return '—'; const units=['B','KB','MB','GB']; const i=Math.min(3,Math.floor(Math.log(n)/Math.log(1024)));return `${(n/1024**i).toFixed(i > 1 ? 1 : 0)} ${units[i]}`;};
const duration = s => {s=Math.floor(s||0);return s>=3600?`${Math.floor(s/3600)}:${String(Math.floor(s/60)%60).padStart(2,'0')}:${String(s%60).padStart(2,'0')}`:`${Math.floor(s/60)}:${String(s%60).padStart(2,'0')}`;};
function toast(message) {$('toast').textContent=message;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,4200);}
async function api(path, data) {
  const response=await fetch(path, data === undefined ? {cache:'no-store'} : {method:'POST',headers:{'Content-Type':'application/json','X-Shiying-Token':token},body:JSON.stringify(data)});
  const body=await response.json();if(!response.ok) throw new Error(body.error||'操作未完成，请重试。');return body;
}
function urls() {return [...new Set($('links').value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean))];}
function updateCount() {const n=urls().length;$('link-count').textContent=`${n} / 50`;$('link-count').classList.toggle('over-limit',n>50);if(!$('form-error').hidden){$('form-error').hidden=true;}}
function showError(message) {$('form-error').textContent=message;$('form-error').hidden=false;}
function options() {return {mode:document.querySelector('input[name="mode"]:checked').value,quality:$('quality').value,container:$('container').value,proxy:$('proxy').value.trim(),connections:Number($('connections').value)};}
async function submit(parseOnly) {
  if(busy)return;const list=urls();
  if(!list.length){showError('请先添加至少一个视频链接。');$('links').focus();return;}
  if(list.length>50){showError('每批最多 50 条链接，请分批添加。');return;}
  const invalid=list.find(u=>{try{const p=new URL(u);return !['http:','https:'].includes(p.protocol)||!p.hostname;}catch{return true;}});
  if(invalid){showError('有链接格式不正确，请确保每行只有一个以 http:// 或 https:// 开头的链接。');return;}
  busy=true;$('submit-button').disabled=true;$('parse-button').disabled=true;$('submit-button').querySelector('span').textContent='正在加入队列…';
  const submitted=$('links').value;
  try{const result=await api('/api/batch',{urls:list,options:options(),parse_only:parseOnly});if($('links').value===submitted)$('links').value='';updateCount();filter='all';setView('queue');toast(`已添加 ${result.ids.length} 个任务${result.skipped?`，跳过 ${result.skipped} 条重复链接`:''}`);await refresh();}
  catch(error){showError(error.message==='Failed to fetch'?'无法连接本机服务，请检查启动窗口。':error.message);}
  finally{busy=false;$('submit-button').disabled=false;$('parse-button').disabled=false;$('submit-button').querySelector('span').textContent='开始批量下载';}
}
function filtered() {return jobs.filter(j=>(view!=='history'||j.status==='completed')&&(filter==='all'||filter==='active'&&(activeStates.has(j.status)||j.status==='ready')||filter==='completed'&&j.status==='completed'||filter==='failed'&&['failed','cancelled'].includes(j.status)));}
function row(j) {
  const opt=j.options||{};const q=opt.quality==='best'?'最佳可用':`${opt.quality}p 上限`;
  const meta=[j.source,j.uploader,opt.mode==='audio'?'MP3 · 192 kbps':`${opt.container==='mp4'?'MP4':'原始封装'} · ${q}`].filter(Boolean).map(escape).join(' · ');
  let status=j.cancelling?'正在取消…':labels[j.status]||'等待中';
  let progress='';
  if(['downloading','processing'].includes(j.status)){
    progress=`<progress value="${Math.max(0,Math.min(100,j.progress||0))}" max="100" aria-label="${escape(j.title)} 下载进度"></progress><div class="transfer"><span>${j.status==='processing'?'正在处理文件':j.speed?bytes(j.speed)+'/s':'正在连接…'}</span><span>${j.status==='downloading'&&j.eta?`剩余 ${duration(j.eta)}`:''}</span></div>`;
  }else if(j.status==='completed'){progress=`<p class="job-size">${bytes(j.total)}${j.file_available?'':' · 文件已移动或删除'}</p>`;}
  let action='';
  if(j.status==='completed'&&j.file_available){action=`<a class="save-file" href="${escape(j.file_url)}" download>${icon('download')}保存文件</a>`;}
  else if(activeStates.has(j.status)){action=`<button class="text-button subtle" data-action="cancel" data-id="${j.id}" ${j.cancelling?'disabled':''}>取消</button>`;}
  else if(['failed','cancelled','ready'].includes(j.status)){action=`<button class="text-button" data-action="${j.status==='ready'?'download':'retry'}" data-id="${j.id}">${icon(j.status==='ready'?'download':'retry')}${j.status==='ready'?'开始下载':'重试'}</button>`;}
  const error=j.error?`<div class="error-detail">${escape(j.error)}${j.detail?`<details><summary>查看详情</summary><pre>${escape(j.detail)}</pre></details>`:''}</div>`:'';
  return `<article class="job-row" data-job="${j.id}"><div class="thumbnail">${icon(opt.mode==='audio'?'audio':'video')}${j.thumbnail?`<img src="${safeLink(j.thumbnail)}" alt="" loading="lazy" referrerpolicy="no-referrer">`:''}${j.duration?`<span class="duration">${duration(j.duration)}</span>`:''}</div><div class="job-info"><a class="job-title" href="${safeLink(j.url)}" target="_blank" rel="noopener noreferrer" title="${escape(j.title)}">${escape(j.title)}</a><p class="job-meta">${meta}</p></div><div class="job-progress"><div class="job-status ${escape(j.status)}"><span class="job-status-label">${j.status==='completed'?icon('check'):''}${status}</span>${j.status==='downloading'?`<span>${Math.floor(j.progress||0)}%</span>`:''}</div>${progress}</div><div class="job-actions">${action}</div>${error}</article>`;
}
function render() {
  const scope=view==='history'?jobs.filter(j=>j.status==='completed'):jobs;
  const counts={all:scope.length,active:scope.filter(j=>activeStates.has(j.status)||j.status==='ready').length,completed:scope.filter(j=>j.status==='completed').length,failed:scope.filter(j=>['failed','cancelled'].includes(j.status)).length};
  document.querySelectorAll('.filter-tab').forEach(b=>{b.classList.toggle('active',b.dataset.filter===filter);b.setAttribute('aria-selected',String(b.dataset.filter===filter));b.querySelector('span').textContent=counts[b.dataset.filter];b.hidden=view==='history'&&b.dataset.filter!=='all';});
  $('queue-total').textContent=`${scope.length} 个任务`;$('start-ready').hidden=view==='history'||!jobs.some(j=>j.status==='ready');$('retry-all').hidden=view==='history'||!jobs.some(j=>j.status==='failed');$('clear-history').disabled=!jobs.some(j=>['completed','failed','cancelled'].includes(j.status));
  const items=filtered();
  if(items.length){
    const openDetails=new Set([...document.querySelectorAll('.job-row details[open]')].map(d=>d.closest('.job-row').dataset.job));
    const focused=document.activeElement;const focusId=focused?.dataset?.id,focusAction=focused?.dataset?.action;
    $('queue-content').innerHTML=items.map(row).join('');
    for(const id of openDetails){const d=$('queue-content').querySelector(`[data-job="${id}"] details`);if(d)d.open=true;}
    if(focusId&&focusAction){$('queue-content').querySelector(`[data-id="${focusId}"][data-action="${focusAction}"]`)?.focus({preventScroll:true});}
    $('queue-content').querySelectorAll('img').forEach(img=>img.addEventListener('error',()=>img.remove(),{once:true}));
  }else{
    const title=scope.length?'这里还没有符合条件的任务':view==='history'?'还没有完成的下载':'你的下一份收藏，从一个链接开始';
    const sub=scope.length?'试试切换其他筛选条件。':view==='history'?'已完成的视频会保留在这里，方便再次取用。':'添加视频链接后，下载进度和文件会出现在这里。';
    $('queue-content').innerHTML=`<div class="empty-state"><div class="empty-icon">${icon('video')}</div><h3>${title}</h3><p>${sub}</p>${view==='queue'&&!scope.length?'<button id="focus-input" class="text-button">添加第一个链接</button>':''}</div>`;
    $('focus-input')?.addEventListener('click',()=>$('links').focus());
  }
}
let lastSnapshot='';
async function refresh() {
  try{const data=await api('/api/jobs');const next=JSON.stringify(data.jobs);jobs=data.jobs;if(next!==lastSnapshot){lastSnapshot=next;render();}online=true;$('connection-error').hidden=true;}
  catch{$('connection-error').hidden=false;online=false;}
  $('engine-state').classList.toggle('online',online);$('engine-state').classList.toggle('offline',!online);$('engine-state').lastElementChild.textContent=online?'本机引擎已就绪':'本机服务未连接';
}
function setView(next) {view=next;filter='all';document.querySelectorAll('[data-view]').forEach(b=>{b.classList.toggle('active',b.dataset.view===view);if(b.dataset.view===view)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});$('composer').hidden=view==='history';$('page-heading').textContent=view==='history'?'下载记录':'批量下载';$('page-description').textContent=view==='history'?'留在本地的好内容，随时回来取用。':'好内容，留一份。粘贴链接，剩下的交给拾影。';$('queue-heading').textContent=view==='history'?'已完成下载':'下载队列';render();}
async function bulkAction(status, action) {const ids=jobs.filter(j=>j.status===status).map(j=>j.id);for(const id of ids){try{await api('/api/action',{id,action});}catch(e){toast(e.message);}}await refresh();}
$('links').addEventListener('input',updateCount);
$('links').addEventListener('keydown',e=>{if((e.metaKey||e.ctrlKey)&&e.key==='Enter'){e.preventDefault();submit(false);}});
$('submit-button').addEventListener('click',()=>submit(false));$('parse-button').addEventListener('click',()=>submit(true));
$('paste-button').addEventListener('click',async()=>{try{const text=await navigator.clipboard.readText();$('links').value+=($('links').value.trim()?'\n':'')+text;updateCount();$('links').focus();}catch{toast('请在输入框中按 ⌘V 或 Ctrl+V 粘贴链接。');$('links').focus();}});
$('import-button').addEventListener('click',()=>$('import-file').click());
$('import-file').addEventListener('change',async e=>{const f=e.target.files[0];if(!f)return;if(f.size>262144){toast('TXT 文件过大，请使用小于 256 KB 的链接列表。');e.target.value='';return;}try{$('links').value+=($('links').value.trim()?'\n':'')+(await f.text()).replace(/^\uFEFF/,'');updateCount();toast('链接已导入，请确认格式后下载。');}catch{toast('读取文件失败，请重新选择。');}e.target.value='';});
$('clear-input').addEventListener('click',()=>{$('links').value='';updateCount();$('links').focus();});
$('focus-input').addEventListener('click',()=>$('links').focus());
document.querySelectorAll('input[name="mode"]').forEach(r=>r.addEventListener('change',()=>{const audio=options().mode==='audio';$('video-options').hidden=audio;$('quality-note').hidden=audio;$('audio-description').hidden=!audio;savePreferences();}));
document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>setView(b.dataset.view)));
document.querySelectorAll('.filter-tab').forEach(b=>b.addEventListener('click',()=>{filter=b.dataset.filter;render();}));
document.querySelector('.filter-tabs').addEventListener('keydown',e=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;const tabs=[...document.querySelectorAll('.filter-tab:not([hidden])')];let i=tabs.indexOf(document.activeElement);if(i<0)return;e.preventDefault();i=e.key==='Home'?0:e.key==='End'?tabs.length-1:(i+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;tabs[i].click();tabs[i].focus();});
$('queue-content').addEventListener('click',async e=>{const b=e.target.closest('[data-action]');if(!b||b.disabled)return;b.disabled=true;try{await api('/api/action',{id:b.dataset.id,action:b.dataset.action});await refresh();}catch(error){toast(error.message);b.disabled=false;}});
$('start-ready').addEventListener('click',()=>bulkAction('ready','download'));$('retry-all').addEventListener('click',()=>bulkAction('failed','retry'));
$('clear-history').addEventListener('click',async()=>{try{await api('/api/clear',{});lastSnapshot='';await refresh();toast('记录已清除，本机文件已保留。');}catch(e){toast(e.message);}});
$('open-folder').addEventListener('click',async()=>{try{await api('/api/open-folder',{});}catch(e){toast(e.message);}});
$('help-button').addEventListener('click',()=>$('help-dialog').showModal());$('close-help').addEventListener('click',()=>$('help-dialog').close());$('help-dialog').addEventListener('click',e=>{if(e.target===$('help-dialog')){const r=e.target.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)e.target.close();}});
function savePreferences(){try{localStorage.setItem('shiying-preferences',JSON.stringify(options()));}catch{}}
['quality','container','proxy','connections'].forEach(id=>$(id).addEventListener('change',savePreferences));
try{const saved=JSON.parse(localStorage.getItem('shiying-preferences'));if(saved){if([...$('quality').options].some(o=>o.value===saved.quality))$('quality').value=saved.quality;if(['mp4','original'].includes(saved.container))$('container').value=saved.container;if(typeof saved.proxy==='string')$('proxy').value=saved.proxy;if([1,4,8].includes(saved.connections))$('connections').value=String(saved.connections);if(saved.mode==='audio'){document.querySelector('input[value="audio"]').checked=true;$('video-options').hidden=true;$('quality-note').hidden=true;$('audio-description').hidden=false;}}}catch{}
async function poll(){await refresh();setTimeout(poll,document.hidden?3500:1100);}
api('/api/status').then(s=>{if(!s.ffmpeg)toast('音视频处理组件未就绪，请重新运行启动程序。');}).catch(()=>{});
poll();
