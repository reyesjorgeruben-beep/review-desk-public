import {realpath} from "node:fs/promises";
import {createInterface} from "node:readline";
import {Readable} from "node:stream";

async function checkout(session){
 const meta=session.rpc.metadata;
 const {isRemote,workingDirectory,executionWorkingDirectory}=await meta.snapshot();
 if(isRemote)throw Error("Select a local conversation.");
 const {gitRoot}=await meta.getWorkingDirectoryContext({cwd:workingDirectory});
 if(!gitRoot)throw Error("Open the target Git checkout first.");
 const repo=await realpath(gitRoot);
 if(await realpath(executionWorkingDirectory||workingDirectory)!==repo)
  throw Error("Use the root of the displayed checkout, not another worktree or subdirectory.");
 return repo
}

async function post(url,token,data,signal){
 const res=await fetch(url,{method:"POST",redirect:"error",signal,
  headers:{"Content-Type":"application/json",Authorization:`Bearer ${token}`},body:JSON.stringify(data)});
 if(!res.ok)throw Error(res.status===400?await res.json():"Review Desk rejected the request.");
 return res
}

export async function start(joinSession){
 let connected=false,active;
 const readTools=new Set(["view","grep","glob","rg","tool_search_tool","task_complete",
  "reviewdesk_list_answers","reviewdesk_save_answers"]);
 function tool(name,description,parameters){
  return {name:`reviewdesk_${name}`,description,parameters,async handler(args,invocation){
   try{
    const turn=active;
    if(!turn||invocation.agentId||invocation.sessionId!==session.sessionId||await checkout(session)!==turn.repo)
     throw Error("No active Review Desk request in this checkout.");
    const response=await post(turn.url,turn.token,{name,arguments:args},AbortSignal.timeout(15000));
    return await response.text()
   }catch(error){return {resultType:"failure",textResultForLlm:error.message}}
  }}
 }
 async function run(repo,url,{token,prompt,answer}){
  let name="failed";
  try{
   if(typeof answer!=="boolean"||typeof prompt!=="string"||await checkout(session)!==repo)
    throw Error("The conversation checkout changed.");
   if((await session.rpc.metadata.isProcessing()).processing)
    throw Error("This conversation is busy. Retry when it is idle.");
   active={repo,url,token,answer};
   await session.sendAndWait({prompt},3600000);
   name="complete"
  }catch(error){
   await session.log(`Review Desk: ${error.message}`,{level:"error"})
  }finally{
   active=null;
   await post(url,token,{name},AbortSignal.timeout(45000))
  }
 }
 async function connect(args){
  const match=/^(\d{1,5}) ([\w-]{32})$/.exec(args.trim());
  if(!match||+match[1]<1024||+match[1]>65535)throw Error("Copy the connection command from your local Review Desk viewer.");
  const repo=await checkout(session);
  const url=`http://127.0.0.1:${match[1]}/desktop`;
  const response=await post(url+"/connect",match[2],{repo,session:session.sessionId.slice(0,8)});
  await session.log(`Review Desk connected to ${repo}. Confirm requests in the viewer. Disconnect there when finished.`);
  const lines=createInterface({input:Readable.fromWeb(response.body)});
  for await(const line of lines){
   if(line)await run(repo,url+"/tool",JSON.parse(line))
  }
  await session.log("Review Desk disconnected.")
 }
 const session=await joinSession({
  interaction:{commands:[{name:"review-desk",description:"Connect this conversation to your local Review Desk viewer",
   handler({args}){
    if(connected)return session.log("Disconnect the current Review Desk viewer first.",{level:"warning"});
    connected=true;
    connect(args).catch(error=>session.log(`Review Desk: ${error.message}`,{level:"error"}))
     .finally(()=>{connected=false})
   }}]},
  hooks:{handlers:{onPreToolUse({toolName}){
   if(active?.answer&&!readTools.has(toolName))
    return {permissionDecision:"deny",permissionDecisionReason:"Review Desk Answer permits only inspection and local replies."}
  }}},
  tools:{definitions:[
   tool("list_answers","Read saved shared questions and replies during a Review Desk request.",
    {type:"object",additionalProperties:false,properties:{offset:{type:"integer",minimum:0}}}),
   tool("save_answers","Save replies to selected tickets during a Review Desk request.",
    {type:"object",additionalProperties:false,required:["answers"],properties:{
     answers:{type:"array",minItems:1,maxItems:100,items:{type:"object",additionalProperties:false,
      required:["ticket","answer"],properties:{ticket:{type:"string"},answer:{type:"string"}}}}}})
  ]}
 });
}
