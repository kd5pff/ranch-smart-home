"""Headless Android-Chrome-like test of the v0.2.4/v0.2.5 tilt card with simulated deviceorientation events (fake board)."""
import json, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
src=(ROOT/'page.h').read_text(); html=src[src.index('R"HTML(')+7:src.rindex(')HTML"')]
LED=dict(available=True,pin=13,invert=False,freq_hz=1000,on=False,pct=20,saved=True,save_fail=0)
ch=[dict(en=False,us=1500,min=1000,center=1500,max=2000,saved=True) for _ in range(16)]
ch[1].update(min=1100,center=1400,max=1900)
sent=[]
def servos(): return json.dumps(dict(type='servos',fw='0.2.8-firebeetle-servo-tuner',abs_min=500,abs_max=2500,hold_ms=1500,pca_ready=True,nvs_ok=True,nvs_write_fail=0,enabled_mask=0,led=LED,ch=ch))
def status(): return json.dumps(dict(type='status',fw='0.2.4',oe_commanded_high=True,pca_present=True,servo_enabled_mask=sum(1<<i for i,c in enumerate(ch) if c['en']),led_on=False,servo_source='boot',servo_hold_age_ms=0,servo_max_hold_gap_ms=0,servo_timeouts=0,oe_low_count=0,oe_low_total_ms=0))
def on_ws(ws):
    ws.send(status()); ws.send(servos())
    def m(x):
        o=json.loads(x); sent.append((time.monotonic(),o))
        if 'servo_enable' in o: c=ch[o['servo_enable']]; c['en']=o['on']; c['us']=c['center']; ws.send(servos())
        elif 'servo' in o and ch[o['servo']]['en']: c=ch[o['servo']]; c['us']=max(c['min'],min(c['max'],o['us']))
        elif o.get('stop'):
            for c in ch: c['en']=False
            ws.send(status()); ws.send(servos())
    ws.on_message(m)
ok=0
def check(c,l):
    global ok
    if not c: print('FAIL',l); sys.exit(1)
    ok+=1
def servo_msgs(since,chn=None): return [o for t,o in sent[since:] if 'servo' in o and (chn is None or o['servo']==chn)]
PW=sync_playwright().start()
def run(secure):
    if True:
        p=PW
        b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=(['--unsafely-treat-insecure-origin-as-secure=http://bot.test'] if secure else []))  # same as the chrome://flags entry
        ctx=b.new_context(viewport={'width':412,'height':915},is_mobile=True,has_touch=True,
            user_agent='Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36')
        pg=ctx.new_page()
        pg.add_init_script("window.__ori=(b,g)=>window.dispatchEvent(new DeviceOrientationEvent('deviceorientation',{alpha:0,beta:b,gamma:g}));"
                           "window.__hide=()=>{Object.defineProperty(document,'hidden',{get:()=>true,configurable:true});Object.defineProperty(document,'visibilityState',{get:()=>'hidden',configurable:true});document.dispatchEvent(new Event('visibilitychange'))};")
        pg.route('http://bot.test/',lambda r:r.fulfill(body=html,content_type='text/html'))
        pg.route('http://bot.test/api/stop',lambda r:r.fulfill(body=status(),content_type='application/json'))
        pg.route_web_socket('ws://bot.test/ws',on_ws)
        pg.goto('http://bot.test/'); pg.wait_for_timeout(1300)
        return b,pg
