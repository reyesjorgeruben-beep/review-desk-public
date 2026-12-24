"use strict";
const $=s=>document.querySelector(s), db=JSON.parse($("#data").textContent), rounds=db.rounds;
let mapFilter=null,priorityFilter=null,ri=rounds.length-1, view="Review", group="", selected="", fileIndex=0, query="", filter="All", order="Priority", role="", effect="", delta=false;
let unreadConversations=false,opportunitiesOnly=false;
const cacheKey="review-desk-v1:"+db.scope, dialog=$("#modal");
let events=[], persistent=true, toastTimer;
const connected=document.body.dataset.storage==="sqlite";
if(!connected)try{events=JSON.parse(localStorage.getItem(cacheKey)||"[]"); if(!Array.isArray(events))throw Error()}catch{persistent=false;events=[]}
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const glyphs={Review:"M5 5h14v16H5z M9 3h6v4H9z M8 13l3 3 5-6",Map:"M3 3h7v6H3z M14 15h7v6h-7z M3 15h7v6H3z M7 9v6 M7 12h11v3",Files:"M5 3h9l5 5v13H5z M14 3v6h5 M9 13h6 M9 17h4",History:"M3 11a9 9 0 1 1 2 7 M3 4v7h6 M12 7v5l3 2",Notes:"M3 4h18v13H9l-6 4z M7 9h10 M7 13h5",Core:"M8 5l-6 7 6 7 M16 5l6 7-6 7 M14 3l-4 18",Tests:"M8 3h8 M10 3v7L4 20h16l-6-10V3 M8 14h8",Documentation:"M3 4h6l3 2 3-2h6v15h-6l-3 2-3-2H3z M12 6v15",Configuration:"M3 6h6m4 0h8M3 18h10m4 0h4M9 3v6m8 6v6",Interface:"M3 4h18v16H3z M3 9h18 M7 6h1",Styling:"M4 20l5-1L21 7l-4-4L5 15z M13 7l4 4",Data:"M3 5h18v14H3z M3 10h18M3 15h18M10 5v14",Tooling:"M3 21L14 10a6 6 0 0 1 7-7l-4 4 1 2 3-1a6 6 0 0 1-7 5L6 21z",branch:"M6 4a2 2 0 1 0 .1 0M18 4a2 2 0 1 0 .1 0M6 17a2 2 0 1 0 .1 0M6 8v9M18 8c0 8-12 3-12 9",search:"M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",arrow:"M5 12h14m-6-6 6 6-6 6",check:"M4 12l5 5 11-11",back:"M19 12H5m6-6-6 6 6 6",close:"M6 6l12 12M6 18L18 6"};
glyphs.Opportunities="M9 17h6c0-4 4-4 4-9a7 7 0 0 0-14 0c0 5 4 5 4 9z M9 20h6 M11 23h2";
const icon=(k,n=16)=>`<svg width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${glyphs[k]||glyphs.Files}"/></svg>`;
const btn=(a,t,v="",cl="",extra="")=>`<button class="${cl}" data-a="${a}" data-v="${esc(v)}" ${extra}>${t}</button>`;
const link=(url,t,cl="")=>url&&/^https:\/\/github\.com\//.test(url)?`<a class="${cl}" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(t)} ↗</a>`:"";
const effects={new:"+ New",extends:"⊕ Extends",changes:"Δ Behavior",removes:"− Removes",maintenance:"≈ Maintenance",unknown:"? Unassessed"};
const tag=u=>`<span class="tag ${u.effect}">${effects[u.effect]||effects.unknown}</span>`;
const roleTag=u=>`<span class="role">${icon(u.role,14)} ${esc(u.role)}</span>`;
const sum=(a,k)=>a.reduce((s,f)=>s+f[k],0), uniq=a=>[...new Set(a)];
const stats=a=>`<span class="stats"><b>+${sum(a,"added").toLocaleString("en")}</b> <i>−${sum(a,"deleted").toLocaleString("en")}</i></span>`;
const humanThreshold=7;
const statusLabel=k=>k==="Human"?`Human (≥${humanThreshold}/10)`:k;
const opts=(a,v,label=k=>k)=>a.map(k=>`<option ${k===v?"selected":""} value="${esc(k)}">${esc(label(k))}</option>`).join("");
const round=()=>rounds[ri], unit=id=>round().units.find(u=>u.id===id);
const file=u=>round().files.find(f=>f.path===u.path);
const at=(e,i)=>e.round===i&&e.head===rounds[i].head;
function latest(id,type,i=ri){
  return events.findLast(e=>e.id===id&&e.type===type&&e.round<=i&&rounds[e.round]?.head===e.head)
}
function read(u,i=ri){
  if(u.members)return u.members.every(x=>read(x,i));
  const e=latest(u.id,"read",i);
  if(rounds.slice(e?e.round+1:0,i+1).some(r=>r.replied?.has(u.id)))return false;
  if(e&&e.stamp===u.stamp&&rounds.slice(e.round,i+1).every(r=>r.units.some(x=>x.id===u.id&&x.stamp===e.stamp)))return e.value;
  return !!u.blankOnly;
}
const note=u=>u.members?u.members.some(x=>note(x)):latest(u.id,"note")?.value||"";
const changed=u=>ri>0&&!u.blankOnly&&u.reasons.length>0;
const done=a=>a.filter(u=>read(u)).length;
function toast(text){
  clearTimeout(toastTimer); $("#toast").textContent=text;
  $("#toast").className="on";toastTimer=setTimeout(()=>$("#toast").className="",4500)
}

