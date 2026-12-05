#pragma once
// /gate status + hold-to-open page. No token. LAN IP allow-list is enforced on /api/trigger.
const char GATE_PAGE[] PROGMEM = R"HTML(<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="dark">
<meta name="robots" content="noindex,nofollow">
<title>gate-1.0.2</title>
<style>
:root{color-scheme:dark;--bg:#10120e;--bg-2:#191c14;--bg-3:#22261b;--ink:#f4f0e6;--muted:#cfc6b6;--brass:#e4c79a;--brass-line:rgba(228,199,154,.45);--green:#d7f0a8;--green-ink:#10200a;--moss:#8eae62;--danger:#f0b5a6;--shadow:0 16px 40px rgba(0,0,0,.28);--sans:"Segoe UI",Candara,"Trebuchet MS",sans-serif;--mono:"Cascadia Mono","Cascadia Code",Consolas,"Courier New",monospace}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%}
body{font-family:var(--sans);color:var(--ink);background-color:var(--bg);background-image:radial-gradient(rgba(228,199,154,.14) 1px,transparent 1px),linear-gradient(180deg,rgba(142,174,98,.05),transparent 28%);background-size:18px 18px,100% 100%;line-height:1.45;padding:28px 20px 32px}
.wrap{max-width:34rem;margin:0 auto}
.eyebrow{margin:0;letter-spacing:.16em;text-transform:uppercase;font-size:.78rem;color:var(--muted)}
h1{margin:4px 0 0;font-size:1.7rem;font-weight:620;letter-spacing:.12em;text-transform:uppercase}
.sub{margin:4px 0 18px;letter-spacing:.08em;text-transform:uppercase;font-size:.82rem;color:var(--muted)}
.panel{background:rgba(25,28,20,.94);border:1px solid var(--brass-line);box-shadow:var(--shadow);position:relative;padding:16px;margin:0 0 14px}
.tick{position:absolute;width:12px;height:12px;border-color:var(--moss);border-style:solid;pointer-events:none}
.tick-nw{top:5px;left:5px;border-width:1px 0 0 1px}
.tick-ne{top:5px;right:5px;border-width:1px 1px 0 0}
.tick-sw{bottom:5px;left:5px;border-width:0 0 1px 1px}
.tick-se{bottom:5px;right:5px;border-width:0 1px 1px 0}
#go{position:relative;display:block;width:100%;overflow:hidden;background:var(--bg-3);color:var(--ink);border:1px solid var(--brass);border-radius:2px;padding:28px 16px;font:inherit;font-size:1.25rem;font-weight:650;letter-spacing:.12em;text-transform:uppercase;cursor:pointer;touch-action:none;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none}
#go .fill{position:absolute;left:0;top:0;bottom:0;width:0;background:var(--green);z-index:0;pointer-events:none}
#go .label{position:relative;z-index:1}
#go.holding{border-color:var(--green)}
#go.armed .label{color:var(--green-ink)}
#go:disabled{opacity:.45;cursor:not-allowed;border-color:var(--brass-line)}
#go:focus-visible{outline:2px solid var(--ink);outline-offset:2px}
#msg{margin:.8rem 0 0;min-height:1.3rem;color:var(--muted);font-family:var(--mono);font-size:.86rem}
#msg.ok{color:var(--green)}
#msg.err{color:var(--danger)}
table{border-collapse:collapse;width:100%}
td{padding:8px 10px;border-bottom:1px solid var(--brass-line);font-size:.9rem;vertical-align:top}
td:first-child{color:var(--brass);font-size:.78rem;letter-spacing:.08em;text-transform:uppercase;font-weight:600;width:48%}
td.on{color:var(--danger)}
.footer{margin:8px 0 0;font-size:.85rem;color:var(--muted)}
a{color:var(--brass)}
</style></head><body>
<div class="wrap">
<p class="eyebrow">Ranch · RANCH</p>
<h1>Gate</h1>
<p class="sub">gate-1.0.2</p>
<div class="panel">
<span class="tick tick-nw"></span><span class="tick tick-ne"></span><span class="tick tick-sw"></span><span class="tick tick-se"></span>
<button id="go" type="button" aria-describedby="msg"><span class="fill" id="fill"></span><span class="label" id="lab">Hold to pulse</span></button>
<div id="msg">Hold the button for 2 seconds to pulse the gate.</div>
</div>
<div class="panel">
<span class="tick tick-nw"></span><span class="tick tick-ne"></span><span class="tick tick-sw"></span><span class="tick tick-se"></span>
<table id="t"></table>
</div>
<p class="footer"><a href="/api/status">/api/status</a></p>
</div>
<script>
const HOLD_MS=2000;
const rows=[["fw","Firmware"],["gate_state","Gate"],["uptime_s","Uptime (s)"],["ip","IP"],["rssi","RSSI (dBm)"],["ready","Ready"],
["relay_on","Relay on"],["relay_pin","Relay pin"],["cooldown_remaining_s","Cooldown left (s)"],["trigger_count","Triggers"],
["last_trigger_ago_s","Last trigger (s ago)"],["last_trigger_ip","Last trigger from"],["last_trigger_source","Trigger source"],["last_off_reason","Last off reason"],
["reset_reason","Last reset"]];
const btn=document.getElementById('go'), fill=document.getElementById('fill'), lab=document.getElementById('lab'), msg=document.getElementById('msg');
let t0=0, holding=false, raf=0, fired=false, pid=null, busy=false, gateState='';
function idleLabel(){return gateState==='not_closed'?'Hold to close':gateState==='closed'?'Hold to open':'Hold to pulse';}
function firingLabel(){return gateState==='not_closed'?'Closing…':gateState==='closed'?'Opening…':'Pulsing…';}
function idleHint(){return gateState==='not_closed'?'Hold the button for 2 seconds to close the gate.':gateState==='closed'?'Hold the button for 2 seconds to open the gate.':'Hold the button for 2 seconds to pulse the gate.';}
function setMsg(t,k){msg.textContent=t;msg.className=k||'';}
function cancelHold(){holding=false;if(raf)cancelAnimationFrame(raf);raf=0;pid=null;if(!fired){fill.style.width='0';btn.classList.remove('holding','armed');}}
function tick(){if(!holding||fired)return;const p=Math.min(1,(performance.now()-t0)/HOLD_MS);fill.style.width=(p*100)+'%';if(p>=1){fire();return;}raf=requestAnimationFrame(tick);}
async function fire(){if(fired||busy)return;fired=true;holding=false;busy=true;btn.classList.add('armed');fill.style.width='100%';lab.textContent=firingLabel();setMsg('Sending…');
try{const r=await fetch('/api/trigger',{method:'POST',cache:'no-store'});const j=await r.json();
if(r.ok){setMsg('Pulsed ('+j.pulse_ms+' ms). Cooldown '+j.cooldown_s+' s.','ok');}
else{setMsg(r.status+': '+j.error+(j.retry_after_s?' — retry in '+j.retry_after_s+' s':''),'err');}
}catch(e){setMsg('Request failed','err');}
lab.textContent=idleLabel();btn.classList.remove('holding','armed');fill.style.width='0';fired=false;busy=false;poll();}
function down(e){if(e.button!=null&&e.button!==0)return;e.preventDefault();if(btn.disabled||busy||holding)return;
try{btn.setPointerCapture(e.pointerId);}catch(_){}
pid=e.pointerId;holding=true;fired=false;t0=performance.now();btn.classList.add('holding');lab.textContent=idleLabel();setMsg('Keep holding…');raf=requestAnimationFrame(tick);}
function up(e){if(pid!=null&&e.pointerId!==pid)return;if(holding&&!fired){setMsg('Released early — hold for 2 seconds.');cancelHold();}}
btn.addEventListener('pointerdown',down);
btn.addEventListener('pointerup',up);
btn.addEventListener('pointercancel',()=>{if(holding&&!fired){setMsg('Hold canceled.');cancelHold();}});
btn.addEventListener('lostpointercapture',()=>{if(holding&&!fired){setMsg('Hold canceled.');cancelHold();}});
btn.addEventListener('contextmenu',e=>e.preventDefault());
async function poll(){try{const j=await (await fetch('/api/status',{cache:'no-store'})).json();
if(j.gate_state)gateState=j.gate_state;
const o=j.opto||{};j.opto_txt=(o.active?'ACTIVE':'idle')+(o.trigger_enabled?' (trigger enabled)':' (trigger disabled)')+' - edges '+o.edges;
document.getElementById('t').innerHTML=rows.concat([['opto_txt','Opto input GPIO'+(o.pin||'').replace('GPIO','')]]).map(([k,l])=>'<tr><td>'+l+'</td><td class="'+(k=='relay_on'&&j[k]?'on':'')+'">'+(j[k]===-1?'never':String(j[k]).replace(/</g,'&lt;'))+'</td></tr>').join('');
const blocked=!j.ready||j.relay_on||(j.cooldown_remaining_s>0);
if(!holding&&!busy){btn.disabled=blocked;if(j.cooldown_remaining_s>0)lab.textContent='Cooldown '+j.cooldown_remaining_s+'s';else if(!j.ready)lab.textContent='Not ready';else if(j.relay_on)lab.textContent='Relay on';else lab.textContent=idleLabel();if(!msg.className)setMsg(idleHint());}
}catch(e){}}
poll();setInterval(poll,2000);
</script></body></html>
)HTML";
