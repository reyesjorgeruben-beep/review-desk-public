"use strict";
// Resolve against the commented revision, never the same line in a newer file.
function commentBlock(history,i,c){
 const find=(sha,line)=>{
  const at=sha?history.findIndex((r,k)=>k<=i&&r.head===sha):i;
  if(at<0||!Number.isInteger(line))return;
  const r=history[at],left=c.side==="LEFT";
  const f=r.files.find(x=>x.path===c.path||x.oldPath===c.path);
  const id=f?.lines.find(l=>l[left?"old":"new"]===line&&l.unit)?.unit;
  if(id)return {at,id};
  const start=left?"oldStart":"newStart",end=left?"oldEnd":"newEnd";
  const u=r.units.filter(x=>x.path===c.path&&x[start]&&x[start]<=line&&line<=x[end])
    .sort((a,b)=>(a[end]-a[start])-(b[end]-b[start]))[0];
  if(u)return {at,id:u.id}
 };
 return find(c.commit,c.line)||(c.currentCommit&&find(c.currentCommit,c.currentLine))
}
function blockThreads(history,i,events,responses,ids){
 const threads=[], roots=new Map(), seen=new Map(), targets=new Map();
 for(let k=0;k<=i;k++){
  const comments=history[k].comments||[];
  for(const c of comments){
   if(c.parent||roots.has(c.id))continue;
   const block=commentBlock(history,k,c);
   if(!block||!ids.includes(block.id))continue;
   const thread={block,messages:[]};
   roots.set(c.id,thread);threads.push(thread)
  }
  for(const c of comments){
   const thread=roots.get(c.parent||c.id);
   if(!thread||seen.get(c.id)===c.body)continue;
   const msg={...c,round:k,edited:seen.has(c.id)};
   thread.messages.push(msg);seen.set(c.id,c.body);
   if(c.url)targets.set(c.url,{thread,body:c.body})
  }
 }
 for(const e of events){
  if(e.type!=="note"||!ids.includes(e.id)||!e.value||e.round>i||history[e.round]?.head!==e.head)continue;
  const thread={block:{at:e.round,id:e.id},messages:[{round:e.round,body:e.value,author:"You",local:true,shared:e.shared,id:e.id,time:e.time}]};
  threads.push(thread);
  if(e.shared)targets.set(JSON.stringify([e.id,e.time]),{thread})
 }
 for(const a of responses||[]){
  if(a.round>i||history[a.round]?.head!==a.head)continue;
  const target=targets.get(a.url||JSON.stringify([a.unit,a.time]));
  if(!target)continue;
  const match=target.thread.messages.find(m=>m.url===a.url&&m.body===a.question);
  if(a.question&&!match)continue;
  target.thread.messages.push({...a,agent:true})
 }
 for(const t of threads)t.messages.sort((a,b)=>a.round-b.round);
 return threads.sort((a,b)=>a.messages[0].round-b.messages[0].round)
}

