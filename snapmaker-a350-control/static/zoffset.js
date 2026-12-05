// Z-offset helpers (browser + node testable). Sign conventions verified against Snapmaker2-Controller source:
//  * M206 Z (home_offset, global, stored per toolhead type): logical = native + home_offset, so a MORE NEGATIVE
//    M206 Z puts the head physically HIGHER at the same commanded Z -> raises BOTH nozzles (T1 is relative to T0).
//  * M218 T1 Z (hotend_offset, T1 relative to T0): on T0->T1 change firmware does current_z += zdiff then moves
//    back to the old logical Z, i.e. head moves DOWN by Z. So a MORE NEGATIVE M218 T1 Z raises T1 only.
//  * Touchscreen live Z offset (per nozzle, -0.5..+2.0): positive = head moves up. Not settable by G-code.
(function(root){
const MAX_STEP=1.0, STEPS=[0.01,0.02,0.05];
const r3=v=>Math.round(v*1000)/1000;
function parseOffsets(txt){
  if(!txt) return null; const o={};
  let m=txt.match(/M206\b[^\n]*?\sZ\s*(-?[\d.]+)/); if(m) o.homeZ=+m[1];
  m=txt.match(/M218 T1\b[^\n]*?\sZ\s*(-?[\d.]+)/); if(m) o.t1Z=+m[1];
  if(o.t1Z==null){m=txt.match(/Hotend offsets:\s*\S+\s+-?[\d.]+,-?[\d.]+,(-?[\d.]+)/); if(m) o.t1Z=+m[1];}
  m=txt.match(/M851\s+Z\s*(-?[\d.]+)/); if(m) o.probeZ=+m[1];
  return (o.homeZ!=null||o.t1Z!=null)?o:null;
}
// raise>0 = move nozzle further from bed; raise<0 = closer. target: 'all' (M206, both nozzles) or 't1' (M218 T1)
function applyRaise(cur, target, raise){
  raise=+raise; if(!isFinite(raise)||raise===0) throw new Error('adjustment must be non-zero');
  if(Math.abs(raise)>MAX_STEP+1e-9) throw new Error('max ±'+MAX_STEP+' mm per apply');
  if(target==='all'){ if(cur.homeZ==null) throw new Error('M206 Z unknown'); return {homeZ:r3(cur.homeZ-raise)} }
  if(target==='t1'){ if(cur.t1Z==null) throw new Error('M218 T1 Z unknown'); return {t1Z:r3(cur.t1Z-raise)} }
  throw new Error('target must be all or t1');
}
function gcodeFor(v){ // only Z is sent, so X/Y offsets are untouched
  const out=[];
  if(v.homeZ!=null){ if(Math.abs(v.homeZ)>3) throw new Error('M206 Z out of safe range ±3'); out.push('M206 Z'+v.homeZ.toFixed(3)); }
  if(v.t1Z!=null){ if(v.t1Z<-5||v.t1Z>3) throw new Error('M218 T1 Z out of safe range -5..3'); out.push('M218 T1 Z'+v.t1Z.toFixed(3)); }
  return out.join('\n');
}
// Effective first-layer height change vs. session start (positive = further from bed)
function relRaise(start, cur){ return {t0:r3(start.homeZ-cur.homeZ), t1:r3((start.homeZ-cur.homeZ)+(start.t1Z-cur.t1Z))} }
const api={MAX_STEP,STEPS,parseOffsets,applyRaise,gcodeFor,relRaise};
if(typeof module!=='undefined')module.exports=api; else root.ZO=api;
})(this);
