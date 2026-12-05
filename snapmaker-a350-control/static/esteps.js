// Pure helpers for extrude + E-steps calibration (browser + node testable)
(function(root){
const MIN_TEMP=170, MARK=120, PUSH=100;
function parseEsteps(txt){ // Snapmaker: "M92 X.. Y.. Z.. B.. Current E667.22, BACKUP SINGLE E212.21, BACKUP DUAL E667.22"
  if(!txt) return null;
  let m=txt.match(/Current E\s*([\d.]+)/i);
  const r={};
  if(m) r.current=+m[1];
  else { m=txt.match(/M92\b[^\n]*?\sE\s*([\d.]+)/); if(m) r.current=+m[1]; }
  const s=txt.match(/BACKUP SINGLE E\s*([\d.]+)/i), d=txt.match(/BACKUP DUAL E\s*([\d.]+)/i);
  if(s) r.single=+s[1]; if(d) r.dual=+d[1];
  const t=[...txt.matchAll(/M92 T(\d) E([\d.]+)/g)]; if(t.length) r.perTool=Object.fromEntries(t.map(x=>[x[1],+x[2]]));
  return r.current!=null?r:null;
}
function parseTemps(txt){const o={};for(const m of (txt||'').matchAll(/\b(T\d?|B):\s*([\d.]+)\s*\/\s*([\d.]+)/g))o[m[1]]={cur:+m[2],target:+m[3]};return o}
function calcEsteps(current, remaining, mark=MARK, pushed=PUSH){
  current=+current; remaining=+remaining;
  if(!(current>0)) throw new Error('current E-steps unknown');
  if(!isFinite(remaining)||remaining<0||remaining>=mark) throw new Error('remaining must be 0..'+(mark-1)+' mm');
  const actual=mark-remaining;
  if(actual<=0) throw new Error('nothing extruded');
  const nw=current*pushed/actual;
  return {actual:+actual.toFixed(2), newSteps:+nw.toFixed(2), pctChange:+((nw/current-1)*100).toFixed(2)};
}
function extrudeGcode(tool, len, feed, retract){
  tool=+tool; len=+len; feed=+feed;
  if(![0,1].includes(tool)) throw new Error('tool must be 0 or 1');
  if(!(len>0)||len>500) throw new Error('length must be 0-500 mm');
  if(!(feed>0)||feed>1200) throw new Error('feedrate must be 1-1200 mm/min');
  return `T${tool}\nM83\nG1 E${retract?'-':''}${len} F${feed}\nM82`;
}
function validEsteps(v){v=+v;return v>=100&&v<=2000}
function normalizeEsteps(v){
  v=+v;
  if(!validEsteps(v)) throw new Error('E-steps must be 100–2000');
  return +v.toFixed(2);
}
function eStepsGcode(tool, v){
  tool=+tool;
  if(![0,1].includes(tool)) throw new Error('tool must be 0 or 1');
  return `M92 T${tool} E${normalizeEsteps(v)}`;
}
const api={MIN_TEMP,MARK,PUSH,parseEsteps,parseTemps,calcEsteps,extrudeGcode,validEsteps,normalizeEsteps,eStepsGcode};
if(typeof module!=='undefined')module.exports=api; else root.ES=api;
})(this);