# ---------- insecure context (plain http, flag not set) ----------
b,pg=run(False)
check('chrome://flags' in pg.locator('#tmsg').inner_text() and 'Insecure origins treated as secure' in pg.locator('#tmsg').inner_text() and 'http://ROBOT_IP' in pg.locator('#tmsg').inner_text(),'insecure-context message with flag steps')
pg.locator('#grid .card').nth(0).locator('.en').click(); pg.wait_for_timeout(200)
pg.locator('#tarm').click(); pg.wait_for_timeout(150)
check(not pg.locator('#tarm').is_checked(),'cannot arm on insecure page')
b.close()
# ---------- secure (flag set) ----------
for c in ch: c['en']=False
sent.clear()
b,pg=run(True)
check(pg.evaluate('window.isSecureContext && ("DeviceOrientationEvent" in window)'),'flag makes the http page a secure context with DeviceOrientationEvent')
check('chrome://flags' in pg.locator('#tmsg').inner_text(),'no-events-yet hint after 1 s when nothing arrives')
# not armed: orientation events produce no servo sends
n=len(sent)
for k in range(10): pg.evaluate(f'__ori({k*3},{k*3})'); pg.wait_for_timeout(20)
check(not servo_msgs(n),'no sends while disarmed')
# arming with ch0/ch1 disabled is refused
pg.locator('#tarm').click(); pg.wait_for_timeout(100)
check(not pg.locator('#tarm').is_checked() and 'Enable CH 00' in pg.locator('#tmsg').inner_text(),'arm requires CH00/CH01 enabled')
check(not any('servo_enable' in o for _,o in sent),'tilt never sends servo_enable')
# enable ch0 + ch1 normally, then arm
for i in (0,1): pg.locator('#grid .card').nth(i).locator('.en').click(); pg.wait_for_timeout(150)
pg.locator('#trange').fill('30'); pg.locator('#trange').dispatch_event('change'); pg.locator('#tdead').fill('2'); pg.locator('#tdead').dispatch_event('change')
setr=lambda id,v: pg.evaluate("([id,v])=>{const e=document.getElementById(id);e.value=v;e.dispatchEvent(new Event('input'));e.dispatchEvent(new Event('change'))}",[id,v])
setr('tsmooth',0); setr('tslew',0)   # v0.2.4 sections below run unfiltered
pg.locator('#tarm').click(); pg.wait_for_timeout(50)
check(pg.locator('#tarm').is_checked(),'armed')
mp=lambda rel,c,r=30,d=2,inv=False: pg.evaluate('([a,c,r,d,i])=>__tiltMap(a,c,r,d,i)',[rel,c,r,d,inv])
c0=dict(min=1000,center=1500,max=2000); c1=dict(min=1100,center=1400,max=1900)
check(mp(0,c0)==1500 and mp(1.9,c0)==1500 and mp(-2,c0)==1500,'deadband → center')
check(mp(30,c0)==2000 and mp(-30,c0)==1000 and mp(80,c0)==2000 and mp(-80,c0)==1000,'±range full travel, clamped')
check(mp(16,c0)==1750 and mp(-16,c0)==1250,'linear outside deadband')
check(mp(30,c1)==1900 and mp(-30,c1)==1100 and mp(16,c1)==1650 and mp(-16,c1)==1250,'uses each channel own min/center/max (asymmetric)')
check(mp(16,c0,inv=True)==1250,'invert')
# live: zero at first reading (beta=10,gamma=5), then tilt
n=len(sent); pg.evaluate('__ori(10,5)'); pg.wait_for_timeout(60)
pg.evaluate('__ori(10,35)'); pg.wait_for_timeout(60)          # roll +30 → ch0 max
pg.evaluate('__ori(-20,35)'); pg.wait_for_timeout(60)         # pitch -30 → ch1 min
s0=servo_msgs(n,0); s1=servo_msgs(n,1)
check(s0 and s0[-1]['us']==2000,'roll → ch0 max'); check(s1 and s1[-1]['us']==1100,'pitch → ch1 min (own limits)')
check('CH00 2000' in pg.locator('#tlive').inner_text() and 'CH01 1100' in pg.locator('#tlive').inner_text(),'live readout')
# invert roll
pg.locator('#tinvr').check(); pg.locator('#tinvr').dispatch_event('change')
pg.evaluate('__ori(-20,21)'); pg.wait_for_timeout(60)        # roll +16 inverted → 1250
check(servo_msgs(n,0)[-1]['us']==1250,'invert roll live'); pg.locator('#tinvr').uncheck(); pg.locator('#tinvr').dispatch_event('change')
# zero button re-centres
pg.evaluate('__ori(30,25)'); pg.wait_for_timeout(60); pg.locator('#tzero').click(); n=len(sent)
pg.evaluate('__ori(30,25.5)'); pg.wait_for_timeout(60)
check(servo_msgs(n,0) and servo_msgs(n,0)[-1]['us']==1500,'zero/calibrate sets neutral')
# rate limit: 60 events over ~300 ms with steadily changing roll → ≤ ~300/45+2 sends per channel; tiny changes suppressed
n=len(sent); t0=time.monotonic()
for k in range(60): pg.evaluate(f'__ori(30,{25+k*0.4})'); pg.wait_for_timeout(5)
dur=(time.monotonic()-t0)*1000; pg.wait_for_timeout(80); cnt=len(servo_msgs(n,0))
check(2<=cnt<=dur/45+3,f'rate limit ({cnt} sends in {dur:.0f} ms)')
ts=[t for t,o in sent[n:] if o.get('servo')==0]; gaps=[(b2-a2)*1000 for a2,b2 in zip(ts,ts[1:])]
check(all(g>=38 for g in gaps),f'min gap ≥ ~45 ms (min {min(gaps) if gaps else 0:.0f})')
last=servo_msgs(n,0)[-1]['us']; check(last==mp(59*0.4,c0),f'trailing send delivers final value ({last})')
n=len(sent); pg.evaluate('__ori(30,48.7)'); pg.wait_for_timeout(80)
check(not servo_msgs(n,0),'change < 3 µs not sent')
# keep-alive continues while armed
n=len(sent); 
for k in range(4): pg.evaluate('__ori(30,55)'); pg.wait_for_timeout(110)
check(any('servo_hold' in o for _,o in sent[n:]),'keep-alive still sent')
# stale events (>500 ms) → disarm + center, then silence
n=len(sent); pg.wait_for_timeout(750)
check(not pg.locator('#tarm').is_checked() and 'stopped' in pg.locator('#tmsg').inner_text(),'disarm on stale events')
cs=servo_msgs(n); check({'servo':0,'us':1500} in cs and {'servo':1,'us':1400} in cs,'center both on stale disarm')
n=len(sent); pg.evaluate('__ori(0,60)'); pg.wait_for_timeout(100); check(not servo_msgs(n),'no sends after disarm')
# rotation change → disarm + center
pg.locator('#tarm').click(); pg.evaluate('__ori(0,0)'); pg.wait_for_timeout(60); n=len(sent)
pg.evaluate("window.dispatchEvent(new Event('orientationchange'))"); pg.wait_for_timeout(60)
check(not pg.locator('#tarm').is_checked() and 'rotated' in pg.locator('#tmsg').inner_text() and {'servo':0,'us':1500} in servo_msgs(n),'disarm on rotation')
# STOP → disarm (and stop sent)
pg.locator('#tarm').click(); pg.evaluate('__ori(0,0)'); pg.wait_for_timeout(60)
pg.locator('#stop').click(); pg.wait_for_timeout(150)
check(not pg.locator('#tarm').is_checked() and any(o.get('stop') for _,o in sent[-5:]),'disarm on STOP')
n=len(sent); pg.evaluate('__ori(0,40)'); pg.wait_for_timeout(100); check(not servo_msgs(n),'no sends after STOP')
# hidden → center then stop
for i in (0,1): pg.locator('#grid .card').nth(i).locator('.en').click(); pg.wait_for_timeout(150)
pg.locator('#tarm').click(); pg.evaluate('__ori(0,0)'); pg.wait_for_timeout(60); n=len(sent)
pg.evaluate('__hide()'); pg.wait_for_timeout(150)
seq=[o for _,o in sent[n:]]
ci=[k for k,o in enumerate(seq) if o.get('servo')==0 and o.get('us')==1500]; si=[k for k,o in enumerate(seq) if o.get('stop')]
check(not pg.locator('#tarm').is_checked() and ci and si and ci[0]<si[0],'hidden → center then stop')
check(not any(o.get('servo') is not None and o.get('servo')>1 for _,o in sent),'only ch0/ch1 driven by tilt')
b.close()
# ================= v0.2.5 smoothing + max speed =================
for c in ch: c['en']=False
sent.clear()
b,pg=run(True)
setr=lambda id,v: pg.evaluate("([id,v])=>{const e=document.getElementById(id);e.value=v;e.dispatchEvent(new Event('input'));e.dispatchEvent(new Event('change'))}",[id,v])
check(pg.eval_on_selector('#tsmooth','e=>e.value')=='60' and pg.eval_on_selector('#tslew','e=>e.value')=='1500','defaults: smoothing 60, max speed 1500 µs/s')
check('τ 288 ms' in pg.locator('#tsmoothv').inner_text() and '1500 µs/s' in pg.locator('#tslewv').inner_text(),'labels show tau and speed')
tau=lambda s_: pg.evaluate('s=>__smoothTau(s)',s_)
check(tau(0)==0 and abs(tau(60)-288)<1e-9 and tau(100)==800 and tau(30)<tau(60)<tau(90),'smoothing → tau 0..800 ms, monotonic')
check(abs(pg.evaluate('__lpfAlpha(100,100)')-(1-2.718281828459045**-1))<1e-12 and pg.evaluate('__lpfAlpha(16,0)')==1,'alpha = 1-exp(-dt/tau); tau 0 → passthrough')
FEED="([g,b,steps,dt,t0])=>{let t=t0;for(let k=0;k<steps;k++){t+=dt;__tiltFeed(b,g,t)}return [__tiltT.f.r,__tiltT.f.p,t]}"
E1=1-2.718281828459045**-1
def step(s_,dt,dur,mag=20.0):
    setr('tsmooth',s_)
    pg.evaluate('()=>{__tiltT.f=null;__tiltT.ft=null;__tiltFeed(0,0,100000)}')
    r,p_,_=pg.evaluate(FEED,[mag,-mag,round(dur/dt),dt,100000]); return r,p_
