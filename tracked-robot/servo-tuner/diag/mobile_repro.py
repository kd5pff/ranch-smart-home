"""Mobile-emulated Chrome (touch, 4x CPU throttle) drives the REAL page.h of v0.2.2 and v0.2.3 against a fake board.
Records the page's own send schedule (enable, drag, idle), checks for spurious stop/visibility/pagehide, then pushes that
schedule through the phone->ESP32 network model into the REAL Tuner (hold_harness.cpp) for each firmware version."""
import os
import json, time, random, subprocess, sys, statistics
from pathlib import Path
from playwright.sync_api import sync_playwright
import netsim
BASE=Path(os.environ.get('SERVO_TUNER_DIR', '.'))
def page_html(v):
    s=(BASE/f'servo-tuner-{v}/tracked-bot-servo-tuner/page.h').read_text(); return s[s.index('R"HTML(')+7:s.rindex(')HTML"')]
def record(v):
    ch=[dict(en=False,us=1500,min=1000,center=1500,max=2000,saved=True) for _ in range(16)]
    LED=dict(available=True,pin=13,invert=False,freq_hz=1000,on=False,pct=20,saved=True,save_fail=0)
    log=[]; t0=[None]
    def servos(): return json.dumps(dict(type='servos',fw=v,abs_min=500,abs_max=2500,hold_ms=500,pca_ready=True,nvs_ok=True,nvs_write_fail=0,enabled_mask=0,led=LED,ch=ch))
    def status(): return json.dumps(dict(type='status',fw=v,oe_commanded_high=True,pca_present=True,servo_enabled_mask=sum(1<<i for i,c in enumerate(ch) if c['en']),led_on=False,servo_source='boot',servo_hold_age_ms=0,servo_max_hold_gap_ms=0,servo_timeouts=0,oe_low_count=0,oe_low_total_ms=0))
    def on_ws(ws):
        ws.send(status()); ws.send(servos())
        def m(x):
            o=json.loads(x); now=time.monotonic()*1000
            if 'servo_enable' in o: ch[0]['en']=o['on']; t0[0]=now; ws.send(servos())
            if t0[0] is not None: log.append((now-t0[0],o))
        ws.on_message(m)
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path='/usr/bin/google-chrome')
        ctx=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,device_scale_factor=3,
            user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1')
        pg=ctx.new_page(); cdp=ctx.new_cdp_session(pg); cdp.send('Emulation.setCPUThrottlingRate',{'rate':4})
        pg.add_init_script("window.__ev=[];['visibilitychange','pagehide','blur'].forEach(e=>window.addEventListener(e,()=>__ev.push(e),true));document.addEventListener('visibilitychange',()=>__ev.push('vis:'+document.visibilityState),true);")
        pg.route('http://bot.test/',lambda r:r.fulfill(body=page_html(v),content_type='text/html'))
        pg.route('http://bot.test/api/stop',lambda r:r.fulfill(body=status(),content_type='application/json'))
        pg.route_web_socket('ws://bot.test/ws',on_ws)
        pg.goto('http://bot.test/'); pg.wait_for_timeout(800)
        card=pg.locator('#grid .card').nth(0)
        card.locator('.en').tap(); pg.wait_for_timeout(1500)                     # enable, idle
        box=card.locator('.sl').bounding_box(); y=box['y']+box['height']/2
        pg.mouse.move(box['x']+box['width']/2,y); pg.mouse.down()               # drag the slider for ~1 s
        for j in range(25): pg.mouse.move(box['x']+box['width']*(0.5+0.018*j),y); pg.wait_for_timeout(40)
        pg.mouse.up()
        for _ in range(5): pg.touchscreen.tap(box['x']+5,box['y']-30); pg.wait_for_timeout(100)  # stray taps on the card
        pg.wait_for_timeout(6000)                                                # idle with channel enabled
        ev=pg.evaluate('window.__ev'); b.close()
    return log, ev
def schedule_stats(log):
    feeds=[t for t,o in log if any(k in o for k in ('servo_hold','servo','servo_enable','servo_center','servo_cfg','led','led_pct'))]
    gaps=[b-a for a,b in zip(feeds,feeds[1:])]
    holds=[t for t,o in log if 'servo_hold' in o]; hg=[b-a for a,b in zip(holds,holds[1:])]
    return dict(messages=len(log), holds=len(holds), hold_interval_median_ms=round(statistics.median(hg)) if hg else None,
                max_feed_gap_ms=round(max(gaps)) if gaps else None, first_hold_after_enable_ms=round(holds[0]) if holds else None,
                stops_sent=sum(1 for _,o in log if o.get('stop')))
def through_network(log, header_dir, net, runs=100, seed=7):
    exe='/tmp/hh_'+Path(header_dir).parent.name
    subprocess.run(['/usr/bin/python3','-m','ziglang','c++','-std=c++17','-O2','-I',header_dir,'hold_harness.cpp','-o',exe],check=True,capture_output=True)
    period=max(t for t,_ in log)+50
    base=[(t,'E' if 'servo_enable' in o else ('H' if 'servo_hold' in o else 'S')) for t,o in log if not o.get('stop')]
    rng=random.Random(seed); hits=0; tos=0
    for _ in range(runs):
        sends=[]; k=0
        while k*period<60000: sends+= [(t+k*period,('H' if (c=='E' and k) else c)) for t,c in base]; k+=1   # repeat 60 s
        sends.sort(); out=[]; hol=0.0
        for st,c in sends:
            a=st+rng.uniform(5,40)+rng.uniform(0,120)
            if rng.random()<net['loss']: a+=rng.uniform(200,600)
            a=max(a,hol); hol=a
            if net['modem_sleep']: per=102.4*net['dtim']; a=(int(a//per)+1)*per
            out.append((a,c))
        r=subprocess.run([exe],input='\n'.join(f'{a:.1f} {c}' for a,c in out),capture_output=True,text=True).stdout.split()
        hits+= int(r[0])>=0; tos+=int(r[1])
    return dict(runs=runs, runs_with_timeout=hits, timeouts_per_min=round(tos/runs,2))
if __name__=='__main__':
    for v,fw_sleep in (('v0.2.2',True),('v0.2.3',False)):
        log,ev=record(v); st=schedule_stats(log)
        print(f'== {v} page (mobile emulation, 4x CPU throttle): {st}; page events: {ev}')
        hd=str(BASE/f'servo-tuner-{v}/tracked-bot-servo-tuner')
        for name,net in (('typical phone Wi-Fi: loss 1%, ESP modem sleep '+('ON (Arduino default)' if fw_sleep else 'OFF (setSleep(false))')+', DTIM 1',dict(loss=0.01,modem_sleep=fw_sleep,dtim=1)),
                         ('bad phone Wi-Fi: loss 2%, ESP modem sleep '+('ON' if fw_sleep else 'OFF')+', DTIM 3',dict(loss=0.02,modem_sleep=fw_sleep,dtim=3)),
                         ('worst case: loss 2%, modem sleep ON, DTIM 3',dict(loss=0.02,modem_sleep=True,dtim=3))):
            print('   ',name,'->',through_network(log,hd,net))
