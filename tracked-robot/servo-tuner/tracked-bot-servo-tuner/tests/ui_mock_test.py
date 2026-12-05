"""Headless UI test of page.h against a mocked firmware WebSocket (Playwright routeWebSocket). Optional; needs playwright+chromium."""
import json, re, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
src=(ROOT/'page.h').read_text(); html=src[src.index('R"HTML(')+7:src.rindex(')HTML"')]
LED=dict(available=False,pin=-1,invert=False,freq_hz=1000,on=False,pct=20,saved=True,save_fail=0)
sent=[]; ch=[dict(en=False,us=1500,min=1000,center=1500,max=2000,saved=True) for _ in range(16)]
def servos(): return json.dumps(dict(type='servos',fw='0.2.8-firebeetle-servo-tuner',abs_min=500,abs_max=2500,pwm_hz=50,prescale=121,hold_ms=1500,pca_ready=True,nvs_ok=True,nvs_loaded=0,nvs_rejected=0,nvs_write_fail=0,enabled_mask=0,led=LED,ch=ch))
SRC={'v':'boot'}
def status(): return json.dumps(dict(type='status',fw='0.2.3',oe_commanded_high=not any(c['en'] for c in ch),pca_present=True,servo_enabled_mask=sum(1<<i for i,c in enumerate(ch) if c['en']),led_on=LED['on'],servo_source=SRC['v'],servo_hold_age_ms=50,servo_max_hold_gap_ms=0,servo_timeouts=0,oe_low_count=0,oe_low_total_ms=0))
def on_ws(ws):
    ws.send(status()); ws.send(servos())
    def msg(m):
        o=json.loads(m); sent.append(o)
        if 'servo_enable' in o: c=ch[o['servo_enable']]; c['en']=o['on']; c['us']=c['center']; ws.send(servos())
        elif 'servo' in o: c=ch[o['servo']]; c['us']=max(c['min'],min(c['max'],o['us']))
        elif 'servo_cfg' in o:
            c=ch[o['servo_cfg']]
            if 500<=o['min']<o['center']<o['max']<=2500: c.update(min=o['min'],center=o['center'],max=o['max'],saved=False); ws.send(servos())
            else: ws.send(json.dumps(dict(type='error',error='bad_order')))
        elif 'led' in o:
            if o['led'] and not LED['available']: ws.send(json.dumps(dict(type='error',error='led_unavailable')))
            else: LED['on']=o['led']
            ws.send(servos())
        elif 'led_pct' in o: LED['pct']=max(0,min(100,o['led_pct'])); LED['saved']=False
        elif 'led_save' in o: LED['saved']=True; ws.send(servos())
        elif 'servo_save' in o: ch[o['servo_save']]['saved']=True; ws.send(servos())
        elif o.get('stop'):
            for c in ch: c['en']=False
            LED['on']=False
            ws.send(status()); ws.send(servos())
    ws.on_message(msg)
    globals()['WS']=ws