n=len(sent)
for s_ in (30,60,90):
    T_=tau(s_); r,p_=step(s_,T_/50,T_)
    check(abs(r-20*E1)<1e-6 and abs(p_+20*E1)<1e-6,f'step reaches 63.2% at t=tau (s={s_}, tau={T_:.0f} ms, got {r:.3f})')
r30,_=step(30,10,150); r90,_=step(90,10,150)
check(r30>r90+5,f'more smoothing = slower response at 150 ms ({r30:.1f} vs {r90:.1f})')
r0,_=step(0,10,10); check(r0==20,'smoothing 0 = no filtering')
a5,_=step(60,5,400); a40,_=step(60,40,400)
check(abs(a5-a40)<1e-9,f'dt independent: 5 ms vs 40 ms events give same value at 400 ms ({a5:.6f}/{a40:.6f})')
pg.evaluate('()=>{__tiltT.f=null;__tiltT.ft=null;__tiltFeed(0,0,0)}')
irr=pg.evaluate('()=>{let t=0;for(const d of [3,17,9,41,30,12,8,50,80,150]){t+=d;__tiltFeed(0,20,t)}return __tiltT.f.r}')
pg.evaluate('()=>{__tiltT.f=null;__tiltT.ft=null;__tiltFeed(0,0,0)}')
reg=pg.evaluate('()=>{let t=0;for(let k=0;k<40;k++){t+=10;__tiltFeed(0,20,t)}return __tiltT.f.r}')
check(abs(irr-reg)<1e-9,'irregular event timing gives same result')
check(not servo_msgs(n),'filter alone (disarmed) sends nothing')
# no jump on arm
for i in (0,1): pg.locator('#grid .card').nth(i).locator('.en').click(); pg.wait_for_timeout(150)
setr('tsmooth',100); setr('tslew',0)
pg.evaluate('()=>{__tiltT.f=null;__tiltT.ft=null;__tiltFeed(0,0,200000);__tiltFeed(0,25,200010)}')
check(pg.evaluate('__tiltT.f.r')<2,'filter lagging before arm')
pg.locator('#tarm').click(); pg.wait_for_timeout(50); n=len(sent)
pg.evaluate('()=>{__tiltFeed(0,25,200030)}'); pg.wait_for_timeout(60)
pg.evaluate('()=>{__tiltFeed(0,25,200050)}'); pg.wait_for_timeout(60)
s0=servo_msgs(n,0); check(s0 and all(o['us']==1500 for o in s0) and pg.evaluate('__tiltT.f.r')==25,'arming starts filter at current reading: no jump (center)')
check('raw → filtered' in pg.locator('#traw').inner_text(),'raw vs filtered readout shown')
n=len(sent); pg.evaluate('()=>{__tiltFeed(0,55,200300)}'); pg.wait_for_timeout(60)
v=servo_msgs(n,0)[-1]['us']; check(1500<v<1800,f'smoothed output eases in (got {v}, unfiltered would be 2000)')
check('roll 30.0° → ' in pg.locator('#traw').inner_text(),'raw angle shown alongside filtered')
pg.locator('#tzero').click(); n=len(sent)
check(pg.evaluate('__tiltT.f.r')==55,'zero resets filter to current reading')
pg.evaluate('()=>{__tiltFeed(0,55,200350)}'); pg.wait_for_timeout(60)
check(servo_msgs(n,0) and servo_msgs(n,0)[-1]['us']==1500,'after zero → center, no filtered drift')
# slew
setr('tsmooth',0); setr('tslew',1000)
outs=pg.evaluate('()=>{const o=[];__tiltFeed(0,55,200400);let t=200400;for(let k=0;k<30;k++){t+=10;__tiltFeed(0,85,t);o.push(__tiltT.out[0])}return o}')
d=[b2-a2 for a2,b2 in zip([1500]+outs,outs)]
check(max(d)<=10+1e-9 and min(d)>=0,f'slew ≤ 1000 µs/s (max {max(d):.2f} µs per 10 ms)')
check(abs(outs[-1]-1800)<1e-6,f'after 300 ms at 1000 µs/s → 1800 µs (got {outs[-1]:.1f})')
pg.wait_for_timeout(80); check(servo_msgs(n,0)[-1]['us']==1800,'sent value follows slew-limited output')
setr('tslew',0); n=len(sent); pg.evaluate('()=>{__tiltFeed(0,85,200800)}'); pg.wait_for_timeout(60)
check(servo_msgs(n,0)[-1]['us']==2000,'max speed off → immediate')
check(pg.locator('#tslewv').inner_text()=='off','off label')
setr('tslew',200); n=len(sent); pg.wait_for_timeout(750)
cs=servo_msgs(n); check(not pg.locator('#tarm').is_checked() and {'servo':0,'us':1500} in cs and {'servo':1,'us':1400} in cs,'stale disarm still centers both directly')
n=len(sent); pg.evaluate('()=>__tiltFeed(0,0,201700)'); pg.wait_for_timeout(80); check(not servo_msgs(n),'no sends after disarm')
setr('tsmooth',25); setr('tslew',800)
pg.reload(); pg.wait_for_timeout(800)
check(pg.eval_on_selector('#tsmooth','e=>e.value')=='25' and pg.eval_on_selector('#tslew','e=>e.value')=='800' and '800 µs/s' in pg.locator('#tslewv').inner_text(),'smoothing / max speed persist in browser storage')
check(not pg.locator('#tarm').is_checked(),'arm still not persisted')
check(not any(o.get('servo') is not None and o.get('servo')>1 for _,o in sent),'only ch0/ch1 driven')
b.close()
PW.stop()
print(f'tilt_test: {ok} checks passed')
