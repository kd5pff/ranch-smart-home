// UI glue for the Bed mesh heatmap and Dual-head XY offset cards. Uses page globals: $, g, post, log, confirmDo, busy, eSave.
// Nothing here sends anything to the printer except through buttons that open a confirm dialog (or read-only M420 V / M218).
(function(){
const head=()=>window.lastJ||{};
const isDual=()=>/dual/i.test(head().toolHead||'');
const knownHead=()=>!!(head().headKind&&head().headKind!=='Unknown');
const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));

/* ---------------- Bed mesh ---------------- */
function drawMesh(grid,st){
  const cv=$('meshcv'),ctx=cv.getContext('2d'),ny=grid.length,nx=grid[0].length;
  const sx=Math.max(50,+$('msx').value||250),sy=Math.max(50,+$('msy').value||270);
  const W=460,pad=34,gw=W-pad-8,gh=Math.round(gw*sy/sx);cv.width=W;cv.height=gh+pad+34;
  ctx.fillStyle='#0d1117';ctx.fillRect(0,0,cv.width,cv.height);
  const cw=gw/nx,ch=gh/ny,rng=st.range||1e-9;
  ctx.textAlign='center';ctx.textBaseline='middle';
  for(let y=0;y<ny;y++)for(let x=0;x<nx;x++){
    const v=grid[y][x],px=pad+x*cw,py=8+(ny-1-y)*ch; // y=0 (front) at the bottom
    ctx.fillStyle=MT.color((v-st.min)/rng);ctx.fillRect(px,py,cw-1,ch-1);
    const rel=v-st.mean;ctx.fillStyle='#0b0f14';ctx.font=(nx>7?9:11)+'px ui-monospace,monospace';
    ctx.fillText((rel>=0?'+':'')+rel.toFixed(nx>7?2:3),px+cw/2,py+ch/2);
    if((x===st.pmax[0]&&y===st.pmax[1])||(x===st.pmin[0]&&y===st.pmin[1])){ctx.strokeStyle='#fff';ctx.lineWidth=2;ctx.strokeRect(px+1,py+1,cw-3,ch-3)}
  }
  ctx.fillStyle='#8b949e';ctx.font='11px system-ui';ctx.textAlign='center';
  ctx.fillText('Left',pad+12,8+gh+10);ctx.fillText('Right',pad+gw-14,8+gh+10);ctx.fillText('X →',pad+gw/2,8+gh+10);
  ctx.save();ctx.translate(12,8+gh/2);ctx.rotate(-Math.PI/2);ctx.fillText('Front ← Y → Back',0,0);ctx.restore();
  const ly=8+gh+20,lw=gw;for(let i=0;i<lw;i++){ctx.fillStyle=MT.color(i/lw);ctx.fillRect(pad+i,ly,1,10)}
  ctx.fillStyle='#8b949e';ctx.textAlign='left';ctx.fillText('low '+(st.min-st.mean).toFixed(3),pad,ly+22);ctx.textAlign='right';ctx.fillText('high +'+(st.max-st.mean).toFixed(3)+' (vs mean, mm)',pad+gw,ly+22);
}
function meshShow(text,src){
  const out=$('meshout'),r=MT.parseMesh(text);
  if(!r||r.error){out.innerHTML='<span style="color:var(--bad)">'+esc(r?r.error:'no text')+'</span>';$('meshcv').style.display='none';return false}
  const st=MT.stats(r.grid),sx=+$('msx').value||250,sy=+$('msy').value||270,fit=MT.fitPlane(r.grid,sx,sy);
  $('meshcv').style.display='block';drawMesh(r.grid,st);
  const L=[`${r.nx}×${r.ny} mesh from ${src}. Min ${st.min.toFixed(3)}, max ${st.max.toFixed(3)}, <b>range ${st.range.toFixed(3)} mm</b>, mean ${st.mean.toFixed(3)}.`];
  if(st.allDefault)L.push('<span style="color:var(--warn)">Every value equals the firmware placeholder (9 or 75) — no mesh has been probed yet.</span>');
  MT.describe(st,fit).forEach(x=>L.push(esc(x)));
  L.push('<span class=mut>Reading: bigger mesh value = bed surface higher at that point (standard Marlin convention; not confirmed for the Snapmaker moving-bed Z). Corner heights assume the mesh spans the X/Y mm entered above — the firmware span constants were not found, so those two numbers are assumptions; the slope per 100 mm is span-independent.</span>');
  out.innerHTML=L.join('<br>');return true;
}
async function meshRead(){const j=await post('/api/gcode',{code:'M420 V'});if(!j)return;if(j.ok===false&&!j.text)return;meshShow(j.text,'printer (M420 V)')}
function meshParse(){meshShow($('meshpaste').value,'pasted text')}
function meshSample(){$('meshpaste').value=MT.SAMPLE;meshParse()}
function meshGate(){
  const b=$('meshprobe'),n=$('meshnote');if(!b)return;
  let ok=true,msg='';
  if(!knownHead()){ok=false;msg='Toolhead unknown — connect to the printer first.'}
  else if(isDual()){ok=false;msg='Auto-probe is disabled: the firmware only runs G1029 A with the single-extruder head (it answers “cannot do auto leveling without 3DP” on the dual head). Level the dual head from the touchscreen, then use “Read existing mesh” here.'}
  else if(head().headKind!=='3D Printer'){ok=false;msg='Needs the 3D-printing head.'}
  else if(busy()){ok=false;msg='Printer is busy.'}
  b.disabled=!ok;n.textContent=msg;
}
function meshProbe(){
  meshGate();if($('meshprobe').disabled)return;
  confirmDo('Run auto-level probing? Sends G1029 A: the printer homes (G28), then probes the whole grid with the bed and head moving for a few minutes. Clear the bed first. Only for the single-extruder head.',async()=>{
    log('G1029 A started — if this request times out, wait for the printer to finish, then press “Read existing mesh”.');
    const j=await g('G1029 A');if(j&&j.ok)await meshRead();});
}