let pending=[],writing=false,failed=false;
function statusText(){return failed?"Save failed · Retry":pending.length?"Saving…":"SQLite · Saved"}
function refreshStatus(){
 const b=$("#dbState");
 if(b){b.textContent=statusText();b.classList.toggle("flag",failed)}
}
async function flush(){
 if(writing)return;
 writing=true;failed=false;refreshStatus();
 try{
  while(pending.length){
   const batch=pending.slice(0,100);
   const response=await fetch("events",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(batch.map(e=>storedEvent(e,rounds))),keepalive:false});
   if(!response.ok)throw Error();
   pending.splice(0,batch.length)
  }
 }catch{
  failed=true;toast("Not saved. Retry or export progress before closing.")
 }finally{writing=false;refreshStatus()}
}
window.addEventListener("beforeunload",e=>{if(pending.length){e.preventDefault();e.returnValue=""}});
function showPushStatus(push){
 db.pushStatus=push;
 const banner=$("#pushStatus");
 if(!banner)return;
 banner.hidden=!push;
 banner.textContent=push?`PR push ${push.state} · ${push.message}`:""
}
async function checkReport(){
 if(document.hidden)return;
 try{
  const res=await fetch("status",{cache:"no-store"});
  if(!res.ok)throw Error();
  const {revision,push}=await res.json();
  showPushStatus(push);
  if(!db.updateReady&&revision!==db.revision){
   db.updateReady=true;
   $("#refreshReport").hidden=false
  }
 }catch{
  if(db.pushStatus?.state==="running")showPushStatus({state:"unverified",message:"Viewer disconnected. Check GitHub before retrying."})
 }
}
function reloadReview(sync=false){
 if(pending.length)return toast("Wait for SQLite to finish saving or retry failed saves first.");
 // A local update (replies or hints) must not trigger the browser reload's GitHub sync.
 if(db.canSync)window.history.replaceState({sync},"");
 location.reload()
}
async function startDesk(){
 if(connected){
  const sync=window.history?.state?.sync;
  if(db.canSync&&sync!==undefined)window.history.replaceState(null,"");
  const reload=window.performance?.getEntriesByType?.("navigation")[0]?.type==="reload"||window.performance?.navigation?.type===1;
  if(db.canSync&&(sync??reload)){
   $("#app").textContent="Refreshing PR from GitHub…";
   try{
    const result=await fetch("sync",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
    if(!result.ok)db.syncError=await result.json()
   }catch{
    db.syncError="Could not confirm GitHub refresh. Check the viewer terminal."
   }
  }
  try{
   const res=await fetch("events",{cache:"no-store"});
   if(!res.ok)throw Error();
   const snapshot=await fetch("snapshot",{cache:"no-store"});
   if(!snapshot.ok)throw Error();
   const manifest=await snapshot.json();
   const parts=await Promise.all(Array.from({length:manifest.parts},async(_,i)=>{
     const response=await fetch("snapshot/"+manifest.revision+"/"+i,{cache:"no-store"});
     if(!response.ok)throw Error();
     return response.text()
   }));
   const data=JSON.parse(parts.join(""));
   Object.assign(db,data,{rounds,pushStatus:manifest.push});
   rounds.push(...reviewRounds(data.rounds,data.responses));
   db.responses=data.responses.map(a=>displayEvent(a,rounds));
   ri=rounds.length-1;
   events=(await res.json()).map(e=>displayEvent(e,rounds));
   setInterval(checkReport,10000);
   document.addEventListener("visibilitychange",checkReport);
   window.addEventListener("focus",checkReport);
  }catch{
   $("#app").innerHTML='<div class="notice">Cannot load the review. Refresh to retry or reopen Review Desk from the launcher.</div>';return
  }
 }
 draw()
}

function save(batch){
  if(connected){pending.push(...batch);flush();return}
  try{localStorage.setItem(cacheKey,JSON.stringify(events));persistent=true}catch{persistent=false;toast("Storage unavailable. Export progress before closing.")}
}
function record(u,type,value,span=0){
  const event={round:ri,head:round().head,id:u.id,stamp:u.stamp,span,name:u.name,path:u.path,type,value,time:new Date().toISOString()};
  if(connected&&type==="note"&&value)event.shared=true;
  events.push(event);save([event])
}

function blockMapButton(u,compact=false){
 const target=u.members?.find(x=>x.kind==="class")||u.members?.[0]||u;
 const title=esc(`View ${target.name} in impact map`);
 return btn("blockMap",icon("Map",15)+(compact?"":"View in map"),target.id,compact?"plain":"",
  `title="${title}" aria-label="${title}"`)
}
function groupedCard(u){
 const f=file(u),ids=new Set(u.members.map(x=>x.id));
 const linked=round().findings.filter(x=>x.units?.some(id=>ids.has(id)));
 const top=u.members.reduce((a,b)=>a.score.combined>=b.score.combined?a:b);
 const hint=u.declaration&&u.members.find(x=>x.annotation?.summary);
 return `<article class="card"><div class="cardTop">
 <div class="row wrap"><strong>${esc(u.name)}</strong><div class="push"></div>${u.declaration?btn("score",`Top priority <b>${top.score.combined.toFixed(1)}</b>`,top.id,"score"):""}<label class="topcheck">${check(u)} Reviewed together</label></div>
 <div class="path">${btn("file",esc(u.path),u.path,"text")} ${link(f.url,"Module diff")}</div>
 <p>${u.declaration?"Class declaration":"Standard library and project imports"} · ${done(u.members)} of ${u.members.length} reviewed</p>
 ${hint?`<p class="summary">${esc(hint.summary)}</p>${btn("guide","What to check",hint.id)}`:""}
 ${opportunityDetail(u)}
 ${linked.map(x=>`<div class="notice">${esc(x.severity)} · ${esc(x.title)} ${btn("view","See finding","Notes","text")}</div>`).join("")}
 <div class="row wrap tools">${blockMapButton(u)}${threadButton(u)}</div></div>
 ${u.declaration?diff(f,u):diff({...f,lines:f.lines.filter(l=>ids.has(l.unit)||l.op==="@")},null,true)}
 <details class="cardTop"><summary>Individual ${u.declaration?"declarations":"imports"} and feedback</summary>${u.members.map(x=>`<div class="mini">${check(x)}${btn("def",esc(x.name),x.id,"unitName")}${tag(x)}${blockMapButton(x,true)}${u.declaration?btn("score",x.score.combined.toFixed(1),x.id,"score")+btn("refs","Uses & callers",x.id)+btn("guide","What to check",x.id):""}${threadButton(x)}${btn("note",note(x)?questionAction(x.id,"Edit note"):askLabel(),x.id)}${link(locationFor(x,round()).diff,"GitHub")}</div>`).join("")}</details></article>`
}
function checkBatch(rows,value){
 const time=new Date().toISOString();
 const entries=rows.filter(u=>read(u)!==value).map(u=>({round:ri,head:round().head,id:u.id,stamp:u.stamp,name:u.name,path:u.path,type:"read",value,time}));
 events.push(...entries);save(entries)
}
function pendingAnswers(){
 const answers=new Map(),reviewedThrough=new Map();
 if(!db.responses?.length)return answers;
 // A later code change can reopen a block without reopening its old answer.
 for(const e of events){
  if(e.type==="read"&&e.value&&e.round<=ri&&rounds[e.round]?.head===e.head)
   reviewedThrough.set(e.id,Math.max(reviewedThrough.get(e.id)??-1,e.round))
 }
 const units=new Map(round().units.map(u=>[u.id,u]));
 for(const a of db.responses){
  const u=units.get(a.unit);
  if(!u||!a.answer?.trim()||a.round>ri||rounds[a.round]?.head!==a.head||
     a.round<=(reviewedThrough.get(u.id)??-1)||read(u))continue;
  if(!answers.has(u.id))answers.set(u.id,new Set());
  answers.get(u.id).add(a.time??a.ticket)
 }
 return answers
}

// Match the one-decimal priority shown on the block, not the raw sort key.
const displayPriority=u=>Number(u.score.combined.toFixed(1));
const priorityLabel=min=>min===0?"Priority under 5":`Priority ${min}+`;
function visible(answers=pendingAnswers()){
  const rows=round().units.filter(u=>(!mapFilter||mapFilter.ids.has(u.id))
    &&(!unreadConversations||answers.has(u.id))
    &&(priorityFilter===null||(priorityFilter===0?displayPriority(u)<5:displayPriority(u)>=priorityFilter))
    &&(!role||u.role===role)&&(!effect||u.effect===effect)&&
    (filter==="All"||filter==="Unread"&&!read(u)||filter==="Reviewed"&&read(u)||filter==="Since last round"&&changed(u)||filter==="Recheck"&&changed(u)&&!u.fresh&&!read(u)||filter==="Flagged"&&note(u)||filter==="Human"&&u.score.human>=humanThreshold))
    .sort((a,b)=>b.score.pin-a.score.pin||(order==="File"?a.path.localeCompare(b.path)||a.start-b.start:b.score[{Priority:"combined",Risk:"risk",Importance:"importance",Human:"human"}[order]]-a.score[{Priority:"combined",Risk:"risk",Importance:"importance",Human:"human"}[order]])||b.score.risk-a.score.risk||a.name.localeCompare(b.name));
  let blocks=collapseBlocks(rows,query.toLowerCase());
  if(opportunitiesOnly)blocks=blocks.filter(opportunityFor);
  if(!answers.size)return blocks;
  // Partition after grouping so the original representative and score stay intact.
  const first=[],rest=[];
  for(const u of blocks){
   if((u.members||[u]).some(x=>answers.has(x.id)))first.push({...u,pendingAnswer:true});
   else rest.push(u)
  }
  return first.concat(rest)
}
function reset(){mapFilter=priorityFilter=null;unreadConversations=opportunitiesOnly=false;group=selected=query=role=effect="";filter="All";fileIndex=0;delta=false}
const blockTrail={items:[],index:-1}, previewTrail={items:[],index:-1};
function visit(trail,entry){
 if(trail.items[trail.index]?.key!==entry.key){
  trail.index++;
  trail.items.length=trail.index
 }
 trail.items[trail.index]=entry
}
function backIndex(trail){
 // Outside the queue, Back returns to the last block rather than skipping it.
 if(trail===blockTrail&&(view!=="Review"||!selected))return trail.index;
 return trail.index-1
}
function navigation(trail){
 const arrow=(action,label,iconName,item)=>{
  const title=item?.name?`${label} to ${item.name} · Round ${item.ri+1}`:label;
  return btn(action,icon(iconName),"","",`aria-label="${label}" title="${esc(title)}" ${item?"":"disabled"}`)
 };
 return `<div class="navigation" role="group" aria-label="${trail===blockTrail?"Block":"Code preview"} history">
 ${arrow("back","Back","back",trail.items[backIndex(trail)])}
 ${arrow("forward","Forward","arrow",trail.items[trail.index+1])}</div>`
}
function navigate(action){
 const trail=dialog.open?previewTrail:blockTrail;
 const index=action==="back"?backIndex(trail):trail.index+1;
 const entry=trail.items[index];
 if(!entry)return;
 trail.index=index;
 if(trail===previewTrail)return preview(entry.action,entry.value);
 ({ri,mapFilter,priorityFilter,unreadConversations,opportunitiesOnly,query,filter,order,role,effect}=entry);
 view="Review";
 draw(entry.selected);scrollTo(0,0)
}
function go(id){if(!unit(id))return;reset();view="Review";draw(id);scrollTo(0,0)}
function progress(reviewed,total){return `<span class="meter" aria-hidden="true"><span style="width:${total?100*reviewed/total:0}%"></span></span>`}
function priorityBands(units){
 const bands=[{min:8.5,label:"8.5+"},{min:6.5,label:"6.5–8.4"},{min:5,label:"5.0–6.4"},{min:0,label:"Under 5"}]
  .map(b=>({...b,reviewed:0,total:0}));
 for(const u of units){
  const score=displayPriority(u),band=bands.find(b=>score>=b.min);
  band.total++;
  if(read(u))band.reviewed++
 }
 return bands
}
function priorityButton({min,label,reviewed,total}){
 const active=priorityFilter===min,action=`${active?"Remove":"Filter review queue by"} ${priorityLabel(min)}`;
 return btn("priority",`<b>${label}</b><span>${reviewed} of ${total}</span>${progress(reviewed,total)}`,min,"priorityBand",
  `aria-pressed="${active}" title="${action}" aria-label="${label}: ${reviewed} of ${total} reviewed. ${action}"`)
}
async function continuePR(button){
 if(pending.length)return toast(failed?"Retry saving before continuing.":"Wait for SQLite to finish saving, then try again.");
 if(usesCopilot())return copilotHandoff(button);
 const prompt=(connected?db.agentPrompt:`$continue-pr Continue https://github.com/${db.slug}/pull/${db.pr} using my latest GitHub feedback. Reuse the existing Review Desk history.`)+" Implement and test locally. Do not push or post replies.";
 if(connected){
  button.disabled=true;
  try{
   const res=await fetch("continue",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
   if(res.status===204)return toast("Check the new terminal. Press Enter there to start local fixes.");
   if(res.status===409)return toast("A Codex terminal is already open for this review.");
  }catch{}finally{button.disabled=false}
 }
 modal("Continue in Codex",`<p>${connected?"Couldn’t open the terminal. Check the local server and Codex CLI, or copy this request.":"Open the SQLite viewer to launch a terminal, or copy this request."} Paste it into Codex in the Review Desk project.</p><textarea id="agentDraft" rows="6" readonly>${esc(prompt)}</textarea><div class="row">${btn("copyAgent","Copy request","","primary")}</div>`)
}
function header(){
  const r=round(),bands=priorityBands(r.units),reviewed=sum(bands,"reviewed"),path=db.slug&&db.pr?`https://github.com/${db.slug}/pull/${db.pr}`:"";
  const counts={Files:r.files.length,Notes:r.comments.length+r.findings.length+allNotes().length,
   Opportunities:opportunityBlocks().length,History:rounds.length};
  return `<header><div class="top bound"><div class="brand"><span class="logo">${icon("branch",21)}</span>Review Desk</div><span class="repo">${esc(db.repo)}</span><div class="push"></div>
  ${connected?btn("dbStatus",statusText(),"",failed?"flag":"plain",'id="dbState"'):""}${btn("export","Export progress","","plain")}${btn("import","Import","","plain")}${link(path,"GitHub","button")}
  ${connected&&db.canSync?btn("syncReport","Refresh from GitHub"):""}
  ${connected?`<span id="refreshReport" ${db.updateReady?"":"hidden"}>${btn("refreshReport","Load updated review","","primary")}</span>`:""}
  ${ri===rounds.length-1&&usesCopilot()?btn("guidance","Titles & hints"):""}
  ${ri===rounds.length-1&&(usesCopilot()||path&&(!connected||db.agentPrompt))?btn("continuePR",(usesCopilot()?"Continue with agent":"Continue in Codex")+" "+icon("arrow",14),"","primary"):""}</div></header>
  <div class="bound head"><div class="row wrap">${navigation(blockTrail)}<h1>${esc(db.title)} <span>#${esc(db.pr||"local")}</span></h1><div class="push"></div>
  <label class="picker">${icon("History")}<select id="round" aria-label="Review round">${rounds.map((x,i)=>`<option value="${i}" ${i===ri?"selected":""}>Round ${i+1} · ${x.replyRound?"Replies · ":""}${x.head.slice(0,7)}${i===rounds.length-1?" (latest)":""}</option>`).reverse().join("")}</select></label></div>
  ${usesCopilot()?'<div id="pushStatus" class="notice" role="status" hidden></div>':""}
  ${db.syncError?`<div class="notice" role="alert">${esc(db.syncError)} Showing the saved review.</div>`:""}
  <div class="meta row wrap"><code>${r.base.slice(0,7)} → ${r.head.slice(0,7)}</code><span>${r.files.length} files</span>${stats(r.files)}
  <span>${esc(r.date.slice(0,10))}</span><div class="push"></div><div class="row totalProgress"><strong>${reviewed} of ${r.units.length} reviewed</strong>${progress(reviewed,r.units.length)}</div></div>
  <div class="priorityProgress" role="group" aria-label="Reviewed by priority"><strong>By priority</strong>
  ${bands.map(priorityButton).join("")}</div>
  <nav>${Object.entries({Review:"Review queue",Map:"Impact map",Files:"Files changed",Notes:"Feedback",Opportunities:"Opportunities",History:"History"}).map(([v,n])=>btn("view",icon(v)+n+(v in counts?` <small>${counts[v]}</small>`:""),v,view===v?"active":"")).join("")}</nav></div>
  ${!persistent?'<div class="notice">Browser storage unavailable. Export your progress before closing.</div>':""}`
}

function fixed(f){
 return f.evidence&&["verified-fix","fix-verified","verified-fixed","pending-recheck","fixed-awaiting-review"].includes(String(f.state).toLowerCase().replace(/[_ ]/g,"-"))
}
function fixEvent(f){
 const rows=[...new Set(f.units||[])].sort().map(unit);
 return {id:"fix:"+f.id,name:f.title,path:"",stamp:JSON.stringify(rows.map(u=>u?.stamp)),ready:rows.length>0&&rows.every(u=>u&&read(u))}
}
function finished(f){
 const x=fixEvent(f),e=latest(x.id,"finish");
 return x.ready&&e?.stamp===x.stamp&&e.value&&f.units.every(id=>latest(id,"read")?.time<=e.time)
}
function findingRow(f){
 const actions=fixed(f)?(finished(f)?"Re-review complete":btn("finish","Finish re-review",f.id,"primary",fixEvent(f).ready?"":"disabled")+(fixEvent(f).ready?"":" Read all affected blocks first.")):"";
 return `<article class="entry"><b>${esc(f.severity)} · ${esc(f.title)}</b><p>${esc(f.state)} · ${esc(f.evidence)}</p>${(f.units||[]).map(id=>unit(id)?btn("go",esc(unit(id).name),id,"text"):"").join(" ")}<p>${esc(f.next)}</p>${actions}</article>`
}
function overview(f,r=round()){
 const rows=r.units.filter(u=>u.path===f.path);
 return {id:"file:"+f.path,name:"File overview",path:f.path,stamp:JSON.stringify(rows.map(u=>[u.id,u.stamp]))}
}
function updateScores(){
 const fixes=round().findings.filter(fixed);
 for(const u of round().units){
  u.initialScore??=u.score;
  const linked=fixes.filter(f=>f.units.includes(u.id));
  u.score=linked.length&&linked.every(finished)&&u.baseScore?u.baseScore:u.initialScore
 }
}

function draw(target){updateScores();
 const r=round();
 document.title=`${db.title} · Round ${ri+1} · Review Desk`;
 const content=view==="Review"?queue(target):view==="Files"?files():view==="Map"?mapView():view==="Notes"?notesView():view==="Opportunities"?opportunitiesView():historyView();
 $("#app").innerHTML=header()+`<main class="bound">${content}</main>`;
 if(usesCopilot())showPushStatus(db.pushStatus);
 observeMap();
}
function activeFilters(){
 const chips=[];
 function add(key,label){
  chips.push(btn("clearFilter",esc(label)+icon("close",13),key,"",`aria-label="Remove ${esc(label)}"`))
 }
 if(priorityFilter!==null)add("priority",priorityLabel(priorityFilter));
 if(unreadConversations)add("conversations","Unread conversations");
 if(opportunitiesOnly)add("opportunities","Abstraction opportunities");
 if(mapFilter)add("map",`Map: ${mapFilter.name}`);
 if(query)add("query",`Search: ${query}`);
 if(filter!=="All")add("filter",`Status: ${statusLabel(filter)}`);
 if(role)add("role",`Role: ${role}`);
 if(effect)add("effect",`Effect: ${effects[effect]}`);
 return chips.length?`<div class="activeFilters row wrap"><strong>Active filters</strong>${chips.join("")}${chips.length>1?btn("reset","Clear filters","","text"):""}</div>`:""
}
function queue(target){
 const answers=pendingAnswers(),count=sum([...answers.values()],"size");
 const label=`${count} unread conversation${count===1?"":"s"}`;
 if(target&&unreadConversations&&!answers.has(target))unreadConversations=false;
 let a=visible(answers);
 if(target){
  const matches=x=>x.id===target||x.members?.some(m=>m.id===target);
  let dest=a.find(matches);
  // A reviewed block may no longer match its saved Unread or Recheck filter.
  if(!dest&&filter!=="All"){filter="All";a=visible(answers);dest=a.find(matches)}
  if(dest){group=dest.group;selected=dest.id}
 }
 const groups=uniq(a.map(u=>u.group)),r=round();
 if(!groups.includes(group))group=(a.find(u=>!read(u))||a[0])?.group||"";
 const list=a.filter(u=>u.group===group);
 if(!list.some(u=>u.id===selected))selected=(list.find(u=>!read(u))||list[0])?.id||"";
 const focus=list.find(u=>u.id===selected);
 if(focus){
  const key=JSON.stringify([ri,blockKey(focus)]);
  visit(blockTrail,{key,name:focus.name,ri,selected,mapFilter,priorityFilter,unreadConversations,opportunitiesOnly,query,filter,order,role,effect})
 }
 return `<div class="filters"><label class="search">${icon("search")}<input id="query" type="search" placeholder="Find a symbol or file" aria-label="Search" value="${esc(query)}"></label>
 <select id="filter" aria-label="Status">${opts(["All","Unread","Since last round","Recheck","Human","Flagged","Reviewed"],filter,statusLabel)}</select>
 ${btn("conversations",icon("Notes",17)+`<small>${count}</small>`,"",count?"unreadConversations hasReplies":"unreadConversations",
  `aria-pressed="${unreadConversations}" aria-label="${label}" title="${label} in this round. Filter by replies awaiting block review."`)}
 ${btn("opportunities",icon("Opportunities",17),"","opportunityFilter",
  `aria-pressed="${opportunitiesOnly}" aria-label="Abstraction opportunities" title="Filter by abstraction opportunities"`)}
 <select id="role" aria-label="Role"><option value="">All roles</option>${opts(uniq(r.units.map(u=>u.role)),role)}</select>
 <select id="effect" aria-label="Effect"><option value="">All effects</option>${Object.entries(effects).map(([k,v])=>`<option value="${k}" ${effect===k?"selected":""}>${v}</option>`).join("")}</select>
 <div class="push"></div><label>Sort by <select id="order">${opts(["Priority","Risk","Importance","Human","File"],order)}</select></label>
 ${btn("next","Next unread "+icon("arrow"),"","primary")}</div>
 ${activeFilters()}
 <div class="layout"><aside><div class="railTitle"><strong>Review groups</strong><small>${groups.length}</small></div>
 ${groups.map(g=>{const rows=a.filter(u=>u.group===g),u=rows[0];return btn("group",`<span class="railIcon">${icon(u.role,17)}</span><span class="label">${esc(u.groupTitle||g)}<span class="sub">${rows.filter(changed).length?`${rows.filter(changed).length} updated · `:""}${done(rows)} / ${rows.length} reviewed</span></span><span class="dot ${u.effect}"></span>`,g,(g===group?"current ":"")+(done(rows)===rows.length?"muted":""))}).join("")}
 <div class="hint">Scores are estimates. ${r.annotated} annotated units. ${btn("about","How it works","","text")}</div></aside>
 <section>${!focus?`<div class="empty">${unreadConversations?"No unread conversations match this view.":filter==="Unread"?"No unread blocks match this view.":"No matching changes."} ${btn("reset","Show all blocks")}</div>`:
 `<div class="sectionTitle row"><h2>${esc(focus.groupTitle||group)}</h2><div class="push"></div><span>${done(list)} / ${list.length}</span></div>
 ${ri?`<div class="roundBar">${icon("History")} ${r.replyRound?esc(r.message)+" "+btn("recheck","Show pending replies","","text"):`${list.filter(changed).length} of ${list.length} changed since round ${ri} ${btn("delta","Compare rounds","","text")}`}</div>`:""}
 ${focus.members?groupedCard(focus):card(focus)}
 <div class="stack">${list.filter(u=>u.id!==selected).map(u=>`<div class="mini">${check(u)}${btn("select",`<span>${esc(u.name)}</span>`,u.id,"unitName")}${note(u)?icon("Notes"):""}${blockMapButton(u,true)}${roleTag(u)}${tag(u)}<b class="num">${u.score.combined.toFixed(1)}</b></div>`).join("")}</div>`}</section></div>`
}
function check(u){return `<input type="checkbox" class="tick" ${u.members?`data-members="${esc(JSON.stringify(u.members.map(x=>x.id)))}"`:""} aria-label="Reviewed ${esc(u.name)}" data-id="${esc(u.id)}" ${read(u)?"checked":""}>`}
function lineUrl(f,l){return f.url?f.url+(l?.new?`R${l.new}`:l?.old?`L${l.old}`:""):""}
function sourceUrl(path,line,side="head",r=round()){return db.slug?`https://github.com/${db.slug}/blob/${r[side]}/${path.split("/").map(encodeURIComponent).join("/")}#L${line}`:""}
function card(u){
 const f=file(u), s=u.score, lines=f.lines.filter(l=>l.unit===u.id&&["-","+"].includes(l.op)), hasNote=note(u);
 const linked=round().findings.filter(x=>x.units?.includes(u.id));
 return `<article class="card"><div class="cardTop"><div class="row wrap">${tag(u)}${roleTag(u)}<span class="kind">${esc(u.kind)}</span><label class="topcheck">${check(u)} Reviewed</label>
 ${changed(u)?`<span class="recheck">${u.fresh?"New this round":read(u)?"Rechecked":"Recheck"}</span>`:""}<div class="push"></div>${btn("score",`Priority <b>${s.combined.toFixed(1)}</b>`,u.id,"score")}</div>
 <h3>${btn("def",esc(u.name),u.id,"unitName")}</h3>
 <div class="path">${btn("file",esc(u.path)+` · ${u.start}–${u.end}`,u.path,"text")} ${link(locationFor(u,round()).diff,"Comment on GitHub")}</div>
 <p class="summary">${u.blankOnly?"Blank lines only · Reviewed by default":esc(u.summary)}</p>
 ${opportunityDetail(u)}
 ${linked.map(x=>`<div class="notice">${esc(x.severity)} · ${esc(x.title)} ${btn("view","See finding","Notes","text")}</div>`).join("")}
 ${changed(u)&&!u.fresh?`<div class="why">${esc(u.reasons.join(" · "))}</div>`:""}
 <div class="row wrap tools">${btn("def","Definition",u.id)}${btn("refs",`Uses & callers (${u.uses.length+u.refs.length})`,u.id)}${blockMapButton(u)}${btn("guide","What to check",u.id)}${threadButton(u)}${btn("score",`Risk ${s.risk} · Importance ${s.importance} · Human ${s.human}`,u.id,"text")}</div></div>
 ${diff(f,u)}
 <div class="bottom row wrap"><span>${lines.length} changed lines</span><div class="push"></div>${btn("note",icon("Notes")+(connected?(hasNote?questionAction(u.id,questionStatus(latest(u.id,"note"))):askLabel()):(hasNote?"Edit follow-up":"Flag for follow-up")),u.id,hasNote?"flag":"plain")}${btn("file","Full file diff",u.path)}</div></article>`
}
function diff(f,u=null,staticCode=false){
 const ls=f.lines, keep=u&&blockLineIndexes(ls,u), tokens=diffTokens(f);

let last=-1, html=(!ls.length||f.status==="R"||f.status==="T"||f.binary||f.oldMode!==f.newMode&&f.status==="M")?
`<div class="empty">${f.binary?"Binary · ":""}${esc(f.oldPath)} → ${esc(f.path)}<br>Mode ${esc(f.oldMode)} → ${esc(f.newMode)}<br>${esc(f.oldOid)} → ${esc(f.newOid)}</div>`:"";

 ls.forEach((l,i)=>{
   if(u&&!keep.has(i))return;
   if(last!==i-1&&l.op!=="@")html+='<div class="gap">···</div>';
   last=i;
   const owner=!staticCode&&l.unit?unit(l.unit):null;
   const url=lineUrl(f,l), nums=`<span>${l.old||""}</span><span>${l.new||""}</span>`;
   html+=`<div class="line ${l.op==="+"?"add":l.op==="-"?"del":l.op==="@"?"hunk":""}">${url&&l.op!=="@"?`<a class="nums" href="${esc(url)}" target="_blank" rel="noopener" title="Open on GitHub">${nums}</a>`:`<span class="nums">${nums}</span>`}${owner&&!u?btn("go",esc(l.op),owner.id,"op",`title="Review ${esc(owner.name)}"`):`<span class="op">${esc(l.op)}</span>`}<code>${codeLine(tokens.get(l)||[{value:l.text,kind:""}],staticCode?null:owner||u,l.new?"head":"base")}</code></div>`
 });
 return `<div class="diff${u?" limited":""}">${html||'<div class="empty">File metadata or non-text change.</div>'}</div>`
}

function files(){
 const r=round(), fs=delta?r.delta||[]:r.files, f=fs[fileIndex], related=f&&!delta?r.units.filter(x=>x.path===f.path):[];
 const priorities=new Map();
 if(!delta)for(const u of r.units)priorities.set(u.path,Math.max(priorities.get(u.path)||0,u.score.combined));
 return `<div class="sectionTitle row wrap"><h2>${delta?`Round ${ri} → ${ri+1}`:"Files changed"}</h2>${stats(fs)}<div class="push"></div>${ri?btn("switch",delta?"Show full PR":"Since last round"):""}</div>
 <div class="layout"><aside>${fs.map((x,i)=>btn("fileIndex",`<span class="status ${x.status}">${esc(x.status)}</span><span class="label">${esc(x.path)}${priorities.has(x.path)?`<span class="sub">Top priority ${priorities.get(x.path).toFixed(1)}</span>`:""}</span>${stats([x])}`,i,i===fileIndex?"current":"")).join("")}</aside>
 <section>${f?`<div class="card"><div class="cardTop"><div class="path">${esc(f.path)} ${link(f.source,"Source")} ${link(f.url,delta?"Compare":"GitHub diff")}</div>
 ${related.length?`<label class="overview"><input type="checkbox" class="tickOverview" ${latest(overview(f).id,"overview")?.stamp===overview(f).stamp&&latest(overview(f).id,"overview").value?"checked":""}> File overview read</label><details><summary>${done(related)} / ${related.length} units reviewed</summary>${collapseBlocks(related).map(u=>`<div class="mini">${check(u)}${btn("go",esc(u.name),u.id,"unitName")}${blockMapButton(u,true)}${tag(u)}</div>`).join("")}</details>`:""}
 </div>${diff(f,null,delta)}</div>`:'<div class="empty">No changes between these revisions.</div>'}</section></div>`
}
function allNotes(){
 return uniq(events.filter(e=>e.type==="note"&&e.round<=ri).map(e=>e.id)).map(id=>latest(id,"note")).filter(e=>e?.value)
}
function commentJump(c,i){
 const root=c.parent?rounds[i].comments.find(x=>x.id===c.parent):c;
 const block=root&&commentBlock(rounds,i,root);
 if(!block)return "";
 const at=rounds[i].units.some(u=>u.id===block.id)?i:block.at;
 return btn("jump","Review block · R"+(at+1),JSON.stringify([at,block.id]),"text")+
  (at!==ri&&i===ri?btn("archivedThread","Conversation",JSON.stringify([at,block.id]),"text"):"")
}
function comments(rows,i=ri){
 return rows.map(c=>`<article class="entry"><div class="row wrap"><strong>${esc(c.author)}</strong><span>${esc(c.date.slice(0,10))}</span><div class="push"></div>${commentJump(c,i)}${link(c.url,"Discussion")}</div>
 <div class="path">${rounds[i].files.some(f=>f.path===c.path)?btn("commentFile",esc(c.path),JSON.stringify([i,c.path]),"text"):esc(c.path)}${c.line?` · ${esc(c.line)}`:""} ${c.commit?` · ${esc(c.commit.slice(0,7))}`:""}</div><p>${esc(c.body)}</p></article>`).join("")
}
function notesView(){
 const r=round(),notes=allNotes();
 return `<div class="sectionTitle row wrap"><h2>Feedback</h2><div class="push"></div>${notes.length?btn("handoff","Copy notes for agent","","primary"):""}</div><div class="notes"><section><h3>GitHub comments · ${r.comments.length}</h3>${comments(r.comments)||'<p class="empty">No comments imported for this round.</p>'}</section>
 <section><h3>Local follow-ups · ${notes.length}</h3>${notes.map(e=>`<article class="entry"><strong>${esc(e.name)}</strong><div class="path">Round ${e.round+1} · ${esc(e.path)}${connected?" · "+questionStatus(e):""}${unit(e.id)?.stamp!==e.stamp?" · Earlier version":""}</div><p>${esc(e.value)}</p>${unit(e.id)?btn("go","Open unit",e.id)+btn("note",questionAction(e.id,"Edit"),e.id):btn("round","Archived · Round "+(e.round+1),e.round)}</article>`).join("")||'<p class="empty">Flag a block to keep it here.</p>'}
 <h3>Findings · ${r.findings.length}</h3>${[...r.findings].sort((a,b)=>["Blocker","Important","Decision","Nit","Pre-existing"].indexOf(a.severity)-["Blocker","Important","Decision","Nit","Pre-existing"].indexOf(b.severity)).map(findingRow).join("")||'<p class="empty">No findings supplied.</p>'}</section></div>`
}
function opportunityFor(block){
 const hints=round().opportunities;
 if(!hints)return;
 const match=(block.members||[block]).find(u=>hints[u.id]?.abstraction===true);
 return match&&hints[match.id]
}
function opportunityBlocks(){
 return round().opportunities?collapseBlocks(round().units).filter(opportunityFor):[]
}
function opportunityDetail(block){
 const hint=opportunityFor(block);
 return hint?`<div class="reuseHint"><strong>${icon("Opportunities")} Possible reuse</strong> <code>${esc(hint.match)}</code>
 <p>${esc(hint.reason)}</p><b>Coupling tradeoff:</b> ${esc(hint.tradeoff)}</div>`:""
}
function opportunitiesView(){
 const blocks=opportunityBlocks(),assessed=Object.keys(round().opportunities||{}).length;
 return `<div class="sectionTitle row wrap"><h2>Abstraction opportunities</h2></div>
 ${assessed?`<p>${assessed} ${assessed===1?"block":"blocks"} assessed in this revision. Verify each suggestion against the source before sharing code across components.</p>`:""}
 ${blocks.map(u=>`<article class="entry"><div class="row wrap"><strong>${esc(u.name)}</strong><div class="push"></div>${blockMapButton(u)}${btn("go","Open block",u.id)}</div>
 <div class="path">${esc(u.path)}</div>${opportunityDetail(u)}</article>`).join("")||
 `<p class="empty">${assessed?"No clear reuse candidates among the assessed blocks.":"No assessment yet. Select Search for opportunities in Continue with agent on the latest round."}</p>`}`
}
function historyView(){
 return `<div class="sectionTitle"><h2>Review history</h2></div><div class="timeline">${rounds.map((r,i)=>{
 const actions=events.filter(e=>at(e,i)), prev=rounds[i-1], rows=r.units.filter(u=>!u.blankOnly&&u.reasons.length), lost=prev?.units.filter(u=>!u.blankOnly&&!r.units.some(x=>x.id===u.id))||[];
 const feedback=r.comments.filter(c=>!prev?.comments.some(x=>x.id===c.id&&x.body===c.body));
 return `<article class="entry ${i===ri?"selected":""}"><div class="row wrap"><b>Round ${i+1}</b><code>${r.head.slice(0,7)}</code><span>${esc(r.date.slice(0,10))}</span><div class="push"></div>${btn("mapRound","View map",i)}${btn("round","Open round",i,"primary")}</div>
 <h3>${esc(r.message)}</h3><div class="meta row wrap">${(r.delta||r.files).length} files ${stats(r.delta||r.files)} · ${r.units.filter(u=>read(u,i)).length} / ${r.units.length} reviewed · ${feedback.length} comments added or edited ${i&&!r.replyRound?btn("deltaRound","Compare code",i,"text"):""}</div>
 ${r.replyRound?db.responses.filter(a=>a.round===i&&a.replyRound).map(a=>`<div class="mini">${btn("reply",esc(r.units.find(u=>u.id===a.unit)?.name||a.unit),JSON.stringify([i,a.unit]),"text")} <code>${esc(a.ticket)}</code> · ${esc(a.answer)}</div>`).join(""):""}
 <details><summary>${rows.length} new or updated units · ${lost.length} no longer in scope</summary>${rows.map(u=>`<div class="mini">${btn("jump",esc(u.name),JSON.stringify([i,u.id]),"text")} ${esc(u.reasons.join(" · "))}</div>`).join("")}${lost.map(u=>`<div class="mini">${esc(u.name)} · archived</div>`).join("")}</details>
 <details><summary>${actions.length} local actions</summary>${actions.map(e=>`<p>${esc(e.time.slice(0,16).replace("T"," "))} UTC · ${esc(e.name)} · ${esc(e.type==="note"?e.value||"Follow-up cleared":e.type==="finish"?"Re-review completed":e.value?"Reviewed":"Reopened")}</p>`).join("")}</details>
 ${feedback.length?`<details><summary>${feedback.length} GitHub comments</summary>${comments(feedback,i)}</details>`:""}</article>`}).reverse().join("")}</div>`
}
function modal(title,content,controls=""){
 if(!controls){previewTrail.items.length=0;previewTrail.index=-1}
 dialog.innerHTML=`<div class="row modalHeader">${controls}<h2>${esc(title)}</h2><div class="push"></div>${btn("close",icon("close",20),"","plain",'aria-label="Close"')}</div>
 <div class="modalBody" tabindex="0">${content}</div>`;
 if(!dialog.open)dialog.showModal()
}
function preview(action,value){
 if(!dialog.open){previewTrail.items.length=0;previewTrail.index=-1}
 visit(previewTrail,{key:JSON.stringify([action,value]),action,value});
 if(action==="refs")return showRefs(unit(value));
 if(action==="mapPart"){
  const [id,start,end]=JSON.parse(value),u=unit(id),src=blockSource(u);
  return showCode(u.name,src.path,src.line(start),src.lines.slice(start-1,end).join("\n"),src.side,u)
 }
 if(action!=="ref")return definition(unit(value),action==="before");
 const [id,i]=JSON.parse(value),x=unit(id).refs[i];
 return x.target?definition(unit(x.target),x.side==="base"):showCode(x.name,x.path,x.line,x.code,x.side)
}
function showCode(name,path,line,text,side,u){
 modal(name,`<div class="path">${esc(path)} · ${esc(side)} ${link(sourceUrl(path,line,side),"Pinned source")}</div>
 ${u?`<div class="row wrap">${btn("go","Review block",u.id)}${u.before&&u.after?btn(side==="base"?"def":"before",side==="base"?"Head definition":"Base definition",u.id):""}${btn("refs","Uses & callers",u.id)}${blockMapButton(u)}</div>`:""}
 <div class="diff code">${lexLines(text.split("\n"),/\.pyi?$/i.test(path)).map((s,i)=>`<div class="line"><span class="ln">${line+i}</span><code>${codeLine(s,u,side)}</code></div>`).join("")}</div>`,navigation(previewTrail))
}
function definition(u,old=false){
 const side=old||!u.after?"base":"head";
 showCode(u.name,side==="base"?u.oldPath:u.path,(side==="base"?u.oldStart:u.newStart)||u.start,side==="base"?u.before:u.after,side,u)
}
function showRefs(u){
 modal("Uses & callers",`<p>${esc(u.name)}</p><h3>References from this block</h3>${u.refs.map((x,i)=>`<div class="entry">${btn("ref",esc(x.name),JSON.stringify([u.id,i]),"text")} · ${esc(x.kind)} ${x.uncertain?" · possible":""}<div class="path">${esc(x.path)}:${x.line} · ${esc(x.side)}</div></div>`).join("")||"<p>No resolved definitions.</p>"}
 <h3>Used by</h3>${u.uses.map(x=>`<div class="entry">${link(sourceUrl(x.path,x.line,x.side),x.name||x.path)||esc(x.name)} · ${esc(x.kind)} ${x.uncertain?" · possible":""}<div class="path">${esc(x.path)}:${x.line} · ${x.side}</div></div>`).join("")||"<p>No resolved callers. Dynamic usage may still exist.</p>"}`,navigation(previewTrail))
}
function changeRound(i,v="Review"){ri=Number(i);reset();view=v;mapZoom("component");draw();scrollTo(0,0)}
function next(afterCheck=false){
 const all=visible(),answersFirst=all[0]?.pendingAnswer;
 const a=answersFirst?all:[...all.filter(x=>x.group===group),...all.filter(x=>x.group!==group)];
 // Checking a reply moves it out of the leading set. Manual navigation can
 // still advance past that set without requiring the reviewer to check it.
 const index=afterCheck&&answersFirst?-1:a.findIndex(u=>u.id===selected);
 const u=[...a.slice(index+1),...a.slice(0,index+1)].find(x=>!read(x));
 if(u){group=u.group;selected=u.id}else toast("No unread blocks in this view.");
 draw();scrollTo(0,0)
}
function exportState(){
 const url=URL.createObjectURL(new Blob([JSON.stringify({scope:db.scope,version:1,events:events.map(e=>storedEvent(e,rounds))},null,2)],{type:"application/json"}));
 const a=document.createElement("a");a.href=url;a.download=`review-${db.pr||"local"}-progress.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000)
}
document.addEventListener("click",async ev=>{
 const b=ev.target.closest("button[data-a]");if(!b)return;
 const a=b.dataset.a,v=b.dataset.v,u=unit(v);
 if(a==="save"&&!$("#draft").value.trim()){ $("#draft").focus();return }
 if(a==="launchCopilot")return;
 if(a==="applyGuidance")return applyGuidance(b);
 if(a==="back"||a==="forward")return navigate(a);
 if(["refs","ref","def","before","mapPart"].includes(a))return preview(a,v);
 if(dialog.open&&!["copy","copyNotes","copyAgent"].includes(a))dialog.close();
 switch(a){
  case "guidance":return copilotHandoff(b,true);
  case "pasteGuidance":return pasteGuidance();
  case "continuePR":return continuePR(b);
  case "syncReport":return reloadReview(true);
  case "refreshReport":return reloadReview();
  case "copyAgent":return copyText(b,agentRequest());
  case "view":view=v;break;
  case "opportunities":
   opportunitiesOnly=!opportunitiesOnly;
   group=selected="";draw();
   $(".opportunityFilter")?.focus();
   return;
  case "conversations":
   unreadConversations=!unreadConversations;
   group=selected="";draw();
   $(".unreadConversations")?.focus();
   return;
  case "priority":
   priorityFilter=priorityFilter===Number(v)?null:Number(v);
   view="Review";group=selected="";draw();
   $(`.priorityBand[data-v="${v}"]`)?.focus();
   return;
  case "clearFilter":
   if(v==="priority")priorityFilter=null;
   else if(v==="conversations")unreadConversations=false;
   else if(v==="opportunities")opportunitiesOnly=false;
   else if(v==="map")mapFilter=null;
   else if(v==="query")query="";
   else if(v==="filter")filter="All";
   else if(v==="role")role="";
   else if(v==="effect")effect="";
   group=selected="";break;
  case "group":group=v;selected="";break;
  case "select":selected=v;break;
  case "go":return go(v);
  case "jump":{const [i,id]=JSON.parse(v);ri=i;return go(id)}
  case "reply":{const [i,id]=JSON.parse(v);changeRound(i,"History");return conversation([id],rounds.findLastIndex((r,k)=>k<=i&&r.units.some(u=>u.id===id)))}
  case "recheck":reset();filter="Recheck";break;
  case "reset":reset();break;
  case "next":return next();
  case "commentFile":{const [i,path]=JSON.parse(v);ri=i;reset();view="Files";fileIndex=round().files.findIndex(f=>f.path===path);break}
  case "finish":{const f=round().findings.find(x=>String(x.id)===v);if(f&&fixEvent(f).ready)record(fixEvent(f),"finish",true);break}
  case "file":view="Files";delta=false;fileIndex=Math.max(0,round().files.findIndex(f=>f.path===v));break;
  case "fileIndex":fileIndex=Number(v);break;
  case "deltaRound":ri=Number(v);reset();
  case "delta":view="Files";fileIndex=0;delta=true;break;
  case "switch":delta=!delta;fileIndex=0;break;
  case "blockMap":
   mapMode="components";compareLinks=false;
   mapZoom("block","",mapGroupKey(u),blockKey(u));view="Map";break;
  case "component":return openMapNode(v);
  case "componentGo":
   if(mapLevel==="inside"||mapLevel==="block")return go(mapData.nodes.get(v)[0].id);
   reset();mapFilter={name:mapLabel(v),ids:new Set(mapData.nodes.get(v).map(u=>u.id))};view="Review";break;
  case "mapRoot":mapZoom("component");break;
  case "scale":
   if(v==="inside")return openMapNode(mapData.layout.focus);
   if(v==="block")mapZoom(v,mapArea,mapGroup,mapLevel==="inside"?mapFocus:"");
   else if(v==="functionality")mapZoom(v,mapArea,"",mapGroup);
   else mapZoom("component");
   break;
  case "perspective":mapMode=v;break;
  case "edge":{
   const edge=mapData.edges[Number(v)];
   return edgeDialog([edge],`${mapName(edge.a)} ${edge.verb} ${mapName(edge.b)}`)
  }
  case "round":return changeRound(v);
  case "mapRound":return changeRound(v,"Map");
  case "close":return;
  case "conversation":return conversation(JSON.parse(v));
  case "archivedThread":{const [at,id]=JSON.parse(v);return conversation([id],at)}
  case "guide":return modal("What to check",`<h3>${esc(u.name)}</h3><p>${esc(u.check)}</p><h3>Expected result</h3><p>${esc(u.expect)}</p><h3>Evidence</h3><p>${esc(u.evidence)}</p>`);
  case "score":return modal("Review priority",`<h3>${esc(u.name)} · ${u.score.combined.toFixed(1)} / 10</h3><p>45% risk (${u.score.risk}) + 35% importance (${u.score.importance}) + 20% human judgment (${u.score.human})</p>${u.score.reasons.map(x=>`<p>${esc(x)}</p>`).join("")}<h3>Review context</h3><p>${esc(u.reasons.join(" · ")||"Unchanged from previous round")}</p>${Object.entries(u.contextParts).map(([k,val])=>`<p>${esc(k)} · <code>${val.slice(0,10)}</code></p>`).join("")}`);
  case "note":return followUp(u);
  case "copy":return copyText(b,feedbackText(u,round(),Number($("#targetSpan")?.value||0),$("#draft").value));
  case "handoff":return agentHandoff();
  case "copyNotes":return copyText(b,selectedHandoff());
  case "discardDraft":questionDrafts.delete(draftKey(v));return;
  case "save":case "clear":{
   const value=a==="clear"?"":$("#draft").value.trim(),span=Number($("#targetSpan")?.value||0);
   questionDrafts.delete(draftKey(v));
   const prior=events.findLast(x=>x.type==="note"&&x.id===u.id);
   if(connected&&value&&sameQuestion(prior,value,span))return toast(questionStatus(prior)+" · No changes saved");
   record(u,"note",value,span);draw();return
  }
  case "dbStatus":if(failed)return flush();return modal("Private SQLite storage",`<p>Changes are saved in review.sqlite3 in your review folder. ${usesCopilot()?"Saved agent answers leave the queue. Load the updated review to see them in Conversation.":"New questions go to the next Codex run. Completed questions stay in Conversation."}</p><p>To bring in browser progress, open the original offline page, export progress, then use Import here. Imported notes start private.</p>`);
  case "export":return exportState();
  case "import":return $("#import").click();
  case "about":return modal("How Review Desk works",`<p>Click Priority to see the evidence for each block. The score estimates runtime reach, data changes, possible interruptions and review effort. Direct test references indicate importance, not coverage. Static analysis can miss dynamic calls and cannot prove a failure will stop the application.</p><p>${connected?"Reading progress and follow-ups are saved locally in SQLite.":"Reading progress and follow-ups stay in this browser. Export them before moving the report."} Historical actions apply forward only while the unit and its context remain unchanged.</p><p>GitHub diff links follow the live PR. Pinned source links preserve the original revision.</p>`);
 }
 draw();scrollTo(0,0)
});
document.addEventListener("change",async e=>{
 const t=e.target,v=t.value;
 if(t.id==="linkScope"){compareLinks=v==="last";draw();return}
 if(t.id==="mapFocus"){mapFocus=v;draw();return}
 if(t.id==="targetSpan"){$("#followLinks").innerHTML=followLinks(unit(t.dataset.id),Number(v));dialog.querySelector('[data-a="copy"]').textContent="Copy feedback";return}
 if(t.matches(".handoffCheck")){
  const n=dialog.querySelectorAll(".handoffCheck:checked").length;
  const copy=dialog.querySelector('[data-a="copyNotes"]');
  copy.disabled=!n;copy.textContent="Copy selected notes";$("#pickedCount").textContent=n+" selected";$("#manualCopy")?.remove();return
 }
 if(t.matches(".tickOverview")){record(overview(round().files[fileIndex]),"overview",t.checked);draw();return}
 if(t.matches(".tick")){
  const u=unit(t.dataset.id);if(t.dataset.members)checkBatch(JSON.parse(t.dataset.members).map(unit),t.checked);else record(u,"read",t.checked);
  if(t.checked&&!t.dataset.members&&view==="Review"&&t.closest(".topcheck"))next(true);else draw();
  toast(t.checked?"Marked reviewed":"Reopened");return
 }
 if(t.id==="import"){
  try{
   const obj=JSON.parse(await t.files[0].text());
   if(obj.scope!==db.scope||obj.version!==1||!Array.isArray(obj.events))throw Error();
   const existing=new Set(events.map(e=>JSON.stringify(e)));
   const incoming=obj.events.map(e=>displayEvent(e,rounds)).filter(x=>Number.isInteger(x.round)&&rounds[x.round]?.head===x.head&&(rounds[x.round].units.some(u=>u.id===x.id&&u.stamp===x.stamp)||x.type==="finish"&&rounds[x.round].findings.some(f=>"fix:"+f.id===x.id)||x.type==="overview"&&rounds[x.round].files.some(f=>"file:"+f.path===x.id&&overview(f,rounds[x.round]).stamp===x.stamp))&&typeof x.time==="string"&&((["read","finish","overview"].includes(x.type)&&typeof x.value==="boolean")||(x.type==="note"&&typeof x.value==="string"))&&!existing.has(JSON.stringify(x)));
   for(const x of incoming)delete x.shared;
   events=events.concat(incoming).sort((a,b)=>a.time.localeCompare(b.time));save(incoming);draw();toast(`Imported ${incoming.length} actions. ${obj.events.length-incoming.length} skipped.`)
  }catch{toast("Invalid progress or a different review.")}t.value="";return
 }
 if(t.id==="round")return changeRound(v,view);
 if(t.id==="filter")filter=v;else if(t.id==="order")order=v;else if(t.id==="role")role=v;else if(t.id==="effect")effect=v;else return;
 group=selected="";draw()
});
document.addEventListener("input",e=>{
 if(["agentDraft","opportunityDraft","searchOpportunities"].includes(e.target.id)){dialog.querySelector('[data-a="copyAgent"]').textContent="Copy request";$("#manualCopy")?.remove();return}
 if(e.target.id==="draft"){dialog.querySelector('[data-a="copy"]').textContent="Copy feedback";$("#manualCopy")?.remove();return}
 if(e.target.id!=="query")return;query=e.target.value;const pos=e.target.selectionStart;group=selected="";draw();$("#query").focus();$("#query").setSelectionRange(pos,pos)
});
startDesk();
