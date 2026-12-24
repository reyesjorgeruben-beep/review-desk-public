const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm"),fs=require("node:fs"),path=require("node:path");
const api={};
vm.createContext(api);
for(const file of ["feedback","syntax","map"]){
 const src=fs.readFileSync(path.resolve(__dirname,"../desk",file+".js"),"utf8");
 vm.runInContext(src,api);
}
test("desktop extension only sends to the paired checkout and scopes Answer tools to the turn",{timeout:5000},async t=>{
 const {start}=await import("../.github/extensions/review-desk/bridge.mjs");
 const {createServer}=require("node:http");
 const repo=fs.realpathSync(process.cwd()),sessionId="01234567-chat",requests=[],messages=[],logs=[];
 let config,busy=false,root=repo,output,finish;
 const done=new Promise(resolve=>{finish=resolve});
 const server=createServer(async(req,res)=>{
  let raw="";
  for await(const chunk of req)raw+=chunk;
  requests.push({path:req.url,auth:req.headers.authorization,body:JSON.parse(raw)});
  if(req.url==="/desktop/connect"){
   output=res;
   res.writeHead(200,{"Content-Type":"application/x-ndjson"});
   res.write("\n");
   res.write(JSON.stringify({prompt:" --exact\n$(ignored) ",answer:true,token:"first"})+"\n");
   return
  }
  res.end('{"saved":1}');
  if(requests.at(-1).body.name==="complete"){
   busy=true;
   output.write(JSON.stringify({prompt:"Do not queue",answer:false,token:"busy"})+"\n")
  }else if(requests.at(-1).body.name==="failed"){
   if(busy){
    busy=false;root=path.dirname(repo);
    output.write(JSON.stringify({prompt:"Wrong checkout",answer:false,token:"moved"})+"\n")
   }else{output.end();finish()}
  }
 });
 t.after(()=>{server.close();server.closeAllConnections()});
 await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
 const session={sessionId,rpc:{metadata:{snapshot:async()=>({workingDirectory:repo,isRemote:false}),
  getWorkingDirectoryContext:async()=>({gitRoot:root}),isProcessing:async()=>({processing:busy})}},
  log:async msg=>logs.push(msg),async sendAndWait(message){
   messages.push(message);
   const hook=config.hooks.handlers.onPreToolUse;
   assert.equal(hook({toolName:"shell"}).permissionDecision,"deny");
   assert.equal(hook({toolName:"write"}).permissionDecision,"deny");
   assert.equal(hook({toolName:"view"}),undefined);
   const save=config.tools.definitions.find(tool=>tool.name==="reviewdesk_save_answers");
   const result=await save.handler({answers:[{ticket:"note-a",answer:"Because."}]},{sessionId});
   assert.equal(JSON.parse(result).saved,1)
  }};
 await start(async options=>{config=options;return session});
 const command=config.interaction.commands[0];
 assert.equal(command.name,"review-desk");
 command.handler({args:`${server.address().port} ${"a".repeat(32)}`});
 await done;
 assert.deepEqual(messages,[{prompt:" --exact\n$(ignored) "}]);
 assert.deepEqual(requests[0].body,{repo,session:"01234567"});
 assert.deepEqual(requests.slice(1).map(r=>[r.auth,r.body.name]),[
  ["Bearer first","save_answers"],["Bearer first","complete"],["Bearer busy","failed"],["Bearer moved","failed"]]);
 assert.equal(config.hooks.handlers.onPreToolUse({toolName:"shell"}),undefined);
 assert.equal((await config.tools.definitions[0].handler({},{sessionId})).resultType,"failure");
 assert.match(logs.join(" "),/busy/);
 assert.match(logs.join(" "),/checkout/)
});
test("Copilot preview is local until confirmation and launches only the edited request",async()=>{
 const repo="/test checkout",calls=[],launch={disabled:true,isConnected:true};
 const draft={focus(){}},confirm={checked:false},alert={};
 const elements={"#agentDraft":draft,"#confirmRepo":confirm,"#launchError":alert};
 let closed=false;
 const viewer={
  db:{canSync:true,revision:"rev"},$:s=>elements[s],dialog:{querySelector:()=>launch,close(){closed=true}},
  modal(){},toast(){},btn:()=>"",esc:s=>s,
  async fetch(url,options){
   calls.push({url,options});
   if(url==="copilot")return {ok:true,json:async()=>({repo,questions:[{value:"Why?"},{value:"Where?"}],error:""})};
   return {status:204}
  }
 };
 vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,"../desk/feedback.js"),"utf8"),viewer);
 await viewer.copilotHandoff({});
 assert.equal(draft.value,"Why?\n\nWhere?");
 await launch.onclick();
 assert.deepEqual(calls.map(c=>c.url),["copilot"]);
 draft.value="   ";confirm.checked=true;confirm.onchange();
 assert.equal(launch.disabled,true);
 draft.value="  --flag\n'quoted' & $(text)  ";draft.oninput();
 assert(!confirm.checked);
 confirm.checked=true;confirm.onchange();
 assert.equal(launch.disabled,false);
 await launch.onclick();
 assert.equal(closed,true);
 assert.equal(calls[1].url,"continue");
 assert.equal(calls[1].options.method,"POST");
 assert.equal(calls[1].options.headers["X-Review-Revision"],"rev");
 assert.deepEqual(JSON.parse(calls[1].options.body),{repo,prompt:draft.value,mode:"answer"});
});
test("opening and checking a chat preserves the draft but requires fresh confirmation",async()=>{
 const app={},check={},draft={focus(options){assert(options.preventScroll)}},launch={},confirm={},calls=[],status={};
 const elements={"#agentDraft":draft,"#confirmRepo":confirm,"#launchError":{},"#openApp":app,"#checkChat":check,"#chatStatus":status};
 let connected=false,html;
 const viewer={db:{revision:"rev"},$:s=>elements[s],dialog:{querySelector:()=>launch},
  modal(title,body){html=body;if(connected){delete elements["#checkChat"];delete elements["#openApp"];delete elements["#chatStatus"]}},btn:()=>"",esc:s=>s,toast(){},
  async fetch(url,options){
   if(url==="copilot")return {ok:true,json:async()=>({repo:"/repo",questions:[],
    desktop:connected?{id:"new",session:"abcdef01"}:{command:"/review-desk 1234 private",setup:{source:"/src/review-desk",destination:"/home/extensions"}}})};
   calls.push([url,JSON.parse(options.body)]);return {ok:true,status:204}
  }};
 vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,"../desk/feedback.js"),"utf8"),viewer);
 await viewer.copilotHandoff({});
 assert.match(html,/Copilot app · Not connected[\s\S]*Open Copilot app[\s\S]*<details open>[\s\S]*\/src\/review-desk[\s\S]*\/home\/extensions/);
 assert.doesNotMatch(html,/<details>/);
 assert.match(html,/does not open a desktop chat/);
 draft.value="My edited text";draft.oninput();confirm.checked=true;confirm.onchange();
 await app.onclick();
 assert.match(status.textContent,/No chat is connected/);
 await check.onclick();
 assert.match(status.textContent,/Still not connected/);
 connected=true;
 await check.onclick();
 assert.deepEqual(calls,[["open-app",{repo:"/repo"}]]);
 assert.equal(draft.value,"My edited text");
 assert(launch.disabled&&!confirm.checked);
 confirm.checked=true;confirm.onchange();await launch.onclick();
 assert.deepEqual(calls[1],["continue",{repo:"/repo",mode:"answer",prompt:"My edited text",desktopId:"new"}])
});
test("local fixes stay local, switching modes requires confirmation and guidance stays read-only",async()=>{
 const launch={disabled:true},confirm={checked:false},mode={value:"answer"},draft={focus(){}};
 const help={};
 const elements={"#agentDraft":draft,"#confirmRepo":confirm,"#copilotMode":mode,"#launchError":{},"#modeHelp":help,
  "#pushInstructions":{},"#confirmLabel":{}};
 const sent=[];
 const viewer={db:{revision:"rev"},$:s=>elements[s],dialog:{querySelector:()=>launch},
  modal(){},toast(){},btn:()=>"",esc:s=>s,async fetch(url,options){
   if(url==="continue"){sent.push(JSON.parse(options.body));return {status:204}}
   return {ok:true,json:async()=>({repo:"/repo",prompt:"Review only",questions:[{value:"Run tests"}]})}
  }};
 vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,"../desk/feedback.js"),"utf8"),viewer);
 await viewer.copilotHandoff({});
 confirm.checked=true;confirm.onchange();
 mode.value="fix";await mode.onchange();
 assert.match(help.textContent,/\/exit/);
 assert.equal(confirm.checked,false);
 await launch.onclick();
 assert.equal(sent.length,0);
 confirm.checked=true;confirm.onchange();await launch.onclick();
 assert.equal(sent[0].mode,"fix");
 assert.match(sent[0].prompt,/Do not push\.\n\nRun tests/);
 assert(!sent[0].pushTarget);
 mode.value="answer";await mode.onchange();
 assert.match(help.textContent,/without changing files/);
 confirm.checked=true;confirm.onchange();await launch.onclick();
 await viewer.copilotHandoff({},true);
 confirm.checked=true;confirm.onchange();await launch.onclick();
 assert.deepEqual(sent.slice(1),[{repo:"/repo",prompt:"Run tests",mode:"answer"},{repo:"/repo",prompt:"Review only",mode:"answer",guidance:true}]);
});
test("paired chat gets the edited prompt and retained tickets, not the answer history",async()=>{
 const launch={disabled:true},confirm={checked:false},mode={value:"answer"},draft={focus(){}};
 const sent=[];
 const elements={"#agentDraft":draft,"#confirmRepo":confirm,"#copilotMode":mode,"#launchError":{}};
 const viewer={db:{revision:"rev",responses:[{unit:"fn",head:"abc",replyRound:1,answer:"Earlier answer"},{answer:"Not a local reply"}]},
  $:s=>elements[s],dialog:{querySelector:()=>launch},
  modal(title,html){
   assert.doesNotMatch(html,/Earlier answer|Not a local reply|saveReplies/);
   assert.match(html,/conversation <code>abcdef01/);
   assert.match(html,/SQLite answer history on demand/);
  },toast(){},btn:()=>"",esc:s=>s,async fetch(url,options){
   if(url==="continue"){sent.push(JSON.parse(options.body));return {status:204}}
   return {ok:true,json:async()=>({repo:"/repo",desktop:{id:"connection",session:"abcdef01"},questions:[{ticket:"note-1",value:"Why?"},{ticket:"note-2",value:"Where?"}]})}
  }};
 vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,"../desk/feedback.js"),"utf8"),viewer);
 await viewer.copilotHandoff({});
 assert.match(draft.value,/one line per answered question[\s\S]*\[note-1\] Why\?[\s\S]*\[note-2\] Where\?/);
 assert.match(viewer.agentRequest(),/reviewdesk_save_answers/);
 assert.match(viewer.agentRequest(),/reviewdesk-save_answers/);
 confirm.checked=true;confirm.onchange();
 draft.value=draft.value.replace("[note-1] Why?","");draft.oninput();
 assert(!confirm.checked&&launch.disabled);
 confirm.checked=true;confirm.onchange();await launch.onclick();
 assert.deepEqual(sent[0],{repo:"/repo",mode:"answer",desktopId:"connection",prompt:draft.value,replyTickets:["note-2"]});
});
test("opportunity search is opt-in, editable, and works without queued questions",async()=>{
 const launch={},confirm={},draft={focus(){}},search={},extra={},section={},sent=[];
 const nodes={"#agentDraft":draft,"#confirmRepo":confirm,"#searchOpportunities":search,
  "#opportunityDraft":extra,"#opportunityPreview":section,"#launchError":{}};
 let html;
 const viewer={db:{revision:"rev"},$:s=>nodes[s],dialog:{querySelector:()=>launch},
  modal(title,body){html=body},toast(){},btn:()=>"",esc:s=>s,
  async fetch(url,options){
   if(url==="continue"){sent.push(JSON.parse(options.body));return {status:204}}
   return {ok:true,json:async()=>({repo:"/repo",questions:[],opportunityTargets:[{ticket:"reuse-abc",path:"a.py",name:"read"}]})}
  }};
 vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,"../desk/feedback.js"),"utf8"),viewer);
 await viewer.copilotHandoff({});
 assert.match(html,/Search for opportunities/);
 assert(!search.checked&&section.hidden);
 const accept=()=>{confirm.checked=true;confirm.onchange()};
 accept();assert(launch.disabled);
 search.checked=true;search.onchange();
 assert(!section.hidden&&!confirm.checked);
 assert.match(viewer.agentRequest(),/current checkout[\s\S]*coupling[\s\S]*\[reuse-abc\].*a\.py/);
 assert.doesNotMatch(viewer.agentRequest(),/Compare the exact base|title|hints/);
 accept();extra.value+="\nOnly consider public methods.";extra.oninput();
 assert(launch.disabled&&!confirm.checked);
 accept();await launch.onclick();
 assert.deepEqual(sent[0],{repo:"/repo",mode:"answer",prompt:extra.value,searchOpportunities:true});
 draft.value="Edited question";draft.oninput();accept();search.checked=false;search.onchange();
 assert(section.hidden&&!confirm.checked&&launch.disabled);
 accept();await launch.onclick();
 assert.deepEqual(sent[1],{repo:"/repo",mode:"answer",prompt:"Edited question"})
});
test("agent and effort switches preserve edits and require fresh confirmation, even with paired Copilot",async()=>{
 const launch={},confirm={},draft={focus(){}},provider={value:"copilot"},effort={value:"medium"},mode={value:"answer"};
 const nodes={"#agentProvider":provider,"#agentEffort":effort,"#agentDraft":draft,"#confirmRepo":confirm,
  "#effortLabel":{},"#pairing":{},"#providerError":{},"#launchError":{},"#agentDestination":{},
  "#copilotMode":mode,"#confirmLabel":{},"#pushInstructions":{},"#modeHelp":{}};
 const sent=[],preview={repo:"/repo",desktop:{id:"chat",session:"12345678"},questions:[{ticket:"t",value:"Why?"}],
  efforts:["low","medium","high"],defaultEffort:"medium"};
 const viewer={db:{revision:"rev"},$:s=>nodes[s],dialog:{querySelector:()=>launch},modal(){},toast(){},btn:()=>"",esc:s=>s,
  async fetch(url,options){
   if(url==="continue"){sent.push(JSON.parse(options.body));return {status:204}}
   return {ok:true,json:async()=>url==="guidance"?{...preview,desktop:null,questions:[],prompt:"Inspect only"}:preview}
  }};
 vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,"../desk/feedback.js"),"utf8"),viewer);
 const accept=()=>{confirm.checked=true;confirm.onchange()};
 await viewer.copilotHandoff({});
 assert(nodes["#effortLabel"].hidden);
 draft.value="[t] Edited";draft.oninput();accept();
 provider.value="codex";provider.onchange();
 assert(!confirm.checked&&launch.disabled&&nodes["#pairing"].hidden&&!nodes["#effortLabel"].hidden);
 assert.equal(draft.value,"[t] Edited");
 accept();effort.value="high";effort.onchange();
 assert(!confirm.checked&&launch.disabled);
 mode.value="fix";await mode.onchange();
 accept();await launch.onclick();
 assert.deepEqual(sent[0],{repo:"/repo",mode:"fix",prompt:viewer.agentRequest(),provider:"codex",effort:"high",replyTickets:["t"]});
 provider.value="copilot";provider.onchange();accept();await launch.onclick();
 assert.equal(sent[1].desktopId,"chat");
 assert(!("effort" in sent[1]));
 preview.codexError="Codex not found";
 provider.value="codex";provider.onchange();
 assert(confirm.disabled&&launch.disabled);
 assert.match(nodes["#providerError"].textContent,/Codex not found.*Copy/);
 nodes["#pushInstructions"].textContent="";
 provider.value="copilot";
 await viewer.copilotHandoff({},true);
 accept();await launch.onclick();
 assert.deepEqual(sent[2],{repo:"/repo",mode:"answer",prompt:"Inspect only",provider:"copilot",effort:"high",guidance:true})
});
test("only Answer + fix checks GitHub and binds confirmation to the displayed branch and text",async()=>{
 const launch={disabled:true},confirm={checked:false},mode={value:"answer"},draft={focus(){}};
 const instructions={},label={},calls=[];
 const elements={"#agentDraft":draft,"#confirmRepo":confirm,"#copilotMode":mode,"#launchError":{},
  "#pushInstructions":instructions,"#confirmLabel":label,"#modeHelp":{}};
 const target={slug:"org/project",number:42,branch:"fix/amount",head:"123456789abcdef"};
 let ok=false,html,status;
 const viewer={db:{revision:"rev"},$:s=>elements[s],dialog:{querySelector:()=>launch},
  showPushStatus(value){status=value},
  modal(title,content){html=content},toast(){},btn:()=>"",esc:s=>s,async fetch(url,options){
   calls.push({url,options});
   if(url==="copilot")return {ok:true,json:async()=>({repo:"/repo",canPush:true,questions:[{value:"Fix amount"}]})};
   if(url==="push-target")return {ok,json:async()=>ok?{target,instructions:"Verify then publish"}:"Dirty checkout"};
   return {status:204}
  }};
 vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,"../desk/feedback.js"),"utf8"),viewer);
 await viewer.copilotHandoff({});
 const modes=html.match(/<select id="copilotMode"[^>]*>([\s\S]*?)<\/select>/)[1];
 assert.deepEqual([...modes.matchAll(/<option value="([^"]+)">([^<]+)/g)].map(m=>m.slice(1)),
                  [["answer","Answer"],["fix","Answer + fix"]]);
 assert.doesNotMatch(html,/allowPytest|allowStaging|saveReplies/);
 assert.deepEqual(calls.map(c=>c.url),["copilot"]);
 confirm.checked=true;confirm.onchange();
 mode.value="fix";await mode.onchange();
 assert.equal(elements["#launchError"].textContent,"Dirty checkout");
 assert(launch.disabled&&confirm.disabled&&!confirm.checked);
 ok=true;await mode.onchange();
 assert(launch.disabled&&!confirm.checked);
 assert.match(label.textContent,/org\/project:fix\/amount/);
 assert.equal(viewer.agentRequest(),"Verify then publish\n\nFix amount");
 mode.value="answer";await mode.onchange();
 assert.equal(viewer.agentRequest(),"Fix amount");
 mode.value="fix";await mode.onchange();
 confirm.checked=true;confirm.onchange();
 draft.value="Fix rounding";draft.oninput();
 assert(!confirm.checked&&launch.disabled);
 confirm.checked=true;confirm.onchange();await launch.onclick();
 const sent=calls.at(-1);
 assert.equal(sent.url,"continue");
 assert.equal(sent.options.headers["X-Review-Revision"],"rev");
 assert.deepEqual(JSON.parse(sent.options.body),{repo:"/repo",mode:"fix",prompt:"Verify then publish\n\nFix rounding",pushTarget:target});
 assert.equal(status.state,"running");
});
test("each question sends its original block, not neighboring changes or current code",async()=>{
 const launch={disabled:true},confirm={checked:false},include={checked:true},draft={focus(){},dispatchEvent(){this.oninput()}};
 const elements={"#agentDraft":draft,"#confirmRepo":confirm,"#includeBlocks":include,"#launchError":{}};
 const units=["last","early","old"].map((id,i)=>({id,name:id,path:i?"a.py":"z.py",stamp:"s",oldPath:"a.py"}));
 const files=[{path:"a.py",lines:[{op:"+",new:2,unit:"early",text:"a = 1"},{op:"+",new:3,unit:"other",text:"unrelated"},
  {op:" ",old:9,new:4,text:"def old():"},{op:"-",old:10,unit:"old",text:"    x = 2"},
  {op:"-",old:11,unit:"old",text:"    return x"},{op:"+",new:5,unit:"old",text:"    return 3"}]},
  {path:"z.py",lines:[{op:"+",new:1,unit:"last",text:"b = 4"}]}];
 const rounds=[{base:"before",head:"after",units,files},{head:"later",units,
  files:[{path:"a.py",lines:[{op:"+",new:5,unit:"old",text:"newer code"}]}]}];
 const questions=["last","old","early"].map(id=>({id,stamp:"s",head:"after",round:0,
  span:id==="old"?1:0,changed:id==="old",value:`Why ${id}?`}));
 let sent;
 const viewer={db:{},rounds,Event:class{},$:s=>elements[s],dialog:{querySelector:()=>launch},
  modal(){},toast(){},btn:()=>"",esc:s=>s,async fetch(url,options){
   if(url==="continue"){sent=JSON.parse(options.body);return {status:204}}
   return {ok:true,json:async()=>({repo:"/repo",questions})}
  }};
 vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,"../desk/feedback.js"),"utf8"),viewer);
 await viewer.copilotHandoff({});
 const preview=draft.value;
 assert.match(preview,/## a\.py[\s\S]*1\. early · line 2 · head after[\s\S]*2\. old · lines 10–11 · base before · round 1 · changed or removed[\s\S]*Why old\?[\s\S]*## z\.py[\s\S]*3\. last/);
 assert(preview.includes("Why old?\n\n```diff\n def old():\n-    x = 2\n-    return x\n+    return 3\n```"));
 assert(!preview.includes("unrelated")&&!preview.includes("newer code"));
 confirm.checked=true;confirm.onchange();
 include.checked=false;include.onchange();
 assert.equal(launch.disabled,true);
 assert.equal(draft.value,"Why last?\n\nWhy old?\n\nWhy early?");
 include.checked=true;include.onchange();
 draft.value+="\nEdited";draft.oninput();
 assert.equal(include.disabled,true);
 confirm.checked=true;confirm.onchange();await launch.onclick();
 assert.equal(sent.prompt,preview+"\nEdited");
 const missing=viewer.questionsWithBlocks([{...questions[1],stamp:"stale"}],rounds);
 assert.match(missing,/Original block unavailable/);
 assert(!missing.includes("return 3"));
});
test("titles and hints use a separate editable preview and a revision-bound JSON import",async()=>{
 const calls=[],draft={focus(){}},response={value:"not JSON"},error={};
 const elements={"#agentDraft":draft,"#suggestions":response,"#applyError":error};
 let reloaded=false;
 const viewer={
  $:s=>elements[s],db:{revision:"report-1"},pending:[],dialog:{querySelector:()=>null},
  modal(){},toast(){},btn:()=>"",esc:s=>s,reloadReview(){reloaded=true},
  async fetch(url,options){
   calls.push({url,options});
   if(options.method==="POST")return {status:204};
   return {ok:true,json:async()=>({repo:"/checkout",prompt:"Read only",error:"Copy manually"})}
  }
 };
 vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,"../desk/feedback.js"),"utf8"),viewer);
 await viewer.copilotHandoff({},true);
 assert.equal(draft.value,"Read only");
 await viewer.applyGuidance({});
 assert.match(error.textContent,/JSON/);
 assert.equal(calls.length,1);
 response.value='```json\n{"answers":{}}\n```';
 await viewer.applyGuidance({});
 assert.deepEqual(calls.map(c=>c.url),["guidance","guidance"]);
 assert(calls.every(c=>c.options.headers["X-Review-Revision"]==="report-1"));
 assert.equal(calls[1].options.body,'{"answers":{}}');
 assert.equal(reloaded,true);
});
test("a field search keeps the class and its sibling fields together in source order",()=>{
 const row=(name,start)=>({name,id:name,start,path:"models.py",group:"Models",declaration:"Record",kind:"field",reasons:[]});
 const title=row("Record.title",4),count=row("Record.count",5),header={...row("Record",1),kind:"class"};
 const method={...row("Record.update",6),kind:"method",declaration:null};
 const rows=[count,method,title,header];
 const blocks=api.collapseBlocks(rows);
 assert.deepEqual(Array.from(blocks,b=>b.name),["Record","Record.update"]);
 const matches=api.collapseBlocks(rows,"count");
 assert.equal(matches.length,1);
 assert.deepEqual(Array.from(matches[0].members,m=>m.id),["Record","Record.title","Record.count"]);
 assert.equal(matches[0].id,count.id);
 assert.equal(count.name,"Record.count");
});
test("field-only edits group by file, qualified owner and review group without a header",()=>{
 const field={kind:"field",name:"A.x",path:"a.py",declaration:"A",group:"Models",reasons:[],start:1};
 const rows=[field,{...field,name:"A.y",start:2},{...field,path:"b.py"},
  {...field,group:"Other"},{...field,name:"A.B.x",declaration:"A.B"}];
 const blocks=api.collapseBlocks(rows);
 assert.deepEqual(Array.from(blocks,b=>[b.name,b.members.length]),[["A",2],["A",1],["A",1],["A.B",1]]);
});
function offlineQueue(rounds){
 const data=JSON.stringify({scope:"fixture",rounds});
 let saved="[]";
 return function open(){
  const dialog={showModal(){this.open=true},close(){this.open=false}};
  const handlers={},app={},nodes={"#data":{textContent:data},"#app":app,"#modal":dialog,"#toast":{}};
  const viewer={
   document:{body:{dataset:{}},querySelector:s=>nodes[s],addEventListener(type,fn){handlers[type]=fn}},
   window:{addEventListener(){}},scrollTo(){},setTimeout(){},clearTimeout(){},
   localStorage:{getItem:()=>saved,setItem(k,v){saved=v}}
  };
  const src=["syntax","feedback","map","ui"].map(f=>fs.readFileSync(path.resolve(__dirname,"../desk",f+".js"),"utf8")).join("\n");
  vm.runInNewContext(src,viewer);
  return {
   html:()=>app.innerHTML,
   dialog,
   click:(a,v)=>handlers.click({target:{closest:()=>({dataset:{a,v}})}}),
   change:target=>handlers.change({target:{matches:()=>false,...target}})
  }
 }
}
test("priority progress partitions the full round by displayed score and tracks review checks",async()=>{
 const units=[8.5,8.46,8.4,6.5,6.4,5,4.9].map((combined,i)=>({
  id:String(i),name:`item${i}`,stamp:String(i),group:"Models",path:"models.py",start:i+1,
  score:{combined,risk:1,pin:0},blankOnly:i===1,reasons:[],refs:[],uses:[]
 }));
 const round={units,files:[{path:"models.py",lines:[],added:7,deleted:0}],head:"new",base:"b",date:"2026-01-01",comments:[],findings:[]};
 const desk=offlineQueue([{...round,head:"old",units:units.slice(-1)},round])();
 const bands=()=>Array.from(desk.html().matchAll(/class="priorityBand"[^>]*><b>([^<]+)<\/b><span>([^<]+)<\/span>.*?width:([^%]+)%/g),
  ([,label,count,width])=>[label,count,width]);
 assert.deepEqual(bands(),[["8.5+","1 of 2","50"],["6.5–8.4","0 of 2","0"],["5.0–6.4","0 of 2","0"],["Under 5","0 of 1","0"]]);
 await desk.change({id:"filter",value:"Unread"});
 await desk.change({matches:s=>s===".tick",closest:()=>true,checked:true,dataset:{id:"0"}});
 assert.match(desk.html(),/2 of 7 reviewed/);
 assert.deepEqual(bands()[0],["8.5+","2 of 2","100"]);
 await desk.change({id:"round",value:"0"});
 assert.deepEqual(bands(),[["8.5+","0 of 0","0"],["6.5–8.4","0 of 0","0"],["5.0–6.4","0 of 0","0"],["Under 5","0 of 1","0"]])
});
test("priority buttons toggle one threshold, combine with visible filters and restore on Back",async()=>{
 const units=[9,8.4,6.46,5,4.9].map((combined,i)=>({
  id:`u${i}`,name:`item${i}`,group:"Models",path:"models.py",start:i+1,role:i===1?"Tests":"Core",
  score:{combined,risk:1,pin:0},reasons:[],refs:[],uses:[]
 }));
 const desk=offlineQueue([{units,files:[{path:"models.py",lines:[],added:5,deleted:0}],head:"h",base:"b",date:"2026-01-01",comments:[],findings:[]}])();
 const shown=()=>Array.from(desk.html().matchAll(/data-a="blockMap" data-v="([^"]+)"/g),m=>m[1]);
 const pressed=()=>Array.from(desk.html().matchAll(/data-a="priority" data-v="([^"]+)" aria-pressed="true"/g),m=>m[1]);
 await desk.click("priority","6.5");
 assert.deepEqual(shown(),["u0","u1","u2"]);
 assert.deepEqual(pressed(),["6.5"]);
 assert.match(desk.html(),/Active filters.*Remove Priority 6\.5\+/);
 assert.match(desk.html(),/0 of 5 reviewed/);
 await desk.change({id:"role",value:"Core"});
 assert.deepEqual(shown(),["u0","u2"]);
 assert.match(desk.html(),/Remove Priority 6\.5\+.*Remove Role: Core.*Clear filters/);
 await desk.click("priority","0");
 assert.deepEqual(shown(),["u4"]);
 assert.deepEqual(pressed(),["0"]);
 await desk.click("back");
 assert.deepEqual(pressed(),["6.5"]);
 assert.deepEqual(shown(),["u0","u2"]);
 await desk.click("priority","6.5");
 assert.deepEqual(pressed(),[]);
 assert.deepEqual(shown(),["u0","u2","u3","u4"]);
 await desk.click("priority","5");
 await desk.click("clearFilter","role");
 assert.deepEqual(shown(),["u0","u1","u2","u3"]);
 await desk.click("priority","8.5");
 assert.deepEqual(shown(),["u0"]);
 await desk.click("clearFilter","priority");
 assert.doesNotMatch(desk.html(),/Active filters/);
 assert.equal(shown().length,5)
});
test("block history restores rounds and filters without undoing progress or keeping abandoned branches",async()=>{
 const units=["alpha","beta","gamma"].map((name,i)=>({
  id:name,name,stamp:name,group:i===2?"Other":"Models",path:"models.py",start:i+1,
  score:{combined:5-i,risk:1,pin:0},reasons:[],refs:[],uses:[]
 }));
 const round={units,files:[{path:"models.py",lines:[],added:3,deleted:0}],head:"old",base:"b",date:"2026-01-01",comments:[],findings:[]};
 const open=offlineQueue([round,{...round,head:"new"}]);
 const desk=open();
 const current=()=>desk.html().match(/<h3><button [^>]*data-a="def" data-v="([^"]+)"/)[1];
 const disabled=a=>new RegExp(`data-a="${a}"[^>]*disabled`).test(desk.html());
 assert.equal(current(),"alpha");
 assert(disabled("back")&&disabled("forward"));
 await desk.change({id:"filter",value:"Unread"});
 await desk.change({matches:s=>s===".tick",closest:()=>true,checked:true,dataset:{id:"alpha"}});
 assert.equal(current(),"beta");
 await desk.click("back");
 assert.equal(current(),"alpha");
 assert.match(desk.html(),/data-id="alpha" checked/);
 assert.match(desk.html(),/option selected value="All"/);
 assert(disabled("back")&&!disabled("forward"));
 await desk.click("forward");
 assert.equal(current(),"beta");
 assert.match(desk.html(),/option selected value="Unread"/);
 await desk.click("file","models.py");
 await desk.click("go","gamma");
 await desk.click("jump",'[0,"gamma"]');
 await desk.click("back");
 assert.equal(current(),"gamma");
 assert.match(desk.html(),/Round 2 · new/);
 await desk.click("back");
 assert.equal(current(),"beta");
 await desk.click("forward");
 assert.equal(current(),"gamma");
 await desk.click("group","Models");
 assert.equal(current(),"beta");
 assert(disabled("forward"));
 await desk.click("select","alpha");
 await desk.click("back");
 assert.equal(current(),"beta");
 assert.match(desk.html(),/1 of 3 reviewed/);
 assert.match(open().html(),/data-a="back"[^>]*disabled/)
});
test("linked definitions have independent back and forward controls for the open preview",async()=>{
 const units=["alpha","beta"].map(name=>({id:name,name,stamp:name,group:"Models",path:"models.py",start:1,
  after:"return 1",score:{combined:5,risk:1,pin:0},reasons:[],refs:[],uses:[]}));
 units[0].refs.push({name:"beta",target:"beta",side:"head",path:"models.py",line:2});
 const desk=offlineQueue([{units,files:[{path:"models.py",lines:[],added:2,deleted:0}],head:"h",base:"b",date:"2026-01-01",comments:[],findings:[]}])();
 await desk.click("refs","alpha");
 await desk.click("ref",'["alpha",0]');
 assert.match(desk.dialog.innerHTML,/<h2>beta<\/h2>/);
 await desk.click("back");
 assert.match(desk.dialog.innerHTML,/References from this block/);
 await desk.click("forward");
 assert.match(desk.dialog.innerHTML,/<h2>beta<\/h2>/);
 await desk.click("go","beta");
 assert(!desk.dialog.open);
 await desk.click("back");
 assert.match(desk.html(),/<h3><button [^>]*data-v="alpha"/);
 await desk.click("def","alpha");
 assert.match(desk.dialog.innerHTML,/data-a="back"[^>]*disabled/)
});
test("review checks persist without a global undo and can be reopened individually",async()=>{
 const units=["A.x","A.y","B.x","B.y"].map((name,i)=>({
  id:name,name,stamp:name,declaration:name[0],kind:"field",group:"Models",path:"models.py",
  start:i+1,score:{combined:5,risk:1,pin:0},reasons:[],refs:[],uses:[]
 }));
 const file={path:"models.py",lines:[],added:4,deleted:0};
 const round={units,files:[file],head:"h",base:"b",date:"2026-01-01",comments:[],findings:[]};
 const open=offlineQueue([round]);
 const check=(id,members)=>({matches:s=>s===".tick",closest:()=>true,checked:true,
  dataset:{id,members:members&&JSON.stringify(members)}});
 let desk=open();
 assert.match(desk.html(),/data-a="blockMap" data-v="A.y"/);
 await desk.click("blockMap","A.y");
 assert.match(desk.html(),/class="node selected"[^>]*>.*<strong>A<\/strong>/);
 await desk.click("scale","inside");
 assert.match(desk.html(),/A.x · Review diff[\s\S]*A.y · Review diff/);
 await desk.click("back");
 await desk.change({...check("A.x"),closest:()=>null});
 await desk.change(check("A.x",["A.x","A.y"]));
 assert.match(desk.html(),/<strong>A<\/strong>/);
 await desk.click("next");
 assert.match(desk.html(),/<strong>B<\/strong>/);
 await desk.click("back");
 assert.match(desk.html(),/<strong>A<\/strong>/);
 await desk.click("forward");
 assert.match(desk.html(),/<strong>B<\/strong>/);
 await desk.change(check("B.x",["B.x","B.y"]));
 await desk.click("next");
 assert.match(desk.html(),/4 of 4 reviewed/);
 assert.match(desk.html(),/<strong>B<\/strong>/);
 await desk.change({id:"filter",value:"Unread"});
 assert.match(desk.html(),/Show all blocks/);
 await desk.click("reset");
 assert.match(desk.html(),/4 of 4 reviewed/);
 desk=open();
 assert.doesNotMatch(desk.html(),/data-a="undo"|Undo review|Reset review/i);
 assert.match(desk.html(),/4 of 4 reviewed/);
 await desk.change({...check("A.y"),checked:false,closest:()=>null});
 desk=open();
 assert.match(desk.html(),/3 of 4 reviewed/);
 assert.match(desk.html(),/data-id="A.x" checked/);
});
test("a GitHub PR reload syncs before opening the snapshot and reports an offline fallback",async()=>{
 const calls=[],app={},nodes={"#app":app,"#modal":{},"#data":{textContent:'{"rounds":[],"canSync":true}'}};
 const data={scope:"test",slug:"org/repo",pr:1,rounds:[{head:"newhead",base:"b",date:"2026-01-01",
  files:[],units:[],findings:[],comments:[]}],responses:[]};
 let navigation="navigate",online=true,click;
 const history={replaceState(state){this.state=state}};
 const viewer={
  document:{body:{dataset:{storage:"sqlite"}},querySelector:s=>nodes[s],addEventListener(k,f){if(k==="click")click=f}},
  window:{history,addEventListener(){},performance:{getEntriesByType:()=>[{type:navigation}]}},setInterval(){},
  location:{reload(){navigation="reload"}},
  async fetch(path,options){
   calls.push(path);
   if(path==="sync"){
    assert.equal(options.method,"POST");
    assert.equal(options.body,"{}");
    return {ok:online,status:online?204:503,json:async()=>"GitHub unavailable"}
   }
   return {ok:true,json:async()=>path==="events"?[]:{revision:"r",parts:1},text:async()=>JSON.stringify(data)}
  }
 };
 const src=["syntax","feedback","map","ui"].map(f=>fs.readFileSync(path.resolve(__dirname,"../desk",f+".js"),"utf8")).join("\n");
 const open=async()=>{calls.length=0;await vm.runInNewContext(src,{...viewer})};
 await open();
 assert(!calls.includes("sync"));
 assert.match(app.innerHTML,/Refresh from GitHub/);
 const press=a=>click({target:{closest:()=>({dataset:{a}})}});
 await press("syncReport");
 await open();
 assert.deepEqual(calls,["sync","events","snapshot","snapshot/r/0"]);
 assert.match(app.innerHTML,/newhead/);
 await press("refreshReport");
 await open();
 assert(!calls.includes("sync"));
 online=false;
 await open();
 assert.match(app.innerHTML,/GitHub unavailable/);
 assert.match(app.innerHTML,/newhead/);
 nodes["#data"].textContent='{"rounds":[]}';
 await open();
 assert(!calls.includes("sync"));
 assert.doesNotMatch(app.innerHTML,/Refresh from GitHub/);
});
function replyQueue(data,events,server={}){
 const handlers={},app={},dialog={showModal(){},close(){}},nodes={"#data":{textContent:'{"rounds":[]}'},
  "#app":app,"#modal":dialog,"#toast":{},"#pushStatus":{},"#refreshReport":{hidden:true}};
 const viewer={
  document:{body:{dataset:{storage:"sqlite"}},querySelector:s=>nodes[s],addEventListener(k,fn){handlers[k]=fn}},
  window:{addEventListener(){}},scrollTo(){},setTimeout(){},clearTimeout(){},setInterval(){},
  async fetch(path,options){
   if(options.method==="POST")events.push(...JSON.parse(options.body));
   return {ok:true,json:async()=>path==="events"?events:{revision:"r",parts:1,...server},text:async()=>JSON.stringify(data)}
  }
 };
 const src=["syntax","feedback","map","ui"].map(f=>fs.readFileSync(path.resolve(__dirname,"../desk",f+".js"),"utf8")).join("\n");
 const open=()=>vm.runInNewContext(src,{...viewer});
 const click=(a,v)=>handlers.click({target:{closest:()=>({dataset:{a,v}})}});
 return {open,click,handlers,app,dialog,nodes}
}
test("unreviewed answers lead across groups, sort modes and rounds without changing scores",async()=>{
 const units=["pinned","ordinary","first","second","C.x","C.y"].map((id,i)=>({
  id,name:id,stamp:id,group:["Other","Model","Model","Data","Fields","Fields"][i],path:"app.py",
  declaration:i>=4?"C":null,kind:i>=4?"field":"function",start:i+1,
  score:{combined:9-i,risk:9-i,pin:i===0?1:0},reasons:[],refs:[],uses:[]
 }));
 const round={units,files:[{path:"app.py",lines:[],added:6,deleted:0}],head:"h",base:"b",date:"2026-01-01",comments:[],findings:[]};
 const responses=["first","second","C.y"].map((unit,i)=>({unit,round:0,head:"h",replyRound:i+1,answer:"Reply"}));
 const data={rounds:[round,{...round,head:"next"}],responses};
 const events=[{id:"first",type:"read",round:0,head:"h",stamp:"first",value:true}];
 const {open,click,handlers,app,nodes}=replyQueue(data,events);
 const check=id=>handlers.change({target:{matches:s=>s===".tick",dataset:{id},checked:true,closest:()=>true}});
 await open();
 assert.match(app.innerHTML,/<h3><button [^>]*data-v="first"/);
 assert.match(app.innerHTML,/Priority <b>7\.0<\/b>/);
 await click("round","0");
 assert.match(app.innerHTML,/<h3><button [^>]*data-v="pinned"/);
 await click("round","4");
 await handlers.change({target:{id:"order",value:"File",matches:()=>false}});
 assert.match(app.innerHTML,/<h3><button [^>]*data-v="first"/);
 await check("first");
 assert.equal(nodes["#toast"].textContent,"Marked reviewed");
 assert.match(app.innerHTML,/<h3><button [^>]*data-v="second"/);
 await click("next");
 assert.match(app.innerHTML,/<strong>C<\/strong>/);
 await click("next");
 assert.match(app.innerHTML,/<h3><button [^>]*data-v="pinned"/);
 await click("back");
 await click("back");
 assert.match(app.innerHTML,/<h3><button [^>]*data-v="second"/);
 await check("second");
 assert.match(app.innerHTML,/<strong>C<\/strong>/);
 await check("C.y");
 data.rounds.push({...round,head:"changed",units:units.map(u=>({...u,stamp:u.id+"2"}))});
 await open();
 assert.match(app.innerHTML,/<h3><button [^>]*data-v="pinned"/);
});
test("opportunities show only positive blocks in the assessed revision and compose with priority",async()=>{
 const units=["unassessed","negative","positive"].map((id,i)=>({id,name:id,stamp:id,group:"Models",path:"app.py",start:i+1,
  score:{combined:9-i,risk:1,pin:0},reasons:[],refs:[],uses:[]}));
 const round={units,files:[{path:"app.py",lines:[],added:3,deleted:0}],head:"h",base:"b",date:"2026-01-01",comments:[],findings:[]};
 const opportunities={positive:{abstraction:true,match:"helpers.py:5 <parse>",reason:"Same contract",tradeoff:"Shared dependency"},
  negative:{abstraction:false}};
 const {open,click,app}=replyQueue({rounds:[{...round,opportunities},{...round,head:"new"}],responses:[]},[]);
 await open();
 await click("view","Opportunities");
 assert.match(app.innerHTML,/No assessment yet/);
 assert.doesNotMatch(app.innerHTML,/Same contract/);
 await click("round","0");
 await click("view","Opportunities");
 assert.match(app.innerHTML,/2 blocks assessed/);
 assert.match(app.innerHTML,/helpers\.py:5 &lt;parse&gt;[\s\S]*Same contract[\s\S]*Shared dependency/);
 assert.doesNotMatch(app.innerHTML.split("<main")[1],/negative|unassessed|<parse>/);
 await click("go","positive");
 assert.match(app.innerHTML,/data-a="def" data-v="positive"/);
 await click("opportunities");
 assert.match(app.innerHTML,/Remove Abstraction opportunities/);
 assert.doesNotMatch(app.innerHTML,/data-a="blockMap" data-v="negative"/);
 await click("priority","8.5");
 assert.match(app.innerHTML,/No matching changes/);
 await click("clearFilter","opportunities");
 assert.match(app.innerHTML,/data-a="blockMap" data-v="unassessed"/);
 assert.match(app.innerHTML,/Remove Priority 8\.5\+/)
});
test("unread conversations count distinct questions across filters until the block is reviewed",async()=>{
 const units=["one","two","other"].map((id,i)=>({id,name:id,stamp:id,group:"Models",path:"app.py",start:i+1,
  score:{combined:9-i*2,risk:1,pin:0},reasons:[],refs:[],uses:[]}));
 const round={units,files:[{path:"app.py",lines:[],added:3,deleted:0}],head:"h",base:"b",date:"2026-01-01",comments:[],findings:[]};
 const events=["one","one","two","other"].map((id,i)=>({id,time:`t${i}`,round:0,head:"h",type:"note",shared:true,value:`Question ${i}`}));
 const responses=events.slice(0,3).map(({id,time},i)=>({unit:id,time,round:0,head:"h",replyRound:i+1,answer:`Reply ${i}`}));
 const {open,click,handlers,app,dialog}=replyQueue({rounds:[round],responses},events);
 const shown=()=>Array.from(app.innerHTML.matchAll(/data-a="blockMap" data-v="([^"]+)"/g),m=>m[1]);
 const badge=()=>app.innerHTML.match(/data-a="conversations"[^>]*aria-pressed="(\w+)" aria-label="(\d+) unread conversation/).slice(1);
 const check=id=>handlers.change({target:{matches:s=>s===".tick",dataset:{id},checked:true,closest:()=>true}});
 await open();
 assert.deepEqual(badge(),["false","3"]);
 await click("conversations");
 assert.deepEqual(shown(),["one","two"]);
 assert.match(app.innerHTML,/Remove Unread conversations/);
 await click("priority","8.5");
 assert.deepEqual(shown(),["one"]);
 assert.deepEqual(badge(),["true","3"]);
 await click("conversations");
 assert.deepEqual(badge(),["false","3"]);
 assert.match(app.innerHTML,/Remove Priority 8\.5\+/);
 await click("priority","8.5");
 await click("conversations");
 await click("conversation",'["one"]');
 assert.match(dialog.innerHTML,/Reply 0[\s\S]*Reply 1/);
 await click("close");
 await check("one");
 assert.deepEqual(badge(),["true","1"]);
 assert.deepEqual(shown(),["two"]);
 await click("back");
 assert.deepEqual(badge(),["false","1"]);
 assert.match(app.innerHTML,/data-id="one" checked/);
 await click("forward");
 assert.deepEqual(badge(),["true","1"]);
 await check("two");
 assert.deepEqual(badge(),["true","0"]);
 assert.match(app.innerHTML,/No unread conversations match/);
 await click("clearFilter","conversations");
 assert.equal(shown().length,3);
 await click("round","1");
 assert.deepEqual(badge(),["false","1"]);
 await click("round","0");
 assert.deepEqual(badge(),["false","0"])
});
test("a reply batch reopens only answered members and links back to the reviewed revision",async()=>{
 const units=["A.x","A.y","B.x"].map((name,i)=>({
  id:name,name,stamp:name,declaration:name[0],kind:"field",group:"Models",path:"models.py",
  start:i+1,score:{combined:5,risk:1,pin:0},reasons:["New"],fresh:true,refs:[],uses:[]
 }));
 const round={units,files:[{path:"models.py",lines:[],added:3,deleted:0}],head:"abcdef123",base:"b",
  date:"2026-01-01",comments:[],findings:[]};
 const read=units.map(u=>({...u,round:0,head:round.head,type:"read",value:true,time:"2026-01-01"}));
 const events=[...read,{...read[0],type:"note",shared:true,value:"Why?",time:"2026-01-02"}];
 const answer={unit:"A.x",time:"2026-01-02",round:0,replyRound:1,head:round.head,author:"Copilot",
  ticket:"note-1234567890abcdef",answer:"Because <x>."};
 const data={scope:"test",slug:"org/repo",copilot:true,rounds:[round],responses:[answer]};
 const server={push:{state:"running",message:"Waiting for confirmation"}};
 const {open,click,handlers,app,dialog,nodes}=replyQueue(data,events,server);
 await open();
 assert.match(nodes["#pushStatus"].textContent,/PR push running/);
 await handlers.visibilitychange();
 assert.equal(nodes["#refreshReport"].hidden,false);
 server.push={state:"failed",message:"Local changes only"};
 await handlers.visibilitychange();
 assert.match(nodes["#pushStatus"].textContent,/PR push failed · Local changes only/);
 assert.match(app.innerHTML,/Round 2 · Replies · abcdef1 \(latest\)/);
 assert.match(app.innerHTML,/2 of 3 reviewed/);
 assert.match(app.innerHTML,/1 of 2 reviewed/);
 assert.match(app.innerHTML,/data-id="A.y" checked/);
 await click("conversations");
 assert.match(app.innerHTML,/data-id="A.x"/);
 assert.doesNotMatch(app.innerHTML,/data-id="A.y"/);
 await click("conversations");
 await click("recheck");
 assert.doesNotMatch(app.innerHTML,/data-id="A.y"/);
 await click("conversation",'["A.x"]');
 assert.match(dialog.innerHTML,/Why\?/);
 assert.match(dialog.innerHTML,/note-1234567890abcdef/);
 assert.match(dialog.innerHTML,/https:\/\/github.com\/org\/repo\/commit\/abcdef123/);
 assert.doesNotMatch(dialog.innerHTML,/Code changed/);
 await click("view","History");
 assert.match(app.innerHTML,/Because &lt;x&gt;\./);
 await click("round","0");
 assert.match(app.innerHTML,/3 of 3 reviewed/);
 await click("conversation",'["A.x"]');
 assert.doesNotMatch(dialog.innerHTML,/Because/);
 await click("round","1");
 await handlers.change({target:{matches:s=>s===".tick",dataset:{id:"A.x"},checked:true,closest:()=>null}});
 assert.equal(events.at(-1).round,0);
 assert.equal(events.at(-1).replyRound,1);
 await open();
 assert.match(app.innerHTML,/3 of 3 reviewed/);
 data.rounds.push({...round,head:"newhead"});
 await open();
 assert.match(app.innerHTML,/Round 3 · newhead \(latest\)/);
 assert.match(app.innerHTML,/3 of 3 reviewed/);
});
test("Ask Copilot keeps unsent text and target per block and round while showing code and replies",async()=>{
 const units=["x","y"].map(id=>({id,name:id,stamp:id,group:"Test",path:"code.py",start:1,end:2,
  after:"return a < b",score:{combined:5,risk:1,pin:0},reasons:[],refs:[],uses:[]}));
 const file={path:"code.py",added:2,deleted:1,lines:[
  {unit:"x",op:"-",old:1,text:"old_value"},{unit:"x",op:"+",new:1,text:"new_value"},
  {unit:"y",op:"+",new:2,text:"neighbor"}]};
 const round={units,files:[file],head:"h",base:"b",date:"2026-01-01",comments:[],findings:[]};
 const question={type:"note",id:"x",round:0,head:"h",time:"t",shared:true,value:"Why?"};
 const data={copilot:true,rounds:[round],responses:[{unit:"x",time:"t",round:0,head:"h",replyRound:1,answer:"Earlier <answer>"}]};
 const handlers={},writes=[],draft={focus(){}},target={value:"0"},discard={};
 const dialog={showModal(){this.open=true},close(){this.open=false},querySelector:()=>discard};
 const nodes={"#data":{textContent:'{"rounds":[]}'},"#app":{},"#modal":dialog,"#draft":draft,"#targetSpan":target};
 const viewer={document:{body:{dataset:{storage:"sqlite"}},querySelector:s=>nodes[s],addEventListener(k,fn){handlers[k]=fn}},
  window:{addEventListener(){}},scrollTo(){},setInterval(){},
  async fetch(path,options){
   if(options.method==="POST")writes.push(...JSON.parse(options.body));
   return {ok:true,json:async()=>path==="events"?[question]:{revision:"r",parts:1},text:async()=>JSON.stringify(data)}
  }};
 const src=["syntax","feedback","map","ui"].map(f=>fs.readFileSync(path.resolve(__dirname,"../desk",f+".js"),"utf8")).join("\n");
 await vm.runInNewContext(src,viewer);
 const click=(a,v)=>handlers.click({target:{closest:()=>({dataset:{a,v}})}});
 await click("note","x");
 assert.match(dialog.innerHTML,/old_value[\s\S]*new_value[\s\S]*return a &lt; b[\s\S]*Earlier &lt;answer&gt;/);
 assert.doesNotMatch(dialog.innerHTML,/neighbor/);
 assert.equal(draft.value,"");
 const text="\nWhy use <new_value>?\n";
 draft.value=text;draft.oninput();target.value="1";target.onchange();
 await click("close");
 await click("conversation",'["x"]');
 await click("note","y");
 assert.equal(draft.value,"");
 await click("close");
 await click("round","0");
 await click("note","x");
 assert.equal(draft.value,"Why?");
 assert.doesNotMatch(dialog.innerHTML,/Earlier &lt;answer&gt;/);
 await click("close");
 await click("round","1");
 await click("note","x");
 assert.equal(draft.value,text);
 assert.match(dialog.innerHTML,/value="1" selected>Removed line 1/);
 await click("discardDraft","x");
 assert.equal(dialog.open,false);
 await click("note","x");
 assert.equal(draft.value,"");
 assert.match(dialog.innerHTML,/value="0" selected>Added line 1/);
 assert.equal(writes.length,0);
 target.value="1";target.onchange();
 draft.value="  Ready  ";draft.oninput();
 await click("save","x");
 assert.equal(writes.length,1);
 assert.equal(writes[0].value,"Ready");
 assert.equal(writes[0].span,1);
 await click("note","x");
 assert.equal(draft.value,"Ready")
});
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
 const edges=api.graphData(rows).edges;
 assert.equal(edges.length,1);
 assert.deepEqual(Array.from(edges[0].links,x=>x.effect).sort(),["extends","new","removes"]);
});
test("between-round overlays preserve earlier links and distinguish missing evidence",()=>{
 const a={id:"a",path:"client.py",component:"Client",refs:[{side:"head",target:"b",kind:"call"}]};
 const b={id:"b",path:"model.py",component:"Model",refs:[]};
 const old=[a,b];
 const current=[{...a,refs:[...a.refs,{side:"head",target:"b",kind:"type"}]},b];
 const edges=api.graphData(current,"component",old).edges;
 assert.deepEqual(Array.from(edges[0].links,x=>x.effect).sort(),["maintenance","new"]);
 assert.equal(api.graphData([{...a,refs:[]},b],"component",old).edges[0].links[0].effect,"removes");
 assert.equal(api.graphData([b],"component",old).edges.length,0);
});
test("block map links pin even an isolated symbol across rounds and Back restores the queue",async()=>{
 const units=Array.from({length:14},(_,i)=>({id:`u${i}`,name:`item${i}`,path:"lib.py",group:"Core",start:i+1,
  score:{combined:15-i,risk:1,pin:0},reasons:[],refs:[],uses:[]}));
 units[0].refs.push({kind:"call",side:"head",target:"u1",sourceLine:1});
 const round={units,files:[{path:"lib.py",lines:[],added:14,deleted:0}],base:"b",head:"before",date:"2026-01-01",comments:[],findings:[]};
 const desk=offlineQueue([round,{...round,head:"after"}])();
 await desk.click("view","Map");
 await desk.click("perspective","data");
 await desk.click("round","0");
 await desk.change({id:"filter",value:"Unread"});
 assert.match(desk.html(),/data-a="blockMap" data-v="u0"[^>]*>.*View in map/);
 assert.match(desk.html(),/data-a="blockMap" data-v="u13"/);
 await desk.click("blockMap","u13");
 assert.match(desk.html(),/class="node selected" data-a="component" data-v="u13"/);
 assert.match(desk.html(),/All connections for item13 · 0/);
 await desk.click("back");
 assert.match(desk.html(),/option selected value="Unread"/);
 assert.match(desk.html(),/<h3><button [^>]*data-v="u0"/);
 await desk.click("blockMap","u0");
 assert.match(desk.html(),/class="node selected" data-a="component" data-v="u0"/);
 assert.match(desk.html(),/All connections for item0 · 1/);
 assert.match(desk.html(),/0 of 14 reviewed/);
});
test("global cards drill through queue groups to blocks and their internal source diagrams",async()=>{
 const unit=(id,path,refs=[])=>({id,path,name:id,refs,uses:[],component:"suite",group:"billing",groupTitle:"Billing rules",role:"Core",
  start:1,kind:"function",change:"new",score:{combined:6,pin:0,risk:1},reasons:[]});
 const entry="src/suite/apps/billing/run.py",helper="src/suite/apps/billing/calc.py";
 const framework="src/suite/apps/shared/engine.py";
 const ref={name:"load",path:framework,side:"head",kind:"call",sourceLine:3,target:null};
 const units=[unit("run",entry,[ref,{...ref,kind:"import"},{...ref,target:"calc",path:helper,name:"calc"},
  {...ref,uncertain:true,path:"elsewhere/a.py"}]),unit("calc",helper),
  {...unit("other","src/suite/apps/report/run.py"),group:"reports",groupTitle:"Reports"}];
 units[0].after="def run():\n    return calc()";
 units[0].outline=[{kind:"Return",start:2,end:2,children:[{kind:"Call",label:"calc",start:2,end:2}]}];
 const graph=api.graphData(units);
 assert.deepEqual(Array.from(graph.edges,e=>[e.a,e.b,e.links.length]),[["suite/apps/shared","suite/apps/billing",2]]);
 const area="suite/apps/billing";
 const groups=api.graphData(units,"functionality",null,{area});
 assert.deepEqual([...groups.local],["billing"]);
 assert(groups.nodes.has(framework)&&!groups.nodes.has("reports"));
 assert.equal(groups.edges.length,1);
 const blocks=api.graphData(units,"block",null,{area,group:"billing"});
 assert.deepEqual([...blocks.local],["run","calc"]);
 assert.equal(blocks.nodes.get(blocks.edges[0].a)[0].external,true);
 const files=units.map(u=>({path:u.path,added:1,deleted:0,lines:[]}));
 const desk=offlineQueue([{units,files,head:"h",base:"b",date:"2026-01-01",comments:[],findings:[]}])();
 await desk.click("view","Map");
 assert.match(desk.html(),/Explore functionalities/);
 assert.match(desk.html(),/suite\/apps\/shared <strong>is used by<\/strong> suite\/apps\/billing/);
 await desk.click("edge","0");
 assert.match(desk.dialog.innerHTML,/<strong>calls<\/strong> <code>load<\/code>/);
 assert.match(desk.dialog.innerHTML,/<strong>imports<\/strong> <code>load<\/code>/);
 desk.dialog.close();
 await desk.click("component",area);
 assert.match(desk.html(),/<strong>Billing rules<\/strong>/);
 assert.match(desk.html(),/Explore blocks/);
 assert.doesNotMatch(desk.html(),/suite\/apps\/report/);
 await desk.click("component","billing");
 assert.match(desk.html(),/Inspect references/);
 await desk.click("component","run");
 assert.match(desk.html(),/outlineTree[\s\S]*Return · head 2[\s\S]*Call · head 2/);
 await desk.click("mapPart",'["run",2,2]');
 assert.match(desk.dialog.innerHTML,/class="ln">2<\/span>[\s\S]*calc/);
 assert.doesNotMatch(desk.dialog.innerHTML,/def run/);
 await desk.click("close");
 await desk.click("scale","block");
 assert.match(desk.html(),/class="node selected" data-a="component" data-v="run"/);
 await desk.click("scale","inside");
 await desk.click("componentGo","run");
 assert.match(desk.html(),/<h3><button [^>]*data-v="run"/);
 await desk.click("view","Map");
 await desk.click("mapRoot");
 await desk.click("componentGo",area);
 assert.match(desk.html(),/0 \/ 2 reviewed/);
 assert.doesNotMatch(desk.html(),/data-id="other"/)
});
test("a functionality includes its tests across folders and keeps separate queue groups in one file distinct",()=>{
 const rows=[{id:"run",path:"src/lib/a.py",group:"billing",refs:[]},
  {id:"test",path:"tests/test_a.py",group:"billing",refs:[{target:"run",kind:"call",side:"head"}]},
  {id:"other",path:"src/lib/a.py",group:"other",refs:[]}];
 const features=api.graphData(rows,"functionality",null,{area:"lib"});
 assert.deepEqual(Array.from(features.nodes.get("billing"),u=>u.id),["run","test"]);
 assert(features.nodes.has("other"));
 const blocks=api.graphData(rows,"block",null,{area:"lib",group:"billing"});
 assert.deepEqual([...blocks.local],["run","test"]);
 assert.equal(blocks.edges.length,1)
});
test("dedicated maps drill into removed hunks using actual changed base lines",async()=>{
 const u={id:"h",name:"Hunk 1",group:"notes",kind:"hunk",path:"notes.md",oldPath:"original.md",
  before:"one\n<two>\n",after:"",start:8,score:{combined:1,pin:0,risk:1},reasons:[],refs:[],uses:[]};
 const file={path:u.path,added:0,deleted:2,lines:[{op:"-",old:8,text:"one",unit:"h"},{op:"-",old:21,text:"<two>",unit:"h"}]};
 const desk=offlineQueue([{units:[u],files:[file],head:"h",base:"b",date:"2026-01-01",comments:[],findings:[]}])();
 await desk.click("blockMap","h");
 await desk.click("component","h");
 assert.match(desk.html(),/Source · base 21[\s\S]*&lt;two&gt;/);
 await desk.click("mapPart",'["h",2,2]');
 assert.match(desk.dialog.innerHTML,/original.md · base[\s\S]*class="ln">21<\/span>/)
});
test("flat projects expose file interactions without splitting an explicitly named component",()=>{
 const rows=[{id:"a",path:"run.py",refs:[{target:"b",kind:"call",side:"head"}]},
  {id:"b",path:"lib.py",refs:[]}];
 assert.deepEqual(Array.from(api.graphData(rows).edges,e=>[e.a,e.b]),[["lib.py","run.py"]]);
 const grouped=rows.map(u=>({...u,component:"Engine"}));
 assert.deepEqual([...api.graphData(grouped).nodes.keys()],["Engine"]);
 assert.equal(api.graphData(grouped,"functionality").edges.length,1)
});
test("large maps keep evidence accessible while bounding nodes and connectors around a hub",()=>{
 const leaves=Array.from({length:120},(_,i)=>({id:`n${i}`,name:`n${i}`,path:`dir${i}/impl.py`,refs:[]}));
 const hub={id:"hub",path:"main.py",refs:leaves.map(x=>({target:x.id,kind:"call",side:"head"}))};
 const graph=api.graphData([hub,...leaves],"block");
 const layout=api.mapLayout(graph);
 assert.equal(layout.focus,"hub");
 assert.equal(graph.edges.length,120);
 assert.equal(layout.keys.length,121);
 assert(layout.columns.flat().length<=9);
 assert(layout.drawn.length>0&&layout.drawn.length<=4);
 const pinned=api.mapLayout(graph,"n119");
 assert(pinned.columns.flat().includes("n119"));
 assert(pinned.drawn.some(e=>e.a==="n119"))
});
test("upstream inputs precede the focused code and its output, including across a scope boundary",()=>{
 const rows=[{id:"train",path:"app/run.py",refs:[
  {kind:"read",side:"head",path:"shared/input.py",name:"features"},
  {kind:"write",side:"head",target:"model"}]},
  {id:"model",path:"app/model.py",refs:[]}];
 for(const data of [false,true]){
  const graph=api.graphData(rows,"functionality",null,{area:"app",data});
  const layout=api.mapLayout(graph,"app/run.py");
  assert.deepEqual(Array.from(layout.columns,col=>[...col]),[["shared/input.py"],["app/run.py"],["app/model.py"]]);
  assert.deepEqual(Array.from(layout.drawn,e=>e.verb).sort(),["is read by","writes to"])
 }
});
test("suggestions display dependencies first without reversing producer-to-consumer data transfers",()=>{
 const rows=[{id:"run",path:"run.py",refs:[]},{id:"lib",path:"lib.py",refs:[]}];
 const hints={links:[{kind:"uses",from:"run",to:"lib"},{kind:"data",from:"lib",to:"run"}]};
 for(const data of [false,true]){
  const graph=api.graphData(rows,"block",null,{data,hints});
  assert.deepEqual(Array.from(api.mapLayout(graph,"run").columns,col=>[...col]),[["lib"],["run"]]);
  assert.equal(graph.edges[0].verb,data?"may feed":"may be used by")
 }
});
test("a direct shortcut never puts the final consumer before an intermediate dependency",()=>{
 const rows=["source","parse","transform","report"].map((id,i,ids)=>({id,path:id+".py",
  refs:i?[{kind:"call",side:"head",target:ids[i-1]}]:[]}));
 rows[3].refs.push({kind:"call",side:"head",target:"source"});
 const graph=api.graphData(rows,"block");
 for(const {id} of rows){
  const layout=api.mapLayout(graph,id);
  assert.deepEqual(Array.from(layout.columns,col=>[...col]),[["source"],["parse"],["transform"],["report"]]);
  assert.equal(layout.drawn.length,3)
 }
});
test("a short input branch stays connected next to the consumer of a longer chain",()=>{
 const rows=["source","parse","settings","report"].map(id=>({id,path:id+".py",refs:[]}));
 rows[1].refs.push({kind:"read",side:"head",target:"source"});
 rows[3].refs=["source","parse","settings"].map(target=>({kind:"read",side:"head",target}));
 const layout=api.mapLayout(api.graphData(rows,"block"),"settings");
 assert(layout.drawn.some(e=>e.a==="settings"&&e.b==="report"));
 assert(layout.columns[1].includes("settings")&&layout.columns[1].includes("parse"))
});
test("data perspective points reads and writes in opposite directions and separates suggested links",()=>{
 const read={kind:"read",side:"head",target:"value"};
 const units=[{id:"fn",path:"app/run.py",refs:[read,{...read,kind:"write"},{...read,kind:"call"}]},
  {id:"value",path:"shared/frame.py",refs:[]}];
 const hints={areas:[{path:"app/run.py",name:"Training"}],
  links:[{from:"fn",to:"value",kind:"data",label:"frame",evidence:"run.py:4"}]};
 const graph=api.graphData(units,"component",null,{data:true,hints});
 assert.deepEqual(Array.from(graph.edges,e=>[e.a,e.b,...e.links.map(l=>l.effect)]),
  [["shared","Training","new"],["Training","shared","new","suggested"]]);
 assert.deepEqual(Array.from(graph.edges,e=>e.verb),["is read by","writes to"]);
 assert.equal(api.graphData(units,"block",units,{data:true,hints}).edges.flatMap(e=>e.links).length,2);
 const structure=api.graphData(units,"block",null,{hints});
 assert.deepEqual(Array.from(api.mapLayout(structure,"fn").drawn,e=>[e.a,e.b,e.verb]),
  [["value","fn","is used by"],["fn","value","writes to"]])
});
test("a read is phrased from the displayed source in both perspectives without moving its evidence",async()=>{
 const units=["train","features"].map(name=>({id:name,name,path:name+".py",group:"Model",start:1,
  score:{combined:5,risk:1,pin:0},reasons:[],refs:[],uses:[]}));
 units[0].refs.push({side:"head",kind:"read",target:"features",sourceLine:8});
 const files=units.map(u=>({path:u.path,added:1,deleted:0,lines:[]}));
 const desk=offlineQueue([{units,files,head:"h",base:"b",date:"2026-01-01",comments:[],findings:[]}])();
 await desk.click("view","Map");
 await desk.click("scale","block");
 await desk.click("edge","0");
 assert.match(desk.dialog.innerHTML,/<h2>features is read by train<\/h2>/);
 assert.match(desk.dialog.innerHTML,/head train\.py:8/);
 desk.dialog.close();
 await desk.click("perspective","data");
 await desk.click("edge","0");
 assert.match(desk.dialog.innerHTML,/<h2>features is read by train<\/h2>/);
 assert.match(desk.dialog.innerHTML,/head train\.py:8/);
});