ok=0
def check(cond,label):
    global ok
    if not cond: print('FAIL',label); sys.exit(1)
    ok+=1
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome'); pg=b.new_page(viewport={'width':1280,'height':1000})
    pg.route('http://bot.test/',lambda r:r.fulfill(body=html,content_type='text/html'))
    pg.route('http://bot.test/api/stop',lambda r:r.fulfill(body=status(),content_type='application/json'))
    pg.route_web_socket('ws://bot.test/ws',on_ws)
    pg.on('pageerror',lambda e:print('PAGEERROR',e)); pg.on('console',lambda m:print('CONSOLE',m.text))
    pg.goto('http://bot.test/'); pg.wait_for_timeout(400)
    check(pg.locator('#grid .card').count()==16,'16 cards')
    check(pg.locator('#grid .sl').nth(4).is_disabled(),'slider disabled at boot')
    check(pg.locator('#conn').inner_text()=='LINK OK','link ok')
    # edit cfg on ch4 then enable
    for cls,v in (('.mn','1100'),('.ct','1450'),('.mx','1900')):
        f=pg.locator('#grid .card').nth(4).locator(cls); f.fill(v); f.dispatch_event('change')
    pg.wait_for_timeout(200)
    check(any(o.get('servo_cfg')==4 and o['min']==1100 and o['center']==1450 and o['max']==1900 for o in sent),'cfg sent')
    check('UNSAVED' in pg.locator('#grid .card').nth(4).locator('.sv').inner_text(),'unsaved shown')
    pg.locator('#grid .card').nth(4).locator('.en').click(); pg.wait_for_timeout(300)
    check(pg.locator('#grid .card').nth(4).locator('.en').is_checked(),'checkbox stays checked after firmware reply')
    check({'servo_enable':4,'on':True} in sent,'enable sent')
    sl=pg.locator('#grid .card').nth(4).locator('.sl')
    check(sl.get_attribute('min')=='1100' and sl.get_attribute('max')=='1900','slider bounded by channel min/max')
    sl.evaluate("e=>{e.value='2400';e.dispatchEvent(new Event('input'));e.dispatchEvent(new Event('change'))}"); pg.wait_for_timeout(150)
    check(sl.input_value()=='1900','browser clamps slider to max')
    check(any(o.get('servo')==4 and o['us']==1900 for o in sent),'position sent')
    pg.wait_for_timeout(350)
    check(sum(1 for o in sent if 'servo_hold' in o)>=2,'keep-alive while enabled')
    # invalid cfg blocked client side
    n=len(sent); f=pg.locator('#grid .card').nth(4).locator('.mn'); f.fill('1950'); f.dispatch_event('change'); pg.wait_for_timeout(100)
    check('MIN < CENTER < MAX' in pg.locator('#msg').inner_text() and not any('servo_cfg' in o for o in sent[n:]),'invalid cfg blocked')
    f.fill('1100'); f.dispatch_event('change')
    pg.locator('#grid .card').nth(4).locator('.cbtn').click(); pg.wait_for_timeout(100)
    check({'servo_center':4} in sent,'center sent')
    pg.locator('#grid .card').nth(4).locator('.save').click(); pg.wait_for_timeout(200)
    check({'servo_save':4} in sent and 'saved in NVS' in pg.locator('#grid .card').nth(4).locator('.sv').inner_text(),'save')
    # LED inert build: toggle disabled
    check(pg.locator('#ledon').is_disabled() and 'LED_PWM_PIN = -1' in pg.locator('#ledsv').inner_text(),'LED inert when pin=-1')
    # configured build
    LED.update(available=True,pin=12); WS.send(servos()); pg.wait_for_timeout(150)
    check(not pg.locator('#ledon').is_disabled(),'LED toggle enabled when configured')
    pg.locator('#ledsl').evaluate("e=>{e.value='65';e.dispatchEvent(new Event('input'));e.dispatchEvent(new Event('change'))}"); pg.wait_for_timeout(100)
    check({'led_pct':65} in sent,'led brightness sent')
    pg.locator('#ledon').click(); pg.wait_for_timeout(200)
    check({'led':True} in sent and pg.locator('#ledv').inner_text()=='65 %','led on shows %')
    pg.locator('#ledsave').click(); pg.wait_for_timeout(150)
    check({'led_save':True} in sent and 'saved' in pg.locator('#ledsv').inner_text(),'led save')
    pg.screenshot(path=str(ROOT/'tests'/'ui_mock_screenshot.png'),full_page=False)
    # hold cadence ~200 ms while idle-but-enabled (ch4 still enabled here)
    WS.send(status()); t0=len(sent); pg.wait_for_timeout(1050)
    nh=sum(1 for o in sent[t0:] if 'servo_hold' in o); check(4<=nh<=7,f'hold every ~200 ms idle (got {nh} in 1.05 s)')
    check(pg.locator('#lag').inner_text().startswith('LINK'),'link pill')
    # firmware-side timeout -> visible banner with reason
    ch[4]['en']=False; LED['on']=False; SRC['v']='servo-failsafe-timeout'; WS.send(status()); WS.send(servos()); pg.wait_for_timeout(200)
    check(pg.locator('#lost').is_visible() and 'servo-failsafe-timeout' in pg.locator('#lost').inner_text(),'stop-reason banner on timeout')
    pg.locator('#grid .card').nth(4).locator('.en').click(); pg.wait_for_timeout(200)
    check(not pg.locator('#lost').is_visible(),'banner clears on re-enable'); SRC['v']='servo-enable'
    pg.locator('#stop').click(); pg.wait_for_timeout(200)
    check({'stop':True} in sent and not pg.locator('#grid .card').nth(4).locator('.en').is_checked() and not pg.locator('#ledon').is_checked(),'stop turns servos and LED off')
    n=len(sent); pg.wait_for_timeout(300)
    check(not any('servo_hold' in o for o in sent[n:]),'no keep-alive when nothing enabled')
    WS.close(); pg.wait_for_timeout(200)
    check('DISCONNECTED' in pg.locator('#conn').inner_text(),'disconnect banner')
    b.close()
print(f'ui_mock_test: {ok} checks passed')
