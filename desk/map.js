"use strict";
let component="", byModule=false, compareLinks=false, mapData, mapObserver;
const nodeKey=(u,modules)=>modules?u.path:u.component;
const edgeNames={new:"Added reference",extends:"Extends behavior",removes:"Removed reference",changes:"Changes behavior",unknown:"Unassessed",maintenance:"Retained reference"};
const edgeColors={new:"#18854c",extends:"#1669cf",removes:"#c43747",changes:"#be6900",unknown:"#8591a3",maintenance:"#69798f"};

// Pair verified baseline and head references before grouping them into connectors.
// A new dependency is evidence of a link, not proof of backward compatibility.
function graphData(rows,modules,previous=null){
 const prior=new Map((previous||[]).map(u=>[u.id,u]));
 const index=new Map(rows.map(u=>[u.id,u])), nodes=new Map(), pairs=new Map();
 for(const u of rows){
  const key=nodeKey(u,modules);
  if(!nodes.has(key))nodes.set(key,[]);
  nodes.get(key).push(u);
  const refs=previous?[
   ...u.refs.filter(x=>x.side==="head"),
   ...(prior.get(u.id)?.refs||[]).filter(x=>x.side==="head").map(x=>({...x,side:"base"}))
  ]:u.refs;
  for(const ref of refs){
   const dest=index.get(ref.target);
   if(!dest||ref.uncertain||key===nodeKey(dest,modules))continue;
   const id=JSON.stringify([u.id,dest.id,ref.kind]);
   if(!pairs.has(id))pairs.set(id,{from:u,to:dest,kind:ref.kind});
   pairs.get(id)[ref.side]=ref
  }
 }
 const grouped=new Map();
 for(const pair of pairs.values()){
  const {from,to,base,head}=pair;
  const a=nodeKey(from,modules),b=nodeKey(to,modules),key=JSON.stringify([a,b]);
  if(!grouped.has(key))grouped.set(key,{a,b,links:[]});
  pair.effect=!head?"removes":!base?"new":previous?"maintenance":
    ["removes","changes","extends","maintenance"].find(k=>to.effect===k||from.effect===k)||"unknown";
  grouped.get(key).links.push(pair)
 }
 const edges=[...grouped.values()];
 edges.forEach((edge,i)=>{
  edge.id=i;
  edge.effects=[...new Set(edge.links.map(l=>l.effect))];
 });
 return {nodes,edges}
}
function shortName(name){return byModule?name.split("/").pop():name}
function mapView(){
 const r=round(), a=visibleMap();
 const overlay=compareLinks&&ri>0;
 mapData=graphData(a,byModule,overlay?rounds[ri-1].units:null);
 const {nodes,edges}=mapData;
 const names=[...nodes.keys()];
 if(!names.length)return '<p class="empty">No changes in this round.</p>';
 function degree(n){
  const incoming=edges.filter(e=>e.b===n).length,outgoing=edges.filter(e=>e.a===n).length;
  return (incoming&&outgoing?100:0)+incoming+outgoing
 }
 if(!nodes.has(component))component=[...names].sort((a,b)=>degree(b)-degree(a))[0];
 const focus=nodes.get(component);
 const left=edges.filter(e=>e.b===component),right=edges.filter(e=>e.a===component);
 const neighbors=new Set([component,...left.map(e=>e.a),...right.map(e=>e.b)]);
 const rest=names.filter(n=>!neighbors.has(n));
 const affected=uniq(focus.flatMap(u=>u.uses.filter(x=>!x.uncertain&&x.side==="head"&&!r.files.some(f=>f.path===x.path)).map(x=>x.path)));
 function node(name,mode,edge){
  const rows=nodes.get(name),top=rows[0],files=uniq(rows.map(u=>u.path));
  const marks=uniq(rows.map(u=>u.effect)).map(e=>`<span class="tag ${e}">${effects[e]} ${rows.filter(u=>u.effect===e).length}</span>`).join("");
  const detail=byModule?top.component:files.slice(0,2).map(p=>p.split("/").pop()).join(" · ")+(files.length>2?` +${files.length-2}`:"");
  return btn("component",`<span class="row">${icon(top.role,17)}<strong>${esc(shortName(name))}</strong><span class="push"></span><b class="priority" title="Highest priority">${top.score.combined.toFixed(1)}</b></span>
   <span class="moduleNames">${esc(detail)}</span><span class="mapMarks">${marks}</span>
   <span class="readCount">${done(rows)} / ${rows.length} reviewed${ri?` · ${rows.filter(changed).length} updated`:""}</span>`,name,`node ${mode}`,`title="${esc(name)}" ${edge?`data-edge="${edge.id}"`:""}`)
 }
 const lane=(list,source)=>list.length?`<div class="lane ${source?"inbound":"outbound"}"><h4>${source?"Used by":"Uses"}</h4>
 ${list.map(e=>node(source?e.a:e.b,"",e)).join("")}</div>`:"";
 return `<div class="sectionTitle row wrap"><h2>Impact map</h2><span>Round ${ri+1}</span>
 <div class="switcher">${btn("scale","Components","component",byModule?"":"chosen")}${btn("scale","Modules","module",byModule?"chosen":"")}</div>
 <div class="push"></div>${ri?`<label class="row">Links <select id="linkScope"><option value="base">Full PR</option><option value="last" ${overlay?"selected":""}>Since round ${ri}</option></select></label>`:""}${btn("componentGo","Review selected "+icon("arrow"),component,"primary")}</div>
 <div class="map"><div class="graph" style="--lanes:${1+Number(!!left.length)+Number(!!right.length)}">
 <svg class="wires" aria-hidden="true"></svg>${lane(left,true)}
 <div class="lane focus"><h4>Selected ${byModule?"module":"component"}</h4>${node(component,"selected")}</div>${lane(right,false)}</div>
 ${!left.length&&!right.length?'<div class="noLinks">No resolved connections to other changed elements.</div>':""}
 </div>
 <div class="legend row wrap">${Object.entries(edgeNames).map(([k,label])=>`<span class="edgeKey"><i style="background:${edgeColors[k]}"></i>${label}</span>`).join("")}</div>
 <p class="mapHelp">Arrows point from the caller to the code it uses. Select a count to inspect the references. ${overlay?`Links compare round ${ri} with ${ri+1} for elements in scope. Node badges cover the full PR.`:"Colors describe the full PR against its base."}</p>
 ${rest.length?`<h4 class="otherTitle">Other ${byModule?"modules":"components"} in this review</h4><div class="others">${rest.map(n=>node(n,"compact")).join("")}</div>`:""}
 ${affected.length?`<h4 class="otherTitle">Callers in unchanged files</h4>${affected.map(p=>`<div class="affected">${link(sourceUrl(p,1),p)||esc(p)}</div>`).join("")}`:""}`
}
function visibleMap(){return [...round().units].sort((a,b)=>b.score.combined-a.score.combined)}
function paintLinks(){
 const graph=$(".graph");
 if(!graph)return;
 const svg=graph.querySelector(".wires"),root=graph.getBoundingClientRect();
 const center=graph.querySelector(".selected").getBoundingClientRect();
 const markup=[];
 graph.querySelectorAll(".edgeBadge").forEach(el=>el.remove());
 for(const dir of ["inbound","outbound"]){
  const sources=[...graph.querySelectorAll(`.${dir} .node`)],incoming=dir==="inbound";
  sources.forEach((el,i)=>{
   const edge=mapData.edges[+el.dataset.edge],rect=el.getBoundingClientRect();
   const port=center.top+center.height*(i+1)/(sources.length+1),mid=rect.top+rect.height/2;
   const x0=(incoming?rect.right:center.right)-root.left,x1=(incoming?center.left:rect.left)-root.left;
   const y0=(incoming?mid:port)-root.top,y1=(incoming?port:mid)-root.top;
   const dx=x1-x0;
   edge.effects.forEach((kind,j)=>{
    const color=edgeColors[kind],off=(j-(edge.effects.length-1)/2)*5, end=x1-7;
    const d=`M${x0},${y0+off} C${x0+dx*.44},${y0+off} ${x1-dx*.44},${y1+off} ${end},${y1+off}`;
    markup.push(`<path d="${d}" fill="none" stroke="${color}" stroke-width="2.25" ${kind==="removes"?'stroke-dasharray="6 4"':""}/><circle cx="${x0}" cy="${y0+off}" r="3" fill="${color}"/><path d="M${x1},${y1+off}l-9,-4v8z" fill="${color}"/>`)
   });
   const title=`${edge.a} → ${edge.b} · ${edge.effects.map(k=>edgeNames[k]).join(", ")}`;
   const badge=document.createElement("button");
   badge.className="edgeBadge";badge.dataset.a="edge";badge.dataset.v=edge.id;
   badge.style.cssText=`left:${(x0+x1)/2}px;top:${(y0+y1)/2}px;--edge:${edgeColors[edge.effects[0]]}`;
   badge.title=title;badge.setAttribute("aria-label",`${edge.links.length} references · ${title}`);
   badge.textContent=edge.links.length;
   graph.append(badge)
  })
 }
 svg.innerHTML=markup.join("");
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
   box.scrollLeft+=focus.getBoundingClientRect().left-box.getBoundingClientRect().left+(focus.offsetWidth-box.clientWidth)/2;
  }
  lastWidth=box.clientWidth
 }
 layout();
 mapObserver=new ResizeObserver(layout);
 mapObserver.observe(graph);mapObserver.observe(box);
 graph.querySelectorAll(".node").forEach(node=>mapObserver.observe(node))
}
function edgeDialog(index){
 const e=mapData.edges[index], overlay=compareLinks&&ri>0;
 modal(`${shortName(e.a)} → ${shortName(e.b)}`,`<p>${e.links.length} resolved references. Each comparison matches the caller, target and reference kind across ${overlay?"the two rounds":"base and head"}.</p>`+
 e.links.map(x=>`<div class="edgeRow"><span class="tag ${x.effect}">${edgeNames[x.effect]}</span> ${esc(x.kind)}
 <div>${btn("go",esc(x.from.name),x.from.id,"text")} → ${btn("go",esc(x.to.name),x.to.id,"text")}</div>
 ${["base","head"].map(s=>{if(!x[s])return "";const old=overlay&&s==="base";return link(sourceUrl(!old&&s==="base"?x.from.oldPath||x.from.path:x.from.path,x[s].sourceLine,old?"head":s,old?rounds[ri-1]:round()),`${old?"previous":s} L${x[s].sourceLine}`)}).join(" ")}</div>`).join(""))
}