function threadButton(block){
 const ids=(block.members||[block]).map(x=>x.id);
 const n=blockThreads(rounds,ri,events,db.responses,ids).length;
 return btn("conversation",icon("Notes",14)+" Conversation"+(n?" · "+n:""),JSON.stringify(ids),n?"hasThread":"")
}
function conversation(ids,at=ri){
 const threads=blockThreads(rounds,ri,events,db.responses,ids);
 const message=m=>{
  const who=m.agent?"Codex":m.author||"Reviewer";
  const meta=m.local?questionStatus(m):m.agent?"":link(m.url,"GitHub");
  return `<div class="bubble ${m.agent?"agent":""}"><div class="row wrap"><strong>${esc(who)}</strong>
   <small>Round ${m.round+1}${m.edited?" · Edited":""}</small><div class="push"></div>${meta}</div>
   ${m.fixed?`<div class="applied">${icon("check")} Code changed · ${link("https://github.com/"+db.slug+"/commit/"+m.head,m.head.slice(0,7))}</div>`:""}
   ${m.answer||m.body?`<p>${esc(m.answer||m.body).replace(/\*\*([^*\n]+)\*\*/g,"<b>$1</b>")}</p>`:""}</div>`
 };
 const u=rounds[at].units.find(x=>x.id===ids[0]);
 modal("Conversation",`<div class="path">${esc(ids.length>1?"Imports":u.name)} · ${esc(u.path)}</div>
 ${threads.map(t=>`<section class="exchange">${ids.length>1?`<strong>${esc(unit(t.block.id)?.name)}</strong>`:""}${t.messages.map(message).join("")}</section>`).join("")||'<p class="empty">No questions yet. Save a follow-up or comment on GitHub to start a conversation.</p>'}
 <div class="row wrap">${at!==ri?btn("jump","Open original block",JSON.stringify([at,u.id])):ids.length===1?btn("note",questionAction(u.id,connected?"Ask Codex":"Follow-up"),u.id,"primary"):""}${link(locationFor(u,rounds[at]).diff,"Comment on GitHub")}</div>`);
 dialog.scrollTop=0
}
function changedSpans(f,id){
 const spans=[];
 for(const side of ["head","base"]){
  const right=side==="head",prefix=right?"R":"L";
  let span=null;
  for(const l of f.lines){
   const number=right?l.new:l.old;
   if(l.unit!==id||l.op!==(right?"+":"-")||!number){span=null;continue}
   if(!span||number!==span.end+1){
    span={side,start:number,end:number};
    spans.push(span)
   }
   span.end=number;
   const suffix=span.end===span.start?"":`-${prefix}${span.end}`;
   span.url=f.url?`${f.url}${prefix}${span.start}${suffix}`:"";
  }
 }
 return spans
}
function locationFor(u,r,choice=0){
 const f=r.files.find(f=>f.path===u.path),spans=changedSpans(f,u.id);
 const span=spans[choice]||spans[0];
 const side=span?.side||(u.newStart?"head":"base"), old=side==="base";
 const path=old?u.oldPath||u.path:u.path;
 const first=(old?u.oldStart:u.newStart)||u.start,last=(old?u.oldEnd:u.newEnd)||u.end;
 const anchor=u.kind==="metadata"?"":`#L${first}${last>first?"-L"+last:""}`;
 const pinned=db.slug?`https://github.com/${db.slug}/blob/${r[side]}/${path.split("/").map(encodeURIComponent).join("/")}${anchor}`:"";
 return {spans,side,path,pinned,sha:r[side],diff:span?.url||f.url,module:f.url,
         line:span?`${span.start}${span.end>span.start?"–"+span.end:""}`:""}
}
function followLinks(u,choice){
 const loc=locationFor(u,round(),choice);
 const label=loc.line.includes("–")?"lines":"line";
 return `<div class="row wrap">${link(loc.diff,loc.line?`Open ${loc.side==="head"?"new":"old"} ${label} ${loc.line}`:"File diff","button")}
 ${loc.line?link(loc.module,"Module diff"):""} ${link(loc.pinned,"Pinned definition")} <code>${loc.sha.slice(0,7)}</code></div>`
}
function sameQuestion(prior,value,span){
 return prior?.shared===true&&prior.value.trim()===value.trim()&&(prior.span||0)===span
}
function questionStatus(e){
 if(!e.shared)return "Private note";
 const reply=db.responses?.find(a=>a.unit===e.id&&a.time===e.time&&a.round<=ri&&rounds[a.round]?.head===a.head&&(a.fixed||a.answer?.trim()));
 if(reply)return reply.fixed?"Fixed":"Answered";
 return events.findLast(x=>x.type==="note"&&x.id===e.id)?.time===e.time?"Queued for Codex":"Archived"
}
function questionDraft(prior,status){
 return ["Answered","Fixed"].includes(status)?"":prior?.value||""
}
function questionAction(id,fallback){
 const prior=latest(id,"note");
 return connected&&prior?.value&&!questionDraft(prior,questionStatus(prior))?"Ask another question":fallback
}
function followUp(u){
 const previous=latest(u.id,"note");
 const status=previous?.value?questionStatus(previous):"";
 const draft=questionDraft(previous,status);
 const prior=draft?previous:null;
 const fresh=previous?.value&&!draft;
 const loc=locationFor(u,round());
 const choice=prior?.stamp===u.stamp&&loc.spans[prior.span]?prior.span:0;
 const options=loc.spans.map((s,i)=>`<option value="${i}" ${choice===i?"selected":""}>${s.side==="head"?"Added":"Removed"} ${s.start===s.end?"line "+s.start:"lines "+s.start+"–"+s.end}</option>`).join("");
 modal(fresh?"Ask another question":connected?"Ask Codex":"Follow-up",`<h3><code>${esc(u.name)}</code></h3><div class="path">${esc(u.path)} · Round ${ri+1}</div>
 ${prior?.value&&prior.stamp!==u.stamp?`<p class="notice">This note was written on an earlier version. Check the target before saving again.</p>`:""}
 ${loc.spans.length>1?`<label class="row wrap">Target <select id="targetSpan" data-id="${esc(u.id)}">${options}</select></label>`:""}
 <textarea id="draft" placeholder="Ask a question or describe a change.">${esc(draft)}</textarea>
 <div id="followLinks">${followLinks(u,choice)}</div>
 ${connected?`<p class="localHelp">${fresh?"Your previous exchange stays in Conversation. ":prior?.value?status+". ":""}Saving a new or edited question queues it for the next Codex run. Nothing is posted to GitHub.</p>`:'<p class="localHelp">Saved notes stay in this browser. To share them with an agent, select them in Feedback and copy the handoff.</p>'}
 <div class="row wrap">${btn("save",connected?"Queue for Codex":"Save locally",u.id,"primary")}${btn("copy","Copy feedback",u.id)}${draft?btn("clear","Clear",u.id):""}</div>`)
 $("#draft").focus()
}
function feedbackText(u,r,choice,text){
 const loc=locationFor(u,r,choice);
 const near=loc.line?` · ${loc.side==="head"?"new":"old"} ${loc.line.includes("–")?"lines":"line"} ${loc.line}`:"";
 return [`${u.name} — ${loc.path}${near} (${loc.sha.slice(0,7)})`,text.trim(),
         loc.diff&&`Review: ${loc.diff}`,loc.pinned&&`Definition: ${loc.pinned}`].filter(Boolean).join("\n")
}
async function copyText(b,text){
 try{await navigator.clipboard.writeText(text);b.textContent="Copied"}
 catch{
  let box=$("#manualCopy");
  if(!box){box=document.createElement("textarea");box.id="manualCopy";box.readOnly=true;dialog.append(box)}
  box.value=text;box.select();b.textContent="Press Ctrl+C or ⌘C"
 }
}
function agentHandoff(){
 modal("Share local follow-ups",`<p>Select the notes you want to paste into an agent chat. The handoff includes each note’s original revision and links. Nothing is sent automatically.</p>
 ${allNotes().map((e,i)=>`<label class="pickNote"><input type="checkbox" class="handoffCheck" value="${i}"><span><strong>${esc(e.name)}</strong> · Round ${e.round+1}
 ${unit(e.id)?.stamp!==e.stamp?" · Code has changed or left the review":""}<span>${esc(e.value)}</span></span></label>`).join("")}
 <div class="row wrap">${btn("copyNotes","Copy selected notes","","primary","disabled")}<span id="pickedCount">0 selected</span></div>`)
}
function selectedHandoff(){
 const active=allNotes();
 const notes=[...dialog.querySelectorAll(".handoffCheck:checked")].map(el=>{
  const e=active[Number(el.value)],r=rounds[e.round],u=r.units.find(x=>x.id===e.id);
  if(!u||u.stamp!==e.stamp)return `${e.name} · ${e.path} · ${e.head.slice(0,7)} (original context unavailable)\n${e.value}`;
  const status=unit(e.id)?.stamp===e.stamp?"":" · Recheck against current code";
  return `Round ${e.round+1}${status}\n${feedbackText(u,r,e.span,e.value)}`
 });
 return [`Review feedback for ${db.repo} ${db.pr?"#"+db.pr:""} · ${round().head.slice(0,7)}`,...notes].join("\n\n")
}
