"use strict";
// Keep lexical state between visible lines, independently for each side of a diff.
const keywords=new Set("as assert async await break case class continue def del elif else except finally for from global if import in is lambda match nonlocal not or and pass raise return try while with yield".split(" "));
const types=new Set("str bool int float list tuple dict set bytes object type range frozenset complex".split(" "));
const extraKeywords=new Set("function const let var new enum throw switch export extends default typeof static of public private interface this void".split(" "));
function lexLines(lines,python=true){
 let quote="",depth=0,signature=0,decl="",pending=false;
 return lines.map(text=>{
  const result=[];
  let i=0,previous="";
  function token(end,kind){
   const value=text.slice(i,end);
   result.push({value,kind});
   if(value.trim())previous=value;
   i=end
  }
  function stringPart(from){
   let end=from;
   while(end<text.length){
    if(text[end]==="\\"){end+=2;continue}
    if(text.startsWith(quote,end)){end+=quote.length;quote="";break}
    end++;
   }
   if(quote.length===1&&quote!=="`"&&!text.endsWith("\\"))quote="";
   token(end,"string")
  }
  while(i<text.length){
   if(quote){stringPart(i);continue}
   const rest=text.slice(i), c=text[i];
   if((python&&c==="#")||(!python&&rest.startsWith("//"))){token(text.length,"comment");break}
   const str=rest.match(/^(?:[bruf]{1,2})?("""|'''|"|'|`)/i);
   if(str){quote=str[1];stringPart(i+str[0].length);continue}
   const decorator=c==="@"&&!previous&&rest.match(/^@[\w.]+/);
   if(decorator){token(i+decorator[0].length,"decorator");continue}
   const number=rest.match(/^(?:0[xob][\da-f_]+|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:e[+-]?[\d_]+)?j?)/i);
   if(number){token(i+number[0].length,"number");continue}
   const word=rest.match(/^[\p{L}_$][\p{L}\p{N}_$]*/u)?.[0];
   if(word){
    const follows=rest.slice(word.length).trimStart();
    let kind="";
    if(decl){kind=decl;pending=decl==="function";decl=""}
    else if(word==="def"||word==="class"||!python&&word==="function"){decl=word==="class"?"type":"function";kind="keyword"}
    else if(keywords.has(word)||!python&&extraKeywords.has(word))kind="keyword";
    else if(/^(None|True|False|true|false|null|undefined|Ellipsis)$/.test(word))kind="literal";
    else if(/^(self|cls)$/.test(word))kind="self";
    else if(signature&&depth===signature&&["","(",",","*","/"].includes(previous))kind="param";
    else if(follows[0]==="(")kind="call";
    else if(/^[A-Z_][A-Z_0-9]+$/.test(word))kind="literal";
    else if(/^[A-Z]/.test(word)||types.has(word))kind="type";
    else if(previous===".")kind="property";
    else if(depth&&/^=(?!=)/.test(follows))kind="param";
    token(i+word.length,kind);continue
   }
   if("([{".includes(c)){
    depth++;
    if(pending&&c==="("){signature=depth;pending=false}
   }else if(")]}".includes(c)){
    if(depth===signature)signature=0;
    depth=Math.max(0,depth-1)
   }
   const part=rest.match(/^\s+|^[+*/%<>=!&|^~:@-]+/);
   token(i+(part?.[0].length||1),part&&!/\s/.test(c)?"operator":"")
  }
  return result
 })
}
function codeLine(tokens,u,side){
 const refs=u?.refs||[];
 return tokens.map(({value,kind})=>{
  const html=esc(value);
  if(!["comment","string","keyword","number","decorator","function"].includes(kind)&&/^[A-Za-z_]/.test(value)){
   const matches=refs.filter(x=>x.side===side&&x.name?.split(".").pop()===value&&!x.uncertain);
   if(uniq(matches.map(x=>x.path+":"+x.line)).length===1){
    const ref=matches[0];
    return btn("ref",html,JSON.stringify([u.id,refs.indexOf(ref)]),"ref "+(kind?"tok-"+kind:""),`title="Go to ${esc(ref.path)}:${ref.line}"`)
   }
  }
  return kind?`<span class="tok-${kind}">${html}</span>`:html
 }).join("")
}
function diffTokens(f){
 const tokens=new Map();
 for(const side of ["old","new"]){
  let rows=[];
  const flush=()=>{
   const runs=lexLines(rows.map(row=>row.text),/\.pyi?$/i.test(f.path));
   rows.forEach((row,i)=>tokens.set(row,runs[i]));
   rows=[]
  };
  for(const l of f.lines){
   if(l.op==="@"){flush();tokens.set(l,[{value:l.text,kind:""}])}
   else if(l[side]!=null)rows.push(l)
  }
  flush()
 }
 return tokens
}