/* ---------------- Dual-head XY offset ---------------- */
let vGen=null,vCur=null;
const val=id=>$(id).value;
function vOpts(){return {t0:val('vt0'),t1:val('vt1'),bed:val('vbed'),step:val('vstep'),layer:val('vlayer'),speed:val('vspeed'),cx:val('vcx'),cy:val('vcy')}}
function vDraw(r){
  const S=r.segments,xs=S.flatMap(s=>[s.x1,s.x2]),ys=S.flatMap(s=>[s.y1,s.y2]),m=9,x0=Math.min(...xs)-m,x1=Math.max(...xs)+m,y0=Math.min(...ys)-m,y1=Math.max(...ys)+m;
  const Y=y=>(y1-y).toFixed(2),p=[];
  S.forEach(s=>{if(s.blk==='purge')return;p.push(`<line x1="${s.x1.toFixed(2)}" y1="${Y(s.y1)}" x2="${s.x2.toFixed(2)}" y2="${Y(s.y2)}" stroke="${s.tool?'#f0883e':'#58a6ff'}" stroke-width="0.45"/>`)});
  S.filter(s=>s.tool===0&&s.blk==='X').forEach(s=>p.push(`<text x="${s.x1}" y="${Y(Math.min(...S.filter(q=>q.blk==='X'&&q.tool===0).map(q=>q.y1))-2)}" font-size="1.8" fill="#8b949e" text-anchor="middle">${s.i}</text>`));
  S.filter(s=>s.tool===0&&s.blk==='Y').forEach(s=>p.push(`<text x="${Math.min(...S.filter(q=>q.blk==='Y'&&q.tool===0).map(q=>q.x1))-2}" y="${Y(s.y1-0.5)}" font-size="1.8" fill="#8b949e" text-anchor="end">${s.i}</text>`));
  S.filter(s=>s.blk==='purge').forEach(s=>p.push(`<line x1="${s.x1}" y1="${Y(s.y1)}" x2="${s.x2}" y2="${Y(s.y2)}" stroke="${s.tool?'#f0883e':'#58a6ff'}" stroke-width="0.4" stroke-dasharray="1.5 1"/>`));
  $('vprev').innerHTML=`<svg viewBox="0 0 ${(x1-x0).toFixed(1)} ${(y1-y0).toFixed(1)}" style="width:100%;background:#0d1117;border:1px solid var(--line);border-radius:10px"><g transform="translate(${-x0.toFixed(2)} 0)">${p.join('')}</g></svg><div class="mut"><span style="color:#58a6ff">■</span> T0 reference (lower / left halves) <span style="color:#f0883e">■</span> T1 stepped (upper / right halves). X block on top: index 0 = left. Y block below: index 0 = front. Numbers are the indexes to enter.</div>`;
}
function vGenerate(){
  let r;try{r=OT.generate(vOpts())}catch(e){vGen=null;$('vmsg').innerHTML='<span style="color:var(--bad)">'+esc(e.message)+'</span>';return}
  const v=OT.validate(r.gcode);vGen=v.ok?r:null;$('vgc').value=r.gcode;vDraw(r);
  $('vmsg').innerHTML=(v.ok?'<span style="color:var(--ok)">G-code passes checks</span>':'<span style="color:var(--bad)">FAILED: '+esc(v.errors.slice(0,3).join('; '))+'</span>')+
    ` — ${v.lines} lines, X ${v.bbox.minX}–${v.bbox.maxX}, Y ${v.bbox.minY}–${v.bbox.maxY} (bed 320×350), max Z ${v.bbox.maxZ}, ~${v.filament} mm filament, nozzles ${r.opts.t0}/${r.opts.t1} °C, bed ${r.opts.bed} °C.`+(v.warnings.length?' Warnings: '+esc(v.warnings.join('; ')):'');
  vCalc();
}
function vDownload(){if(!vGen)return log('generate valid G-code first');const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([vGen.gcode],{type:'text/plain'}));a.download=`snapmaker-xy-vernier-${vGen.opts.step}.gcode`;document.body.append(a);a.click();a.remove()}
function vUpload(){
  if(!vGen)return log('generate valid G-code first');if(isDual()===false&&knownHead())return log('needs the dual-extruder head');if(busy())return log('printer is busy');
  const o=vGen.opts;
  confirmDo(`Upload this vernier G-code to the printer? It will NOT start by itself. When you start it, both nozzles heat (${o.t0}/${o.t1} °C, bed ${o.bed} °C), the printer homes and prints at about X ${o.cx-40}–${o.cx+40}, Y ${o.cy-70}–${o.cy+35}. Load filament in both extruders and clear the bed first.`,async()=>{
    const fd=new FormData();fd.append('file',new File([vGen.gcode],`xy-vernier-${o.step}.gcode`,{type:'text/plain'}));fd.append('start','0');log('uploading vernier G-code…');
    try{const j=await (await fetch('/api/upload',{method:'POST',body:fd})).json();log('upload: '+(j.ok?'ok — start it with “Start loaded file” or the touchscreen':'FAIL '+(j.error||'')))}catch(e){log('upload error '+e)}});
}
async function vRead(){const j=await post('/api/gcode',{code:'M218'});const o=OT.parseHotendOffset(j&&j.text);if(!o)return log('could not parse hotend offsets from M218');vCur=o;$('vcur').textContent=`T1: X ${o.x}, Y ${o.y}${o.z!=null?', Z '+o.z:''}`;vCalc()}
function vCalc(){
  const step=+val('vstep'),out=[],cmd={x:null,y:null};
  for(const ax of ['x','y']){const v=val('vb'+ax);if(v==='')continue;
    try{const c=OT.correct(vCur||{},ax,v,step);cmd[ax]=c.value;out.push(`${ax.toUpperCase()}: index ${v} → T1 line was commanded ${c.d>0?'+':''}${c.d} mm → new ${ax.toUpperCase()} offset <b>${c.value}</b> (was ${vCur[ax]}, change ${c.delta>0?'+':''}${c.delta})`)}
    catch(e){out.push(`<span style="color:var(--bad)">${ax.toUpperCase()}: ${esc(e.message)}</span>`)}}
  $('vres').innerHTML=out.join('<br>')||'Enter the best-aligned index for X and/or Y.';vCmd=(cmd.x!=null||cmd.y!=null)?OT.m218(cmd.x,cmd.y):null;
}
let vCmd=null;
function vApply(){
  vCalc();if(!vCmd)return log('no valid correction to apply');if(knownHead()&&!isDual())return log('needs the dual-extruder head');if(busy())return log('printer is busy');
  confirmDo(`Send ${vCmd}? (current ${vCur?`X ${vCur.x}, Y ${vCur.y}`:'?'}). Not saved permanently until you press Save M500.`,async()=>{await g(vCmd);vRead()});
}
function init(){
  if(!$('mesh'))return;
  $('meshbtn1').onclick=meshRead;$('meshprobe').onclick=meshProbe;$('meshbtn2').onclick=meshParse;$('meshbtn3').onclick=meshSample;
  $('vread').onclick=vRead;$('vgen').onclick=vGenerate;$('vdl').onclick=vDownload;$('vup').onclick=vUpload;$('vapply').onclick=vApply;$('vsave').onclick=eSave;
  ['vbx','vby','vstep'].forEach(i=>$(i).addEventListener('input',vCalc));
  setInterval(meshGate,2000);meshGate();
}
window.CT={meshShow,vGenerate,vCalc};
init();
})();
