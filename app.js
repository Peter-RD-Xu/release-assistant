'use strict';
const byId=id=>document.getElementById(id);
const escapeHtml=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let bridge='',session='',engineeringReview=null,finalReview=null,busy=false;
let configuredModels=[],releaseFunction='Production version';
const parameters=new URLSearchParams(location.hash.slice(1));
const candidate=parameters.get('bridge')||'';
if(/^http:\/\/127\.0\.0\.1:[0-9]{1,5}$/.test(candidate)&&/^[A-Za-z0-9_-]{30,100}$/.test(parameters.get('session')||'')){
  bridge=candidate;session=parameters.get('session');
}
// Connection secrets live only in this page's memory, never storage or request URLs.
if(location.hash)history.replaceState(null,'',location.pathname+location.search);
function showError(error){byId('error').textContent=error.message||String(error);byId('error').hidden=false;
  if(bridge&&session&&location.origin!==bridge){byId('local-fallback-link').href=bridge+'/#'+new URLSearchParams({bridge,session});byId('local-fallback').hidden=false;}}
function clearError(){byId('error').hidden=true;byId('error').textContent='';}
function setBusy(value,label='Reading GitHub…'){
  busy=value;byId('busy').hidden=!value;byId('busy').textContent=label;
  document.querySelectorAll('button,input,select,textarea').forEach(control=>{control.disabled=value;});
  if(!value)updateConfirmation();
}
async function request(path,payload){
  if(!bridge||!session)throw new Error('Start the connection helper and open its temporary connection link.');
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),path==='session'?12000:180000);
  try{
    const response=await fetch(bridge+'/api/'+path,{method:payload?'POST':'GET',cache:'no-store',credentials:'omit',
      headers:{'X-Release-Session':session,...(payload?{'Content-Type':'application/json'}:{})},
      body:payload?JSON.stringify(payload):undefined,signal:controller.signal});
    const data=await response.json();
    if(!response.ok)throw new Error(data.error||'The connection request failed.');
    return data;
  }catch(error){
    if(error.name==='AbortError')throw new Error('The request timed out. Refresh progress before retrying; a GitHub step may already have completed.');
    if(error instanceof TypeError)throw new Error('Cannot reach the local helper. Keep it running, allow this site to connect to your local network, or use the local interface link from the helper window.');
    throw error;
  }finally{clearTimeout(timer);}
}
async function action(task,label){if(busy)return;clearError();setBusy(true,label);try{await task();}catch(error){showError(error);}finally{setBusy(false);}}
const selection=()=>({model:byId('model').value,version:byId('version').value.trim().replace(/^v/,'')});
function invalidate(){engineeringReview=null;finalReview=null;byId('review-panel').hidden=true;byId('confirm-panel').hidden=true;byId('result-panel').hidden=true;}
function link(url,label){return `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`;}
function renderProgress(context){
  const p=byId('progress');
  p.innerHTML=`<p><strong>${escapeHtml(context.branch)}</strong> ${context.branchExists?'':'(will be created from '+escapeHtml(context.source)+')'}</p><p class="source">${escapeHtml(context.path)} · commit <code>${escapeHtml(context.head.slice(0,12))}</code></p>`;
  if(context.production){
    p.innerHTML+=`<p>${link(context.production.url,context.finalTag+' — published')}</p>`;
    if(context.pr)p.innerHTML+=`<p>${link(context.pr.url,context.pr.merged?'PR merged — cycle complete':'Open release PR')}</p>`;
    else p.innerHTML+='<button type="button" id="recover-pr">Create missing PR to main</button>';
    return;
  }
  const latest=context.engineering.at(-1);
  p.innerHTML+=`<p>Next engineering release: <strong>${escapeHtml(context.nextTag)}</strong></p>`;
  if(latest){
    p.innerHTML+=`<p>Latest in this cycle: ${link(latest.url,latest.tag)} · Vehicle validation is decided by you.</p><div class="actions"><button type="button" id="prepare-final">Prepare production release</button>${link(context.actionsUrl,'View CI builds')}</div>`;
  }
}
function inferTable(){
  const lines=byId('table').value.split(/\r?\n/),markdown=lines.some(l=>/^\s*\|/.test(l));
  const rows=lines.map(l=>(markdown?l.trim().replace(/^\|/,'').replace(/\|$/,'').split('|'):l.split('\t')).map(c=>c.trim()));
  const index=rows.findIndex(r=>r.some(c=>c.toLowerCase()==='function'));
  if(index<0)return;
  const title=rows.slice(0,index).flat().join(' ').toUpperCase();
  const models=configuredModels.filter(model=>new RegExp('\\b'+model.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'\\b').test(title));
  if(new Set(models).size===1)byId('model').value=models[0];
  const header=rows[index].map(c=>c.toLowerCase()),fn=header.indexOf('function'),target=header.indexOf('target version');
  const bsp=rows.slice(index+1).find(r=>r[fn]?.toLowerCase()===releaseFunction.toLowerCase());
  if(bsp&&/^v?\d+\.\d+\.\d+$/.test(bsp[target]||''))byId('version').value=bsp[target].replace(/^v/,'');
}
function renderReview(review){
  engineeringReview=review;finalReview=null;byId('confirm-panel').hidden=true;renderProgress(review);
  const panel=byId('review-panel');panel.hidden=false;
  panel.innerHTML=`<h2>Review import</h2><div class="summary"><strong>${escapeHtml(review.model)}</strong><span>${escapeHtml(review.version)}</span><span>${review.changes} change${review.changes===1?'':'s'} · ${review.rows.length-review.changes} unchanged</span></div><p class="source">Compared with ${escapeHtml(review.source)}: ${escapeHtml(review.path)}. Spreadsheet Current Version is ignored.</p><table class="versions" aria-label="Component version changes"><thead><tr><th scope="col">Component</th><th scope="col">.inc</th><th scope="col">Target</th><th scope="col">Status</th></tr></thead><tbody>${review.rows.map(row=>`<tr class="${row.changed?'changed':''}"><th scope="row">${escapeHtml(row.name)}</th><td>${escapeHtml(row.current||'(empty)')}</td><td class="target">${escapeHtml(row.target||'(empty)')}</td><td>${row.changed?'<span class="badge">Changed</span>':row.keep?'Keep current':'Unchanged'}</td></tr>`).join('')}</tbody></table><div class="actions"><button type="button" class="primary" id="review-engineering">Continue to publication review</button></div>`;
  panel.scrollIntoView({behavior:'auto',block:'start'});
}
function renderEngineeringConfirmation(){
  const review=engineeringReview;if(!review)return;
  const panel=byId('confirm-panel');panel.hidden=false;
  panel.innerHTML=`<h2>Confirm engineering release</h2><div class="tag">${escapeHtml(review.nextTag)}</div><p>${escapeHtml(review.changes)} version change${review.changes===1?'':'s'} on <strong>${escapeHtml(review.branch)}</strong>.</p><p>This will commit the reviewed .inc changes, publish a real GitHub Pre-release and trigger the repository's CI.</p>${!review.changes?'<label class="check"><input type="checkbox" id="allow-unchanged"><span>Publish a new engineering release without version changes.</span></label>':''}<label class="check"><input type="checkbox" id="confirm-engineering"><span>I confirm publication of <strong>${escapeHtml(review.nextTag)}</strong>.</span></label><div class="actions"><button type="button" class="primary" id="publish-engineering" disabled>Publish ${escapeHtml(review.nextTag)}</button><button type="button" id="cancel-confirmation">Back to review</button></div>`;
  panel.scrollIntoView({behavior:'auto',block:'start'});
}
function renderFinalConfirmation(review){
  finalReview=review;engineeringReview=null;byId('review-panel').hidden=true;
  const panel=byId('confirm-panel');panel.hidden=false;
  panel.innerHTML=`<h2>Confirm production release</h2><div class="tag">${escapeHtml(review.finalTag)}</div><p>Accepted engineering release: <strong>${escapeHtml(review.acceptedTag)}</strong><br>Commit: <code>${escapeHtml(review.head)}</code></p><ol><li>Delete the following engineering Releases, their attached assets and corresponding tags:<ul>${review.cleanup.map(item=>`<li>${escapeHtml(item.tag)} (${item.assets} asset${item.assets===1?'':'s'})</li>`).join('')}</ul></li><li>Publish ${escapeHtml(review.finalTag)} from the same validated commit.</li><li>Open a PR from ${escapeHtml(review.branch)} into main.</li></ol><label class="check"><input type="checkbox" id="vehicle-validated"><span>I have completed vehicle validation of ${escapeHtml(review.acceptedTag)}.</span></label><label class="check"><input type="checkbox" id="confirm-cleanup"><span>I confirm deletion of exactly the listed Releases, assets and tags, followed by production publication.</span></label><div class="actions"><button type="button" class="primary" id="publish-final" disabled>Clean up and publish ${escapeHtml(review.finalTag)}</button><button type="button" id="cancel-confirmation">Cancel</button></div>`;
  panel.scrollIntoView({behavior:'auto',block:'start'});
}
function updateConfirmation(){
  if(byId('publish-engineering'))byId('publish-engineering').disabled=busy||!byId('confirm-engineering')?.checked||(!engineeringReview?.changes&&!byId('allow-unchanged')?.checked);
  if(byId('publish-final'))byId('publish-final').disabled=busy||!byId('vehicle-validated')?.checked||!byId('confirm-cleanup')?.checked;
}
function resultPanel(result,production=false){
  const panel=byId('result-panel');panel.hidden=false;
  panel.innerHTML=`<h2>${production?'Production':'Engineering'} release published</h2><p>${link(result.url,result.tag)}</p><p class="source">Commit: <code>${escapeHtml(result.head)}</code></p>${result.prUrl?`<p>${link(result.prUrl,'Open PR in GitHub to review and merge')}</p>`:`<p>CI builds may still be running. Vehicle validation is not automatically marked as passed.</p><p>${link(result.actionsUrl,'View CI builds')}</p>`}`;
  panel.scrollIntoView({behavior:'auto',block:'start'});
}
byId('preview').addEventListener('click',()=>action(async()=>{
  inferTable();invalidate();const review=await request('preview',{...selection(),table:byId('table').value});renderReview(review);
},'Reading .inc and tags from GitHub…'));
byId('refresh').addEventListener('click',()=>action(async()=>{
  invalidate();const selected=selection();const context=await request('context?'+new URLSearchParams(selected));renderProgress(context);
},'Refreshing GitHub progress…'));
byId('table').addEventListener('input',()=>{invalidate();inferTable();});
byId('model').addEventListener('change',invalidate);byId('version').addEventListener('input',invalidate);
byId('connected').addEventListener('change',updateConfirmation);
byId('connected').addEventListener('click',event=>{
  const button=event.target.closest('button');if(!button||button.disabled)return;
  if(button.id==='review-engineering')renderEngineeringConfirmation();
  else if(button.id==='cancel-confirmation'){finalReview=null;byId('confirm-panel').hidden=true;}
  else if(button.id==='publish-engineering')action(async()=>{
    const result=await request('publish-engineering',{reviewId:engineeringReview.reviewId,confirmedTag:engineeringReview.nextTag,allowUnchanged:!!byId('allow-unchanged')?.checked});
    invalidate();resultPanel(result);renderProgress(await request('context?'+new URLSearchParams(selection())));
  },'Publishing engineering release. Keep this page open…');
  else if(button.id==='prepare-final')action(async()=>{
    invalidate();renderFinalConfirmation(await request('preview-final',selection()));
  },'Reading the validated commit and cleanup list…');
  else if(button.id==='publish-final')action(async()=>{
    const result=await request('publish-final',{reviewId:finalReview.reviewId,acceptedTag:finalReview.acceptedTag,
      vehicleValidated:byId('vehicle-validated').checked,confirmCleanup:byId('confirm-cleanup').checked});
    invalidate();resultPanel(result,true);renderProgress(await request('context?'+new URLSearchParams(selection())));
  },'Cleaning up, publishing production release and opening PR…');
  else if(button.id==='recover-pr')action(async()=>{
    const result=await request('open-pr',selection());byId('progress').innerHTML+=`<p>${link(result.prUrl,'Open release PR')}</p>`;
  },'Creating the missing release PR…');
});
byId('disconnect').addEventListener('click',()=>action(async()=>{
  await request('disconnect',{});
  session='';bridge='';engineeringReview=null;finalReview=null;byId('table').value='';byId('progress').textContent='';
  byId('connected').hidden=true;byId('connect-panel').hidden=false;byId('connection-status').textContent='Disconnected';
  invalidate();clearError();byId('account').textContent='';
},'Disconnecting the local helper…'));
async function connect(){
  if(!session)return;
  await action(async()=>{
    const account=await request('session');
    configuredModels=account.models;releaseFunction=account.releaseFunction;
    byId('model').innerHTML=configuredModels.map(model=>`<option>${escapeHtml(model)}</option>`).join('');
    byId('connect-panel').hidden=true;byId('connected').hidden=false;
    byId('account').textContent=account.login+' · '+account.repository;
    byId('connection-status').textContent=account.canWrite?'Connected':'Connected (read only)';
    if(location.origin!==bridge){
      const local=byId('local-link');local.href=bridge+'/#'+new URLSearchParams({bridge,session});local.hidden=false;
    }
    if(!account.canWrite)showError(new Error(account.readOnlyMode?'This helper is in read-only verification mode. Real publication is disabled.':'Your GitHub account can read this repository but does not have push access. Publication will be rejected.'));
  },'Connecting to your saved GitHub login…');
}
connect();
