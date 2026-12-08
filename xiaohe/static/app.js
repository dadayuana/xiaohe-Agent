"use strict";

const by = (id) => document.getElementById(id);
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const list = (value) => Array.isArray(value) ? value : Array.isArray(value?.items) ? value.items : [];
const asText = (value) => typeof value === "string" ? value : value == null ? "" : JSON.stringify(value,null,2);
const sid = (value) => encodeURIComponent(String(value ?? ""));
const trim = (s,max=50) => {const v=String(s??"");return v.length>max?v.slice(0,max)+"…":v;};
const stamp = (value) => {
  if (!value) return "—";
  const t=typeof value==="number" && value<1e12?value*1000:value, date=new Date(t);
  return Number.isNaN(date.getTime())?String(value):new Intl.DateTimeFormat("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false}).format(date);
};
const nav = [
 ["home","工作台","home"],["chat","AI 对话","chat"],["workspace","工作空间","folder"],["agent","Agent 中心","cube"],
 ["experts","专家中心","users"],["skills","技能中心","layers"],["knowledge","知识中心","book"],["connectors","连接器中心","link"],
 ["models","模型中心","chip"],["security","安全中心","shield"],["automations","自动化","bolt"],["developers","开发者","code"]
];
const shapes={
 home:'<path d="m3 11 9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
 chat:'<path d="M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 4v-4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Z"/><path d="M7 9h10m-10 4h7"/>',
 folder:'<path d="M3 6h7l2.5 3H21v11H3Z"/>',
 cube:'<path d="m12 2 9 5v10l-9 5-9-5V7zm0 10 9-5m-9 5L3 7m9 5v10"/>',
 users:'<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m18 0v-2a4 4 0 0 0-3-4m-1-12a4 4 0 0 1 0 8"/><circle cx="9" cy="7" r="4"/>',
 layers:'<path d="m12 2 10 5-10 5L2 7zm10 10-10 5-10-5m20 5-10 5-10-5"/>',
 book:'<path d="M12 6a9 9 0 0 0-9-2v15a9 9 0 0 1 9 2 9 9 0 0 1 9-2V4a9 9 0 0 0-9 2Zm0 0v15"/>',
 link:'<path d="m10 14 4-4m-6 6-1 1a4 4 0 0 1-6-6l5-5a4 4 0 0 1 6 0m0 12a4 4 0 0 0 6 0l5-5a4 4 0 0 0-6-6l-1 1" transform="translate(1 0) scale(.92)"/>',
 chip:'<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4m6-4v4m-6 12v4m6-4v4M2 9h4m-4 6h4m12-6h4m-4 6h4"/><rect x="10" y="10" width="4" height="4" rx="1"/>',
 shield:'<path d="M12 2c3 2 6 3 9 4v6c0 5-4 8-9 10-5-2-9-5-9-10V6c3-1 6-2 9-4Z"/><path d="m8 12 3 3 5-5"/>',
 bolt:'<path d="M13 2 4 14h7l-1 8 10-12h-7z"/>',
 code:'<path d="m6 6-5 6 5 6m12-12 5 6-5 6M14 3l-4 18"/>',
 search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
 bell:'<path d="M6 9a6 6 0 1 1 12 0c0 6 3 7 3 8H3c0-1 3-2 3-8Zm4 11a2 2 0 0 0 4 0"/>',
 file:'<path d="M5 3h9l5 5v13H5zm9 0v5h5M8 12h8m-8 4h8"/>',
 upload:'<path d="M3 15v5h18v-5m-9 2V3m-5 5 5-5 5 5"/>',
 plus:'<path d="M12 5v14M5 12h14"/>',
 pause:'<path d="M9 5v14m6-14v14" stroke-width="2.7"/>',
 send:'<path d="m22 2-7 20-4-9-9-4 20-7Zm0 0L11 13"/>',
 check:'<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
 clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v6l4 2"/>',
 play:'<circle cx="12" cy="12" r="9"/><path d="m10 8 6 4-6 4z"/>'
};
const icon = (name) => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(shapes[name]||shapes.file)+'</svg>';
const STATUS = {queued:"排队中",running:"运行中",waiting_approval:"待审批",completed:"已完成",succeeded:"已完成",success:"已完成",rejected:"已拒绝",cancelled:"已取消",failed:"执行失败",interrupted:"待恢复",incomplete:"回复未完成"};
const RUNTIME = {chat:"AI 对话",report:"生成报告",workflow:"工作流"};
const kindLabel = k=>k==="fill-sheet"?"PDF 回填 Excel":RUNTIME[k]||k||"—";
const good = new Set(["completed","succeeded","success"]);
const active = new Set(["queued","running"]);
const ui={ws:localStorage.getItem("xiaohe.workspace")||"",models:[],workspaces:[],runs:[],focus:"",expert:"",chosen:{},catalog:{},documents:[],automations:[],audit:[],metrics:{},status:null,busy:false,connected:false,view:"home",globalResults:null,error:"",poll:0,events:null,draft:"",skill:"",files:[],model:"",queue:[],pausedScope:"",sending:null,seq:0,streamFrame:0,streamText:new Map(),attachmentNames:new Map()};
function statusPill(key){return '<span class="pill '+(good.has(key)?"good":key==="waiting_approval"?"warn":key==="failed"||key==="rejected"?"bad":active.has(key)?"blue":"")+'">'+esc(STATUS[key]||key||"—")+'</span>';}
function dotPill(label,type="good"){return '<span class="pill '+type+'"><span class="dot"></span>'+esc(label)+'</span>';}
function button(label,attrs="",glyph="",type="button"){return '<button type="'+type+'" '+attrs+'>'+ (glyph?icon(glyph):"")+esc(label)+'</button>';}
function linkbtn(label,href,glyph="",cls=""){return '<a class="button '+cls+'" href="'+esc(href)+'">'+(glyph?icon(glyph):"")+esc(label)+'</a>';}
function empty(msg){return '<p class="empty">'+esc(msg)+'</p>';}
function panel(title,body,extra=""){return '<section class="panel"><div class="panel-title"><h2>'+esc(title)+'</h2>'+extra+'</div>'+body+'</section>';}
function mark(glyph,tone=""){return '<span class="mark '+tone+'">'+icon(glyph)+'</span>';}
function title(name,desc,glyph,action=""){return '<div class="section-title"><div class="section-heading">'+mark(glyph)+'<div><h1>'+esc(name)+'</h1><p>'+esc(desc)+'</p></div></div>'+action+'</div>';}
function metric(label,value,glyph,tone=""){return '<div class="metric">'+mark(glyph,tone)+'<div><small>'+esc(label)+'</small><strong>'+esc(value)+'</strong></div></div>';}
function table(head,rows,fallback){return rows.length?'<div class="table-wrap"><table><thead><tr>'+head.map((h)=>'<th scope="col">'+esc(h)+'</th>').join("")+'</tr></thead><tbody>'+rows.map((row)=>'<tr>'+row.map((cell)=>'<td>'+cell+'</td>').join("")+'</tr>').join("")+'</tbody></table></div>':empty(fallback);}
async function api(path,options={}){
  const init={...options,headers:{...options.headers},cache:"no-store"};
  if (init.body && !(init.body instanceof FormData)) {init.headers["Content-Type"]="application/json";init.body=JSON.stringify(init.body);}
  if (!init.signal) init.signal=AbortSignal.timeout(init.method && init.method!=="GET"?95000:10000);
  const response=await fetch('/api'+path,init);
  if (!response.ok) {
    const data=await response.json().catch(()=>({}));
    const err=new Error(typeof data.detail==="string"?data.detail:asText(data.detail||data.error)||"本地服务返回 "+response.status);
    err.status=response.status;throw err;
  }
  return response.status===204?null:response.json();
}
function toast(msg,err=false){const t=by("toast");t.textContent=msg;t.dataset.error=String(err);t.hidden=false;clearTimeout(t.timeout);t.timeout=setTimeout(()=>t.hidden=true,4200);}
function setWs(id){
  ui.ws=String(id??"");ui.draft="";ui.files=[];ui.skill="";ui.expert="";ui.queue=[];ui.pausedScope="";localStorage.setItem("xiaohe.workspace",ui.ws);ui.focus="";ui.globalResults=null;ui.chosen={};ui.documents=[];ui.error="";
}
function scope(path){return path+(ui.ws?(path.includes("?")?"&":"?")+"workspace_id="+sid(ui.ws):"");}
function scopedRuns(){return ui.runs.filter((r)=>!ui.ws||r.workspace_id==null||String(r.workspace_id)===ui.ws);}
function selectedRun(){return scopedRuns().find(r=>String(r.id)===ui.focus)||null;}
function catalogList(key){return list(ui.catalog?.[key]);}
function runLabel(r){return r.prompt||r.name||r.title||r.id;}
function timestamp(r){return stamp(r.updated_at||r.updatedAt||r.created_at||r.createdAt||r.time||r.next_run_at||r.timestamp);}
function choose(items,key){
  const match=items.find(x=>String(x.id??x.name)===ui.chosen[key]);
  return match||items[0]||null;
}
function buttonRow(actions){return '<div class="strip">'+actions.join("")+'</div>';}
function workspaceName(){return ui.workspaces.find(w=>String(w.id)===ui.ws)?.name||"尚未选择工作空间";}
function renderChrome(){
  const current=nav.find(([page])=>page===ui.view);
  document.title=(current?.[1]||"工作台")+" · 小荷助手";
  by("navigation").innerHTML=nav.map(([key,label,glyph])=>'<a href="#'+key+'"'+(ui.view===key?' aria-current="page"':"")+'>'+icon(glyph)+'<span>'+label+'</span></a>').join("");
  by("workspace").innerHTML=ui.workspaces.length?ui.workspaces.map(w=>'<option value="'+esc(w.id)+'"'+(String(w.id)===ui.ws?" selected":"")+'>'+esc(w.name)+'</option>').join(""):'<option value="">暂无工作空间</option>';
  const status=by("connection");
  status.className="pill "+(ui.connected?"good":ui.error?"bad":"");
  status.innerHTML='<span class="dot"></span>'+(ui.connected?"本地运行":ui.error?"服务未连接":"连接中");
  const online=ui.models.filter(m=>modelName(m)!=="offline").length;
  by("modelStatus").textContent=online?(ui.models.some(m=>m.remote)?"已配置 · ":"本机 · ")+online+" 个模型":"离线基础模式";
  const pending=ui.runs.filter((r)=>r.status==="waiting_approval").length;
  by("approvalShortcut").innerHTML=icon("bell")+(pending?'<b>'+pending+'</b>':"");
}
function formatRunList(rows,msg="还没有任务。"){
  return rows.length?'<div class="activity-list">'+rows.map(r=>'<div class="entry">'+icon("chat")+'<div class="entry-info"><strong title="'+esc(runLabel(r))+'">'+esc(trim(runLabel(r),68))+'</strong><small>'+esc(timestamp(r))+'</small></div><button type="button" class="subtle" data-run="'+esc(r.id)+'" title="查看运行详情">查看</button>'+(!active.has(r.status)&&r.status!=="waiting_approval"?'<button type="button" class="subtle delete-run" data-delete-run="'+esc(r.id)+'" aria-label="删除记录 '+esc(trim(runLabel(r),68))+'">删除</button>':"")+'</div>').join("")+'</div>':empty(msg);
}
function artifactName(artifact){
  const name=typeof artifact==="string"?artifact.split(/[\\/]/).pop():artifact?.name||"";
  return /^[0-9a-f]{24,}\.md$/i.test(name)?"工作报告.md":name||"成果文件";
}
function artifactLinks(rows){
  const ready=rows.filter(run=>good.has(run.status)&&run.artifact);
  return ready.length?'<div class="activity-list">'+ready.slice(0,6).map(r=>'<div class="entry">'+mark("file")+'<div class="entry-info"><strong>'+esc(artifactName(r.artifact))+'</strong><small>'+esc(timestamp(r))+'</small></div><a aria-label="下载产物" href="/api/runs/'+sid(r.id)+'/artifact" download>下载</a></div>').join("")+'</div>':empty("暂无已交付文件。批准报告任务后，可在这里下载。");
}
function modelName(m){return typeof m==="string"?m:m?.id||m?.name||m?.model||"";}
function modelSelect(selected="offline"){
  const available=ui.models.length?ui.models:["offline"];
  const current=available.find(m=>modelName(m)===selected)||available[0];
  const label=m=>modelName(m)==="offline"?"离线基础模式":(m?.name||modelName(m))+(m?.remote?" · HTTPS 网关":"");
  return '<details class="composer-picker model-picker"><summary aria-label="选择模型"><span>'+icon("chip")+'</span><span class="model-name" title="'+esc(label(current))+'">'+esc(label(current))+'</span><span aria-hidden="true">⌄</span></summary><input type="hidden" name="model" value="'+esc(modelName(current))+'"><div class="popover model-options" aria-label="可用模型">'+available.map(m=>button(label(m),'data-chat-model="'+esc(modelName(m))+'" aria-pressed="'+(m===current)+'"')).join("")+'</div></details>';
}
function composer({kind="chat",parent="",label="输入问题或任务",model="offline",extended=true}={}){
  model=ui.model || model;
  const skills=catalogList("skills"), experts=catalogList("experts");
  const pick=(items,key)=>items.map(e=>button(e.name,'data-chat-'+key+'="'+esc(e.id)+'" title="'+esc(e.description||e.name)+'"')).join("");
  const skill=skills.find(x=>String(x.id)===ui.skill), expert=experts.find(x=>String(x.id)===ui.expert);
  const plus=extended?'<details class="composer-picker"><summary aria-label="添加附件、技能或专家" title="添加附件、技能或专家">'+icon("plus")+'</summary><div class="popover composer-menu">'+button("上传本轮附件",'data-chat-add="1"',"upload")+'<section role="group" aria-label="技能"><small>技能</small>'+pick(skills,"skill")+'</section><section role="group" aria-label="专家"><small>专家</small>'+pick(experts,"expert")+'</section></div></details><input type="file" id="chatFiles" aria-label="选择聊天附件" multiple hidden>':"";
  const tags=extended?'<div class="composer-tags" id="composerTags">'+(skill?button("技能 · "+skill.name+" ×",'class="composer-chip" data-chat-clear="skill" aria-label="移除技能 '+esc(skill.name)+'"',"layers"):"")+(expert?button("专家 · "+expert.name+" ×",'class="composer-chip" data-chat-clear="expert" aria-label="移除专家 '+esc(expert.name)+'"',"users"):"")+(kind!=="chat"?'<span class="composer-chip task-kind">'+icon("file")+esc(RUNTIME[kind]||kind)+'</span>':"")+attachmentDraftMarkup()+'</div>':"";
  const running=ownsConversation(), remote=ui.models.find(m=>modelName(m)===model)?.remote;
  return '<form id="composer" class="composer" data-form="run" data-parent="'+esc(parent)+'" data-extended="'+Number(extended)+'"><select class="form-compat" tabindex="-1" name="kind" aria-label="任务类型">'+Object.entries(RUNTIME).map(([value,k])=>'<option value="'+value+'"'+(kind===value?" selected":"")+'>'+k+'</option>').join("")+'</select>'+(extended?'<select class="form-compat" tabindex="-1" name="expert_id" aria-label="选择专家"><option value="general">通用助手</option>'+experts.filter(e=>e.id!=="general").map(e=>'<option value="'+esc(e.id)+'"'+(ui.expert===String(e.id)?" selected":"")+'>'+esc(e.name)+'</option>').join("")+'</select>':"")+tags+'<textarea name="prompt" rows="2" required maxlength="12000" aria-label="'+esc(label)+'" placeholder="'+esc(label)+'">'+esc(ui.draft)+'</textarea><div class="actions"><div class="strip composer-tools">'+plus+modelSelect(model)+'</div><div class="strip composer-buttons">'+(running?button("","type='button' class='primary composer-pause' data-chat-pause='1' aria-label='暂停回答' title='暂停回答'","pause"):"")+'<button type="submit" id="composerSubmit" class="'+(running?"":"primary")+'" title="'+(running?"加入队列":"发送")+'" aria-label="'+(running?"加入队列":"发送")+'">'+icon(running?"clock":"send")+'</button></div></div><span class="composer-hint">Enter 发送 · Shift + Enter 换行</span>'+(remote?'<p class="gateway-notice">已选 HTTPS 网关。发送时会把你的消息及本轮所选资料发送给此模型；本地 PDF 回填 Excel 不经过网关。</p>':"")+'</form>'+ (extended?queueMarkup():"");
}
function attachmentDraftMarkup(){
  return ui.files.map(f=>'<span class="composer-chip attachment-draft'+(f.status==="error"?" file-error":"")+'" title="'+esc(f.error||f.name)+'">'+icon("file")+'<span>'+esc(f.name)+(f.status==="uploading"?" · 导入中":f.status==="error"?" · 导入失败":"")+'</span>'+button("×",'class="remove-chip" aria-label="移除附件 '+esc(f.name)+'" data-chat-remove="'+esc(f.key)+'"')+'</span>').join("");
}
function attachmentMarkup(run){
  const items=list(run.attachments).length?list(run.attachments):list(run.attachment_ids).map(id=>ui.attachmentNames.get(String(id))).filter(Boolean);
  return items.length?'<ul class="message-files" aria-label="本轮附件">'+items.map(f=>'<li title="'+esc(f.name||f.title)+'">'+icon("file")+'<span>'+esc(f.name||f.title)+'</span></li>').join("")+'</ul>':"";
}
function selectionMarkup(run){
  const skill=catalogList("skills").find(s=>String(s.id)===String(run.skill_id));
  const expert=catalogList("experts").find(e=>e.id!=="general"&&String(e.id)===String(run.expert_id));
  return skill||expert?'<div class="message-context">'+[skill&&"技能 · "+skill.name,expert&&"专家 · "+expert.name].filter(Boolean).map(x=>'<span>'+esc(x)+'</span>').join("")+'</div>':"";
}
function safeInline(value){
  return esc(value).replace(/`([^`\n]+)`|\*\*([^*\n]+)\*\*|__([^_\n]+)__|(?<!\*)\*([^*\n]+)\*(?!\*)/g,(match,code,bold,under,em)=>code?'<code>'+code+'</code>':em?'<em>'+em+'</em>':'<strong>'+(bold||under)+'</strong>');
}
function renderAnswer(value){
  const lines=asText(value).split(/\r?\n/), html=[];
  let paragraph=[], group="", code=null;
  const flush=()=>{if(paragraph.length){html.push('<p>'+paragraph.join("<br>")+'</p>');paragraph=[];}if(group){html.push('</'+group+'>');group="";}};
  for(const line of lines){
    if(/^\s*```/.test(line)){
      flush();if(code!==null){html.push('<pre><code>'+esc(code.join("\n"))+'</code></pre>');code=null;}else code=[];
      continue;
    }
    if(code!==null){code.push(line);continue;}
    const heading=line.match(/^\s{0,3}(#{1,6})\s+(.+)$/), item=line.match(/^\s*(?:([-+*])|(\d+)[.)])\s+(.+)$/);
    if(heading){flush();const h=Math.min(6,heading[1].length+2);html.push('<h'+h+'>'+safeInline(heading[2])+'</h'+h+'>');}
    else if(item){const wanted=item[1]?"ul":"ol";if(group!==wanted){flush();group=wanted;html.push('<'+group+'>');}html.push('<li>'+safeInline(item[3])+'</li>');}
    else if(!line.trim())flush();
    else{if(group)flush();paragraph.push(safeInline(line));}
  }
  flush();
  if(code!==null)html.push('<pre><code>'+esc(code.join("\n"))+'</code></pre>');
  return html.join("");
}
function queueMarkup(){
  if((!ownsConversation()&&ui.pausedScope!==ui.focus)||!ui.queue.length)return "";
  return '<section class="chat-queue" aria-label="消息队列"><h3>等待发送 · '+ui.queue.length+'</h3>'+ui.queue.map((q,i)=>'<div><span title="'+esc(q.prompt)+'">'+esc(q.prompt)+'</span>'+button("立即发送",'type="button" data-chat-send-now="'+i+'"')+button("移除",'type="button" aria-label="移除排队消息 '+(i+1)+'" data-chat-dequeue="'+i+'"')+'</div>').join("")+'</section>';
}
function promptChain(run){
  const indexed=new Map(scopedRuns().map(r=>[String(r.id),r]));
  const seen=new Set(), chain=[];
  let current=run;
  while(current&&!seen.has(String(current.id))&&chain.length<24){chain.unshift(current);seen.add(String(current.id));current=indexed.get(String(current.parent_id));}
  return chain;
}
function citeMarkup(citations){
  return list(citations).map((c,i)=>{
    const name=c.title||c.name||c.source||c.document_name||c.document_id||"引用 "+(i+1);
    const excerpt=c.excerpt||c.text||c.snippet||"";
    return '<div class="citation"><strong>'+esc(name)+'</strong>'+(excerpt?'\n'+esc(excerpt):"")+'</div>';
  }).join("");
}
function runButtons(r){
  return '<div class="strip controls-end">'+(r.status==="waiting_approval"?button("拒绝",'data-approval="reject" data-id="'+esc(r.id)+'"')+button("批准写入",'class="primary" data-approval="approve" data-id="'+esc(r.id)+'"',"shield"):"")+(r.status==="waiting_approval"?button("取消运行",'data-cancel="'+esc(r.id)+'"'):"")+(r.artifact?'<span class="artifact-filename">'+esc(artifactName(r.artifact))+'</span>'+linkbtn(/\.xlsx$/i.test(r.artifact.name||"")?"下载表格":"下载报告","/api/runs/"+sid(r.id)+"/artifact","file")+(r.artifact.audit?linkbtn("查看核对记录","/api/runs/"+sid(r.id)+"/artifact/audit","search"):""):"")+'</div>';
}
function runFocus(r){
  if(!r)return empty("选择一条运行记录查看详情。");
  return '<div class="strip">'+statusPill(r.status)+'<small>'+esc(timestamp(r))+'</small></div><p class="detail-body">'+esc(runLabel(r))+'</p>'+(r.answer?'<div class="divider"></div><div class="response-text">'+esc(asText(r.answer))+'</div>':"")+(r.error?'<p class="error">'+esc(asText(r.error))+'</p>':"")+citeMarkup(r.citations)+runButtons(r);
}
function home(){
  const rs=scopedRuns(), approvals=rs.filter(r=>r.status==="waiting_approval"), recent=rs.slice(0,5);
  return '<div class="grid home-grid"><div class="workspace-content"><section class="home-intro"><img src="/static/logo.svg" width="78" height="78" alt=""><h1>你好，我是<em>小荷助手</em></h1><p>你的本地 AI 工作助手。基于工作空间的知识，处理任务并交付成果。</p><div class="strip quick">'+linkbtn("生成报告","#chat?new=1&kind=report","file")+linkbtn("导入资料","#knowledge","upload")+'</div>'+composer({label:"输入你的问题或任务，例如：根据资料整理项目周报"})+'</section>'+panel("最近对话",formatRunList(recent,"发起第一条对话后，最近任务会显示在这里。"),'<a href="#agent">查看运行记录 →</a>')+'</div><aside class="panel hero-aside"><div class="panel-title"><h2>任务状态</h2>'+(approvals.length?'<a class="pill warn" href="#security">'+approvals.length+' 项待审批</a>':"")+'</div>'+(recent.length?'<div class="activity-list">'+recent.map(r=>'<div class="entry">'+mark(r.status==="waiting_approval"?"shield":good.has(r.status)?"check":"clock",good.has(r.status)?"green":"")+'<div class="entry-info"><strong>'+esc(trim(runLabel(r),38))+'</strong><small>'+esc(timestamp(r))+'</small></div>'+statusPill(r.status)+'</div>').join("")+'</div>':empty("暂无运行记录。"))+'<div class="divider"></div><div class="panel-title"><h2>最新成果</h2></div>'+artifactLinks(rs)+'</aside></div>';
}
function chat(){
  const r=selectedRun();
  const messages=r?promptChain(r).map(rn=>{
    const running=active.has(rn.status), chatOnly=rn.kind==="chat"&&!rn.progress&&!rn.artifact&&rn.status!=="waiting_approval";
    const pending=ui.streamText.get(String(rn.id))||"";
    const warnings=list(rn.warnings).map(w=>'<p class="inline-chat-warning">'+esc(w)+'</p>').join("");
    const body=running?'<div class="answer streamed" data-stream="'+esc(rn.id)+'">'+(pending?esc(pending):'<span class="answer-pending">小荷正在回答<span aria-hidden="true">…</span></span>')+'</div>':rn.answer?'<div class="answer markdown">'+renderAnswer(rn.answer)+'</div>':"";
    return '<article class="message user"><div class="byline">你 · '+esc(timestamp(rn))+'</div><p class="answer">'+esc(runLabel(rn))+'</p>'+attachmentMarkup(rn)+selectionMarkup(rn)+'</article><article class="message assistant"><div class="strip byline">小荷 '+(!chatOnly||["failed","interrupted","incomplete","cancelled"].includes(rn.status)?statusPill(rn.status):"")+'</div>'+body+(rn.error?'<p class="error inline-chat-error">'+esc(asText(rn.error))+'</p>':"")+(!rn.answer&&rn.status==="waiting_approval"?'<p class="muted">任务需要审批后才能交付文件。</p>':"")+warnings+citeMarkup(rn.citations)+runButtons(rn)+'</article>';
  }).join(""):empty("输入问题就能对话。拖入附件，或用「＋」选取本轮要使用的技能、专家。");
  const canReply=r?.kind==="chat"&&(good.has(r.status)||["interrupted","incomplete","cancelled"].includes(r.status));
  return title("AI 对话","用同一个输入框提问、引用技能或交办有附件的任务。","chat",linkbtn("新建对话","#chat?new=1","chat"))+'<div class="grid split chat-layout"><aside>'+panel("最近对话",formatRunList(scopedRuns().slice(0,15)))+'</aside><section class="chat-column"><div class="chat-history">'+messages+'</div>'+composer({kind:ui.kind||"chat",parent:canReply?r.id:"",model:r?.model||"offline",label:r?"继续追问或发起新的任务":"输入你的问题，使用当前工作空间"})+'</section></div>';
}
function wsList(){
  return '<div class="choice-list">'+ui.workspaces.map(w=>'<button type="button" data-ws="'+esc(w.id)+'" class="choice'+(String(w.id)===ui.ws?" is-active":"")+'">'+mark("folder")+'<span><strong>'+esc(w.name)+'</strong></span></button>').join("")+'</div>';
}
function workspace(){
  const rs=scopedRuns(), done=rs.filter(r=>good.has(r.status)).length;
  return title("工作空间","按项目组织任务、资料和交付成果。","folder",linkbtn("创建任务","#chat","chat","primary"))+'<div class="grid triple"><aside>'+panel("项目列表",'<form data-form="workspace" class="inline-form"><input name="name" aria-label="工作空间名称" placeholder="新建工作空间" maxlength="80" required><button class="primary" type="submit" title="创建工作空间" aria-label="创建工作空间">＋</button></form>'+wsList())+'</aside><section>'+panel(workspaceName(),'<div class="grid metrics">'+metric("任务总数",rs.length,"cube")+metric("已完成",done,"check","green")+metric("已导入文档",ui.documents.length,"file")+'</div>'+table(["任务名称","任务类型","状态","更新时间"],rs.slice(0,10).map(r=>['<button data-run="'+esc(r.id)+'" class="subtle truncate">'+esc(trim(runLabel(r),36))+'</button>',esc(kindLabel(r.kind)),statusPill(r.status),esc(timestamp(r))]),"该空间尚无任务。"))+panel("文件 / 知识",docTable(ui.documents.slice(0,8)),'<a href="#knowledge">管理资料 →</a>')+'</section><aside class="third">'+panel("最近成果",artifactLinks(rs))+'</aside></div>';
}
function steps(names){return '<div class="graph" aria-label="工作流">'+names.map((item,i)=>(i?'<span class="graph-arrow" aria-hidden="true">→</span>':"")+'<div class="node">'+icon(item[1])+'<span>'+esc(item[0])+'</span></div>').join("")+'</div>';}
function agent(){
  const rs=scopedRuns(), d=rs.filter(r=>good.has(r.status)).length, finished=d+rs.filter(r=>r.status==="failed").length;
  const w=selectedRun();
  return title("Agent 中心","查看执行图、运行状态、审批与产物。","cube",linkbtn("发起运行","#chat","play","primary"))+'<div class="grid metrics">'+metric("当前空间运行",rs.length,"cube")+metric("待处理",rs.filter(r=>active.has(r.status)||r.status==="waiting_approval").length,"play")+metric("已完成 / 处置结束",finished?d+" / "+finished:"—","check","green")+'</div><div class="grid dual"><div>'+panel("任务编排",steps([["接收任务","play"],["知识检索","search"],["规划","layers"],["权限审批","shield"],["结果交付","check"]])+'<p class="muted">审批节点仅在任务需要写入产物时暂停。</p>')+panel("运行记录",table(["任务","状态","更新"],rs.map(r=>['<button data-focus="'+esc(r.id)+'" class="subtle truncate">'+esc(trim(runLabel(r),40))+'</button>',statusPill(r.status),esc(timestamp(r))]),"暂无可查看的运行记录。"))+'</div><aside>'+panel("运行详情",runFocus(w)+(w&&w.plan?'<div class="divider"></div><h3>执行计划</h3><pre class="code">'+esc(asText(w.plan))+'</pre>':""))+'</aside></div>';
}
function capabilityPage(key,caption,desc,glyph){
  const items=catalogList(key), sel=choose(items,key);
  const choices=items.map((e,i)=>'<button type="button" class="choice'+(e===sel?" is-active":"")+'" data-catalog="'+key+'" data-choice="'+esc(e.id)+'">'+mark(glyph,i%2&&key==="experts"?"lilac":"")+'<span><strong>'+esc(e.name)+'</strong><small>'+esc(e.version || "本机")+'</small></span></button>').join("");
  let body=sel?'<div class="section-title"><div class="section-heading">'+mark(glyph)+'<div><h2>'+esc(sel.name)+'</h2><p>'+esc(sel.description||"未填写描述")+'</p></div></div><span class="pill blue">'+esc(sel.version||"内置")+'</span></div>':empty("暂无已登记能力。");
  if(sel&&key==="experts"){
    body+='<div class="divider"></div><h3>专家指令</h3><div class="code prepad"><pre class="detail-body">'+esc(sel.instructions||"未填写")+'</pre></div><div class="strip controls-end">'+linkbtn("与此专家对话","#chat?new=1&expert="+sid(sel.id),"chat","primary")+'</div>';
  }
  if(sel&&key==="skills"){
    const action=sel.operation||sel.id;
    const purpose=action==="fill-sheet"?"只读取本轮上传的 PDF 和 XLSX，确认后交付原表副本。":action==="local-report"?"生成当前空间的报告，审批通过才会写入。":"只检索当前空间已导入的文档。";
    body+='<div class="divider"></div><h3>权限范围</h3><p class="muted fieldset-help">'+purpose+'</p>'+linkbtn("在对话中引用","#chat?new=1&skill="+sid(sel.id),"play","primary");
  }
  if(sel&&key==="connectors"){
    const model=sel.id==="ollama";
    body+='<div class="divider"></div><h3>资源与权限</h3><p class="muted fieldset-help">'+(model?"本地模型使用环回地址，不会自动切换到外部模型。":"使用明确导入到当前工作空间的资料，不扫描其他目录。")+'</p>'+linkbtn(model?"查看连接与模型":"打开工作空间知识库",model?"#models":"#knowledge",model?"chip":"book","primary");
  }
  const extra=key==="experts"?panel("创建专家",'<form class="compact-form" data-form="expert"><label>名称<input name="name" maxlength="80" required placeholder="例如：项目助理"></label><label>简述<input name="description" maxlength="240" placeholder="适用范围"></label><label>专家指令<textarea name="instructions" rows="3" maxlength="4000" required placeholder="说明专家的工作原则和输出要求"></textarea></label><button type="submit" class="primary">保存专家</button></form>'):"";
  return title(caption,desc,glyph,key==="experts"?"":linkbtn("登记声明式扩展","#developers","code"))+'<div class="grid split"><aside>'+panel("能力列表（"+items.length+"）",choices?'<div class="choice-list">'+choices+'</div>':empty("暂无条目。"))+'</aside><section><div class="panel">'+body+'</div>'+extra+'</section></div>';
}
function docTable(docs){
  return table(["文档名称","字符数","导入时间"],docs.map(d=>['<div class="truncate" title="'+esc(d.title||d.name)+'">'+icon("file")+" "+esc(trim(d.title||d.name,34))+'</div>',esc(d.chars??"—"),esc(timestamp(d))]),"当前空间还没有文档。");
}
function foundCards(results,msg="没有匹配的资料。"){
  return results.length?'<div class="list-stack">'+results.map(r=>'<article class="book-result"><strong>'+esc(r.title||r.name||r.ref||"导入资料")+'</strong><p>'+esc(trim(r.text||r.excerpt||r.snippet,420))+'</p></article>').join("")+'</div>':empty(msg);
}
function knowledge(){
  const total=ui.documents.reduce((n,d)=>n+Number(d.chars||0),0);
  return title("知识中心","导入资料、测试检索，并在 Agent 结果中追溯引用。","book")+'<div class="grid triple"><aside>'+panel("工作空间",wsList())+'</aside><section>'+panel(workspaceName(),'<div class="grid metrics">'+metric("文档总数",ui.documents.length,"file")+metric("文本字符",total,"layers")+metric("检索方式","全文","search")+'</div>'+docTable(ui.documents))+panel("检索测试",'<form class="inline-form" data-form="search"><input name="q" maxlength="500" aria-label="检索关键词" value="'+esc(ui.searchQuery||"")+'" placeholder="输入一个主题或关键词" required><button type="submit" class="primary">'+icon("search")+'检索</button></form>'+(ui.searchResults?foundCards(ui.searchResults):empty("搜索结果将在此显示，并包含原文片段。")))+'</section><aside class="third">'+panel("导入资料",'<form class="compact-form" data-form="document"><label>选择本地文件<input type="file" name="file" accept=".txt,.md,.pdf,.json,.csv" aria-label="选择本地文件" required></label><p class="muted fieldset-help">支持 UTF-8 TXT、Markdown、CSV、JSON 和带文字层的 PDF，单个文件不超过 3 MB。</p><button type="submit" class="primary">'+icon("upload")+'导入并索引</button></form>')+'</aside></div>';
}
function models(){
  const entries=ui.models, connected=entries.filter(m=>modelName(m)!=="offline");
  return title("模型中心","发现本机模型，或明确选用管理员配置的 HTTPS 网关。","chip",button("重新检测",'data-refresh="models"',"search"))+'<div class="grid dual"><div><div class="grid metrics">'+metric("可用模式",entries.length,"chip")+metric("已检测模型",connected.length,"play","green")+metric("云端回退","关闭","shield")+'</div>'+panel("模型列表",table(["模型名称","运行时","状态"],entries.map(m=>[esc(m.name||modelName(m)),esc(m.provider||"内置"),statusPill(m.status==="ready"?"completed":m.status)]),"没有返回可用模型。"))+panel("本地运行方式",'<p class="muted">本地证据模式无需推理模型即可检索资料和生成报告。启动 Ollama 或配置 llama.cpp 后，点击「重新检测」加载模型。</p>')+'</div><aside>'+panel("模型测试",'<p class="muted fieldset-help">发送一条消息；结果以一次真实运行显示在对话页。</p>'+composer({kind:"chat",extended:false,label:"输入一条验证消息"}))+'</aside></div>';
}
function auditTable(entries){
  return table(["时间","动作","状态 / 详情"],entries.map(r=>[esc(timestamp(r)),esc(r.action||r.event||"—"),'<span title="'+esc(asText(r.detail))+'">'+esc(trim(r.status||asText(r.detail),52))+'</span>']),"暂无审计记录。");
}
function security(){
  const all=ui.runs, pending=scopedRuns().filter(r=>r.status==="waiting_approval"), rejected=all.filter(r=>r.status==="rejected").length, approved=all.filter(r=>r.decision===true&&good.has(r.status)).length;
  const approvalRun=pending.find(r=>String(r.id)===ui.focus)||pending[0];
  return title("安全中心","审批本地写入，查看真实运行审计。","shield")+'<div class="grid dual"><div><div class="grid metrics">'+metric("本空间待审批",pending.length,"file")+metric("已批准并完成",approved,"check","green")+metric("已拒绝",rejected,"shield")+'</div>'+panel("审批列表",table(["申请","状态","提交时间"],pending.map(r=>['<button type="button" data-focus="'+esc(r.id)+'" class="subtle truncate">'+esc(trim(runLabel(r),42))+'</button>',statusPill(r.status),esc(timestamp(r))]),"当前工作空间没有待审批的运行。"))+panel("审计日志",auditTable(ui.audit.slice(0,30)))+'</div><aside>'+panel("审批详情",approvalRun?'<p class="muted fieldset-help">批准后可下载本地成果文件；不会改动原始附件。</p>'+runFocus(approvalRun):empty("有待审批任务时，这里会显示任务内容及批准、拒绝选项。"))+'</aside></div>';
}
function automation(){
  const all=ui.automations.filter(a=>!ui.ws||a.workspace_id==null||String(a.workspace_id)===ui.ws);
  return title("自动化中心","运行时在线时执行本地定时工作流。报告写入仍需你批准。","bolt",linkbtn("开发者工具","#developers","code"))+'<div class="grid dual"><div>'+panel("定时任务",table(["名称","触发间隔","下次运行","操作"],all.map(a=>[esc(a.name),esc(a.interval_minutes)+" 分钟",a.enabled?esc(stamp(a.next_at)):"已停止",a.enabled?button("停止",'data-stop="'+esc(a.id)+'" aria-label="停止定时任务 '+esc(a.name)+'"'):'<span class="pill">已停止</span>']),"暂无定时任务。"))+panel("工作流预览",steps([["定时触发","clock"],["本地检索","search"],["生成报告","file"],["等待批准","shield"]]))+'</div><aside>'+panel("新建定时任务",'<form class="compact-form" data-form="automation"><label>任务名称<input name="name" maxlength="80" required placeholder="每周项目回顾"></label><label>提示词<textarea name="prompt" rows="4" maxlength="12000" required placeholder="根据当前空间的资料生成项目回顾"></textarea></label><label>间隔（分钟）<input name="interval_minutes" type="number" value="60" min="1" max="43200" required></label><button type="submit" class="primary">创建定时任务</button></form>')+'</aside></div>';
}
const manifest={id:"team.doc-search",name:"团队文档检索",kind:"skill",version:"1.0.0",description:"在当前工作空间中检索导入的资料。",operation:"local-search"};
function developers(){
  return title("开发者","通过声明式清单注册本地能力；应用不会执行扩展包中的代码。","code")+'<div class="grid dual"><section>'+panel("登记扩展",'<form class="compact-form" data-form="extension"><label>Manifest JSON<textarea name="manifest" rows="12" spellcheck="false" maxlength="15000" required>'+esc(JSON.stringify(manifest,null,2))+'</textarea></label><button type="submit" class="primary">校验并登记</button></form>')+'</section><aside>'+panel("支持的操作",'<div class="list-stack"><div class="book-result"><code>local-search</code><p>技能：搜索当前空间的资料。</p></div><div class="book-result"><code>local-report</code><p>技能：审批后写入一份本地报告。</p></div><div class="book-result"><code>local-library</code><p>连接器：读取用户已经导入的资料。</p></div></div>')+panel("本地 API",'<p class="muted">服务仅监听本机，浏览器由启动链接建立会话。使用 API 时，请保管自己的令牌，不要粘贴到扩展清单。</p><pre class="code">GET /api/status\nGET /api/catalog\nPOST /api/extensions</pre>')+'</aside></div>';
}
function searchView(){
  return title("搜索结果","检索当前工作空间的任务及已导入资料。","search")+'<div class="grid dual"><div>'+panel("匹配任务",formatRunList(ui.globalResults?.runs||[],"没有匹配的任务。"))+'</div><div>'+panel("匹配资料",foundCards(ui.globalResults?.docs||[]))+'</div></div>';
}
const views={home,chat,workspace,agent,experts:()=>capabilityPage("experts","专家中心","配置业务领域专家、专业指令和对话入口。","users"),skills:()=>capabilityPage("skills","技能中心","管理内置和已登记的声明式技能。","layers"),knowledge,connectors:()=>capabilityPage("connectors","连接器中心","查看本机连接器与它们能够访问的数据范围。","link"),models,security,automations:automation,developers,search:searchView};
function render(){
  renderChrome();
  const main=by("main");
  main.setAttribute("aria-busy",ui.busy?"true":"false");
  if(!ui.connected){
    main.innerHTML=ui.error?title("无法连接本地运行时","请使用服务终端生成的启动链接打开浏览器。","bolt")+'<p class="error">'+esc(ui.error)+'</p><div class="strip controls-end">'+button("重新连接",'class="primary" data-refresh="all"')+'</div>':'<p class="loading">正在连接本地运行时…</p>';
    return;
  }
  main.innerHTML=(ui.error?'<p class="error" role="alert">'+esc(ui.error)+'</p>':"")+(views[ui.view]||home)();
}
async function fetchData(quiet=false){
  const items=await Promise.allSettled([api("/status"),api("/workspaces"),api("/catalog"),api("/models"),api("/runs"),api("/audit"),api("/automations"),api("/metrics")]);
  if(items[0].status!=="fulfilled"||items[1].status!=="fulfilled"){
    const failure=items.find(x=>x.status==="rejected")?.reason;
    ui.connected=false;ui.error=failure?.message||"本地服务不可用";if(!quiet) render();return;
  }
  ui.connected=true;
  const keys=["status","workspaces","catalog","models","runs","audit","automations","metrics"];
  items.forEach((r,i)=>{if(r.status==="fulfilled")ui[keys[i]]=r.value;});
  if(!ui.workspaces.some(w=>String(w.id)===ui.ws))setWs(ui.workspaces[0]?.id);
  try{ui.documents=ui.ws?list(await api(scope("/documents"))):[];ui.error=items.find(r=>r.status==="rejected")?.reason?.message||"";}
  catch(e){ui.error=e.message;}
  if(!quiet)render();
}
let knownHash;
function parseRoute(){
  knownHash=location.hash;
  const [key,query]=location.hash.slice(1).split("?"), args=new URLSearchParams(query||"");
  const prior=ui.view;
  ui.view=Object.hasOwn(views,key)?key:"home";
  if(ui.view==="chat"){
    if(args.get("new")==="1"){ui.focus="";ui.expert="";ui.skill="";ui.files=[];ui.draft="";ui.queue=[];ui.pausedScope="";}
    if(args.has("id"))ui.focus=args.get("id");
    if(args.has("expert"))ui.expert=args.get("expert");
    if(args.has("skill"))ui.skill=args.get("skill");
    const kind=args.get("kind");
    ui.kind=Object.hasOwn(RUNTIME,kind)?kind:"chat";
  }
  if(prior!==ui.view&&ui.view!=="chat"){ui.expert="";ui.kind="chat";}
  if(key==="search"&&!ui.globalResults)ui.view="home";
  closeMenu();
}
function closeMenu(){
  by("sidebar").classList.remove("is-open");by("menu").setAttribute("aria-expanded","false");
}
function updateRun(item){if(item?.id==null)return;ui.runs=[item,...ui.runs.filter(r=>r.id!==item.id)];}
function poll(){
  clearInterval(ui.poll);
  ui.poll=window.setInterval(async()=>{
    if(ui.busy||document.hidden||!ui.connected) return;
    if(!["home","agent","security","automations"].includes(ui.view)) return;
    if(by("main").contains(document.activeElement) && /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName||""))return;
    const before=JSON.stringify([ui.runs,ui.audit,ui.automations]);
    try{
      const [runs,logs,scheduled]=await Promise.all([api("/runs"),api("/audit"),api("/automations")]);
      ui.runs=list(runs);ui.audit=list(logs);ui.automations=list(scheduled);
      if(!ui.busy && before!==JSON.stringify([ui.runs,ui.audit,ui.automations]) && !(by("main").contains(document.activeElement) && /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName||"")))render();
    }catch{/* Non-disruptive background refresh; a foreground refresh reports failures. */}
  },6000);
}
async function runMutation(action){
  if(ui.busy)return;
  ui.busy=true;const main=by("main");main.setAttribute("aria-busy","true");
  const buttons=[...main.querySelectorAll("button:not([disabled])")];for(const b of buttons)b.disabled=true;
  try{await action();}
  catch(error){toast(error.message,true);}
  finally{ui.busy=false;main.setAttribute("aria-busy","false");for(const b of buttons)b.disabled=false;}
}
function ownsConversation(){
  return Boolean(ui.sending && ui.sending.workspace_id===ui.ws && (ui.sending.view===ui.view && !ui.sending.id || ui.view==="chat"&&ui.focus===String(ui.sending.id)));
}
function updateDraftFiles(){
  const tags=by("composerTags");
  if(!tags)return;
  tags.querySelectorAll(".attachment-draft").forEach(el=>el.remove());
  tags.insertAdjacentHTML("beforeend",attachmentDraftMarkup());
}
function redrawComposer(){
  const form=by("composer"), input=form?.elements.prompt;
  if(!input){render();return;}
  const focused=document.activeElement===input, start=input.selectionStart,end=input.selectionEnd;
  render();
  const next=by("composer")?.elements.prompt;
  if(next&&focused){next.focus({preventScroll:true});next.setSelectionRange(start,end);}
}
function selectFiles(files){
  if(!ui.ws){toast("请先选择工作空间",true);return;}
  const ws=ui.ws;
  for(const file of Array.from(files)){
    if(ui.files.length>=8){toast("每轮最多可引用 8 份附件",true);break;}
    const item={key:String(++ui.seq),name:file.name,id:null,status:"uploading"};
    ui.files.push(item);
    const form=new FormData();
    form.append("file",file);form.append("workspace_id",ws);
    api("/attachments",{method:"POST",body:form,signal:AbortSignal.timeout(300000)}).then(result=>{
      item.id=result.id;item.name=result.name||result.title||item.name;item.status="ready";ui.attachmentNames.set(String(item.id),{id:item.id,name:item.name});
    }).catch(error=>{item.error=error.message;item.status="error";if(ui.ws===ws&&ui.files.includes(item))toast(file.name+"："+error.message,true);})
      .finally(()=>{if(ui.ws===ws)updateDraftFiles();});
  }
  updateDraftFiles();
}
function focusChat(reply,conversation){
  if(ui.ws!==conversation.workspace_id)return;
  if(conversation.route!==location.hash&&!(ui.view==="chat"&&ui.focus===String(conversation.id)))return;
  ui.focus=String(reply.id);
  conversation.id=reply.id;
  const hash="#chat?id="+sid(reply.id);
  if(location.hash!==hash){
    // Replace instead of firing hashchange so the next edit retains its cursor.
    history.replaceState(null,"",hash);parseRoute();
  }else ui.kind="chat";
  redrawComposer();
  if(!ui.draft)by("composer")?.elements.prompt.focus({preventScroll:true});
}
function streamText(runId,text){
  if(!text)return;
  const key=String(runId);
  ui.streamText.set(key,(ui.streamText.get(key)||"")+text);
  if(ui.streamFrame)return;
  ui.streamFrame=requestAnimationFrame(()=>{
    ui.streamFrame=0;
    for(const el of document.querySelectorAll("[data-stream]")){
      const value=ui.streamText.get(el.dataset.stream);
      if(value)el.textContent=value;
    }
  });
}
async function followStream(reply,conversation){
  const deadline=Date.now()+300000;
  let lastEventId="";
  while(Date.now()<deadline){
    try{
      const signal=AbortSignal.any([conversation.controller.signal,AbortSignal.timeout(Math.max(1,deadline-Date.now()))]);
      const response=await fetch("/api/runs/"+sid(reply.id)+"/events",{cache:"no-store",signal,headers:lastEventId?{"Last-Event-ID":lastEventId}:{}});
      if(!response.ok||!response.body)throw new Error("无法读取回答流");
      const reader=response.body.getReader(), textDecoder=new TextDecoder();
      let buffer="",done=false;
      try{
        while(!done){
          const chunk=await reader.read();
          if(chunk.done)break;
          buffer+=textDecoder.decode(chunk.value,{stream:true});
          let boundary;
          while((boundary=buffer.match(/\r?\n\r?\n/))){
            const block=buffer.slice(0,boundary.index), lines=block.split(/\r?\n/);
            buffer=buffer.slice(boundary.index+boundary[0].length);
            const event=lines.find(x=>x.startsWith("event:"))?.slice(6).trim()||"message";
            const data=lines.filter(x=>x.startsWith("data:")).map(x=>x.slice(5).trimStart()).join("\n");
            if(event==="done"){done=true;break;}
            let value;
            try{value=data?JSON.parse(data):{};}catch{continue;}
            if(event==="delta"&&typeof value.text==="string"){
              const eventId=lines.find(x=>x.startsWith("id:"))?.slice(3).trim();
              if(eventId&&lastEventId&&Number(eventId)<=Number(lastEventId))continue;
              streamText(reply.id,value.text);
              if(eventId&&/^\d+$/.test(eventId))lastEventId=eventId;
            }
          }
        }
      }finally{await reader.cancel().catch(()=>{});}
    }catch(error){
      if(conversation.controller.signal.aborted)throw error;
    }
    const item=await api("/runs/"+sid(reply.id)).catch(()=>null);
    if(item&&!active.has(item.status))return item;
    await new Promise(resolve=>setTimeout(resolve,700));
  }
  throw new Error("回答状态暂时未能确认，请打开这条记录查看，已接收的内容仍保留。");
}
async function startChat(payload){
  const conversation={workspace_id:payload.workspace_id,view:ui.view,route:location.hash,controller:new AbortController(),id:null,hold:false};
  ui.sending=conversation;
  redrawComposer();
  let reply=null, finished=false;
  try{
    const raw=await api("/runs",{method:"POST",body:{...payload,stream:true}});
    const localAttachments=payload.attachment_ids.map(id=>ui.attachmentNames.get(String(id))).filter(Boolean);
    reply={...raw,attachments:list(raw.attachments).length?raw.attachments:localAttachments};
    updateRun(reply);focusChat(reply,conversation);
    conversation.id=reply.id;
    if(active.has(reply.status))reply={...reply,...await followStream(reply,conversation)};
    finished=true;
    updateRun(reply);
    if(reply.status==="waiting_approval")toast("任务已生成，等待审批");
    else if(reply.status==="failed")toast("运行失败，查看详细信息",true);
  }catch(error){
    if(!conversation.controller.signal.aborted){
      if(!reply&&ui.ws===payload.workspace_id&&location.hash===conversation.route&&!ui.draft){
        ui.draft=payload.prompt;ui.skill=payload.skill_id||"";ui.expert=payload.expert_id||"";
        ui.files.push(...payload.attachment_ids.map(id=>({key:String(++ui.seq),id,name:ui.attachmentNames.get(String(id))?.name||id,status:"ready"})));
      }
      toast(error.message,true);
    }
  }finally{
    if(ui.sending!==conversation)return;
    if(conversation.pauseRequest) await conversation.pauseRequest.catch(()=>{});
    if(ui.sending!==conversation)return;
    const inThread=ui.ws===conversation.workspace_id&&ui.view==="chat"&&ui.focus===String(conversation.id);
    if(reply?.id&&finished)ui.streamText.delete(String(reply.id));
    ui.sending=null;
    if(conversation.hold)return;
    if(finished&&inThread&&ui.queue.length){
      const next=ui.queue.shift();
      if(next.kind==="chat"&&reply.kind==="chat"&&next.model===reply.model&&(!["failed","interrupted","incomplete"].includes(reply.status)||reply.answer))next.parent_id=reply.id;
      void startChat(next);
    }else{
      if(ui.queue.length){ui.queue=[];toast("对话已切换，未发送排队消息。");}
      redrawComposer();
    }
  }
}
function chatSubmit(form,f){
  const prompt=String(f.get("prompt")||"").trim();
  const extended=form.dataset.extended==="1";
  if(!ui.ws){toast("请先创建或选择工作空间",true);return;}
  if(!prompt){toast("请填写任务内容",true);return;}
  if(extended&&ui.files.some(file=>file.status!=="ready")){toast("请等待附件处理完成，或移除处理失败的附件。",true);return;}
  if(ui.sending&&!ownsConversation()){toast("另一段对话正在回答，完成后可以发送。");return;}
  if(ui.sending&&ui.queue.length>=10){toast("消息队列已满",true);return;}
  const skill=extended?ui.skill:"";
  const kind=String(f.get("kind")||"chat");
  const payload={workspace_id:ui.ws,prompt,kind,model:String(f.get("model")||"offline"),expert_id:String(f.get("expert_id")||"general"),parent_id:kind==="chat"?form.dataset.parent||null:null,skill_id:skill||null,attachment_ids:extended?ui.files.map(file=>file.id):[]};
  if(extended){
    ui.files=[];ui.skill="";ui.expert="";
  }
  ui.draft="";form.elements.prompt.value="";
  if(ui.sending){ui.queue.push(payload);redrawComposer();by("composer")?.elements.prompt.focus({preventScroll:true});return;}
  if(ui.pausedScope===ui.focus)ui.pausedScope="";
  void startChat(payload);
}
async function pauseChat(sendIndex=null){
  const running=ui.sending;
  const next=sendIndex===null?null:ui.queue[sendIndex];
  if(!running&&next&&ui.pausedScope===ui.focus){
    ui.queue.splice(sendIndex,1);
    const previous=selectedRun();
    if(previous?.kind==="chat"&&next.kind==="chat"&&next.model===previous.model)next.parent_id=previous.id;
    ui.pausedScope="";
    void startChat(next);return;
  }
  if(!running?.id||!ownsConversation()||running.pauseRequest)return;
  if(sendIndex!==null&&!next)return;
  running.hold=true;
  const operation=api("/runs/"+sid(running.id)+"/cancel",{method:"POST"}).catch(async error=>{
    if(error.status!==409||!next)throw error;
    const latest=await api("/runs/"+sid(running.id));
    if(active.has(latest.status))throw error;
    return latest;
  });
  running.pauseRequest=operation;
  try{
    const item=await operation;
    updateRun(item);
    running.controller.abort();
    if(ui.sending===running)ui.sending=null;
    if(next){
      const index=ui.queue.indexOf(next);
      if(index>=0)ui.queue.splice(index,1);
      if(next.kind==="chat"&&item.kind==="chat"&&next.model===item.model)next.parent_id=item.id;
      void startChat(next);
    }else{
      const rest=ui.queue.length;
      ui.pausedScope=String(item.id);
      redrawComposer();
      toast(rest?"回答已暂停，可以手动发送排队中的消息。":"回答已暂停。");
    }
  }catch(error){
    running.hold=false;
    toast(error.message,true);
  }finally{running.pauseRequest=null;}
}
document.addEventListener("submit", (event)=>{
  const form=event.target;
  if(form.id!=="globalSearch"&&!form.dataset.form)return;
  event.preventDefault();
  const f=new FormData(form), type=form.dataset.form;
  if(type==="run"){chatSubmit(form,f);return;}
  runMutation(async()=>{
    if(form.id==="globalSearch"){
      const q=String(f.get("q")).trim(), low=q.toLocaleLowerCase();
      if(!q) return;
      ui.globalResults={docs:list(await api(scope("/search?q="+sid(q)))),runs:scopedRuns().filter(r=>runLabel(r).toLocaleLowerCase().includes(low))};
      if(location.hash==="#search")render();else location.hash="#search";
      return;
    }
    if(type==="workspace"){
      const item=await api("/workspaces",{method:"POST",body:{name:String(f.get("name")).trim()}});
      setWs(item.id);await fetchData();toast("已创建工作空间");return;
    }
    if(type==="document"){
      if(!ui.ws)throw new Error("请先选择工作空间");
      if(f.get("file").size>3000000)throw new Error("文件不得超过 3 MB");
      f.append("workspace_id",ui.ws);await api("/documents",{method:"POST",body:f});await fetchData();toast("已导入并索引");return;
    }
    if(type==="search"){
      const q=String(f.get("q")).trim();if(!q)return;
      ui.searchQuery=q;ui.searchResults=list(await api(scope("/search?q="+sid(q))));render();return;
    }
    if(type==="expert"){
      const item=await api("/experts",{method:"POST",body:{name:String(f.get("name")).trim(),description:String(f.get("description")).trim(),instructions:String(f.get("instructions")).trim()}});
      ui.chosen.experts=String(item.id);await fetchData();toast("已创建专家");return;
    }
    if(type==="extension"){
      let body;try{body=JSON.parse(String(f.get("manifest")));}catch{throw new Error("扩展清单不是有效 JSON");}
      await api("/extensions",{method:"POST",body});await fetchData();toast("已登记扩展，可在对应中心查看");return;
    }
    if(type==="automation"){
      await api("/automations",{method:"POST",body:{name:String(f.get("name")).trim(),workspace_id:ui.ws,prompt:String(f.get("prompt")).trim(),interval_minutes:Number(f.get("interval_minutes"))}});
      await fetchData();toast("已创建定时任务");
    }
  });
});
document.addEventListener("input",(event)=>{
  if(event.target.matches("#composer textarea"))ui.draft=event.target.value;
});
document.addEventListener("change",(event)=>{
  if(event.target.id==="chatFiles"){selectFiles(event.target.files);event.target.value="";}
});
document.addEventListener("dragover",(event)=>{
  const form=event.target.closest("#composer[data-extended='1']");
  if(!form||!Array.from(event.dataTransfer?.types||[]).includes("Files"))return;
  event.preventDefault();event.dataTransfer.dropEffect="copy";form.classList.add("drop-active");
});
document.addEventListener("dragleave",(event)=>{
  const form=event.target.closest("#composer.drop-active");
  if(form&&!form.contains(event.relatedTarget))form.classList.remove("drop-active");
});
document.addEventListener("drop",(event)=>{
  const form=event.target.closest("#composer[data-extended='1']");
  if(!form||!event.dataTransfer?.files.length)return;
  event.preventDefault();form.classList.remove("drop-active");selectFiles(event.dataTransfer.files);
});
document.addEventListener("toggle",(event)=>{
  const menu=event.target;
  if(menu.matches?.("details.composer-picker[open]")){
    const rect=menu.getBoundingClientRect();
    menu.classList.toggle("opens-below",rect.top<260&&window.innerHeight-rect.bottom>rect.top);
    for(const other of by("composer")?.querySelectorAll("details[open]")||[])if(other!==menu)other.open=false;
  }
},true);
document.addEventListener("click",(event)=>{
  const anchor=event.target.closest('a[href^="#"]:not(.skip)');
  if(anchor&&!event.defaultPrevented&&event.button===0&&!event.metaKey&&!event.ctrlKey&&!event.shiftKey&&!event.altKey){
    event.preventDefault();
    location.hash=anchor.getAttribute("href");
    if(knownHash!==location.hash||location.hash.includes("new=1"))renderRoute();
    return;
  }
  if(!event.target.closest("details.composer-picker"))document.querySelectorAll("details.composer-picker[open]").forEach(el=>el.open=false);
  const t=event.target.closest("button");if(!t||t.disabled)return;
  const d=t.dataset;
  if(d.chatAdd){by("chatFiles")?.click();t.closest("details").open=false;return;}
  if(d.chatRemove){ui.files=ui.files.filter(f=>f.key!==d.chatRemove);updateDraftFiles();return;}
  if(d.chatModel){
    const candidate=ui.models.find(m=>modelName(m)===d.chatModel);
    if(candidate?.remote&&ui.model!==d.chatModel&&!window.confirm("选用 HTTPS 网关后，你发送的消息、所引用的资料文本及同一模型的必要会话上下文会发给此网关。继续选用此模型？"))return;
    ui.model=d.chatModel;redrawComposer();by("composer")?.elements.prompt.focus();return;
  }
  if(d.chatSkill||d.chatExpert||d.chatClear){
    if(d.chatSkill)ui.skill=d.chatSkill;
    if(d.chatExpert)ui.expert=d.chatExpert;
    if(d.chatClear)ui[d.chatClear]="";
    redrawComposer();by("composer")?.elements.prompt.focus();return;
  }
  if(d.chatPause){void pauseChat();return;}
  if(d.chatSendNow!==undefined){void pauseChat(Number(d.chatSendNow));return;}
  if(d.chatDequeue!==undefined){ui.queue.splice(Number(d.chatDequeue),1);redrawComposer();return;}
  if(d.deleteRun){
    if(!window.confirm("从最近记录中删除这条运行？已交付的文件不会被删除。"))return;
    runMutation(async()=>{
      await api("/runs/"+sid(d.deleteRun),{method:"DELETE"});
      ui.runs=ui.runs.filter(item=>String(item.id)!==d.deleteRun);
      if(ui.focus===d.deleteRun){ui.focus="";history.replaceState(null,"","#chat?new=1");parseRoute();}
      render();toast("已删除近期记录");
    });
    return;
  }
  if(t.id==="menu"){const open=by("sidebar").classList.toggle("is-open");t.setAttribute("aria-expanded",String(open));return;}
  if(t.id==="approvalShortcut"){closeMenu();const pending=[...scopedRuns(),...ui.runs].find(r=>r.status==="waiting_approval");if(pending&&String(pending.workspace_id)!==ui.ws){setWs(pending.workspace_id);void fetchData();}ui.focus=pending?String(pending.id):"";location.hash="#security";return;}
  if(d.run){if(ui.pausedScope&&ui.focus!==d.run){ui.queue=[];ui.pausedScope="";}ui.focus=d.run;location.hash="#chat?id="+sid(d.run);return;}
  if(d.focus){ui.focus=d.focus;render();return;}
  if(d.catalog){ui.chosen[d.catalog]=d.choice;render();return;}
  if(d.ws){setWs(d.ws);ui.searchQuery="";ui.searchResults=null;runMutation(async()=>fetchData());return;}
  if(d.refresh){runMutation(async()=>{await fetchData();if(ui.connected)toast("本地状态已刷新");});return;}
  if(d.approval)runMutation(async()=>{
    const answer=await api("/runs/"+sid(d.id)+"/approval",{method:"POST",body:{approve:d.approval==="approve"}});
    updateRun(answer);await fetchData();toast(good.has(answer.status)?"审批通过，报告可下载":answer.status==="rejected"?"已拒绝，未写入产物":"审批状态已更新");
  });
  if(d.cancel)runMutation(async()=>{const answer=await api("/runs/"+sid(d.cancel)+"/cancel",{method:"POST"});updateRun(answer);await fetchData();toast("已取消运行");});
  if(d.stop)runMutation(async()=>{await api("/automations/"+sid(d.stop)+"/stop",{method:"POST"});await fetchData();toast("已停止定时任务");});
});
by("workspace").addEventListener("change",(event)=>{setWs(event.target.value);ui.searchQuery="";ui.searchResults=null;if(ui.view==="search")location.hash="#home";runMutation(async()=>fetchData());});
function renderRoute(){parseRoute();render();by("main").focus({preventScroll:true});window.scrollTo(0,0);}
window.addEventListener("hashchange",()=>{if(knownHash!==location.hash)renderRoute();});
document.addEventListener("keydown",(event)=>{
  if(event.key==="Escape"){
    closeMenu();
    for(const menu of document.querySelectorAll("details.composer-picker[open]")){
      menu.open=false;menu.querySelector("summary")?.focus();
    }
  }
  if((event.metaKey||event.ctrlKey)&&event.key.toLowerCase()==="k"){event.preventDefault();by("globalSearch").elements.q.focus();}
  if(event.key==="Enter"&&!event.shiftKey&&!event.isComposing&&event.keyCode!==229&&event.target.matches("#composer textarea")){event.preventDefault();by("composer").requestSubmit();}
});
document.querySelector(".skip").addEventListener("click",(event)=>{event.preventDefault();by("main").focus();});
by("searchGlyph").innerHTML=icon("search");
parseRoute();render();void fetchData();poll();
