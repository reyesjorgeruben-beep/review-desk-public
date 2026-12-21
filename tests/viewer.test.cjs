const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm"),fs=require("node:fs"),path=require("node:path");
const api={};
vm.createContext(api);
for(const file of ["feedback","syntax","map"]){
 const src=fs.readFileSync(path.resolve(__dirname,"../desk",file+".js"),"utf8");
 vm.runInContext(src,api);
}
test("completed questions start a blank draft while pending questions remain editable",()=>{
 const note={value:"Why?"};
 for(const status of ["Answered","Fixed"])assert.equal(api.questionDraft(note,status),"");
 assert.equal(api.questionDraft(note,"Queued for Codex"),"Why?");
 assert.equal(api.questionDraft(null,""),"");
});
test("unchanged questions do not requeue, edits and private conversions do",()=>{
 const previous={value:"Why?",shared:true,span:0};
 assert.equal(api.sameQuestion(previous," Why? ",0),true);
 assert.equal(api.sameQuestion(previous,"Why now?",0),false);
 assert.equal(api.sameQuestion(previous,"Why?",1),false);
 assert.equal(api.sameQuestion({...previous,shared:false},"Why?",0),false);
});
test("block threads follow original lines, replies, shared answers and round boundaries",()=>{
 const c={id:"1",path:"a",commit:"h",line:4,body:"why?",url:"url"};
 const first={head:"h",units:[{id:"u",path:"a"}],files:[{path:"a",lines:[{new:4,unit:"u"}]}],comments:[c]};
 const next={...first,head:"j",files:[],comments:[c,{id:"2",parent:"1",body:"reply"}]};
 const notes=[{type:"note",id:"u",round:0,head:"h",time:"t",value:"local",shared:true}];
 const answers=[{round:1,head:"j",url:"url",answer:"because"},{round:1,head:"j",unit:"u",time:"t",fixed:true}];
 const rows=i=>api.blockThreads([first,next],i,notes,answers,["u"]);
 assert.equal(rows(0).length,2);
 assert.equal(rows(0)[0].messages.length,1);
 assert.equal(rows(1)[0].messages.length,3);
 assert.equal(rows(1)[0].messages.at(-1).answer,"because");
 assert.equal(rows(1)[1].messages.at(-1).fixed,true);
 assert.equal(api.blockThreads([first,next],1,notes,answers,["other"]).length,0);
});
test("a replacement points to contiguous head edits and keeps the removed side",()=>{
 const f={url:"https://github.com/x/y/pull/42/files#diff-h",lines:[
  {unit:"a",op:"-",old:2},{unit:"a",op:"+",new:3},{unit:"a",op:"+",new:4},
  {unit:"b",op:"+",new:5},{unit:"a",op:"+",new:6}]};
 const links=api.changedSpans(f,"a");
 assert.deepEqual(Array.from(links,s=>s.url),[f.url+"R3-R4",f.url+"R6",f.url+"L2"]);
 assert.equal(api.changedSpans(f,"other").length,0);
 assert.equal(api.changedSpans({...f,url:""},"a")[0].url,"");
});
test("syntax distinguishes decorator, parameters, calls, comments and multiline strings",()=>{
 const lines=api.lexLines(['@memo(limit=12)','def run(value: int):','    """if run', '    return"""','    return len("x #") + value # note'],true);
 const types=lines.map(row=>Array.from(row,t=>t.kind));
 assert(types[0].includes("decorator")&&types[0].includes("number"));
 assert(types[1].includes("function")&&types[1].includes("param"));
 for(const i of [2,3])assert(!types[i].includes("keyword")&&types[i].includes("string"));
 assert(types[4].includes("call")&&types[4].includes("comment"));
});
test("links distinguish removal, adoption, extensions and uncertainty",()=>{
 const usage=(side,kind="call")=>({side,target:"b",kind});
 const rows=[{id:"a",component:"Client",path:"c.py",refs:[usage("base"),usage("head"),usage("base","read"),usage("head","construct"),{...usage("head","import"),uncertain:true}]},
 {id:"b",component:"Model",effect:"extends",path:"m.py",refs:[]}];
 const edges=api.graphData(rows,false).edges;
 assert.equal(edges.length,1);
 assert.deepEqual(Array.from(edges[0].links,x=>x.effect).sort(),["extends","new","removes"]);
});
test("between-round overlays preserve earlier links and distinguish missing evidence",()=>{
 const a={id:"a",component:"Client",refs:[{side:"head",target:"b",kind:"call"}]};
 const b={id:"b",component:"Model",refs:[]};
 const old=[a,b];
 const current=[{...a,refs:[...a.refs,{side:"head",target:"b",kind:"type"}]},b];
 const edges=api.graphData(current,false,old).edges;
 assert.deepEqual(Array.from(edges[0].links,x=>x.effect).sort(),["maintenance","new"]);
 assert.equal(api.graphData([{...a,refs:[]},b],false,old).edges[0].links[0].effect,"removes");
 assert.equal(api.graphData([b],false,old).edges.length,0);
});
