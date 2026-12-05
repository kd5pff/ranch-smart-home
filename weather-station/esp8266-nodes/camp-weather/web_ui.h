#pragma once
const char WEB_UI[] PROGMEM = R"HTML(<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CampWeather</title><style>
body{margin:0;background:radial-gradient(circle at 50% 0,#0b1a2e,#02040a 70%);color:#cfe8ff;font-family:monospace,Consolas,"Courier New";min-height:100vh}
h1{text-align:center;letter-spacing:.3em;color:#0ff;text-shadow:0 0 8px #0ff,0 0 20px #08f;margin:14px 0 2px;font-size:22px}
#st{text-align:center;font-size:12px;color:#6af}#st.err{color:#f44;text-shadow:0 0 8px #f00;font-size:16px}
.g{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;padding:12px;max-width:1000px;margin:auto}
.c{background:rgba(0,30,60,.45);border:1px solid #0af4;border-radius:12px;box-shadow:0 0 14px #0af3 inset,0 0 10px #0af2;padding:8px;text-align:center}
.c svg{width:100%;max-width:170px}.v{font-size:26px;font-weight:bold}.l{font-size:11px;letter-spacing:.2em;opacity:.8}
.mm{font-size:11px;opacity:.75}.a{font-size:22px}
.ch{max-width:1000px;margin:auto;padding:0 12px 12px}.ch .c{margin-bottom:12px;text-align:left}canvas{width:100%;height:170px}
.tb button{background:#012;color:#0ff;border:1px solid #0ff6;border-radius:6px;padding:4px 10px;font-family:inherit;margin-right:6px}.tb button.on{background:#0ff3;box-shadow:0 0 8px #0ff}
</style></head><body><h1>CAMP&middot;WEATHER</h1><div id="st">connecting…</div>
<div class="g" id="g"></div>
<div class="ch"><div class="tb"><button id="bl" class="on">LIVE 20 MIN</button><button id="bh">24 HOURS</button></div><br>
<div class="c"><div class="l">TEMPERATURE °F</div><canvas id="c0"></canvas></div>
<div class="c"><div class="l">HUMIDITY %</div><canvas id="c1"></canvas></div>
<div class="c"><div class="l">PRESSURE inHg</div><canvas id="c2"></canvas></div></div>
<script>
const M=[{k:'t',n:'TEMP',u:'°F',min:0,max:110,col:'#ff3cac',d:1},{k:'h',n:'HUMIDITY',u:'%',min:0,max:100,col:'#00e5ff',d:0},
{k:'inhg',n:'PRESSURE',u:'inHg',min:28,max:31,col:'#b46cff',d:2},{k:'d',n:'DEW POINT',u:'°F',min:0,max:90,col:'#39ff88',d:1}];
const g=document.getElementById('g');
M.forEach((m,i)=>{g.insertAdjacentHTML('beforeend',`<div class="c"><svg viewBox="0 0 200 130"><defs><filter id="f${i}"><feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>
<path d="M20 110 A80 80 0 0 1 180 110" stroke="#123" stroke-width="14" fill="none" stroke-linecap="round"/>
<path id="arc${i}" d="M20 110 A80 80 0 0 1 180 110" stroke="${m.col}" stroke-width="14" fill="none" stroke-linecap="round" filter="url(#f${i})" pathLength="100" stroke-dasharray="0 100"/>
<text x="100" y="95" text-anchor="middle" fill="${m.col}" font-size="30" font-family="monospace" id="v${i}" filter="url(#f${i})">--</text>
<text x="100" y="122" text-anchor="middle" fill="#9bd" font-size="12" font-family="monospace">${m.u}</text></svg>
<div class="l">${m.n} <span class="a" id="a${i}"></span></div><div class="mm" id="m${i}"></div></div>`)});
const AR=['▼','▬','▲'],AC=['#4af','#888','#f84'];
function fx(v,d){return v==null?'--':(+v).toFixed(d)}
async function cur(){try{const r=await fetch('/api/current');const j=await r.json();
 const st=document.getElementById('st');
 if(!j.ok){st.className='err';st.textContent='⚠ SENSOR OFFLINE — check BME280 wiring (SDA D2, SCL D1, 3V3, GND)';}
 else{st.className='';st.textContent='ONLINE · uptime '+Math.floor(j.uptime/3600)+'h '+Math.floor(j.uptime%3600/60)+'m';}
 if(j.p!=null)j.inhg=j.p*0.02953;
 M.forEach((m,i)=>{const v=j[m.k];document.getElementById('v'+i).textContent=fx(v,m.d);
  const pct=v==null?0:Math.max(0,Math.min(100,(v-m.min)/(m.max-m.min)*100));document.getElementById('arc'+i).setAttribute('stroke-dasharray',pct+' 100');
  const ti=m.k=='t'?0:m.k=='h'?1:m.k=='inhg'?2:-1;const a=document.getElementById('a'+i);
  if(ti>=0){const t=j.tr[ti];a.textContent=AR[t+1];a.style.color=AC[t+1];}
  let mm='';if(ti>=0){const kk=['t','h','p'][ti],cv=x=>x==null?null:(ti==2?x*0.02953:x),dd=ti==2?2:m.d;
   mm='boot '+fx(cv(j.boot[kk][0]),dd)+'–'+fx(cv(j.boot[kk][1]),dd)+'<br>24h '+fx(cv(j.day[kk][0]),dd)+'–'+fx(cv(j.day[kk][1]),dd);
   if(ti==2&&j.p!=null)mm+='<br>'+fx(j.p,1)+' hPa';}
  document.getElementById('m'+i).innerHTML=mm;});
}catch(e){document.getElementById('st').textContent='link lost…';}}
let mode='live',H=null;
async function hist(){try{H=await (await fetch('/api/history')).json();draw();}catch(e){}}
function draw(){if(!H)return;const arr=H[mode],step=mode=='live'?H.liveStep:H.histStep;
 const tf=[s=>s[0]/10,s=>s[1]/10,s=>(s[2]/10+800)*0.02953],cols=['#ff3cac','#00e5ff','#b46cff'],dp=[1,0,2];
 for(let c=0;c<3;c++){const cv=document.getElementById('c'+c),r=cv.getBoundingClientRect(),dpr=window.devicePixelRatio||1;
  cv.width=r.width*dpr;cv.height=r.height*dpr;const x=cv.getContext('2d');x.scale(dpr,dpr);const W=r.width,Hh=r.height,L=44,B=18;
  x.clearRect(0,0,W,Hh);x.strokeStyle='#0af3';x.fillStyle='#7ac';x.font='10px monospace';
  if(arr.length<2){x.fillText('collecting data…',L,Hh/2);continue;}
  const vals=arr.map(tf[c]);let lo=Math.min(...vals),hi=Math.max(...vals);if(hi-lo<0.1){lo-=.5;hi+=.5}
  const span=(arr.length-1)*step;
  for(let k=0;k<=4;k++){const y=4+(Hh-B-8)*k/4;x.beginPath();x.moveTo(L,y);x.lineTo(W,y);x.stroke();x.fillText((hi-(hi-lo)*k/4).toFixed(dp[c]),2,y+3);}
  for(let k=0;k<=4;k++){const xx=L+(W-L-4)*k/4,ago=span*(1-k/4);x.fillText(ago<1?'now':(mode=='live'?Math.round(ago/60)+'m':(ago/3600).toFixed(1)+'h')+(ago<1?'':' ago'),xx-14,Hh-4);}
  x.beginPath();vals.forEach((v,i)=>{const xx=L+(W-L-4)*i/(vals.length-1),y=4+(Hh-B-8)*(hi-v)/(hi-lo);i?x.lineTo(xx,y):x.moveTo(xx,y)});
  x.strokeStyle=cols[c];x.lineWidth=2;x.shadowColor=cols[c];x.shadowBlur=10;x.stroke();x.shadowBlur=0;x.lineWidth=1;}}
const bl=document.getElementById('bl'),bh=document.getElementById('bh');
bl.onclick=()=>{mode='live';bl.className='on';bh.className='';draw()};bh.onclick=()=>{mode='hist';bh.className='on';bl.className='';draw()};
window.onresize=draw;cur();hist();setInterval(cur,5000);setInterval(hist,30000);
</script></body></html>)HTML";
