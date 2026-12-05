// web_ui.h - phone control page served at "/" (stored in flash/PROGMEM)
#pragma once
#include <Arduino.h>

static const char INDEX_HTML[] PROGMEM = R"HTML(<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>TrackedBot</title>
<style>
:root{--bg:#0b0f14;--fg:#d8e6f0;--ac:#19c3ff;--warn:#ff3b3b;--ok:#2bd96b}
*{box-sizing:border-box;-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent}
html,body{margin:0;height:100%;background:var(--bg);color:var(--fg);font-family:system-ui,sans-serif;overflow:hidden;touch-action:none}
#wrap{display:flex;flex-direction:column;height:100%}
#bar{display:flex;gap:8px;align-items:center;padding:6px 8px;font-size:13px;background:#111821}
#bar .dot{width:10px;height:10px;border-radius:50%;background:var(--warn)}
#bar .dot.on{background:var(--ok)}
#bar button{background:#1c2733;color:var(--fg);border:1px solid #2b3a4a;border-radius:6px;padding:5px 10px;font-size:13px}
#bar button.sel{border-color:var(--ac);color:var(--ac)}
#vid{flex:0 0 auto;width:100%;max-height:42vh;object-fit:contain;background:#000}
#ctl{flex:1;display:flex;align-items:stretch;justify-content:space-between;padding:10px;gap:10px;min-height:0}
.trk{position:relative;width:26%;background:#141c26;border:1px solid #2b3a4a;border-radius:14px;touch-action:none}
.trk .mid{position:absolute;left:0;right:0;top:50%;border-top:1px dashed #39506a}
.knob{position:absolute;left:8%;width:84%;height:56px;margin-top:-28px;top:50%;border-radius:12px;background:var(--ac);opacity:.85}
#joy{position:relative;flex:1;max-width:min(60vw,46vh);aspect-ratio:1;align-self:center;border-radius:50%;background:#141c26;border:1px solid #2b3a4a;touch-action:none}
#joy .knob{width:28%;height:28%;left:50%;top:50%;margin:0;transform:translate(-50%,-50%);border-radius:50%}
#mid{display:flex;flex-direction:column;justify-content:center;align-items:center;gap:10px;flex:1}
#stop{width:min(36vw,160px);aspect-ratio:1;border-radius:50%;border:4px solid #fff3;background:var(--warn);color:#fff;font-size:26px;font-weight:800}
#stop:active{filter:brightness(1.3)}
#info{font:12px ui-monospace,monospace;text-align:center;opacity:.8;white-space:pre}
label{font-size:12px;opacity:.85}
.hide{display:none!important}
</style></head><body>
<div id="wrap">
 <div id="bar">
  <span class="dot" id="dot"></span><b>TrackedBot</b>
  <span style="flex:1"></span>
  <button id="mTank" class="sel">Tank</button><button id="mJoy">Joystick</button><button id="mCam">Cam</button>
 </div>
 <img id="vid" alt="camera">
 <div id="ctl">
  <div class="trk" id="tl"><div class="mid"></div><div class="knob"></div></div>
  <div id="mid">
   <div id="joy" class="hide"><div class="knob"></div></div>
   <button id="stop">STOP</button>
   <label>Speed <input id="gain" type="range" min="20" max="100" value="60"> <span id="gv">60</span>%</label>
   <div id="info">connecting…</div>
  </div>
  <div class="trk" id="tr"><div class="mid"></div><div class="knob"></div></div>
 </div>
</div>
<script>
const $=id=>document.getElementById(id);
let ws,mode='tank',L=0,R=0,X=0,Y=0,camOn=true,stopped=false;
const vid=$('vid'),streamURL='http://'+location.hostname+':81/stream';
function cam(on){camOn=on;vid.src=on?streamURL+'?t='+Date.now():'';vid.classList.toggle('hide',!on);$('mCam').classList.toggle('sel',on)}
cam(true);vid.onerror=()=>{if(camOn)setTimeout(()=>cam(true),2000)};
$('mCam').onclick=()=>cam(!camOn);
const gain=()=>$('gain').value/100;$('gain').oninput=()=>$('gv').textContent=$('gain').value;
function connect(){
 ws=new WebSocket('ws://'+location.host+'/ws');
 ws.onopen=()=>$('dot').classList.add('on');
 ws.onclose=()=>{$('dot').classList.remove('on');$('info').textContent='disconnected – retrying';setTimeout(connect,1000)};
 ws.onmessage=e=>{try{const s=JSON.parse(e.data);if(s.type!=='status')return;
  $('info').textContent=`L ${s.l.toFixed(2)} (${s.l_us}us)  R ${s.r.toFixed(2)} (${s.r_us}us)\n${s.failsafe?'FAILSAFE':'driving'}  rssi ${s.sta_rssi??'-'}  up ${Math.round(s.uptime_ms/1000)}s`}catch(_){}}
}
connect();
function send(o){if(ws&&ws.readyState===1)ws.send(JSON.stringify(o))}
// 10 Hz command stream doubles as keep-alive for the 500 ms failsafe
setInterval(()=>{const g=gain();if(stopped)return;
 if(mode==='tank')send({l:+(L*g).toFixed(3),r:+(R*g).toFixed(3)});
 else send({x:+(X*g).toFixed(3),y:+(Y*g).toFixed(3)});},100);
function slider(el,set){const k=el.querySelector('.knob');let pid=null;
 const upd=e=>{const b=el.getBoundingClientRect();let v=1-2*(e.clientY-b.top)/b.height;v=Math.max(-1,Math.min(1,v));k.style.top=((1-v)/2*100)+'%';set(v)};
 el.addEventListener('pointerdown',e=>{pid=e.pointerId;el.setPointerCapture(pid);stopped=false;upd(e)});
 el.addEventListener('pointermove',e=>{if(e.pointerId===pid)upd(e)});
 const rel=e=>{if(e.pointerId!==pid)return;pid=null;k.style.top='50%';set(0)};
 el.addEventListener('pointerup',rel);el.addEventListener('pointercancel',rel);
 return()=>{k.style.top='50%';set(0)}}
const rL=slider($('tl'),v=>L=v),rR=slider($('tr'),v=>R=v);
(function(){const el=$('joy'),k=el.querySelector('.knob');let pid=null;
 const upd=e=>{const b=el.getBoundingClientRect(),r=b.width/2;let dx=(e.clientX-b.left-r)/r,dy=(e.clientY-b.top-r)/r;const m=Math.hypot(dx,dy);if(m>1){dx/=m;dy/=m}
  k.style.left=(50+dx*50)+'%';k.style.top=(50+dy*50)+'%';X=dx;Y=-dy};
 el.addEventListener('pointerdown',e=>{pid=e.pointerId;el.setPointerCapture(pid);stopped=false;upd(e)});
 el.addEventListener('pointermove',e=>{if(e.pointerId===pid)upd(e)});
 const rel=e=>{if(e.pointerId!==pid)return;pid=null;k.style.left=k.style.top='50%';X=Y=0};
 el.addEventListener('pointerup',rel);el.addEventListener('pointercancel',rel);})();
function setMode(m){mode=m;const t=m==='tank';$('tl').classList.toggle('hide',!t);$('tr').classList.toggle('hide',!t);$('joy').classList.toggle('hide',t);
 $('mTank').classList.toggle('sel',t);$('mJoy').classList.toggle('sel',!t);L=R=X=Y=0;send({stop:true})}
$('mTank').onclick=()=>setMode('tank');$('mJoy').onclick=()=>setMode('joy');
$('stop').addEventListener('pointerdown',e=>{e.preventDefault();stopped=true;L=R=X=Y=0;rL();rR();send({stop:true});
 fetch('/api/stop').catch(()=>{});setTimeout(()=>stopped=false,600)});
document.addEventListener('visibilitychange',()=>{if(document.hidden){L=R=X=Y=0;send({stop:true})}});
</script></body></html>)HTML";

static const char UPDATE_HTML[] PROGMEM = R"HTML(<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TrackedBot update</title><style>body{font-family:system-ui;background:#0b0f14;color:#d8e6f0;padding:20px}</style></head><body>
<h2>TrackedBot firmware update</h2>
<p>Upload the compiled <code>tracked-bot.ino.bin</code>. Motors are held at neutral during the update.</p>
<form method="POST" action="/update" enctype="multipart/form-data"><input type="file" name="firmware" accept=".bin"> <input type="submit" value="Update"></form>
</body></html>)HTML";
