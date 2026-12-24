"use strict";
let mapLevel="component",mapArea="",mapGroup="",mapFocus="",mapMode="components",compareLinks=false,mapData,mapObserver;
const mapLevels={component:"Global",functionality:"Functionalities",block:"Blocks",inside:"Inside block"};
const mapGroupKey=u=>u.group||u.path;
const edgeNames={new:"Added reference",extends:"Extends behavior",removes:"Removed reference",changes:"Changes behavior",unknown:"Unassessed",maintenance:"Retained reference",suggested:"Agent suggestion",mixed:"Mixed references"};
const edgeColors={new:"#18854c",extends:"#1669cf",removes:"#c43747",changes:"#be6900",unknown:"#8591a3",maintenance:"#69798f",suggested:"#8246b5",mixed:"#37485e"};
const mapVerbs={call:["calls","called"],construct:["creates","created"],import:["imports","imported"],
 read:["reads","once read"],write:["writes to","wrote to"],type:["uses type","used type"]};
const dependencyVerbs={call:"called",construct:"created",import:"imported",read:"read"};

function mapVerb(links,upstream=true){
 const refs=links.filter(x=>x.effect!=="suggested");
 if(!refs.length)return links[0].kind==="data"?"may feed":upstream?"may be used by":"may use";
 const current=refs.filter(x=>x.head);
 const kinds=new Set((current.length?current:refs).map(x=>x.kind));
 const [kind]=kinds;
 if(kinds.size>1&&kinds.has("write"))return current.length?"links to":"linked to";
 if(upstream&&kind!=="write"){
  const verb=kinds.size===1&&Object.hasOwn(dependencyVerbs,kind)?dependencyVerbs[kind]:"used";
  return `${current.length?"is":"was"} ${verb} by`
 }
 const verbs=Object.hasOwn(mapVerbs,kind)?mapVerbs[kind]:["uses","used"];
 return verbs[current.length?0:1]
}

