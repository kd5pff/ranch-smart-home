#pragma once
// Web UI. Dark Ranch style: black, brass, green. The Track List is built in the
// browser from GET /api/tracks (tracks.h, generated from sounds-v2/tracks.json).
const char PAGE[] PROGMEM = R"HTML(<!doctype html>
<html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Driveway chime</title>
<style>
:root{--bg:#000;--panel:#0a0a08;--line:#3a2f1a;--txt:#e9e2cf;--dim:#9a8f74;--brass:#b5893b;--brass2:#d9ad5c;--green:#49d18a;--green2:#2f7d55;--red:#e0503a;--amber:#e6a23c}
*{box-sizing:border-box}
body{background:var(--bg);color:var(--txt);font-family:"Segoe UI",system-ui,Arial,sans-serif;margin:0;padding:3vh 4vw}
h1{font-weight:300;letter-spacing:.3em;font-size:1.25rem;text-transform:uppercase;color:var(--brass2);margin:.2rem 0 1rem}
h1 small{font-size:.7rem;letter-spacing:.15em;color:var(--dim);margin-left:.6rem}
h2{font-weight:400;letter-spacing:.2em;font-size:.9rem;text-transform:uppercase;color:var(--brass);margin:0 0 .6rem}
.wrap{display:flex;flex-wrap:wrap;gap:1rem;align-items:flex-start}
.c{border:1px solid var(--line);border-top:2px solid var(--brass);background:var(--panel);padding:1rem;max-width:34rem;flex:1 1 22rem}
.c.wide{max-width:60rem;flex-basis:100%}
table{border-collapse:collapse;width:100%}td,th{padding:.3rem .4rem;border-bottom:1px solid #1c1810;font-size:.9rem;text-align:left;vertical-align:middle}
th{color:var(--brass);font-weight:400;font-size:.75rem;letter-spacing:.12em;text-transform:uppercase}
#t td:first-child{color:var(--dim)}
button,input,label{font:inherit}input[type=number],input[type=text]{font-size:1.05rem;padding:.45rem;background:#000;color:var(--txt);border:1px solid var(--line);width:6rem}
input[type=range]{width:100%;accent-color:var(--brass)}input[type=checkbox]{accent-color:var(--green)}
button{font-size:1.1rem;padding:.65rem 1.1rem;margin:.4rem .4rem 0 0;background:#14110a;color:var(--brass2);border:1px solid var(--brass);cursor:pointer}
button:hover{background:#221b0e}
button.go{color:#000;background:var(--green);border-color:var(--green)}
button.warn{background:#2a0e0a;color:#f3b3a8;border-color:var(--red)}
button.sm{font-size:.85rem;padding:.3rem .7rem;margin:0}
#msg{margin-top:.7rem;min-height:1.3rem;color:var(--dim)}a{color:var(--brass2)}
.on{color:var(--green)}.busy{color:var(--amber)}
.row{margin:.5rem 0}label{color:var(--dim);margin-right:.6rem}
.num{font-family:Consolas,monospace;color:var(--brass2);white-space:nowrap}
.nws{font-family:Consolas,monospace;font-size:.8rem;color:var(--dim)}
.tag{display:inline-block;font-size:.7rem;letter-spacing:.08em;text-transform:uppercase;padding:.1rem .45rem;border-radius:2px;border:1px solid}
.k-warning{color:#fff;background:#8a1f12;border-color:var(--red)}
.k-watch{color:#000;background:var(--amber);border-color:var(--amber)}
.k-advisory{color:#000;background:#c9b458;border-color:#c9b458}
.k-chime{color:#000;background:var(--brass);border-color:var(--brass)}
.k-other{color:var(--green);background:transparent;border-color:var(--green2)}
tr.playing td{background:#10170f}
.desc{color:var(--dim);font-size:.78rem}
@media(max-width:640px){.hide-s{display:none}}
</style></head><body>
<h1>Driveway chime <small id=fwv></small></h1>
<div class=wrap>
<div class=c><h2>Status</h2><table id=t></table></div>
<div class=c><h2>Controls</h2>
  <div class=row><label>Volume <span id=voln></span> / 30</label>
    <input id=vol type=range min=0 max=30 step=1></div>
  <div class=row><label>Driveway track</label><input id=trk type=number min=1 max=255 value=1></div>
  <div class=row><label>Cooldown (s)</label><input id=cd type=number min=0 max=600 value=10></div>
  <button id=play class=go>Play test chime</button>
  <button id=stop class=warn>Stop</button>
  <button id=save>Save settings</button>
  <div id=msg></div>
</div>
<div class="c wide"><h2>Track list</h2>
  <table><thead><tr><th>#</th><th>Name</th><th>NWS alert</th><th>Kind</th><th class=hide-s>File</th><th></th></tr></thead>
  <tbody id=tl><tr><td colspan=6 class=desc>Loading…</td></tr></tbody></table>
  <p class=desc>Number = file on the DY-SV17F (00001.mp3 = track 1). Play buttons call <code>/api/play?track=N</code> and ignore the driveway cooldown.</p>
</div>
</div>
<p><a href="/api/status">/api/status</a> · <a href="/api/tracks">/api/tracks</a></p>
<script>
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const rows=[
  ["fw","Firmware"],["ip","IP"],["rssi","RSSI (dBm)"],["uptime_s","Uptime (s)"],
  ["uart","UART path"],["volume","Volume"],["track","Driveway track"],
  ["playing","Playing"],["last_track","Last track played"],["busy_raw","BUSY pin (CON3)"],
  ["cooldown_remaining_s","Cooldown left (s)"],["last_reason","Last play reason"],
  ["last_ago_s","Last play (s ago)"],["mqtt","MQTT"],["alerts","Weather auto-alerts"]
];
function setMsg(t){$('msg').textContent=t||'';}
let lastTrack=0,playing=false;
async function poll(){
  try{
    const j=await (await fetch('/api/status',{cache:'no-store'})).json();
    $('fwv').textContent=j.fw||'';
    $('t').innerHTML=rows.filter(([k])=>k in j).map(([k,l])=>{
      let v=j[k]; if(v===-1)v='never';
      const cls=(k==='playing'&&j.playing)?'busy':(k==='mqtt'&&v==='connected')?'on':'';
      return `<tr><td>${l}</td><td class="${cls}">${esc(v)}</td></tr>`;
    }).join('');
    if(document.activeElement!==$('vol')){$('vol').value=j.volume;$('voln').textContent=j.volume;}
    if(document.activeElement!==$('trk')) $('trk').value=j.track;
    if(document.activeElement!==$('cd')) $('cd').value=j.cooldown_s;
    lastTrack=j.last_track||0; playing=!!j.playing;
    document.querySelectorAll('#tl tr[data-n]').forEach(r=>r.classList.toggle('playing',playing&&+r.dataset.n===lastTrack));
  }catch(e){}
}
async function post(path,body){
  const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body,cache:'no-store'});
  const t=await r.text(); setMsg(r.ok?'OK':`${r.status}: ${t}`); poll();
}
function playTrack(n){setMsg('Playing track '+n+'…');post('/api/play','track='+n+'&reason=web');}
async function loadTracks(){
  try{
    const list=await (await fetch('/api/tracks',{cache:'no-store'})).json();
    $('tl').innerHTML=list.map(t=>`<tr data-n="${t.n}">
      <td class=num>${t.n}</td>
      <td>${esc(t.name)}<div class=desc>${esc(t.desc)}</div></td>
      <td class=nws>${t.nws?esc(t.nws):'—'}</td>
      <td><span class="tag k-${esc(t.kind)}">${esc(t.kind)}</span></td>
      <td class="num hide-s">${esc(t.f)}</td>
      <td><button class=sm onclick="playTrack(${+t.n})">Play</button></td></tr>`).join('');
  }catch(e){$('tl').innerHTML='<tr><td colspan=6>Could not load /api/tracks</td></tr>';}
}
$('play').onclick=()=>post('/api/play','track='+encodeURIComponent($('trk').value)+'&reason=web');
$('stop').onclick=()=>post('/api/stop','');
$('save').onclick=()=>{
  const q='volume='+$('vol').value+'&track='+$('trk').value+'&cooldown_s='+$('cd').value;
  post('/api/cfg',q);
};
$('vol').oninput=()=>{$('voln').textContent=$('vol').value};
$('vol').onchange=()=>post('/api/volume','v='+$('vol').value);
loadTracks(); poll(); setInterval(poll,2000);
</script></body></html>
)HTML";
