"""Headless browser test of the v0.2.7/v0.2.8 Accelerometer card against a fake board (mock WebSocket)."""
import json, sys, math, time
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
src=(ROOT/'page.h').read_text(); html=src[src.index('R"HTML(')+7:src.rindex(')HTML"')]
LED=dict(available=True,pin=13,invert=False,freq_hz=1000,on=False,pct=20,saved=True,save_fail=0)
ch=[dict(en=False,us=1500,min=1000,center=1500,max=2000,saved=True) for _ in range(16)]
CFG=dict(zero_mv=[2500,2500,2500],inv=[False,False,False],sens_mv_g=300,div_pm=600,saved_nvs=False,save_fail=0)
def servos(): return json.dumps(dict(type='servos',fw='0.2.8-firebeetle-servo-tuner',abs_min=500,abs_max=2500,hold_ms=1500,pca_ready=True,nvs_ok=True,nvs_write_fail=0,enabled_mask=0,led=LED,ch=ch))
def status(): return json.dumps(dict(type='status',fw='0.2.7',oe_commanded_high=True,pca_present=True,servo_enabled_mask=0,led_on=False,servo_source='boot',servo_hold_age_ms=-1,servo_max_hold_gap_ms=0,servo_timeouts=0,oe_low_count=0,oe_low_total_ms=0))
AZ=[dict(phase='idle',msg='',boot=False,pct=0,remaining_ms=0,sd_g=0,mag=0)]; OPTS=dict(boot_az=False,saved_nvs=False,save_fail=0)
def astate(conn=(True,False,False)): return json.dumps(dict(az=AZ[0],opts=OPTS,type='accel_state',fw='0.2.7',pins=[4,5,6],sample_hz=200,stream_hz=50,oversample=4,samples=1000,age_ms=3,overruns=0,
    pin_mv=[1500,12,8],sensor_mv=[2500,20,13],g=[0.0,None,None],conn=list(conn),conn_why=['ok' if c else 'not connected (~0 V)' for c in conn],mag=0.0,cfg=CFG,log_len=10,log_cap=3000,log_total=10))
sent=[]; WS=[None]
def on_ws(ws):
    WS[0]=ws; ws.send(status()); ws.send(servos())
    def m(x):
        o=json.loads(x); sent.append(o)
        if o.get('accel'): ws.send(astate())
        if o.get('accel_cfg'):
            CFG.update(zero_mv=o['zero_mv'],sens_mv_g=o['sens_mv_g'],div_pm=o['div_pm'],inv=[bool(o['inv']>>a&1) for a in range(3)],saved_nvs=True); ws.send(astate())
        if 'accel_autozero' in o:
            AZ[0]=dict(phase='waiting' if o['accel_autozero'] else 'failed',msg='' if o['accel_autozero'] else 'cancelled',boot=False,pct=0,remaining_ms=15000,sd_g=0.05,mag=1.0); ws.send(astate())
        if 'accel_az_boot' in o: OPTS.update(boot_az=o['accel_az_boot'],saved_nvs=True); ws.send(astate())
    ws.on_message(m)
ok=0
def check(c,l):
    global ok
    if not c: print('FAIL',l); sys.exit(1)
    ok+=1
T0=[100000]
def frame(gs,c=1,n=2,dt=20):
    t=[];g=[];mv=[]
    for k in range(n):
        T0[0]+=dt; t.append(T0[0]); gg=[gs[a] if (c>>a)&1 else None for a in range(3)]; g.append(gg)
        mv.append([round((2500+(v or 0)*300)*0.6) if (c>>a)&1 else 10 for a,v in enumerate(gg)])
    return json.dumps(dict(type='accel',c=c,t=t,g=g,mv=mv))
