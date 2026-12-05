#pragma once
const char PAGE[] PROGMEM = R"HTML(<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Ranch — TrackedBot Servo Tuner</title>
<style>
:root{--bg:#071714;--panel:#0c221d;--line:#1d4a3e;--txt:#b7e8d0;--dim:#6fa58c;--gold:#eabf70;--red:#c33;--ok:#49d18a}
*{box-sizing:border-box}body{background:var(--bg);color:var(--txt);font:15px/1.35 ui-monospace,Menlo,Consolas,monospace;margin:0;padding:12px}
h1{color:var(--gold);font-size:18px;letter-spacing:.08em;margin:0 0 6px}
.top{position:sticky;top:0;z-index:5;background:var(--bg);padding:6px 0 10px;border-bottom:1px solid var(--line)}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.badge{border:1px solid var(--gold);color:var(--gold);padding:6px 8px;margin:6px 0;font-size:13px}
.pill{border:1px solid var(--line);padding:3px 8px;border-radius:12px;font-size:12px}.pill.ok{border-color:var(--ok);color:var(--ok)}.pill.bad{border-color:var(--red);color:#f88}
button{font:inherit;padding:8px 12px;background:#163a31;color:var(--txt);border:1px solid var(--line);border-radius:4px;cursor:pointer}
button:disabled{opacity:.4;cursor:default}
#stop{background:var(--red);color:#fff;border:0;font-weight:bold;padding:12px 18px;font-size:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px;margin-top:10px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:10px}
.card.on{border-color:var(--gold);box-shadow:0 0 0 1px var(--gold) inset}
.hd{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px}.hd b{color:var(--gold)}
.us{font-size:22px;color:var(--gold);text-align:center;margin:4px 0}
input[type=range]{width:100%;accent-color:var(--gold)}
.f{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin:6px 0}.f label{font-size:11px;color:var(--dim)}
.f input{width:100%;font:inherit;background:#05110e;color:var(--txt);border:1px solid var(--line);padding:5px;border-radius:3px}
.f button{padding:3px;font-size:11px;margin-top:3px;width:100%}
.btns{display:flex;gap:6px}.btns button{flex:1}
.sv{font-size:11px}.sv.d{color:var(--gold)}
.sw{display:flex;align-items:center;gap:6px;font-size:12px}.sw input{width:20px;height:20px;accent-color:var(--gold)}
#msg{min-height:1.2em;font-size:12px;color:#f88}
select{font:inherit;font-size:12px;background:#05110e;color:var(--txt);border:1px solid var(--line);padding:4px;border-radius:3px}
</style></head><body>
<div class="top"><h1>RANCH // TRACKEDBOT SERVO TUNER</h1>
<div class="row"><button id="stop">STOP ALL</button><span id="conn" class="pill bad">CONNECTING</span><span id="oe" class="pill">OE ?</span><span id="pca" class="pill">PCA ?</span><span id="act" class="pill">0 ENABLED</span><span id="fw" class="pill">fw ?</span><span id="lag" class="pill">LINK ?</span></div><div id="diag" style="font-size:11px;color:var(--dim);margin-top:4px"></div>
<div class="badge">Servo V+ must stay UNPOWERED until boot/OE behaviour is verified on hardware. Outputs start OFF; each channel pulses only after you enable it here. Closing/hiding this page, STOP, or 1.5&nbsp;s without keep-alive turns every output (servos and LED) off. LED is OFF at boot; brightness may be saved, ON never restores.</div>
<div id="lost" style="display:none;background:#3a0d0d;border:1px solid #c33;color:#fbb;padding:8px;margin:6px 0;font-weight:bold"></div><div id="msg"></div></div>
<div class="card" id="ledc" style="margin-top:10px;max-width:640px"><div class="hd"><b>HIGH-POWER LED (LDD DIM)</b><label class="sw">ON<input type="checkbox" id="ledon"></label></div>
<div class="us" id="ledv">OFF</div><input type="range" id="ledsl" min="0" max="100" step="1" value="20">
<div class="btns" style="margin-top:6px"><button id="ledsave">SAVE BRIGHTNESS</button></div><div class="sv" id="ledsv"></div></div>
<div class="card" id="tiltc" style="margin-top:10px;max-width:640px"><div class="hd"><b>TILT CONTROL (phone gyro → CH 00 roll, CH 01 pitch)</b><label class="sw">ARM<input type="checkbox" id="tarm"></label></div>
<div class="sv">Enable CH 00 / CH 01 below first; tilt never enables a channel. Hold the phone in portrait (lock rotation). Arm is never saved.</div>
<div class="f"><div><label>RANGE ±° (full travel)</label><input type="number" id="trange" min="5" max="90" step="1" value="30"></div>
<div><label>DEADBAND °</label><input type="number" id="tdead" min="0" max="20" step="0.5" value="2"></div>
<div><label>&nbsp;</label><button id="tzero">ZERO / CALIBRATE</button></div></div>
<div class="f"><div><label>SMOOTHING <span id="tsmoothv">60</span> (0 = off)</label><input type="range" id="tsmooth" min="0" max="100" step="1" value="60"></div>
<div><label>MAX SPEED <span id="tslewv">1500 µs/s</span> (0 = off)</label><input type="range" id="tslew" min="0" max="4000" step="100" value="1500"></div></div>
<div class="row" style="font-size:12px"><label class="sw">INVERT ROLL<input type="checkbox" id="tinvr"></label><label class="sw">INVERT PITCH<input type="checkbox" id="tinvp"></label></div>
<div class="us" id="tlive" style="font-size:14px">roll — · pitch — · CH00 — · CH01 —</div><div class="sv" id="traw">raw → filtered: —</div><div class="sv d" id="tmsg"></div></div>
<div class="card" id="accc" style="margin-top:10px"><div class="hd"><b>ACCELEROMETER (read-only · X=A0/GPIO4 · Y=A1/GPIO5 · Z=A2/GPIO6)</b><label class="sw">LIVE<input type="checkbox" id="acclive" checked></label></div>
<div class="sv">Sensor input only: never moves a servo, never touches the LED, no keep-alive needed. Data stays in this browser unless you download it.</div>
<div class="row" style="justify-content:space-around;margin:6px 0" id="accread">
<div style="text-align:center"><div class="sv">X</div><div class="us" id="accx" style="color:#ff6b6b">—</div><div class="sv" id="accxn"></div></div>
<div style="text-align:center"><div class="sv">Y</div><div class="us" id="accy" style="color:#49d18a">—</div><div class="sv" id="accyn"></div></div>
<div style="text-align:center"><div class="sv">Z</div><div class="us" id="accz" style="color:#5aa9ff">—</div><div class="sv" id="acczn"></div></div>
<div style="text-align:center"><div class="sv">|g|</div><div class="us" id="accm">—</div><div class="sv" id="accrate"></div></div></div>
<div class="row" style="font-size:12px"><span id="accpk">peak X — · Y — · Z — · |g| —</span><button id="accpkr">RESET PEAKS</button></div>
<div class="hd" style="margin-top:8px"><b>TREND</b><span class="row" style="font-size:12px">
<select id="accwin"><option value="5000">5 s</option><option value="10000">10 s</option><option value="30000" selected>30 s</option><option value="60000">1 min</option><option value="120000">2 min</option><option value="300000">5 min</option><option value="600000">10 min</option></select>
<select id="accscale"><option value="auto" selected>auto</option><option value="0.5">±0.5 g</option><option value="1">±1 g</option><option value="2">±2 g</option><option value="4">±4 g</option></select>
<button id="acczin">＋</button><button id="acczout">－</button><label class="sw">PAUSE<input type="checkbox" id="accpause"></label></span></div>
<canvas id="acctrend" style="width:100%;height:220px;background:#05110e;border:1px solid var(--line);touch-action:none;display:block"></canvas>
<div class="sv" id="accwinv">window 30 s · wheel / pinch / ＋－ to zoom</div>
<div class="hd" style="margin-top:8px"><b>3D VIEW</b><span class="sv">drag to rotate · wheel/pinch zoom · double-tap reset</span></div>
<canvas id="acc3d" style="width:100%;height:300px;background:#05110e;border:1px solid var(--line);touch-action:none;display:block"></canvas>
<div class="hd" style="margin-top:8px"><b>DATA LOGGER</b><span class="sv" id="acclogv">0 samples · 0.0 s</span></div>
<div class="btns"><button id="accrec">● REC</button><button id="accdl">DOWNLOAD CSV</button><button id="accclr">CLEAR</button></div>
<div class="sv d" id="acclogw"></div><div class="sv">Board keeps its own last 60 s too: <a id="accboard" href="/api/accel/log.csv" style="color:var(--gold)">board log CSV</a></div>
<div class="hd" style="margin-top:8px"><b>CALIBRATION (saved on the bot)</b></div>
<div class="f"><div><label>X ZERO mV (sensor)</label><input type="number" id="accz0" step="1"></div><div><label>Y ZERO mV</label><input type="number" id="accz1" step="1"></div><div><label>Z ZERO mV</label><input type="number" id="accz2" step="1"></div></div>
<div class="f"><div><label>SENS mV/g</label><input type="number" id="accsens" step="1"></div><div><label>DIVIDER</label><select id="accdivs"><option value="600">10k/15k ×0.600</option><option value="643">10k/18k ×0.643</option><option value="custom">custom</option></select></div><div><label>DIV ×1000</label><input type="number" id="accdiv" step="1"></div></div>
<div class="row" style="font-size:12px"><label class="sw">INV X<input type="checkbox" id="accinv0"></label><label class="sw">INV Y<input type="checkbox" id="accinv1"></label><label class="sw">INV Z<input type="checkbox" id="accinv2"></label></div>
<div class="btns" style="margin-top:6px"><button id="accapply">APPLY &amp; SAVE</button><button id="acczero">ZERO ALL (flat, Z up)</button></div><div class="btns" style="margin-top:6px"><button id="accaz">AUTO ZERO (waits for still)</button><button id="accazx" disabled>CANCEL</button><label class="sw" style="font-size:12px">Auto zero on boot when still<input type="checkbox" id="accazboot"></label></div><div style="height:6px;background:#2a2f3a;border-radius:3px;margin-top:4px"><div id="accazbar" style="height:6px;width:0;background:#4caf50;border-radius:3px"></div></div><div class="sv" id="accazs">Auto zero: idle</div><div class="sv" id="accmsg"></div></div>
<div class="grid" id="grid"></div>
<script>
const N=16,HOLD_EVERY=200,$=id=>document.getElementById(id);let ws,lastRx=0,prevActive=false,userOff=false,st=null,lims={abs_min:500,abs_max:2500},cards=[],last=[],drag=[],timers=[];
function msg(t){$('msg').textContent=t;if(t)setTimeout(()=>{if($('msg').textContent==t)$('msg').textContent=''},5000)}
function send(o){if(ws&&ws.readyState==1){ws.send(JSON.stringify(o));return true}msg('Not connected');return false}
function anyOn(){return cards.some(k=>k.en.checked)||$('ledon').checked}
function hold(){if(anyOn())send({servo_hold:1})}
function lost(t){const b=$('lost');if(t){b.textContent=t;b.style.display='block'}else b.style.display='none'}
const WHY={'servo-failsafe-timeout':'no keep-alive reached the bot for 1.5 s (Wi-Fi stall)','ws-disconnect':'a page/WebSocket disconnected','ws-stop':'STOP pressed','http-stop':'STOP (HTTP)','pca-verify-fail':'PCA9685 register readback failed','led-attach-fail':'LED PWM attach failed'};
function build(){const g=$('grid');for(let i=0;i<N;i++){const c=document.createElement('div');c.className='card';c.innerHTML=
`<div class="hd"><b>CH ${String(i).padStart(2,'0')}</b><label class="sw">ENABLE<input type="checkbox" class="en"></label></div>
<div class="us"><span class="v">—</span></div><input type="range" class="sl" min="1000" max="2000" value="1500" disabled>
<div class="f"><div><label>MIN µs</label><input type="number" class="mn" step="1"><button class="smn">← slider</button></div>
<div><label>CENTER µs</label><input type="number" class="ct" step="1"><button class="sct">← slider</button></div>
<div><label>MAX µs</label><input type="number" class="mx" step="1"><button class="smx">← slider</button></div></div>
<div class="btns"><button class="cbtn" disabled>CENTER</button><button class="save">SAVE</button></div><div class="sv"></div>`;
g.appendChild(c);const q=s=>c.querySelector(s);const k={c,en:q('.en'),sl:q('.sl'),v:q('.v'),mn:q('.mn'),ct:q('.ct'),mx:q('.mx'),cb:q('.cbtn'),save:q('.save'),sv:q('.sv'),smn:q('.smn'),sct:q('.sct'),smx:q('.smx')};cards.push(k);last.push(0);drag.push(false);timers.push(0);
k.en.onchange=()=>{userOff=!k.en.checked;if(k.en.checked)lost('');if(!send({servo_enable:i,on:k.en.checked}))k.en.checked=false;else if(k.en.checked)hold()};
k.sl.oninput=()=>{drag[i]=true;k.v.textContent=k.sl.value+' µs';const now=Date.now();clearTimeout(timers[i]);if(now-last[i]>=40){last[i]=now;send({servo:i,us:+k.sl.value})}else timers[i]=setTimeout(()=>{last[i]=Date.now();send({servo:i,us:+k.sl.value})},40)};
k.sl.onchange=()=>{send({servo:i,us:+k.sl.value});drag[i]=false};
const cfg=()=>({servo_cfg:i,min:parseInt(k.mn.value,10),center:parseInt(k.ct.value,10),max:parseInt(k.mx.value,10)});
const valid=o=>{const a=lims.abs_min,b=lims.abs_max;if([o.min,o.center,o.max].some(x=>!Number.isInteger(x)||x<a||x>b)){msg(`Values must be whole µs ${a}–${b}`);return false}if(!(o.min<o.center&&o.center<o.max)){msg('Need MIN < CENTER < MAX');return false}return true};
const apply=()=>{const o=cfg();if(valid(o))send(o)};[k.mn,k.ct,k.mx].forEach(e=>e.onchange=apply);
k.smn.onclick=()=>{k.mn.value=k.sl.value;apply()};k.sct.onclick=()=>{k.ct.value=k.sl.value;apply()};k.smx.onclick=()=>{k.mx.value=k.sl.value;apply()};
k.cb.onclick=()=>send({servo_center:i});
k.save.onclick=()=>{const o=cfg();if(valid(o)&&send(o))send({servo_save:i})};}}
function q(c,s){return c.querySelector(s)}
function renderServos(s){lims=s;let n=0;s.ch.forEach((ch,i)=>{const k=cards[i];if(ch.en)n++;k.c.classList.toggle('on',ch.en);k.en.checked=ch.en;
k.sl.min=ch.min;k.sl.max=ch.max;k.sl.disabled=!ch.en;k.cb.disabled=!ch.en;if(!drag[i]){k.sl.value=ch.us;k.v.textContent=ch.en?ch.us+' µs':'OFF'}
const f=document.activeElement;if(f!==k.mn)k.mn.value=ch.min;if(f!==k.ct)k.ct.value=ch.center;if(f!==k.mx)k.mx.value=ch.max;
k.sv.textContent=ch.saved?'saved in NVS':'UNSAVED changes';k.sv.className='sv'+(ch.saved?'':' d')});
if(s.led)renderLed(s.led);$('act').textContent=n+' ENABLED';$('act').className='pill'+(n?' ok':'');$('fw').textContent='fw '+s.fw;if(s.nvs_write_fail)msg('NVS write failures: '+s.nvs_write_fail)}
let ledDrag=false,ledLast=0,ledT=0,ledInfo=null;
function renderLed(l){ledInfo=l;const on=$('ledon'),sl=$('ledsl');on.disabled=!l.available;on.checked=l.on;if(!ledDrag)sl.value=l.pct;
$('ledv').textContent=l.on?(ledDrag?sl.value:l.pct)+' %':'OFF';$('ledc').classList.toggle('on',l.on);
$('ledsv').textContent=!l.available?'LED not configured in this build (LED_PWM_PIN = -1) — controls inert':((l.saved?'brightness saved in NVS':'UNSAVED brightness')+' · GPIO '+l.pin+(l.invert?' (inverted)':''));$('ledsv').className='sv'+(l.available&&l.saved?'':' d')}
function renderStatus(s){st=s;const act=!!(s.servo_enabled_mask||s.led_on);
if(prevActive&&!act&&!userOff&&WHY[s.servo_source]!==undefined)lost('OUTPUTS STOPPED by the bot at '+new Date().toLocaleTimeString()+': '+WHY[s.servo_source]+' ['+s.servo_source+']. Re-enable to continue.');
if(act)userOff=false;prevActive=act;
$('diag').textContent='keep-alive age '+s.servo_hold_age_ms+' ms · max gap '+s.servo_max_hold_gap_ms+' ms · timeouts '+s.servo_timeouts+' · OE-low '+s.oe_low_count+'× / '+s.oe_low_total_ms+' ms';$('oe').textContent=s.oe_commanded_high?'OE HIGH (outputs off)':'OE LOW (outputs live)';$('oe').className='pill'+(s.oe_commanded_high?'':' bad');
$('pca').textContent=s.pca_present?'PCA 0x40 ok':'PCA MISSING';$('pca').className='pill'+(s.pca_present?' ok':' bad')}
function offline(){$('conn').textContent='DISCONNECTED — firmware forces outputs off';$('conn').className='pill bad';$('ledon').checked=false;$('ledv').textContent='OFF';$('ledc').classList.remove('on');cards.forEach(k=>{k.en.checked=false;k.sl.disabled=true;k.cb.disabled=true;k.c.classList.remove('on');k.v.textContent='OFF'})}
function connect(){ws=new WebSocket('ws://'+location.host+'/ws');ws.onopen=()=>{$('conn').textContent='LINK OK';$('conn').className='pill ok';send({servos:true});if(typeof accOnOpen=='function')accOnOpen()};
ws.onmessage=e=>{lastRx=Date.now();let m;try{m=JSON.parse(e.data)}catch(x){return}if(m.type=='status')renderStatus(m);else if(m.type=='servos')renderServos(m);else if(m.type=='accel'){if(typeof onAccel=='function')onAccel(m)}else if(m.type=='accel_state'){if(typeof accState=='function')accState(m)}else if(m.type=='error')msg(m.error)};
ws.onclose=()=>{if(typeof disarm=='function')disarm('link lost',false);if(anyOn())lost('LINK LOST at '+new Date().toLocaleTimeString()+' — WebSocket closed; the bot turned every output off.');offline();setTimeout(connect,1500)};ws.onerror=()=>{try{ws.close()}catch(x){}}}
function stopAll(){if(typeof disarm=='function')disarm('STOP',false);userOff=true;send({stop:true});fetch('/api/stop',{method:'POST'}).catch(()=>{})}
$('stop').onclick=stopAll;
$('ledon').onchange=()=>{userOff=!$('ledon').checked;if($('ledon').checked)lost('');if(!send({led:$('ledon').checked}))$('ledon').checked=false;else if($('ledon').checked)hold()};
$('ledsl').oninput=()=>{ledDrag=true;const v=+$('ledsl').value;if($('ledon').checked)$('ledv').textContent=v+' %';const now=Date.now();clearTimeout(ledT);if(now-ledLast>=40){ledLast=now;send({led_pct:v})}else ledT=setTimeout(()=>{ledLast=Date.now();send({led_pct:+$('ledsl').value})},40)};
$('ledsl').onchange=()=>{send({led_pct:+$('ledsl').value});ledDrag=false};
$('ledsave').onclick=()=>{if(send({led_pct:+$('ledsl').value}))send({led_save:true})};
setInterval(hold,HOLD_EVERY);
setInterval(()=>{const a=lastRx?Date.now()-lastRx:-1,l=$('lag');l.textContent=a<0?'LINK ?':(a>1500?'LINK LAG '+a+' ms':'LINK '+a+' ms');l.className='pill'+(a>=0&&a<=1500?' ok':' bad')},250);
document.addEventListener('visibilitychange',()=>{if(document.hidden){disarm('page hidden',true);stopAll()}});
window.addEventListener('pagehide',stopAll);
// ---- Tilt control (v0.2.4; v0.2.5 adds smoothing low-pass + max-speed slew limit): page-only; uses the existing {"servo":ch,"us":n} messages and keep-alive ----
const TILT_SEND_MS=45,TILT_MIN_STEP=3,TILT_STALE_MS=500,FLAG_HELP='Tilt needs orientation events. Android Chrome only sends them on secure pages. On the phone: open chrome://flags → search "Insecure origins treated as secure" → type http://ROBOT_IP,http://SOFTAP_IP in the box (home Wi-Fi and TrackBot hotspot) → set it to Enabled → tap Relaunch, then reload this page.';
const T={armed:false,armedAt:0,zero:null,roll:null,pitch:null,f:null,ft:null,out:[null,null],lastEv:0,got:false,last:[null,null],sentAt:[0,0],pend:[null,null],tmr:[0,0]};
function tcfg(){return{range:Math.min(90,Math.max(5,+$('trange').value||30)),dead:Math.min(20,Math.max(0,+$('tdead').value||0)),inv:[$('tinvr').checked,$('tinvp').checked],
smooth:Math.min(100,Math.max(0,+$('tsmooth').value||0)),slew:Math.min(4000,Math.max(0,+$('tslew').value||0))}}
// Smoothing 0..100 → time constant tau = 800 ms·(s/100)² (0 = off, 60 ≈ 288 ms, 100 = 800 ms); finer control at the low end.
function smoothTau(s){s=Math.min(100,Math.max(0,+s||0));return 800*(s/100)*(s/100)}
// time-based EMA: alpha from the real event dt, so the response is the same at any event rate
function lpfAlpha(dt,tau){return tau<=0?1:1-Math.exp(-Math.max(0,dt)/tau)}
// output slew limit: move at most rate µs/s toward target (rate 0 = off)
function slewStep(cur,tgt,rate,dt){if(!(rate>0)||cur==null)return tgt;const m=rate*Math.max(0,dt)/1000;return cur+Math.max(-m,Math.min(m,tgt-cur))}
window.__smoothTau=smoothTau;window.__lpfAlpha=lpfAlpha;window.__slewStep=slewStep;
function wrap180(d){while(d>180)d-=360;while(d<-180)d+=360;return d}
// rel°, channel {min,center,max} → µs (deadband removed, ±range = full travel, clamped)
function tiltMap(rel,ch,range,dead,inv){let r=inv?-rel:rel,a=Math.abs(r);if(a<=dead)return ch.center;let f=Math.min(1,(a-dead)/Math.max(0.5,range-dead));f=r<0?-f:f;
let us=f>=0?ch.center+f*(ch.max-ch.center):ch.center+f*(ch.center-ch.min);return Math.round(Math.min(ch.max,Math.max(ch.min,us)))}
window.__tiltMap=tiltMap;
function tmsg(t){$('tmsg').textContent=t||''}
function chCfg(i){const k=cards[i],f=lims.ch&&lims.ch[i];return f?{min:f.min,center:f.center,max:f.max,en:k.en.checked}:{min:+k.sl.min,center:+k.ct.value,max:+k.sl.max,en:k.en.checked}}
function tsend(i,us,force){const now=Date.now();if(!force&&T.last[i]!==null&&Math.abs(us-T.last[i])<TILT_MIN_STEP)return;
if(!force&&now-T.sentAt[i]<TILT_SEND_MS){T.pend[i]=us;if(!T.tmr[i])T.tmr[i]=setTimeout(()=>{T.tmr[i]=0;if(T.armed&&T.pend[i]!==null&&cards[i].en.checked){const v=T.pend[i];T.pend[i]=null;tsend(i,v,false)}},TILT_SEND_MS-(now-T.sentAt[i]));return}
T.pend[i]=null;if(send({servo:i,us:us})){T.last[i]=us;T.sentAt[i]=now;cards[i].sl.value=us;cards[i].v.textContent=us+' µs'}}
function disarm(why,center){if(!T.armed){return}T.armed=false;T.out=[null,null];$('tarm').checked=false;for(let i=0;i<2;i++){clearTimeout(T.tmr[i]);T.tmr[i]=0;T.pend[i]=null;
if(center&&cards[i].en.checked)send({servo:i,us:chCfg(i).center})}tmsg('Tilt disarmed: '+why+'.')}
function tfeed(beta,gamma,t){if(beta==null||gamma==null)return;T.lastEv=Date.now();T.got=true;T.roll=gamma;T.pitch=beta;const c=tcfg();
let dt=T.ft==null?0:Math.min(250,Math.max(0,t-T.ft));T.ft=t;
if(!T.f)T.f={r:gamma,p:beta};else{const a=lpfAlpha(dt,smoothTau(c.smooth));T.f={r:wrap180(T.f.r+a*wrap180(gamma-T.f.r)),p:wrap180(T.f.p+a*wrap180(beta-T.f.p))}}
if(T.armed&&!T.zero){T.zero={r:gamma,p:beta};T.f={r:gamma,p:beta}}   // arming: filter starts from the current reading (no jump)
const z=T.zero||{r:gamma,p:beta},raw=[wrap180(gamma-z.r),wrap180(beta-z.p)],rel=[wrap180(T.f.r-z.r),wrap180(T.f.p-z.p)],out=['—','—'];
if(T.armed){for(let i=0;i<2;i++){const ch=chCfg(i);if(!ch.en)continue;const tgt=tiltMap(rel[i],ch,c.range,c.dead,c.inv[i]);
T.out[i]=slewStep(T.out[i],tgt,c.slew,dt);const us=Math.round(Math.min(ch.max,Math.max(ch.min,T.out[i])));out[i]=us;tsend(i,us,false)}
if(!cards[0].en.checked&&!cards[1].en.checked)disarm('CH 00 and CH 01 are both disabled',false)}
$('tlive').textContent='roll '+rel[0].toFixed(1)+'° · pitch '+rel[1].toFixed(1)+'° · CH00 '+out[0]+' · CH01 '+out[1];
$('traw').textContent='raw → filtered: roll '+raw[0].toFixed(1)+'° → '+rel[0].toFixed(1)+'° · pitch '+raw[1].toFixed(1)+'° → '+rel[1].toFixed(1)+'°'}
function onOri(e){tfeed(e.beta,e.gamma,e.timeStamp||performance.now())}
window.__tiltFeed=tfeed;window.__tiltT=T;
function tiltSupportCheck(){if(!window.isSecureContext){tmsg('Not a secure page (http), so Chrome hides the motion sensors. '+FLAG_HELP);return false}
if(!('DeviceOrientationEvent' in window)){tmsg('This browser has no DeviceOrientationEvent — tilt unavailable.');return false}return true}
$('tarm').onchange=async()=>{if(!$('tarm').checked){disarm('arm switched off',true);return}
if(!cards[0].en.checked&&!cards[1].en.checked){$('tarm').checked=false;tmsg('Enable CH 00 and/or CH 01 first (tilt does not enable channels).');return}
if(!tiltSupportCheck()){$('tarm').checked=false;return}
try{if(typeof DeviceOrientationEvent.requestPermission==='function'){const r=await DeviceOrientationEvent.requestPermission();if(r!=='granted'){$('tarm').checked=false;tmsg('Motion-sensor permission denied.');return}}}catch(x){$('tarm').checked=false;tmsg('Motion-sensor permission failed: '+x);return}
const armedAt=Date.now();T.armed=true;T.armedAt=armedAt;T.zero=null;T.out=[0,1].map(i=>+cards[i].sl.value||null);  // slew starts from the current position
T.last=[null,null];T.sentAt=[0,0];tmsg('Armed — current orientation becomes neutral on the first reading.');hold();
setTimeout(()=>{if(T.armed&&T.lastEv<armedAt){disarm('no orientation events within 1 s',false);tmsg('No orientation events within 1 s. '+FLAG_HELP)}},1000)};
$('tzero').onclick=()=>{if(T.roll===null){tmsg('No orientation reading yet.');return}T.zero={r:T.roll,p:T.pitch};T.f={r:T.roll,p:T.pitch};tmsg('Neutral set to current orientation (filter reset).')};
const tlbl=()=>{$('tsmoothv').textContent=$('tsmooth').value+' (τ '+Math.round(smoothTau($('tsmooth').value))+' ms)';$('tslewv').textContent=+$('tslew').value>0?$('tslew').value+' µs/s':'off'};
['trange','tdead','tinvr','tinvp','tsmooth','tslew'].forEach(id=>{const e=$(id);try{const v=localStorage.getItem('tilt_'+id);if(v!==null){if(e.type=='checkbox')e.checked=v=='1';else e.value=v}}catch(x){}
e.oninput=tlbl;e.onchange=()=>{tlbl();try{localStorage.setItem('tilt_'+id,e.type=='checkbox'?(e.checked?'1':'0'):e.value)}catch(x){}}});tlbl();
window.addEventListener('deviceorientation',onOri);
setInterval(()=>{if(T.armed&&T.lastEv>=T.armedAt&&Date.now()-T.lastEv>TILT_STALE_MS)disarm('orientation events stopped for >0.5 s',true)},100);
const rot=()=>disarm('screen rotated — use portrait',true);window.addEventListener('orientationchange',rot);if(screen.orientation&&screen.orientation.addEventListener)screen.orientation.addEventListener('change',rot);
setTimeout(()=>{if(!tiltSupportCheck())return;if(!T.got)tmsg('No orientation events yet (they start when the phone moves). If none ever arrive: '+FLAG_HELP)},1000);
// ---- Accelerometer (v0.2.7): display/logger only. Sends ONLY accel* messages: never servo/LED/hold, so it can't move anything or keep outputs alive.
const ACC_BUF=32768,ACC_LOG_CAP=200000,ACC_CHUNK=10000,ACC_COL=['#ff6b6b','#49d18a','#5aa9ff'],ACC_AX='XYZ';
const A={t:new Float64Array(ACC_BUF),g:[new Float32Array(ACC_BUF),new Float32Array(ACC_BUF),new Float32Array(ACC_BUF)],head:0,count:0,conn:[false,false,false],
 why:['','',''],cfg:null,peak:[0,0,0,0],last:null,paused:false,pauseEnd:0,win:30000,scale:'auto',yaw:-0.7,pit:0.45,z3:1,dirty:true,
 rec:false,chunks:[],logN:0,logT0:null,logT1:null,warned:false,cloud:[],grav:[0,0,1],rxN:0,rxT:Date.now(),rate:0,lastRx:0};
function accWinClamp(ms){return Math.min(600000,Math.max(5000,Math.round(+ms||30000)))}
function accScale(mode,lo,hi){if(mode!=='auto'){const n=Math.abs(+mode)||1;return{lo:-n,hi:n}}
 if(!(isFinite(lo)&&isFinite(hi))||lo>hi){lo=-1;hi=1}const pad=Math.max(0.05,(hi-lo)*0.1);let a=lo-pad,b=hi+pad;
 if(b-a<0.4){const m=(a+b)/2;a=m-0.2;b=m+0.2}return{lo:Math.floor(a*10)/10,hi:Math.ceil(b*10)/10}}
function accTicks(lo,hi){const raw=(hi-lo)/5,p=Math.pow(10,Math.floor(Math.log10(raw))),s=[1,2,5,10].map(k=>k*p).find(v=>v>=raw-1e-12),o=[];
 for(let v=Math.ceil(lo/s-1e-9)*s;v<=hi+1e-9;v+=s)o.push(+v.toFixed(6));return o}
function accParse(m){const out=[];if(!m||!Array.isArray(m.t))return out;
 for(let i=0;i<m.t.length;i++){const g=(m.g&&m.g[i])||[],mv=(m.mv&&m.mv[i])||[];
  const v=[0,1,2].map(a=>((m.c>>a)&1)&&typeof g[a]==='number'?g[a]:null);
  out.push({t:+m.t[i],g:v,mag:Math.hypot(v[0]||0,v[1]||0,v[2]||0),mv:[0,1,2].map(a=>typeof mv[a]==='number'?mv[a]:null)})}return out}
function accCsv(rows){const f=x=>x==null||Number.isNaN(x)?'':(+x).toFixed(4),n=x=>x==null||Number.isNaN(x)?'':String(Math.round(x));
 let s='timestamp_ms,x_g,y_g,z_g,magnitude_g,x_mv,y_mv,z_mv\n';for(const r of rows)s+=r.t+','+f(r.g[0])+','+f(r.g[1])+','+f(r.g[2])+','+f(r.mag)+','+n(r.mv[0])+','+n(r.mv[1])+','+n(r.mv[2])+'\n';return s}
// rotation taking +Z to unit(g) (Rodrigues); identity if |g| too small
function accRotZto(g){const L=Math.hypot(g[0],g[1],g[2]);if(L<0.2)return[[1,0,0],[0,1,0],[0,0,1]];const n=g.map(v=>v/L),c=n[2],ax=[-n[1],n[0],0],s=Math.hypot(ax[0],ax[1]);
 if(s<1e-9)return c>0?[[1,0,0],[0,1,0],[0,0,1]]:[[1,0,0],[0,-1,0],[0,0,-1]];const k=ax.map(v=>v/s),C=1-c;
 return[[c+k[0]*k[0]*C,k[0]*k[1]*C-k[2]*s,k[0]*k[2]*C+k[1]*s],[k[1]*k[0]*C+k[2]*s,c+k[1]*k[1]*C,k[1]*k[2]*C-k[0]*s],[k[2]*k[0]*C-k[1]*s,k[2]*k[1]*C+k[0]*s,c+k[2]*k[2]*C]]}
function accMul(R,p){return[R[0][0]*p[0]+R[0][1]*p[1]+R[0][2]*p[2],R[1][0]*p[0]+R[1][1]*p[1]+R[1][2]*p[2],R[2][0]*p[0]+R[2][1]*p[1]+R[2][2]*p[2]]}
function accT(R){return[[R[0][0],R[1][0],R[2][0]],[R[0][1],R[1][1],R[2][1]],[R[0][2],R[1][2],R[2][2]]]}
function accProj(p,yaw,pit,S,cx,cy){const x1=p[0]*Math.cos(yaw)-p[1]*Math.sin(yaw),y1=p[0]*Math.sin(yaw)+p[1]*Math.cos(yaw),
 up=p[2]*Math.cos(pit)+y1*Math.sin(pit),d=y1*Math.cos(pit)-p[2]*Math.sin(pit),f=3/(3+d*0.35);return[cx+x1*S*f,cy-up*S*f,d]}
// v0.2.8 Auto zero status text/progress from accel_state.az (pure; exported for tests)
function accAzText(z){if(!z)return{t:'Auto zero: idle',p:0,run:false};const s=Math.ceil((z.remaining_ms||0)/1000),b=z.boot?' (boot)':'';
 if(z.phase=='waiting')return{t:'Auto zero'+b+': waiting for still… '+s+' s left (sd '+(z.sd_g||0).toFixed(3)+' g, |g| '+(z.mag||0).toFixed(2)+')',p:0,run:true};
 if(z.phase=='averaging')return{t:'Auto zero'+b+': averaging… '+(z.pct|0)+' %',p:z.pct|0,run:true};
 if(z.phase=='done')return{t:'Auto zero'+b+': done, zeros '+(z.zero_mv||[]).join(' / ')+' mV saved',p:100,run:false};
 if(z.phase=='failed')return{t:'Auto zero'+b+' failed: '+(z.msg||'')+' (saved zeros kept)',p:0,run:false};
 return{t:'Auto zero: idle',p:0,run:false}}
window.__acc={accWinClamp,accScale,accTicks,accParse,accCsv,accRotZto,accMul,accT,accProj,accAzText,A};
function accLogPush(r){if(!A.rec)return;if(A.logN>=ACC_LOG_CAP){accRecStop('memory cap of '+ACC_LOG_CAP+' samples reached — download, then CLEAR');return}
 const ci=Math.floor(A.logN/ACC_CHUNK),o=(A.logN%ACC_CHUNK)*8;if(!A.chunks[ci])A.chunks[ci]=new Float64Array(ACC_CHUNK*8);const c=A.chunks[ci];
 c[o]=r.t;for(let a=0;a<3;a++){c[o+1+a]=r.g[a]==null?NaN:r.g[a];c[o+5+a]=r.mv[a]==null?NaN:r.mv[a]}c[o+4]=r.mag;A.logN++;
 if(A.logT0==null)A.logT0=r.t;A.logT1=r.t;if(!A.warned&&A.logN>=ACC_LOG_CAP*0.9){A.warned=true;$('acclogw').textContent='Logger at 90 % of its '+ACC_LOG_CAP+'-sample cap; it stops automatically at the cap.'}}
function accLogRows(){const rows=[];for(let i=0;i<A.logN;i++){const c=A.chunks[Math.floor(i/ACC_CHUNK)],o=(i%ACC_CHUNK)*8;
 rows.push({t:c[o],g:[c[o+1],c[o+2],c[o+3]].map(v=>Number.isNaN(v)?null:v),mag:c[o+4],mv:[c[o+5],c[o+6],c[o+7]].map(v=>Number.isNaN(v)?null:v)})}return rows}
function accLogView(){$('acclogv').textContent=A.logN+' samples · '+(A.logN?((A.logT1-A.logT0)/1000).toFixed(1):'0.0')+' s'+(A.rec?' · RECORDING':'');$('accrec').textContent=A.rec?'■ STOP':'● REC'}
function accRecStop(why){A.rec=false;accLogView();if(why)$('acclogw').textContent='Recording stopped: '+why+'.'}
function onAccel(m){const rows=accParse(m);if(!rows.length)return;A.conn=[0,1,2].map(a=>!!((m.c>>a)&1));A.rxN+=rows.length;A.lastRx=Date.now();
 for(const r of rows){const i=A.head;A.t[i]=r.t;for(let a=0;a<3;a++)A.g[a][i]=r.g[a]==null?NaN:r.g[a];A.head=(A.head+1)%ACC_BUF;if(A.count<ACC_BUF)A.count++;
  for(let a=0;a<3;a++)if(r.g[a]!=null)A.peak[a]=Math.max(A.peak[a],Math.abs(r.g[a]));A.peak[3]=Math.max(A.peak[3],r.mag);
  const gv=r.g.map(v=>v||0);for(let a=0;a<3;a++)A.grav[a]+=0.05*(gv[a]-A.grav[a]);
  A.cloud.push(gv);if(A.cloud.length>300)A.cloud.shift();accLogPush(r);A.last=r}
 A.dirty=true;accReadout();accLogView()}
function accReadout(){const r=A.last;if(!r)return;for(let a=0;a<3;a++){const id='acc'+'xyz'[a];$(id).textContent=r.g[a]==null?'—':r.g[a].toFixed(3)+' g';
 $(id+'n').textContent=A.conn[a]?(r.mv[a]+' mV'):(A.why[a]||'not connected');$(id+'n').className='sv'+(A.conn[a]?'':' d')}
 $('accm').textContent=r.mag.toFixed(3)+' g';$('accpk').textContent='peak X '+A.peak[0].toFixed(2)+' · Y '+A.peak[1].toFixed(2)+' · Z '+A.peak[2].toFixed(2)+' · |g| '+A.peak[3].toFixed(2)}
function accState(s){if(!s||!s.cfg)return;A.cfg=s.cfg;A.why=s.conn_why||A.why;const f=document.activeElement,c=s.cfg;
 for(let a=0;a<3;a++){if(f!==$('accz'+a))$('accz'+a).value=c.zero_mv[a];$('accinv'+a).checked=!!c.inv[a]}
 if(f!==$('accsens'))$('accsens').value=c.sens_mv_g;if(f!==$('accdiv'))$('accdiv').value=c.div_pm;$('accdivs').value=(c.div_pm==600||c.div_pm==643)?String(c.div_pm):'custom';
 $('accmsg').textContent=(c.saved_nvs?'calibration saved in NVS':'defaults (not yet saved)')+(c.save_fail?' · NVS save failures '+c.save_fail:'')+' · ADC '+s.sample_hz+' Hz ×'+s.oversample+', stream '+s.stream_hz+' Hz';
 if(!A.last)for(let a=0;a<3;a++)$('acc'+'xyz'[a]+'n').textContent=s.conn[a]?'':s.conn_why[a];
 const zt=accAzText(s.az);$('accazs').textContent=zt.t;$('accazs').className='sv'+(s.az&&s.az.phase=='failed'?' d':'');$('accazbar').style.width=zt.p+'%';
 $('accaz').disabled=zt.run;$('accazx').disabled=!zt.run;if(s.opts&&f!==$('accazboot'))$('accazboot').checked=!!s.opts.boot_az}
function accCanvas(cv){const d=window.devicePixelRatio||1,w=cv.clientWidth,h=cv.clientHeight;if(cv.width!==Math.round(w*d)||cv.height!==Math.round(h*d)){cv.width=Math.round(w*d);cv.height=Math.round(h*d)}const c=cv.getContext('2d');c.setTransform(d,0,0,d,0,0);return[c,w,h]}
function accDrawTrend(){const[c,w,h]=accCanvas($('acctrend'));c.clearRect(0,0,w,h);if(!A.count){c.fillStyle='#6fa58c';c.fillText('no accelerometer data yet',10,20);return}
 const newest=A.t[(A.head-1+ACC_BUF)%ACC_BUF],end=A.paused?A.pauseEnd:newest,start=end-A.win,I=k=>(A.head-1-k+2*ACC_BUF)%ACC_BUF;let k0=0,n=0,lo=Infinity,hi=-Infinity;
 while(k0<A.count&&A.t[I(k0)]>end)k0++;
 for(let k=k0;k<A.count;k++){const i=I(k);if(A.t[i]<start)break;n++;for(let a=0;a<3;a++){const v=A.g[a][i];if(!Number.isNaN(v)){if(v<lo)lo=v;if(v>hi)hi=v}}}
 const sc=accScale(A.scale,lo,hi),L=34,X=t=>L+(t-start)/A.win*(w-L-4),Y=v=>4+(sc.hi-v)/(sc.hi-sc.lo)*(h-20);
 c.font='10px monospace';c.strokeStyle='#1d4a3e';c.fillStyle='#6fa58c';c.lineWidth=1;
 for(const v of accTicks(sc.lo,sc.hi)){const y=Y(v);c.beginPath();c.moveTo(L,y);c.lineTo(w,y);c.stroke();c.fillText(v.toFixed(Math.abs(v)<1&&v!==0?1:0)+'g',2,y+3)}
 c.strokeStyle='#eabf70';c.beginPath();c.moveTo(L,Y(0));c.lineTo(w,Y(0));c.stroke();c.fillText('-'+(A.win/1000)+' s',L,h-4);c.fillText(A.paused?'PAUSED':'now',w-40,h-4);
 const stride=Math.max(1,Math.floor(n/(w*2)));
 for(let a=0;a<3;a++){if(!A.conn[a])continue;c.strokeStyle=ACC_COL[a];c.lineWidth=1.5;c.beginPath();let pen=false;
  for(let k=k0+n-1;k>=k0;k-=stride){const i=I(k);const v=A.g[a][i];if(Number.isNaN(v)){pen=false;continue}
   const x=X(A.t[i]),y=Y(Math.max(sc.lo,Math.min(sc.hi,v)));if(pen)c.lineTo(x,y);else{c.moveTo(x,y);pen=true}}c.stroke()}
 $('accwinv').textContent='window '+(A.win>=60000?(A.win/60000).toFixed(A.win%60000?1:0)+' min':(A.win/1000)+' s')+' · scale '+(A.scale=='auto'?'auto '+sc.lo+'…'+sc.hi+' g':'±'+A.scale+' g')+' · wheel / pinch / ＋－ to zoom'}
function accDraw3d(){const[c,w,h]=accCanvas($('acc3d'));c.clearRect(0,0,w,h);const cx=w/2,cy=h/2+20,S=Math.min(w,h)*0.28*A.z3,P=p=>accProj(p,A.yaw,A.pit,S,cx,cy);
 const line=(a,b,col,lw)=>{const p=P(a),q=P(b);c.strokeStyle=col;c.lineWidth=lw||1;c.beginPath();c.moveTo(p[0],p[1]);c.lineTo(q[0],q[1]);c.stroke()};
 c.font='11px monospace';for(let a=0;a<3;a++){const e=[0,0,0];e[a]=1.3;line([0,0,0],e,ACC_COL[a]+'88',1);const p=P(e);c.fillStyle=ACC_COL[a];c.fillText(ACC_AX[a],p[0]+3,p[1])}
 for(let k=-2;k<=2;k++){line([k*0.5,-1,-1.05],[k*0.5,1,-1.05],'#1d4a3e');line([-1,k*0.5,-1.05],[1,k*0.5,-1.05],'#1d4a3e')}
 const Rb=accT(accRotZto(A.grav)),bx=[[-0.9,-0.6,-0.06],[0.9,-0.6,-0.06],[0.9,0.6,-0.06],[-0.9,0.6,-0.06],[-0.9,-0.6,0.06],[0.9,-0.6,0.06],[0.9,0.6,0.06],[-0.9,0.6,0.06]].map(p=>P(accMul(Rb,p)));
 c.fillStyle='rgba(234,191,112,0.18)';c.strokeStyle='#eabf70';c.lineWidth=1;c.beginPath();[4,5,6,7].forEach((k,j)=>j?c.lineTo(bx[k][0],bx[k][1]):c.moveTo(bx[k][0],bx[k][1]));c.closePath();c.fill();c.stroke();
 [[0,1],[1,2],[2,3],[3,0],[0,4],[1,5],[2,6],[3,7]].forEach(([a,b])=>{c.beginPath();c.moveTo(bx[a][0],bx[a][1]);c.lineTo(bx[b][0],bx[b][1]);c.stroke()});
 const fx=P(accMul(Rb,[1.05,0,0.06]));c.fillStyle='#eabf70';c.fillText('board +X',fx[0],fx[1]);
 A.cloud.forEach((g,k)=>{const p=P(accMul(Rb,g));c.fillStyle='rgba(183,232,208,'+(0.1+0.6*k/A.cloud.length).toFixed(2)+')';c.fillRect(p[0]-1.5,p[1]-1.5,3,3)});
 if(A.last){const g=A.last.g.map(v=>v||0),tip=accMul(Rb,g);line([0,0,0],tip,'#ffffff',3);const p=P(tip);c.fillStyle='#fff';c.beginPath();c.arc(p[0],p[1],4,0,7);c.fill()}
 c.fillStyle='#6fa58c';c.fillText('board tilt from gravity (low-pass) · white = live vector · dots = last '+A.cloud.length+' samples',6,14)}
function accLoop(){if(A.dirty&&$('acclive').checked&&document.visibilityState!=='hidden'){A.dirty=false;try{accDrawTrend();accDraw3d()}catch(x){}}
 const now=Date.now();if(now-A.rxT>=1000){A.rate=A.rxN*1000/(now-A.rxT);A.rxN=0;A.rxT=now;$('accrate').textContent=A.lastRx&&now-A.lastRx<2000?A.rate.toFixed(0)+' Hz':'no data'}
 requestAnimationFrame(accLoop)}
function accZoom(f){A.win=accWinClamp(A.win*f);$('accwin').value=String([5000,10000,30000,60000,120000,300000,600000].find(v=>v>=A.win)||600000);A.dirty=true}
function accPinch(cv,onScale,onDrag){const pts=new Map();let d0=0;
 cv.addEventListener('pointerdown',e=>{cv.setPointerCapture(e.pointerId);pts.set(e.pointerId,[e.clientX,e.clientY]);if(pts.size==2){const[a,b]=[...pts.values()];d0=Math.hypot(a[0]-b[0],a[1]-b[1])}});
 cv.addEventListener('pointermove',e=>{if(!pts.has(e.pointerId))return;const o=pts.get(e.pointerId);pts.set(e.pointerId,[e.clientX,e.clientY]);
  if(pts.size==2){const[a,b]=[...pts.values()],d=Math.hypot(a[0]-b[0],a[1]-b[1]);if(d0>0&&d>0){onScale(d0/d);d0=d}}else if(pts.size==1&&onDrag)onDrag(e.clientX-o[0],e.clientY-o[1])});
 const up=e=>{pts.delete(e.pointerId);d0=0};cv.addEventListener('pointerup',up);cv.addEventListener('pointercancel',up);
 cv.addEventListener('wheel',e=>{e.preventDefault();onScale(e.deltaY>0?1.2:1/1.2)},{passive:false})}
accPinch($('acctrend'),f=>accZoom(f),null);
accPinch($('acc3d'),f=>{A.z3=Math.min(4,Math.max(0.3,A.z3/f));A.dirty=true},(dx,dy)=>{A.yaw+=dx*0.01;A.pit=Math.min(1.5,Math.max(-1.5,A.pit+dy*0.01));A.dirty=true});
$('acc3d').addEventListener('dblclick',()=>{A.yaw=-0.7;A.pit=0.45;A.z3=1;A.dirty=true});
$('accwin').onchange=()=>{A.win=accWinClamp($('accwin').value);A.dirty=true};$('accscale').onchange=()=>{A.scale=$('accscale').value;A.dirty=true};
$('acczin').onclick=()=>accZoom(0.5);$('acczout').onclick=()=>accZoom(2);
$('accpause').onchange=()=>{A.paused=$('accpause').checked;A.pauseEnd=A.count?A.t[(A.head-1+ACC_BUF)%ACC_BUF]:0;A.dirty=true};
$('accpkr').onclick=()=>{A.peak=[0,0,0,0];accReadout()};
$('accrec').onclick=()=>{if(A.rec){accRecStop('');return}if(A.logN>=ACC_LOG_CAP){$('acclogw').textContent='Logger full — download, then CLEAR.';return}A.rec=true;$('acclogw').textContent='';accLogView()};
$('accclr').onclick=()=>{A.chunks=[];A.logN=0;A.logT0=A.logT1=null;A.warned=false;$('acclogw').textContent='';accLogView()};
$('accdl').onclick=()=>{if(!A.logN){$('acclogw').textContent='Nothing recorded yet.';return}const b=new Blob([accCsv(accLogRows())],{type:'text/csv'}),a=document.createElement('a');
 a.href=URL.createObjectURL(b);a.download='trackbot-accel-'+new Date().toISOString().replace(/[:.]/g,'-')+'.csv';document.body.appendChild(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},1000)};
$('accdivs').onchange=()=>{if($('accdivs').value!=='custom')$('accdiv').value=$('accdivs').value};
$('accapply').onclick=()=>{const z=[0,1,2].map(a=>parseInt($('accz'+a).value,10)),sens=parseInt($('accsens').value,10),div=parseInt($('accdiv').value,10),inv=[0,1,2].reduce((m,a)=>m|($('accinv'+a).checked?1<<a:0),0);
 if(z.some(v=>!Number.isInteger(v)||v<0||v>5000)){$('accmsg').textContent='Zero must be whole mV 0–5000';return}if(!Number.isInteger(sens)||sens<50||sens>2000){$('accmsg').textContent='Sensitivity must be 50–2000 mV/g';return}
 if(!Number.isInteger(div)||div<100||div>1000){$('accmsg').textContent='Divider ×1000 must be 100–1000';return}send({accel_cfg:true,zero_mv:z,sens_mv_g:sens,div_pm:div,inv})};
$('accaz').onclick=()=>{if(confirm('Auto zero: lay the board FLAT with Z pointing up and don\'t touch it. It waits until the board is still (up to 15 s), averages 2 s, then sets X/Y = 0 g and Z = +1 g and saves. Continue?'))send({accel_autozero:true})};
$('accazx').onclick=()=>send({accel_autozero:false});
$('accazboot').onchange=e=>send({accel_az_boot:e.target.checked});
$('acczero').onclick=()=>{if(confirm('Zero all: hold the accelerometer still and FLAT with Z pointing up. X and Y become 0 g, Z becomes +1 g. Continue?'))send({accel_zero:true})};
$('acclive').onchange=()=>{send({accel_stream:$('acclive').checked});A.dirty=true};
function accOnOpen(){send({accel_stream:$('acclive').checked});send({accel:true})}
accLogView();requestAnimationFrame(accLoop);
setInterval(()=>{if(ws&&ws.readyState==1)ws.send(JSON.stringify({accel:true}))},2000);   // calibration/connection state refresh (read-only)
build();connect();
</script></body></html>)HTML";