// Split a shared package at its first meaningful directory boundary. Never split
// an explicit component from a review profile or an imported architecture hint.
function mapAreas(rows,hints){
 const areas=new Map(),folders=new Map();
 let assigned=false;
 for(const u of rows){
  if(areas.has(u.path))continue;
  const parts=u.path.replace(/^src\//,"").split("/").slice(0,-1);
  const root=parts[0]||"Repository root";
  const custom=u.component&&u.component!==root;
  const hint=hints.get(u.path);
  if(custom||hint)assigned=true;
  areas.set(u.path,custom?u.component:hint||root);
  if(custom||hint||!parts.length)continue;
  if(!folders.has(root))folders.set(root,[]);
  folders.get(root).push([u.path,parts])
 }
 for(const paths of folders.values()){
  let depth=1;
  while(paths[0][1][depth]&&paths.every(([,p])=>p[depth]===paths[0][1][depth]))depth++;
  const branches=new Set(paths.map(([,p])=>p[depth]));
  if(branches.size<2||branches.size>8&&folders.size>1)continue;
  for(const [path,parts] of paths)areas.set(path,parts.slice(0,depth+1).join("/"))
 }
 // A flat repository has no package boundary to draw. Expose the individual
 // modules instead of collapsing the entire review to one disconnected box.
 if(!assigned&&areas.size>1&&new Set(areas.values()).size===1){
  for(const path of areas.keys())areas.set(path,path)
 }
 return areas
}

// Pair evidence before aggregation so unchanged definitions, repeated calls and
// previous-round links are treated consistently at every zoom level.
function graphData(rows,level="component",previous=null,{area="",group="",data=false,hints={}}={}){
 const index=new Map(rows.map(u=>[u.id,u])),pairs=new Map();
 const paths=new Set(rows.map(u=>u.path));
 function context(ref){
  const id=JSON.stringify([ref.path,ref.name]);
  if(!index.has(id))index.set(id,{id,path:ref.path,name:ref.name,external:true,refs:[],uses:[]});
  return index.get(id)
 }
 function pair(from,to,ref,side){
  if(!from||!to||from.id===to.id||ref.uncertain)return;
  const key=JSON.stringify([from.id,to.id,ref.kind]);
  if(!pairs.has(key))pairs.set(key,{from,to,kind:ref.kind});
  pairs.get(key)[side]=ref
 }
 function scan(units,old){
  for(const u of units){
   const current=index.get(u.id);
   if(!current)continue;
   for(const ref of u.refs){
    if(ref.uncertain||previous&&ref.side!=="head")continue;
    const dest=ref.target?index.get(ref.target):ref.path&&ref.name?context(ref):null;
    pair(current,dest,ref,old?"base":ref.side)
   }
   for(const use of u.uses||[]){
    if(use.uncertain||paths.has(use.path)||previous&&use.side!=="head")continue;
    pair(context(use),current,{...use,sourceLine:use.line},old?"base":use.side)
   }
  }
 }
 scan(rows,false);
 if(previous)scan(previous,true);
 const members=[...index.values()];
 const areas=mapAreas(members,new Map((hints.areas||[]).map(x=>[x.path,x.name])));
 // A queue group can span components, for example a feature and its tests.
 const groups=area&&!group?new Set(members.filter(u=>areas.get(u.path)===area).map(mapGroupKey)):null;
 const inside=u=>group?mapGroupKey(u)===group:!groups||groups.has(mapGroupKey(u));
 const key=u=>level==="component"?areas.get(u.path):level==="functionality"?mapGroupKey(u):blockKey(u);
 const nodes=new Map(),grouped=new Map(),local=new Set();
 function add(u){
  const k=key(u);
  if(!nodes.has(k))nodes.set(k,[]);
  if(inside(u))local.add(k);
  return k
 }
 if(!data)for(const u of rows)if(inside(u))add(u);
 function connect(item){
  const {from,to}=item;
  if(!inside(from)&&!inside(to))return;
  // Lay out dependencies before consumers, but keep the source reference intact
  // for the evidence dialog. Writes and data transfers already run downstream.
  const [a,b]=item.kind==="write"||item.kind==="data"?[add(from),add(to)]:[add(to),add(from)];
  if(a===b)return;
  const id=JSON.stringify([a,b]);
  if(!grouped.has(id))grouped.set(id,{a,b,links:[]});
  grouped.get(id).links.push(item)
 }
 for(const item of pairs.values()){
  const {from,to,base,head,kind}=item;
  if(data&&!["read","write"].includes(kind))continue;
  item.effect=!head?"removes":!base?"new":previous?"maintenance":
   ["removes","changes","extends","maintenance"].find(k=>to.effect===k||from.effect===k)||"unknown";
  connect(item)
 }
 if(!previous)for(const hint of hints.links||[]){
  const from=index.get(hint.from),to=index.get(hint.to);
  if(from&&to&&hint.kind===(data?"data":"uses"))connect({...hint,from,to,effect:"suggested"})
 }
 for(const u of index.values())nodes.get(key(u))?.push(u);
 const edges=[...grouped.values()];
 edges.forEach((edge,i)=>{
  edge.id=i;
  edge.verb=mapVerb(edge.links);
  edge.effects=[...new Set(edge.links.map(l=>l.effect))];
  edge.style=edge.effects.length===1?edge.effects[0]:"mixed";
  const strength=l=>["import","type"].includes(l.kind)?1:l.effect==="removes"?2:4;
  edge.weight=edge.links.reduce((max,l)=>Math.max(max,strength(l)),0)+Math.min(3,Math.log2(edge.links.length))
 });
 return {nodes,edges,areas,local}
}

// Lay out a small connected slice. Keep the full inventory and every edge
// available below the diagram, even for hubs with hundreds of dependencies.
function mapLayout({nodes,edges,local},pin){
 const rank=new Map(),links=new Map();
 for(const [key,rows] of nodes){
  const top=rows.find(u=>!u.external);
  rank.set(key,(local.has(key)?8:0)+(top?4:0)+(top?.score?.combined||0)/2+
   (["class","function","method"].includes(top?.kind)?2:0));
  links.set(key,[])
 }
 for(const e of edges)for(const k of [e.a,e.b]){
  links.get(k).push(e);
  rank.set(k,rank.get(k)+e.weight*(local.has(e.a)&&local.has(e.b)?2:1))
 }
 const keys=[...nodes.keys()].sort((a,b)=>rank.get(b)-rank.get(a));
 const candidates=keys.filter(k=>local.has(k)&&nodes.get(k).some(u=>!u.external));
 const focus=nodes.has(pin)?pin:candidates.find(k=>links.get(k).length)||candidates[0]||keys.find(k=>local.has(k))||keys[0];
 const columns=[[],[],[]],position=new Map(),drawn=[];
 function place(k,col){
  columns[col].push(k);position.set(k,col)
 }
 if(focus===undefined)return {keys,columns:[],drawn,focus};
 const incident=links.get(focus);
 place(focus,!incident.some(e=>e.b===focus)?0:!incident.some(e=>e.a===focus)?2:1);
 const priority=e=>e.weight+(local.has(e.a)&&local.has(e.b)?2:0)+(e.a===focus||e.b===focus?8:0);
 const sorted=[...edges].sort((a,b)=>priority(b)-priority(a));
 while(position.size<9){
  const size=position.size;
  for(const e of sorted){
   const a=position.get(e.a),b=position.get(e.b);
   if((a===undefined)===(b===undefined))continue;
   const col=a===undefined?b-1:a+1;
   if(!columns[col]||columns[col].length>=3)continue;
   place(a===undefined?e.a:e.b,col);
   if(position.size===9)break
  }
  if(position.size!==size)continue;
  if(pin===focus)break;
  // Start another pair in dependency order rather than putting an arbitrary
  // consumer in the shortest lane and forcing its inputs to the right.
  const lane=[0,1].find(i=>columns[i].length<3&&columns[i+1].length<3);
  const pair=lane!==undefined&&sorted.find(e=>!position.has(e.a)&&!position.has(e.b));
  if(pair){
   place(pair.a,lane);place(pair.b,lane+1);
   continue
  }
  const next=keys.find(k=>!position.has(k)&&local.has(k)&&!links.get(k).length);
  if(next===undefined)break;
  const shortest=Math.min(...columns.map(c=>c.length));
  place(next,columns.findIndex(c=>c.length===shortest))
 }
 // A shortcut can put a consumer beside or before one of its inputs. Layer
 // just the selected slice, retaining the focus-first order within each lane.
 const pending=new Set(columns.flat()),lanes=[];
 const selected=sorted.filter(e=>pending.has(e.a)&&pending.has(e.b));
 while(pending.size){
  const blocked=new Set(selected.filter(e=>pending.has(e.a)).map(e=>e.b));
  const lane=[...pending].filter(k=>!blocked.has(k)).slice(0,3);
  // A cycle has no upstream end. Keep its first card and allow a return arrow.
  if(!lane.length)lane.push(pending.values().next().value);
  for(const k of lane){
   pending.delete(k);
   position.set(k,lanes.length)
  }
  lanes.push(lane)
 }
 // A short input branch can otherwise end up several lanes from its consumer,
 // with no adjacent connector to draw. Slide it up to the first consumer.
 for(const [k,i] of position){
  if(selected.some(e=>e.b===k))continue;
  const outgoing=selected.filter(e=>e.a===k);
  if(!outgoing.length)continue;
  const col=Math.min(...outgoing.map(e=>position.get(e.b)))-1;
  if(col<=i||lanes[col].length>=3)continue;
  lanes[i].splice(lanes[i].indexOf(k),1);
  lanes[col].push(k);position.set(k,col)
 }
 const degree=new Map();
 for(const e of selected){
  if(Math.abs(position.get(e.a)-position.get(e.b))!==1)continue;
  if(drawn.length===10)break;
  if(degree.get(e.a)>=4||degree.get(e.b)>=4)continue;
  drawn.push(e);
  for(const k of [e.a,e.b])degree.set(k,(degree.get(k)||0)+1)
 }
 const shown=lanes.map(c=>c.filter(k=>k===focus||degree.has(k)||!links.get(k).length));
 return {keys,columns:shown.filter(c=>c.length),drawn,focus}
}

function mapName(key){
 const rows=mapData.nodes.get(key),u=rows[0];
 if(mapLevel==="functionality")return u.groupTitle||key;
 if(mapLevel==="component")return key===u.path?key.split("/").pop():key;
 return blockName(u,rows.length)
}
function mapLabel(key){
 if(mapLevel==="component")return key;
 if(mapLevel==="functionality")return mapName(key);
 return `${mapName(key)} · ${mapData.nodes.get(key)[0].path}`
}
function mapView(){
 if(mapData&&mapData.round!==ri)mapZoom("component");
 const r=round(),overlay=compareLinks&&ri>0,data=mapMode==="data",detail=mapLevel==="inside";
 const rows=[...r.units].sort((a,b)=>b.score.combined-a.score.combined);
 mapData=graphData(rows,mapLevel,overlay?rounds[ri-1].units:null,{area:mapArea,group:mapGroup,data,hints:r.mapHints});
 mapData.round=ri;
 const {nodes,edges,local}=mapData;
 const layout=mapLayout(mapData,mapFocus);
 const {keys,focus,columns,drawn}=layout;
 mapData.layout=layout;
 const current=nodes.get(focus),reviewable=current?.some(u=>!u.external);
 const groupTitle=mapGroup&&rows.find(u=>mapGroupKey(u)===mapGroup)?.groupTitle||mapGroup;
 const switcher=(action,options,value)=>`<div class="switcher">${Object.entries(options).map(([k,label])=>
  btn(action,label,k,value===k?"chosen":"",`aria-pressed="${value===k}" ${k==="inside"&&!detail&&(!reviewable||mapLevel!=="block")?"disabled":""}`)).join("")}</div>`;
 const toolbar=`<div class="sectionTitle row wrap"><h2>Impact map</h2><span>Round ${ri+1}</span>
 ${detail?"":switcher("perspective",{components:"Structure",data:"Data"},mapMode)}
 <div class="push"></div>${ri&&!detail?`<label class="row">Links <select id="linkScope"><option value="base">Full PR</option><option value="last" ${overlay?"selected":""}>Since round ${ri}</option></select></label>`:""}
 ${switcher("scale",mapLevels,mapLevel)}</div>
 <div class="row wrap mapPath">${btn("mapRoot","Overview","","text")}${mapArea?` / ${btn("scale",esc(mapArea),"functionality","text")}`:""}${mapGroup?` / ${btn("scale",esc(groupTitle),"block","text")}`:""}${detail?` / <strong>${esc(mapName(focus))}</strong>`:""}
 <div class="push"></div>${keys.length&&!detail?`<label>Focus <select id="mapFocus">${keys.map(k=>`<option value="${esc(k)}" ${k===focus?"selected":""}>${esc(mapLabel(k))}</option>`).join("")}</select></label>`:""}
 ${reviewable?btn("componentGo",(detail?"Review block":"Review selected")+" "+icon("arrow"),focus,"primary"):""}</div>`;
 if(detail)return toolbar+insideBlock(current);
 if(!nodes.size)return toolbar+`<div class="empty">${data?"No resolved reads, writes or data suggestions here. Switch to Structure to see code dependencies.":"No elements in this scope."}</div>`;
 function node(k){
  const members=nodes.get(k),units=members.filter(u=>!u.external),top=members[0];
  const added=units.filter(u=>u.change==="new").length;
  const files=uniq(members.map(u=>u.path));
  const detail=mapLevel==="block"?`${top.path}${top.start?":"+top.start:""}`:
   k===top.path?top.path:files.slice(0,2).map(p=>p.split("/").pop()).join(" · ")+(files.length>2?` +${files.length-2}`:"");
  const hint=mapLevel==="block"?top.annotation?.summary:k===top.path?units.find(u=>u.annotation?.title)?.annotation.title:"";
  const action=mapLevel==="block"?(units.length?"Inside block":"Inspect references"):mapLevel==="component"?"Explore functionalities":"Explore blocks";
  return btn("component",`<span class="row">${icon(top.role||"Core",16)}<strong>${esc(mapName(k))}</strong><span class="push"></span>${icon("arrow",14)}</span>
   <span class="moduleNames">${esc(detail)}</span>${hint?`<span class="mapHint">${esc(hint)}</span>`:""}
   <span class="readCount">${!local.has(k)?"Outside scope · ":""}${units.length?`${done(units)} / ${units.length} reviewed`:"Referenced code"} ${added?`<span class="tag new">+${added} new</span>`:""}</span>
   <span class="drill">${action}</span>`,k,`node${k===focus?" selected":""}${units.length?"":" external"}`,`title="${esc(mapLabel(k))}"`)
 }
 const kinds=uniq(drawn.map(e=>e.style));
 const visible=columns.flat().length;
 const relations=edges.filter(e=>e.a===focus||e.b===focus);
 function relation(e){
  const labels=uniq(e.links.map(x=>x.label||x.kind));
  const description=labels.slice(0,3).join(", ")+(labels.length>3?"…":"");
  return btn("edge",`<span>${esc(mapLabel(e.a))} <strong>${e.verb}</strong> ${esc(mapLabel(e.b))}</span> <small>${labels.length>1||e.links[0].label?esc(description)+" · ":""}${e.links.length}</small>`,e.id,"text")
 }
 return toolbar+`<p class="mapHelp">${data?"Left to right: inputs → readers and writers → outputs. Static accesses are not runtime lineage.":"Left to right: dependencies → code that uses them → outputs."} Select a card to drill down or a verb for evidence.
 ${overlay?`Comparing heads from rounds ${ri} and ${ri+1}.`:""} ${visible} of ${keys.length} ${mapLevel==="component"?"components":mapLevels[mapLevel].toLowerCase()} · ${drawn.length} of ${edges.length} connections.</p>
 <div class="map"><div class="graph" style="--lanes:${columns.length}"><svg class="wires" aria-hidden="true"></svg>
 ${columns.map(col=>`<div class="lane">${col.map(node).join("")}</div>`).join("")}</div>
 ${!edges.length?`<div class="noLinks">No resolved links at this level. Open a card to inspect its contents.</div>`:""}</div>
 <div class="legend row wrap">${kinds.map(k=>`<span class="edgeKey"><i style="background:${edgeColors[k]}"></i>${edgeNames[k]}</span>`).join("")}
 ${r.mapHints?.areas.length||edges.some(e=>e.effects.includes("suggested"))?'<span>Includes agent guidance · verify against source</span>':""}</div>
 <h4 class="otherTitle">All connections for ${esc(mapName(focus))} · ${relations.length}</h4>
 <div class="mapLinks">${relations.map(relation).join("")}</div>`
}
function mapZoom(level,area="",group="",focus=""){
 mapData=null;
 mapLevel=level;mapArea=area;mapGroup=group;mapFocus=focus
}
function openMapNode(k){
 const rows=mapData.nodes.get(k),u=rows[0];
 if(mapLevel==="component")mapZoom("functionality",k);
 else if(mapLevel==="functionality")mapZoom("block",mapArea&&mapData.local.has(k)?mapArea:mapData.areas.get(u.path),k);
 else if(!u.external)mapZoom("inside",mapArea,mapGroup,k);
 else return edgeDialog(mapData.edges.filter(e=>e.a===k||e.b===k),mapLabel(k));
 draw();scrollTo(0,0)
}
function blockSource(u){
 const head=!!u.after,lines=(u.after||u.before||"").split("\n");
 // A fallback hunk can contain nonconsecutive edits. Use the actual diff
 // coordinates rather than adding offsets to the first changed line.
 const numbers=u.kind==="hunk"?file(u).lines.filter(l=>l.unit===u.id&&l.op===(head?"+":"-"))
  .map(l=>head?l.new:l.old):[];
 const start=(head?u.newStart:u.oldStart)||u.start;
 return {lines,side:head?"head":"base",path:head?u.path:u.oldPath||u.path,
  line:i=>numbers[i-1]??start+i-1}
}
function insideBlock(rows){
 const members=[...rows].sort((a,b)=>a.start-b.start);
 const root=members.find(u=>u.kind==="class")||members[0];
 const source=blockSource(root);
 function branches(items){
  const list=items.slice(0,6).join("");
  const more=items.length>6?`<li><details><summary>${items.length-6} more elements</summary><ul>${items.slice(6).join("")}</ul></details></li>`:"";
  return `<ul>${list}${more}</ul>`
 }
 function element(u,src,part){
  const {kind,label,start,end,children}=part,line=src.line(start);
  const title=label||src.lines[start-1]?.trim()||"Blank line";
  const location=u.kind==="metadata"?"":` · ${src.side} ${line}${end>start?"–"+src.line(end):""}`;
  const card=btn("mapPart",`<small>${esc(kind+location)}</small><code>${esc(title)}</code>`,
   JSON.stringify([u.id,start,end]),"part");
  return `<li>${card}${children?.length?branches(children.map(child=>element(u,src,child))):""}</li>`
 }
 const items=[];
 for(const u of members){
  const src=u===root?source:blockSource(u);
  if(u!==root&&root.kind==="class"&&root.outline&&src.side===source.side&&u.start>=root.start&&u.end<=root.end)continue;
  if(u.outline?.length){
   for(const part of u.outline)items.push(element(u,src,part))
  }else if(u.kind==="metadata"){
   items.push(`<li>${btn("go","Review file metadata",u.id,"part")}</li>`)
  }else if(u.after||u.before){
   src.lines.forEach((text,i)=>{
    if(!text&&i===src.lines.length-1)return;
    items.push(element(u,src,{kind:"Source",start:i+1,end:i+1}))
   })
  }else items.push(`<li>${btn("go",esc(u.name)+" · Review diff",u.id,"part")}</li>`)
 }
 const title=`<small>${esc(root.path)}</small><strong>${esc(blockName(root,members.length))}</strong>`;
 const parent=members.length===1&&root.kind!=="hunk"&&root.kind!=="metadata"&&(root.after||root.before)?
  btn("def",title,root.id,"part selected"):`<div class="part selected">${title}</div>`;
 return `<p class="mapHelp">Branches show what the block contains, not execution order. Select an element to see its source.</p>
 <div class="map"><div class="outlineTree">${parent}
 ${items.length?branches(items):'<p class="noLinks">No source elements in this block.</p>'}</div></div>`
}
function paintLinks(){
 const graph=$(".graph");
 if(!graph)return;
 const root=graph.getBoundingClientRect(),svg=graph.querySelector(".wires");
 const rects=new Map([...graph.querySelectorAll(".node")].map(el=>[el.dataset.v,el.getBoundingClientRect()]));
 const markup=[],ports=new Map();
 graph.querySelectorAll(".edgeBadge").forEach(el=>el.remove());
 function port(key,right,e){
  const rect=rects.get(key),id=JSON.stringify([key,right]);
  if(!ports.has(id)){
   const other=x=>rects.get(x.a===key?x.b:x.a);
   ports.set(id,mapData.layout.drawn.filter(x=>(x.a===key||x.b===key)&&(other(x).left>rect.left)===right)
    .sort((a,b)=>other(a).top-other(b).top))
  }
  const list=ports.get(id);
  return rect.top-root.top+rect.height*(list.indexOf(e)+1)/(list.length+1)
 }
 for(const e of mapData.layout.drawn){
  const a=rects.get(e.a),b=rects.get(e.b),right=a.left<b.left,sign=right?1:-1;
  const x0=(right?a.right:a.left)-root.left,x1=(right?b.left:b.right)-root.left;
  const y0=port(e.a,right,e),y1=port(e.b,!right,e);
  // Keep labels on the left card's separate ports, even for reciprocal arrows.
  const left=right?x0:x1,y=right?y0:y1,end=right?x1:x0,otherY=right?y1:y0;
  const bend=left+126,mid=(bend+end)/2;
  const kind=e.style,color=edgeColors[kind];
  markup.push(`<path d="M${left},${y} H${bend} C${mid},${y} ${mid},${otherY} ${end},${otherY}" fill="none" stroke="${color}" stroke-width="2.25" ${kind==="removes"||kind==="suggested"?'stroke-dasharray="6 4"':""}/><path d="M${x1},${y1}l${-9*sign},-4v8z" fill="${color}"/>`);
  const badge=document.createElement("button");
  badge.className="edgeBadge";badge.dataset.a="edge";badge.dataset.v=e.id;
  badge.style.cssText=`left:${left+71}px;top:${y}px;--edge:${color}`;
  badge.title=`${mapLabel(e.a)} ${e.verb} ${mapLabel(e.b)} · ${e.links.length} ${e.links.length===1?"reference":"references"} · ${e.effects.map(k=>edgeNames[k]).join(", ")}`;
  badge.setAttribute("aria-label",badge.title);
  badge.textContent=e.verb;graph.append(badge)
 }
 svg.innerHTML=markup.join("")
}
function observeMap(){
 mapObserver?.disconnect();
 const graph=$(".graph");
 if(!graph)return;
 const box=$(".map"),focus=graph.querySelector(".selected");
 let lastWidth=0;
 function layout(){
  paintLinks();
  if(box.clientWidth!==lastWidth&&box.scrollWidth>box.clientWidth){
   box.scrollLeft+=focus.getBoundingClientRect().left-box.getBoundingClientRect().left+(focus.offsetWidth-box.clientWidth)/2
  }
  lastWidth=box.clientWidth
 }
 layout();
 mapObserver=new ResizeObserver(layout);
 mapObserver.observe(graph);mapObserver.observe(box);
 graph.querySelectorAll(".node").forEach(node=>mapObserver.observe(node))
}
function edgeDialog(edges,title){
 const overlay=compareLinks&&ri>0;
 function endpoint(u){return u.external?`<code>${esc(u.name)}</code>`:btn("go",esc(u.name),u.id,"text")}
 modal(title,edges.flatMap(e=>e.links).map(x=>{
  const source=x.from;
  const evidence=["base","head"].map(s=>{
   if(!x[s])return "";
   const old=overlay&&s==="base",path=!old&&s==="base"?source.oldPath||source.path:source.path;
   const label=`${old?"previous":s} ${path}:${x[s].sourceLine}`;
   const ref=source.refs.indexOf(x[s]);
   const definition=ref>=0&&!x[s].target?btn("ref","Definition",JSON.stringify([source.id,ref]),"text"):"";
   return (link(sourceUrl(path,x[s].sourceLine,old?"head":s,old?rounds[ri-1]:round()),label)||esc(label))+" "+definition
  }).join(" ");
  return `<div class="edgeRow"><span class="tag ${x.effect}">${edgeNames[x.effect]}</span> ${esc(x.label||"")}
   <div>${endpoint(x.from)} <strong>${mapVerb([x],false)}</strong> ${endpoint(x.to)}</div>${x.evidence?esc(x.evidence):evidence}</div>`
 }).join(""))
}
