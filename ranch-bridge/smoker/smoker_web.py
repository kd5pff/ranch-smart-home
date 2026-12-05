"""Smoker page + API for ranch-weather-web (read-only; data from pitboss-bridge)."""
import json, sqlite3, time
from pathlib import Path
BASE = Path.home() / "ranch-bridge" / "smoker"

def _hist(hours):
    try:
        con = sqlite3.connect(f"file:{BASE/'history.db'}?mode=ro", uri=True)
        since = time.time() - hours * 3600
        rows = con.execute("SELECT ts,on_,grill,setp,p1,p2,p3,p4 FROM readings WHERE ts>=? ORDER BY ts", (since,)).fetchall()
        ev = con.execute("SELECT ts,kind,msg FROM events WHERE ts>=? ORDER BY ts DESC LIMIT 20", (since,)).fetchall()
        con.close()
    except Exception:
        return {"points": [], "events": []}
    step = max(1, len(rows) // 400)
    pts = [dict(zip(("ts", "on", "grill", "set", "p1", "p2", "p3", "p4"), r)) for r in rows[::step]]
    return {"points": pts, "events": [{"ts": t, "kind": k, "msg": m} for t, k, m in ev]}

def handle(h, path, qs):
    if path == "/smoker":
        h._send(200, PAGE.encode(), "text/html; charset=utf-8"); return True
    if path == "/api/smoker":
        try:
            d = json.loads((BASE / "latest.json").read_text())
            d["age_s"] = round(time.time() - d.get("ts", 0))
            if d["age_s"] > 120: d["online"] = False
            h._send_json(200, d)
        except FileNotFoundError:
            h._send_json(503, {"error": "no smoker data yet", "online": False})
        return True
    if path == "/api/smoker/history":
        try: hrs = min(72.0, float(qs.get("hours", ["12"])[0]))
        except ValueError: hrs = 12.0
        h._send_json(200, _hist(hrs)); return True
    return False

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Ranch Smoker</title>
<style>
:root{--bg:#0f1410;--card:#1a231c;--text:#e8efe6;--muted:#9aab9a;--accent:#7cb87c;--warn:#d4a574;--bad:#e07a6a;--border:#2a362c}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--text);
background:radial-gradient(1200px 600px at 10% -10%,#3a2a1e 0%,var(--bg) 55%);min-height:100vh}
header{padding:1.25rem 1.5rem .5rem;display:flex;justify-content:space-between;align-items:baseline;gap:1rem;flex-wrap:wrap}
h1{margin:0;font-size:1.4rem;font-weight:650}a{color:var(--accent)}
h2{margin:1.25rem 0 .6rem;font-size:1.05rem;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:.05em;max-width:980px;padding:0 1.5rem}
.sub{color:var(--muted);font-size:.9rem}
main.cards{padding:.75rem 1.5rem .5rem;display:grid;gap:.9rem;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));max-width:980px}
.card{background:color-mix(in srgb,var(--card) 92%,transparent);border:1px solid var(--border);border-radius:14px;padding:1rem 1.1rem}
.label{color:var(--muted);font-size:.78rem;text-transform:uppercase;letter-spacing:.06em}
.value{font-size:1.85rem;font-weight:650;margin-top:.25rem;line-height:1.1}.unit{font-size:.95rem;color:var(--muted)}
.small{font-size:.85rem;color:var(--muted);margin-top:.3rem}
.ok{color:var(--accent)}.warn{color:var(--warn)}.bad{color:var(--bad)}
.section{max-width:980px;padding:0 1.5rem .5rem}.pill{display:inline-block;padding:.2rem .6rem;border-radius:99px;border:1px solid var(--border);margin:.15rem;font-size:.85rem}
.pill.on{border-color:var(--accent);color:var(--accent)}.pill.err{border-color:var(--bad);color:var(--bad)}
button{border:1px solid var(--border);background:var(--card);color:var(--text);border-radius:8px;padding:.3rem .7rem;cursor:pointer}
button.sel{border-color:var(--accent)}svg{width:100%;height:260px}footer{padding:0 1.5rem 1.5rem;color:var(--muted);font-size:.8rem}
</style></head><body>
<header><div><h1>Ranch Smoker</h1><div class="sub">Pit Boss · read-only · <a href="/">← Weather</a></div></div>
<div class="sub" id="upd">Waiting for data…</div></header>
<main class="cards">
<div class="card"><div class="label">Grill</div><div class="value" id="grill">—</div><div class="small" id="setp"></div></div>
<div class="card"><div class="label">Status</div><div class="value" id="status">—</div><div class="small" id="model"></div></div>
<div class="card"><div class="label">Probe 1</div><div class="value" id="p1">—</div><div class="small" id="p1t"></div></div>
<div class="card"><div class="label">Probe 2</div><div class="value" id="p2">—</div><div class="small" id="p2t"></div></div>
<div class="card"><div class="label">Probe 3</div><div class="value" id="p3">—</div><div class="small" id="p3t"></div></div>
<div class="card"><div class="label">Probe 4</div><div class="value" id="p4">—</div><div class="small" id="p4t"></div></div>
</main>
<h2>Components &amp; alerts</h2><div class="section" id="pills"></div>
<h2>Cook history</h2><div class="section"><div style="margin-bottom:.5rem">
<button data-h="3">3h</button><button data-h="12" class="sel">12h</button><button data-h="24">24h</button><button data-h="72">3d</button></div>
<svg id="chart" viewBox="0 0 900 260" preserveAspectRatio="none"></svg>
<div class="small">Grill <span style="color:#e07a6a">━</span> Set <span style="color:#9aab9a">┅</span> P1 <span style="color:#6a9fd4">━</span> P2 <span style="color:#d4a574">━</span> P3 <span style="color:#b48ad4">━</span> P4 <span style="color:#7cb87c">━</span></div></div>
<h2>Recent alerts</h2><div class="section small" id="events">None</div>
<footer>Data from pitboss-bridge (MQTT ranch/smoker/state). This page never controls the grill.</footer>
<script>
let hrs=12;const $=id=>document.getElementById(id);const f=v=>(v==null||v<=0)?null:Math.round(v);
async function cur(){try{const r=await fetch('/api/smoker?_='+Date.now(),{cache:'no-store'});const d=await r.json();
 const s=d.state||{};const on=d.online&&s.moduleIsOn;
 $('upd').textContent=d.online?('Updated '+new Date(d.ts*1000).toLocaleTimeString()):('Offline'+(d.ts?' · last '+new Date(d.ts*1000).toLocaleString():''));
 $('upd').className='sub '+(d.online?'ok':'warn');
 $('grill').innerHTML=(f(s.grillTemp)??'—')+'<span class="unit"> °F</span>';
 $('setp').textContent=f(s.grillSetTemp)?('Set '+f(s.grillSetTemp)+'°F'):'';
 $('status').textContent=!d.online?'Offline':(on?'Cooking':'Off');$('status').className='value '+(!d.online?'warn':on?'ok':'');
 $('model').textContent=(d.model||'')+(d.mcu_fw?' · fw '+d.mcu_fw:'');
 for(let i=1;i<=4;i++){const v=f(s['p'+i+'Temp']);$('p'+i).innerHTML=v?v+'<span class="unit"> °F</span>':'<span class="unit">not connected</span>';
  const t=(d.probe_targets||{})['p'+i]||(i==1&&s.p1Target>=100?s.p1Target:null);
  $('p'+i+'t').textContent=t?('Target '+t+'°F'+(v?' · '+Math.max(0,t-v)+'° to go':'')):'';$('p'+i).className='value'+(t&&v>=t?' ok':'');}
 const P=[['fanState','Fan'],['hotState','Igniter'],['motorState','Auger'],['lightState','Light']].map(([k,n])=>`<span class="pill ${s[k]?'on':''}">${n} ${s[k]?'on':'off'}</span>`);
 const E={err1:'Err1',err2:'Err2',err3:'Err3',highTempErr:'High temp',fanErr:'Fan err',hotErr:'Igniter err',motorErr:'Auger err',noPellets:'No pellets',erL:'ErL'};
 const errs=Object.keys(E).filter(k=>s[k]).map(k=>`<span class="pill err">${E[k]}</span>`);
 $('pills').innerHTML=P.join('')+(errs.length?errs.join(''):'<span class="pill on">No errors · pellets OK</span>');
}catch(e){$('upd').textContent='No data';}}
async function hist(){const r=await fetch('/api/smoker/history?hours='+hrs+'&_='+Date.now());const d=await r.json();const p=d.points;const svg=$('chart');
 if(!p.length){svg.innerHTML='<text x="20" y="40" fill="#9aab9a">No history yet</text>';}else{
 const t0=p[0].ts,t1=Math.max(p[p.length-1].ts,t0+1);const keys=['grill','set','p1','p2','p3','p4'];let mx=100;
 p.forEach(q=>keys.forEach(k=>{if(q[k]>0)mx=Math.max(mx,q[k])}));mx=Math.ceil(mx/50)*50+25;
 const X=t=>20+(t-t0)/(t1-t0)*870,Y=v=>245-v/mx*230;
 const C={grill:'#e07a6a',set:'#9aab9a',p1:'#6a9fd4',p2:'#d4a574',p3:'#b48ad4',p4:'#7cb87c'};let o='';
 for(let g=0;g<=mx;g+=50)o+=`<line x1="20" x2="890" y1="${Y(g)}" y2="${Y(g)}" stroke="#2a362c"/><text x="22" y="${Y(g)-2}" fill="#9aab9a" font-size="10">${g}°</text>`;
 keys.forEach(k=>{let d='',pen=false;p.forEach(q=>{if(q[k]>0){d+=(pen?'L':'M')+X(q.ts).toFixed(1)+' '+Y(q[k]).toFixed(1);pen=true}else pen=false});
  if(d)o+=`<path d="${d}" fill="none" stroke="${C[k]}" stroke-width="2" ${k=='set'?'stroke-dasharray="5 4"':''}/>`;});
 o+=`<text x="20" y="258" fill="#9aab9a" font-size="10">${new Date(t0*1000).toLocaleTimeString()}</text><text x="820" y="258" fill="#9aab9a" font-size="10">${new Date(t1*1000).toLocaleTimeString()}</text>`;svg.innerHTML=o;}
 $('events').innerHTML=d.events.length?d.events.map(e=>new Date(e.ts*1000).toLocaleString()+' — '+e.msg).join('<br>'):'None';}
document.querySelectorAll('button[data-h]').forEach(b=>b.onclick=()=>{hrs=+b.dataset.h;document.querySelectorAll('button[data-h]').forEach(x=>x.classList.toggle('sel',x==b));hist();});
cur();hist();setInterval(cur,10000);setInterval(hist,60000);
</script></body></html>"""