PW=sync_playwright().start()
b=PW.chromium.launch(executable_path='/usr/bin/google-chrome')
ctx=b.new_context(viewport={'width':412,'height':915},is_mobile=True,has_touch=True,accept_downloads=True)
pg=ctx.new_page(); errs=[]; pg.on('pageerror',lambda e: errs.append(str(e)))
ext=[]; pg.on('request',lambda r: ext.append(r.url) if not r.url.startswith(('http://bot.test','ws://bot.test','data:','blob:')) else None)
pg.route('http://bot.test/',lambda r:r.fulfill(body=html,content_type='text/html'))
pg.route_web_socket('ws://bot.test/ws',on_ws)
pg.goto('http://bot.test/'); pg.wait_for_timeout(800)
check(pg.locator('#accc').count()==1,'accelerometer card present')
check({'accel_stream':True} in sent and {'accel':True} in sent,'page subscribes to the stream and asks for state on connect')
check(pg.input_value('#accsens')=='300' and pg.input_value('#accdiv')=='600' and pg.input_value('#accdivs')=='600' and pg.input_value('#accz0')=='2500','calibration fields filled from accel_state')
check('not connected' in pg.inner_text('#accyn') and 'not connected' in pg.inner_text('#acczn'),'Y/Z shown as not connected before data')
# X only connected
for k in range(10): WS[0].send(frame([0.25,0,0],c=1)); pg.wait_for_timeout(15)
pg.wait_for_timeout(150)
check(pg.inner_text('#accx')=='0.250 g' and pg.inner_text('#accy')=='—' and pg.inner_text('#accz')=='—','X live, Y/Z blank when not connected')
check('mV' in pg.inner_text('#accxn') and 'not connected' in pg.inner_text('#accyn'),'connection labels')
check(pg.inner_text('#accm')=='0.250 g','magnitude uses connected axes only')
# all three
WS[0].send(frame([0.6,0.0,0.8],c=7)); pg.wait_for_timeout(120)
check(pg.inner_text('#accm')=='1.000 g' and pg.inner_text('#accz')=='0.800 g','3-axis readout + magnitude')
WS[0].send(frame([-1.5,0.2,0.9],c=7,n=1)); WS[0].send(frame([0.1,0.1,1.0],c=7,n=1)); pg.wait_for_timeout(120)
check('peak X 1.50' in pg.inner_text('#accpk'),'peaks track |max|')
pg.click('#accpkr'); check('peak X 0.00' in pg.inner_text('#accpk'),'reset peaks')
# pure helpers
J=lambda e,*a: pg.evaluate(e,list(a)) if a else pg.evaluate(e)
sa=J('([m,l,h])=>__acc.accScale(m,l,h)','auto',-0.03,0.02); check(sa['hi']-sa['lo']>=0.4-1e-9 and sa['lo']<=-0.03 and sa['hi']>=0.02,f'auto scale min span 0.4 g {sa}')
sa=J('([m,l,h])=>__acc.accScale(m,l,h)','auto',-1.73,2.4); check(sa['lo']<=-1.73 and sa['hi']>=2.4 and abs(sa['lo']*10-round(sa['lo']*10))<1e-9,f'auto scale covers data, rounded to 0.1 g {sa}')
for f in ('0.5','1','2','4'): s_=J('([m])=>__acc.accScale(m,0,0)',f); check(s_=={'lo':-float(f),'hi':float(f)},'fixed ±'+f)
s_=J('([m,l,h])=>__acc.accScale(m,l,h)','auto',float('nan'),float('nan')) if False else J("()=>__acc.accScale('auto',Infinity,-Infinity)"); check(s_['lo']<0<s_['hi'],'auto with no data → sane default')
tk=J('([l,h])=>__acc.accTicks(l,h)',-2,2); check(tk==[-2,-1,0,1,2] or tk==[-2,-1.5,-1,-0.5,0,0.5,1,1.5,2] or 0 in tk,f'ticks {tk}')
check(J('([x])=>__acc.accWinClamp(x)',1000)==5000 and J('([x])=>__acc.accWinClamp(x)',1e9)==600000 and J('([x])=>__acc.accWinClamp(x)',60000)==60000,'window clamp 5 s..10 min')
rows=J("()=>__acc.accParse({type:'accel',c:5,t:[1,2],g:[[0.1,null,0.9],[0.2,0.5,1]],mv:[[1518,9,1662],[1536,8,1680]]})")
check(len(rows)==2 and rows[0]['g']==[0.1,None,0.9] and rows[1]['g'][1] is None and abs(rows[1]['mag']-math.hypot(0.2,1))<1e-9,'WS parse: c bitmask nulls unconnected axes')
check(J("()=>__acc.accParse({type:'accel'}).length")==0 and J("()=>__acc.accParse(null).length")==0,'WS parse: malformed frames ignored')
csv=J("()=>__acc.accCsv([{t:5,g:[1,null,-0.12345],mag:1.0076,mv:[1680,null,1478]}])")
check(csv=='timestamp_ms,x_g,y_g,z_g,magnitude_g,x_mv,y_mv,z_mv\n5,1.0000,,-0.1235,1.0076,1680,,1478\n',f'CSV row format {csv!r}')
R=J("()=>{const g=[0.3,-0.4,0.866];const R=__acc.accRotZto(g),z=__acc.accMul(R,[0,0,1]),L=Math.hypot(...g);return [z.map((v,i)=>v-g[i]/L),R]}")
check(max(abs(v) for v in R[0])<1e-9,'3D: rotation maps +Z onto the gravity vector')
Rm=R[1]; check(all(abs(sum(Rm[i][k]*Rm[j][k] for k in range(3))-(1 if i==j else 0))<1e-9 for i in range(3) for j in range(3)),'3D: rotation orthonormal')
check(J("()=>{const R=__acc.accRotZto([0,0,-1]);return __acc.accMul(R,[0,0,1])[2]}")==-1,'3D: upside-down case')
# trend: window controls
pg.select_option('#accwin','60000'); check(J('()=>__acc.A.win')==60000,'window select')
pg.click('#acczin'); check(J('()=>__acc.A.win')==30000,'＋ halves the window')
for k in range(5): pg.click('#acczin')
check(J('()=>__acc.A.win')==5000,'zoom clamps at 5 s')
pg.hover('#acctrend'); pg.mouse.wheel(0,300); pg.wait_for_timeout(50); check(J('()=>__acc.A.win')>5000,'wheel zooms out')
pg.select_option('#accscale','2'); check(J('()=>__acc.A.scale')=='2' and '±2 g' in (pg.wait_for_timeout(100) or pg.inner_text('#accwinv')),'fixed scale select')
pg.check('#accpause'); pe=J('()=>__acc.A.pauseEnd'); WS[0].send(frame([0,0,1],c=7)); pg.wait_for_timeout(100)
check(J('()=>__acc.A.paused')==True and J('()=>__acc.A.pauseEnd')==pe and J('()=>__acc.A.t[(__acc.A.head-1+32768)%32768]')>pe,'pause freezes the view while data keeps arriving')
pg.uncheck('#accpause')
nonblank=lambda sel: pg.evaluate("s=>{const c=document.querySelector(s),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let n=0;for(let i=3;i<d.length;i+=4)if(d[i])n++;return n}",sel)
pg.wait_for_timeout(150); check(nonblank('#acctrend')>500 and nonblank('#acc3d')>500,'trend and 3D canvases render')
# 3D drag + reset
pg.locator('#acc3d').scroll_into_view_if_needed(); y0=J('()=>__acc.A.yaw'); bb=pg.locator('#acc3d').bounding_box()
pg.mouse.move(bb['x']+100,bb['y']+100); pg.mouse.down(); pg.mouse.move(bb['x']+180,bb['y']+140,steps=5); pg.mouse.up()
check(J('()=>__acc.A.yaw')!=y0 and J('()=>__acc.A.pit')!=0.45,'drag rotates the 3D view')
pg.dblclick('#acc3d'); check(J('()=>__acc.A.yaw')==-0.7 and J('()=>__acc.A.pit')==0.45,'double-click resets the view')
# logger
n0=J('()=>__acc.A.logN'); WS[0].send(frame([0,0,1],c=7)); pg.wait_for_timeout(80); check(J('()=>__acc.A.logN')==n0==0,'nothing logged before REC')
pg.click('#accrec'); 
for k in range(5): WS[0].send(frame([0.1*k,None,1.0],c=5,n=2)); pg.wait_for_timeout(20)
pg.wait_for_timeout(100); check(J('()=>__acc.A.logN')==10 and '10 samples' in pg.inner_text('#acclogv') and 'RECORDING' in pg.inner_text('#acclogv'),'REC logs samples with count')
check('0.2 s' in pg.inner_text('#acclogv') or '0.1 s' in pg.inner_text('#acclogv'),'duration shown')
pg.click('#accrec'); WS[0].send(frame([0,0,1],c=7)); pg.wait_for_timeout(80); check(J('()=>__acc.A.logN')==10,'STOP stops logging')
with pg.expect_download() as dl: pg.click('#accdl')
d=Path(dl.value.path()).read_text().splitlines()
check(d[0]=='timestamp_ms,x_g,y_g,z_g,magnitude_g,x_mv,y_mv,z_mv' and len(d)==11,'CSV download: header + 10 rows')
f=d[3].split(','); check(len(f)==8 and f[2]=='' and f[3]=='1.0000' and f[7]!='' ,f'CSV: unconnected Y blank, raw mV present {d[3]}')
check(all(int(d[i+1].split(',')[0])>int(d[i].split(',')[0]) for i in range(1,10)),'CSV timestamps increasing (board ms)')
check(dl.value.suggested_filename.startswith('trackbot-accel-') and dl.value.suggested_filename.endswith('.csv'),'CSV filename')
pg.click('#accclr'); check(J('()=>__acc.A.logN')==0 and '0 samples' in pg.inner_text('#acclogv'),'CLEAR')
# memory cap
J("()=>{__acc.A.logN=199990;}"); pg.click('#accrec')
for k in range(3): WS[0].send(frame([0,0,1],c=7,n=4)); pg.wait_for_timeout(30)
pg.wait_for_timeout(100)
check(J('()=>__acc.A.logN')==200000 and not J('()=>__acc.A.rec') and 'cap' in pg.inner_text('#acclogw'),'200k cap: auto-stop with message')
pg.click('#accrec'); check(not J('()=>__acc.A.rec') and 'full' in pg.inner_text('#acclogw'),'cannot restart while full')
pg.click('#accclr'); J("()=>{__acc.A.logN=179999;}"); pg.click('#accrec'); WS[0].send(frame([0,0,1],c=7,n=2)); pg.wait_for_timeout(80)
check('90 %' in pg.inner_text('#acclogw'),'90 % warning'); pg.click('#accrec'); pg.click('#accclr')
check(pg.get_attribute('#accboard','href')=='/api/accel/log.csv','board log link is same-origin')
# calibration commands
n=len(sent); pg.fill('#accz0','2550'); pg.fill('#accsens','330'); pg.select_option('#accdivs','643'); pg.check('#accinv2'); pg.click('#accapply'); pg.wait_for_timeout(100)
cfgm=[o for o in sent[n:] if 'accel_cfg' in o]
check(cfgm and cfgm[-1]=={'accel_cfg':True,'zero_mv':[2550,2500,2500],'sens_mv_g':330,'div_pm':643,'inv':4},f'APPLY sends integer accel_cfg {cfgm}')
check('saved in NVS' in pg.inner_text('#accmsg'),'saved state shown')
n=len(sent); pg.fill('#accdiv','50'); pg.click('#accapply'); pg.wait_for_timeout(50)
check(not any('accel_cfg' in o for o in sent[n:]) and 'Divider' in pg.inner_text('#accmsg'),'invalid divider rejected in page')
pg.fill('#accdiv','643')
pg.once('dialog',lambda dlg: (check('FLAT' in dlg.message,'zero confirm explains flat / Z up'),dlg.accept()))
n=len(sent); pg.click('#acczero'); pg.wait_for_timeout(80); check({'accel_zero':True} in sent[n:],'ZERO ALL sends accel_zero')
pg.once('dialog',lambda dlg: dlg.dismiss()); n=len(sent); pg.click('#acczero'); pg.wait_for_timeout(80); check(not any('accel_zero' in o for o in sent[n:]),'ZERO ALL cancel sends nothing')
n=len(sent); pg.uncheck('#acclive'); pg.wait_for_timeout(50); check({'accel_stream':False} in sent[n:],'LIVE off unsubscribes')
# v0.2.8 Auto zero
check('idle' in pg.inner_text('#accazs') and not pg.is_disabled('#accaz') and pg.is_disabled('#accazx'),'auto zero idle: start enabled, cancel disabled')
pg.once('dialog',lambda dlg: dlg.dismiss()); n=len(sent); pg.click('#accaz'); pg.wait_for_timeout(80); check(not any('accel_autozero' in o for o in sent[n:]),'AUTO ZERO confirm cancel sends nothing')
pg.once('dialog',lambda dlg: (check('FLAT' in dlg.message and 'still' in dlg.message,'auto zero confirm explains flat / still'),dlg.accept()))
n=len(sent); pg.click('#accaz'); pg.wait_for_timeout(120); check({'accel_autozero':True} in sent[n:],'AUTO ZERO sends accel_autozero:true')
t_=pg.inner_text('#accazs'); check('waiting for still' in t_ and '15 s left' in t_,f'waiting shown with countdown {t_}')
check(pg.is_disabled('#accaz') and not pg.is_disabled('#accazx'),'while running: start disabled, cancel enabled')
AZ[0]=dict(phase='averaging',msg='',boot=False,pct=40,remaining_ms=9000,sd_g=0.004,mag=1.0); WS[0].send(astate()); pg.wait_for_timeout(80)
check('averaging' in pg.inner_text('#accazs') and '40 %' in pg.inner_text('#accazs') and J("()=>document.getElementById('accazbar').style.width")=='40%','averaging progress bar')
AZ[0]=dict(phase='done',msg='',boot=False,pct=100,remaining_ms=0,sd_g=0.004,mag=1.0,zero_mv=[1510,1490,1520]); WS[0].send(astate()); pg.wait_for_timeout(80)
check('done' in pg.inner_text('#accazs') and '1510 / 1490 / 1520' in pg.inner_text('#accazs') and not pg.is_disabled('#accaz'),'done shows the new zeros, start re-enabled')
AZ[0]=dict(phase='failed',msg='timed out: board never still (keep it flat and don\'t touch it)',boot=True,pct=0,remaining_ms=0,sd_g=0.2,mag=1.3); WS[0].send(astate()); pg.wait_for_timeout(80)
t_=pg.inner_text('#accazs'); check('failed' in t_ and 'never still' in t_ and '(boot)' in t_ and 'saved zeros kept' in t_,f'failure message clear {t_}')
check(' d' in (pg.get_attribute('#accazs','class') or ''),'failure styled as warning')
pg.once('dialog',lambda dlg: dlg.accept()); pg.click('#accaz'); pg.wait_for_timeout(80); n=len(sent); pg.click('#accazx'); pg.wait_for_timeout(80)
check({'accel_autozero':False} in sent[n:] and 'cancelled' in pg.inner_text('#accazs'),'CANCEL sends accel_autozero:false')
check(not pg.is_checked('#accazboot'),'boot auto zero off by default')
n=len(sent); pg.check('#accazboot'); pg.wait_for_timeout(80); check({'accel_az_boot':True} in sent[n:] and pg.is_checked('#accazboot'),'boot setting on → accel_az_boot:true')
n=len(sent); pg.uncheck('#accazboot'); pg.wait_for_timeout(80); check({'accel_az_boot':False} in sent[n:],'boot setting off → accel_az_boot:false')
check(J("()=>__acc.accAzText(undefined).t")=='Auto zero: idle' and J("()=>__acc.accAzText({phase:'averaging',pct:75}).p")==75,'accAzText pure helper')
# safety: accel UI never sent anything that can move or keep alive outputs
bad=[o for o in sent if any(k in o for k in ('servo','servo_hold','servo_enable','servo_center','servo_cfg','servo_save','led','led_pct','led_save','stop'))]
check(not bad,f'accel interactions sent no servo/LED/keep-alive/stop messages {bad[:3]}')
check(all(set(o)<= {'servos','accel','accel_stream','accel_cfg','zero_mv','sens_mv_g','div_pm','inv','accel_zero','accel_autozero','accel_az_boot'} for o in sent),'only accel*/servos-query keys sent')
check(not ext,f'no external requests {ext}')
check(not errs,f'no page errors {errs}')
b.close(); PW.stop()
print(f'accel_page_test: {ok} checks passed')
