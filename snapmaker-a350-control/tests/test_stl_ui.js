// DOM-level UI tests without a browser session or printer connection.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
class Element {
  constructor() { this.children=[]; this.style={}; this.handlers={}; this.classList={add(){},remove(){}}; this.files=[]; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children=items; }
  setAttribute(key,value) { this[key]=value; }
  addEventListener(event,fn) { this.handlers[event]=fn; }
  querySelectorAll(tag) { return this.children.flatMap(c => [c, ...c.querySelectorAll(tag)]).filter(c => c.tag === tag); }
}
const ids = Object.fromEntries(['drop','picker','upload','refresh','status','progress','list','count'].map(id => ['stl-'+id,new Element()]));
let stored=[], requests=[], progressCalls=0;
const reply = (ok,data) => ({ok,json:async()=>data});
const context = {
  document:{getElementById:id=>ids[id],createElement:tag=>{const e=new Element();e.tag=tag;return e;}},
  window:{confirm:()=>true,addEventListener(){}}, Intl, Date,
  fetch:async(url,options={})=>{
    requests.push([url,options.method||'GET']);
    if(options.method==='DELETE') {stored=stored.filter(f=>!url.endsWith(f.id));return reply(true,{ok:true});}
    return reply(true,{ok:true,files:stored});
  },
  FormData:class {append(key,file){this.file=file;}},
  XMLHttpRequest:class {
    constructor(){this.upload={};}
    open(method,url){assert.equal(url,'/api/stl');requests.push([url,method]);}
    setRequestHeader(name,value){assert.equal(name,'X-Staging-Request');assert.equal(value,'1');}
    send(form){
      const file={id:'a'.repeat(32)+'--'+form.file.name,name:form.file.name,size:form.file.size,uploaded_at:'2026-11-06T02:00:00+00:00'};
      stored.push(file);progressCalls++;this.upload.onprogress({lengthComputable:true,loaded:100,total:100});
      this.status=201;this.responseText=JSON.stringify({ok:true,file});this.onload();
    }
  }
};
const flush = () => new Promise(resolve=>setImmediate(resolve));
(async()=>{
  vm.runInNewContext(fs.readFileSync('static/stl.js','utf8'),context);
  await flush(); assert.match(ids['stl-count'].textContent,/No staged models/);
  ids['stl-picker'].files=[{name:'bad.gcode',size:12}];await ids['stl-upload'].onclick();
  assert.match(ids['stl-status'].textContent,/only .stl/);assert.equal(stored.length,0);
  ids['stl-picker'].files=[{name:'large.stl',size:51*1024*1024}];await ids['stl-upload'].onclick();
  assert.match(ids['stl-status'].textContent,/no larger than 50 MiB/);
  ids['stl-picker'].files=[{name:'cube.stl',size:134},{name:'other.stl',size:200}];
  ids['stl-picker'].onchange();assert.match(ids['stl-status'].textContent,/2 file/);
  await ids['stl-upload'].onclick();assert.equal(stored.length,2);assert.equal(progressCalls,2);
  assert.match(ids['stl-status'].textContent,/2 models staged locally/);
  assert.match(ids['stl-count'].textContent,/2 staged models/);
  const row=ids['stl-list'].children[0];assert.match(row.children[0].children[1].textContent,/America\/Chicago/);
  assert.equal(row.children[1].download,'cube.stl');assert.equal(ids['stl-picker'].disabled,false);
  await row.children[2].onclick();assert.equal(stored.length,1);
  ids['stl-drop'].handlers.drop({dataTransfer:{files:[{name:'dropped.stl',size:150}]}});
  await flush();assert.equal(stored.length,2);assert.equal(progressCalls,3);
  assert.ok(requests.every(([url])=>url.startsWith('/api/stl')));
  console.log('STL UI: picker, drag/drop, validation, progress, list, download, delete passed; staging endpoints only');
})().catch(error=>{console.error(error);process.exit(1);});
