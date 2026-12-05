"""Offline source-invariant tests for v0.2.0 servo tuner (not on-device or electrical tests)."""
import re, subprocess, shutil, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SKETCH=(ROOT/'tracked-bot-servo-tuner.ino').read_text()
POLICY=(ROOT/'safety_policy.h').read_text()
TUNER=(ROOT/'servo_tuner.h').read_text()
PAGE=(ROOT/'page.h').read_text()
WFB=(ROOT/'wifi_fallback.h').read_text()
ACC=(ROOT/'accel.h').read_text()
REF=(ROOT/'tests'/'reference_v0.1.0.ino.txt').read_text()
def body(src,sig):
    i=src.index(sig)
    while ';' in src[i:src.index('{',i)]: i=src.index(sig,i+1)   # skip forward declarations
    j=src.index('{',i); d=0
    for k in range(j,len(src)):
        d+= src[k]=='{'; d-= src[k]=='}'
        if d==0: return src[j:k+1]
    raise AssertionError(sig)
class OfflineSafety(unittest.TestCase):
    def test_no_other_actuation_paths(self):
        for tok in ('analogWrite(','setPWM(','writeMicroseconds(','digitalWrite(OE_PIN,LOW)','ArduinoOTA','Update.begin'):
            self.assertNotIn(tok,SKETCH)
        # v0.2.6: softAP is allowed only as the single WPA2 fallback-AP site inside wifiService (see test_v026_fallback_ap)
        self.assertEqual(SKETCH.count('softAP('),1); self.assertIn('softAP(',body(SKETCH,'void wifiService(uint32_t now)'))
    def test_ledc_only_on_led_pin(self):
        self.assertEqual(re.findall(r'ledcWrite\((\w+),',SKETCH),['LED_PIN','LED_PIN'])
        self.assertEqual(re.findall(r'ledcAttach\((\w+),',SKETCH),['LED_PIN'])
    def test_led_config_placeholder_and_guard(self):
        cfg=(ROOT/'led_config.h').read_text()
        self.assertRegex(cfg,r'#define LED_PWM_PIN 13\b'); self.assertIn('#define LED_PWM_INVERT 0',cfg); self.assertIn('#define LED_PWM_FREQ_HZ 1000',cfg)
        self.assertIn('static_assert(tuner::ledPinAllowed(LED_PWM_PIN)',SKETCH)
        self.assertIn('constexpr bool LED_AVAILABLE=(LED_PWM_PIN>=0);',SKETCH)
        for fn in ('void ledForceOff(','void ledApply('): self.assertIn('if(!LED_AVAILABLE) return;',body(SKETCH,fn))
    def test_led_off_early_and_on_stop(self):
        s=body(SKETCH,'void setup(')
        order=['gpio_set_level(GPIO_NUM_14,1)','gpio_set_level((gpio_num_t)LED_PIN,tuner::ledOffLevel(LED_INVERT))','pinMode(LED_PIN,OUTPUT)','Serial.begin','Wire.begin','loadNvs()','WiFi.begin']
        idx=[s.index(x) for x in order]; self.assertEqual(idx,sorted(idx))
        self.assertNotIn('ledcAttach',s)                                    # LEDC attached only on first ON
        self.assertIn('ledForceOff();',body(SKETCH,'void stopNow('))
        self.assertIn('if(timedOut){ ledForceOff();',body(SKETCH,'void loop('))
        nv=body(SKETCH,'void loadNvs('); self.assertIn('tune.ledLoad(pct)',nv); self.assertNotIn('ledOn',nv); self.assertNotIn('ledSet',nv)
        ap=body(SKETCH,'void ledApply('); self.assertIn('bool still=tune.ledOn && tune.ledGen==g;',ap)
        self.assertIn('ledOn=false; ledGen++;',body(TUNER,'void stopAll('))
    def test_single_oe_low_site_is_gated(self):
        self.assertEqual(SKETCH.count('oeLow()'),2)  # definition + one call
        self.assertIn('bool allowOutputs=outputsVerified && pcaActive && verifiedStopGen==tune.stopGen && tune.anyEnabled();\n if(allowOutputs) oeLow(); else oeHigh();',SKETCH)
        self.assertIn('gpio_set_level(GPIO_NUM_14,0)',SKETCH); self.assertEqual(SKETCH.count('gpio_set_level(GPIO_NUM_14,0)'),1)
    def test_drive_still_unavailable(self):
        self.assertIn('bool drive(uint32_t) { return false; }',POLICY)
        self.assertIn('constexpr bool CAN_ARM = false;',POLICY); self.assertIn('constexpr bool CAN_DRIVE = false;',POLICY)
        self.assertNotIn('state.drive(',SKETCH); self.assertIn('r->send(503,',SKETCH)
        self.assertIn('doc["armed"]=false; doc["can_arm"]=false; doc["drive_available"]=false;',SKETCH)
    def test_status_ping_do_not_feed_watchdogs(self):
        self.assertIn('void ping(uint32_t) const {}',POLICY)
        onws=body(SKETCH,'void onWs(')
        self.assertLess(onws.index('doc["status"]'),onws.index('handleServo('))
        self.assertEqual(SKETCH.count('tune.hold('),1)
        self.assertIn('if(!doc["servo_hold"].isNull()){\n  portENTER_CRITICAL(&stateMux); tune.hold(now);',SKETCH)
    def test_disable_path_unchanged_from_v010(self):
        old=body(REF,'void forceDisabled(');new=body(SKETCH,'void forceDisabled(')
        core=old[old.index(' Wire.beginTransmission(PCA_ADDR);'):old.index(' portENTER_CRITICAL')]
        # v0.2.2: the only intended change is masking MODE1 RESTART (bit7) in the sleep readback.
        core=core.replace('good=(value==0x10) && good;','good=tuner::mode1SleepOk(value) && good; // RESTART bit7 masked (v0.2.2)')
        self.assertIn(core,new); self.assertNotIn('value==0x10',new)
        self.assertEqual(new.count('readReg(0x09+4*ch,value)'),1)   # all 16 channels still read back full-off self.assertTrue(new.lstrip('{\n ').startswith('digitalWrite(OE_PIN,HIGH);'))
        self.assertIn('for(uint8_t ch=0;ch<16;ch++) good=writeReg(0x09+4*ch,0x10) && good;',new)
        self.assertIn('outputsVerified=false',new)
    def test_register_writes_whitelist(self):
        calls=re.findall(r'writeReg\(([^;\n]+?)\)',SKETCH)
        self.assertEqual(calls,['uint8_t reg,uint8_t value','0x00,0x10','0x01,0x04','0xFD,0x10','0x09+4*ch,0x10','0x00,0x30','0xFE,tuner::PRESCALE','0x01,0x04','0x00,0x20','0x00,0xA0'])
        cp=body(SKETCH,'bool configurePca(')
        self.assertLess(cp.index('writeReg(0x00,0x20)'),cp.index('delayMicroseconds(600)')); self.assertLess(cp.index('delayMicroseconds(600)'),cp.index('writeReg(0x00,0xA0)'))
        self.assertLess(cp.rindex('writeChannel(ch,tuner::PCA_FULL_OFF)'),cp.index('writeReg(0x00,0xA0)'))
        self.assertNotRegex(SKETCH,r'v==0x20|value==0x10|v==0x10')
        self.assertIn('constexpr uint8_t  PRESCALE     = 121;',TUNER)
        self.assertEqual(SKETCH.count('writeChannel('),3)  # def + configure(full-off) + apply
    def test_boot_order_and_no_enable_from_nvs(self):
        s=body(SKETCH,'void setup(')
        order=['gpio_set_level(GPIO_NUM_14,1)','pinMode(OE_PIN,OUTPUT)','forceDisabled()','loadNvs()','WiFi.begin','server.begin()']
        idx=[s.index(x) for x in order]; self.assertEqual(idx,sorted(idx))
        nv=body(SKETCH,'void loadNvs(')
        self.assertNotIn('enable',nv); self.assertIn('tune.loadCfg(',nv)
        self.assertIn('bool enabled[CHANNELS] = {};',TUNER)
        lc=body(TUNER,'void loadCfg('); self.assertNotIn('enabled',lc)
        self.assertNotRegex(SKETCH,r'put(Bool|UChar|Bytes)\("en')
    def test_stop_paths_disable_servos(self):
        sn=body(SKETCH,'void stopNow(')
        for x in ('oeHigh();','tune.stopAll(source);','outputsVerified=false;','fullOffRequested.store(true);'): self.assertIn(x,sn)
        self.assertIn('if(type==WS_EVT_DISCONNECT){accSub(client->id(),false);stopNow("ws-disconnect")',SKETCH)
        self.assertIn('stopNow("http-stop")',SKETCH); self.assertIn('stopNow("ws-stop")',SKETCH)
        self.assertIn('stopNow("pca-verify-fail")',SKETCH)
        lp=body(SKETCH,'void loop(')
        self.assertIn('bool timedOut=tune.tick(tnow);',lp); self.assertIn('if(timedOut){ oeHigh();',lp)
    def test_inputs_integer_validated(self):
        self.assertIn('if(!doc[key].is<int32_t>()) return false;',SKETCH)
        for k in ('"servo"','"servo_enable"','"servo_center"','"servo_cfg"','"servo_save"','"servo_hold"','"servos"'): self.assertIn(k,SKETCH)
        self.assertIn('len>512',SKETCH)
    def test_network_and_endpoints(self):
        self.assertIn('WiFi.mode(WIFI_STA)',SKETCH)
        for ep in ('/api/drive','/api/stop','/api/status','/api/servos','/ws','/update'): self.assertIn('"'+ep+'"',SKETCH)
        self.assertIn('r->send(403,',SKETCH); self.assertNotIn('Access-Control-Allow-Origin',SKETCH)
    def test_page(self):
        self.assertIn('const N=16',PAGE)
        for x in ('led:$(\'ledon\').checked','led_pct:','led_save:true','servo_hold:1','servo_enable:i','servo_center:i','servo_save:i','servo_cfg:i','{stop:true}','visibilitychange','pagehide','UNPOWERED'): self.assertIn(x,PAGE)
    def test_v023_keepalive_fixes(self):
        self.assertIn('holdAge(now) >= int32_t(HOLD_MS)',TUNER); self.assertNotIn('uint32_t(now - lastHoldMs) >= HOLD_MS',TUNER)
        lp=body(SKETCH,'void loop(')
        self.assertLess(lp.index('portENTER_CRITICAL(&stateMux);'),lp.index('uint32_t tnow=millis();'))
        self.assertIn('bool timedOut=tune.tick(tnow);',lp)
        self.assertIn('WiFi.setSleep(false);',SKETCH)
        self.assertIn('const N=16,HOLD_EVERY=200',PAGE); self.assertIn('setInterval(hold,HOLD_EVERY);',PAGE)
        self.assertIn("OUTPUTS STOPPED by the bot",PAGE); self.assertIn("LINK LOST",PAGE); self.assertIn("'servo-failsafe-timeout':",PAGE)
        for f in ('servo_hold_age_ms','servo_max_hold_gap_ms','servo_timeouts','oe_low_count','oe_low_total_ms'): self.assertIn('doc["'+f+'"]',SKETCH)
    def test_v024_tilt_page_only(self):
        t=PAGE[PAGE.index('// ---- Tilt control'):PAGE.index('// ---- Accelerometer')]   # v0.2.7: accel block follows
        self.assertNotIn('servo_enable',t); self.assertNotIn('localStorage.setItem(\'tilt_tarm',t)
        self.assertEqual(set(re.findall(r'send\(\{(\w+):',t)),{'servo'})          # tilt only ever sends {"servo":ch,"us":n}
        for x in ('TILT_SEND_MS=45','TILT_MIN_STEP=3','TILT_STALE_MS=500',"'orientationchange'","Insecure origins treated as secure",'http://ROBOT_IP','window.isSecureContext','DeviceOrientationEvent.requestPermission'):
            self.assertIn(x,t)
        self.assertIn("disarm('page hidden',true);stopAll()",PAGE); self.assertIn("disarm('STOP',false)",PAGE)
    def test_v025_smoothing_page_only(self):
        t=PAGE[PAGE.index('// ---- Tilt control'):PAGE.index('// ---- Accelerometer')]   # v0.2.7: accel block follows
        for x in ('id="tsmooth"','id="tslew"','id="traw"','1-Math.exp(-Math.max(0,dt)/tau)','800*(s/100)*(s/100)',"'tsmooth','tslew'"):
            self.assertIn(x,PAGE)
        f=t[t.index('function tfeed('):t.index('function onOri(')]
        self.assertLess(f.index('lpfAlpha('),f.index('tiltMap('))            # filter before deadband/mapping
        self.assertLess(f.index('tiltMap('),f.index('slewStep('))            # slew on output µs
        self.assertEqual(set(re.findall(r'send\(\{(\w+):',t)),{'servo'})
        d=t[t.index('function disarm('):t.index('function tfeed(')]
        self.assertIn('send({servo:i,us:chCfg(i).center})',d); self.assertNotIn('slewStep',d)   # disarm centers directly
        self.assertRegex(SKETCH,r'FW_VERSION="0\.2\.[5-9]-firebeetle-servo-tuner"')
    def test_v026_fallback_ap(self):
        self.assertRegex(SKETCH,r'FW_VERSION="0\.2\.[6-9]-firebeetle-servo-tuner"')
        ip=re.search(r'AP_IP\[4\]\s*=\s*\{(\d+),(\d+),(\d+),(\d+)\}',WFB).groups()
        self.assertEqual(ip,('192','0','2','1')); self.assertNotEqual(ip[:3],('203','0','113'))
        self.assertIn('AP_MASK[4] = {255,255,255,0}',WFB); self.assertIn('AP_SSID = "TrackBot"',WFB)
        self.assertNotRegex(SKETCH+WFB,r'IPAddress\(\s*192\s*,\s*168\s*,\s*4\s*,')          # no AP on the home subnet
        # password: only via the generated ap_secret.h; never a literal, never printed
        self.assertIn('#include "ap_secret.h"',SKETCH)
        self.assertEqual(len(re.findall(r'WiFi\.softAP\(',SKETCH)),1)
        self.assertIn('WiFi.softAP(wfb::AP_SSID,AP_PASSWORD,',SKETCH); self.assertIn('WIFI_AUTH_WPA2_PSK',SKETCH)
        for line in SKETCH.splitlines():
            if 'Serial.' in line: self.assertNotIn('AP_PASSWORD',line); self.assertNotIn('WIFI_PASSWORD',line)
        self.assertNotIn('AP_PASSWORD',WFB+PAGE+TUNER)
        ex=(ROOT/'ap_secret.h.example').read_text(); self.assertRegex(ex,r'#define AP_PASSWORD ""')
        local=ROOT/'ap_secret.h'
        if local.exists():   # box placeholder must be empty; the PC copy is generated and checked by the compile script
            m=re.search(r'#define AP_PASSWORD "([^"]*)"',local.read_text()); self.assertIsNotNone(m)
        gi=(ROOT/'.gitignore').read_text(); self.assertIn('ap_secret.h',gi); self.assertIn('ap-password.txt',(ROOT.parent/'.gitignore').read_text())
        self.assertIn('constexpr bool AP_ALLOWED=wfb::passwordOk(sizeof(AP_PASSWORD)-1);',SKETCH)
        self.assertIn('static_assert(!(AP_IP[0]==203 && AP_IP[1]==0 && AP_IP[2]==113)',WFB)
        # mode changes only ever stop; stop happens before the radio is touched
        ws_=body(SKETCH,'void wifiService(uint32_t now)')
        for bad in ('enable(','setUs(','ledSet(','oeLow(','center(','hold('): self.assertNotIn(bad,ws_)
        i_stop=ws_.index('if(o.stop!=wfb::NONE) stopNow(wfb::stopName(o.stop));')
        for radio in ('WiFi.mode(WIFI_AP_STA)','WiFi.softAPdisconnect(true); Serial','WiFi.begin('): self.assertLess(i_stop,ws_.index(radio))
        ev=body(SKETCH,'void onWifiEvent(arduino_event_id_t e, arduino_event_info_t)')
        self.assertIn('ARDUINO_EVENT_WIFI_AP_STADISCONNECTED) stopNow("wifi-ap-client-left")',ev); self.assertIn('stopNow("wifi-sta-lost")',ev)
        for bad in ('enable(','setUs(','ledSet(','oeLow('): self.assertNotIn(bad,ev)
        self.assertIn('WiFi.setAutoReconnect(false);',SKETCH); self.assertIn('wifiService(now);',body(SKETCH,'void loop()'))
        for f in ('wifi_mode','ap_active','ap_ip','ap_clients'): self.assertIn('doc["'+f+'"]',SKETCH)
        self.assertIn('ws.onEvent(onWs); server.addHandler(&ws);',SKETCH)    # one server: same page + WS on STA and AP
        self.assertIn('http://SOFTAP_IP',PAGE)
    def test_v027_accel_readonly(self):
        self.assertIn('FW_VERSION="0.2.8-firebeetle-servo-tuner"',SKETCH)
        self.assertIn('PIN_X = 4, PIN_Y = 5, PIN_Z = 6',ACC)
        self.assertIn('USED_PINS[] = {1, 2, 13, 14}',ACC)
        for f in ('void accelTaskFn(void*)','bool handleAccel(AsyncWebSocketClient* client,JsonDocument& doc)','void accStreamService(uint32_t now)','void accSaveIfRequested()','String accelJson()','void sendAccLog(AsyncWebServerRequest* r)'):
            b_=body(SKETCH,f)
            for bad in ('tune.','stopNow(','oeLow(','oeHigh(','stateMux','ledcWrite','ledForceOff','state.'): self.assertNotIn(bad,b_,f+' must not touch '+bad)
        self.assertIn('analogReadMilliVolts(',body(SKETCH,'void accelTaskFn(void*)')); self.assertIn('ADC_11db',SKETCH)
        self.assertEqual(SKETCH.count('analogReadMilliVolts('),1)                 # ADC only in the accel task
        self.assertIn('xTaskCreatePinnedToCore(accelTaskFn,"accel",4096,nullptr,1,&accTask,0);',SKETCH)
        lp=body(SKETCH,'void loop()'); self.assertNotIn('analogRead',lp)
        self.assertLess(lp.index('bool timedOut=tune.tick(tnow);'),lp.index('accStreamService(now);'))   # safety work first
        on=body(SKETCH,'void onWs(AsyncWebSocket*, AsyncWebSocketClient* client,AwsEventType type,void* arg,uint8_t* data,size_t len)')
        self.assertLess(on.index('if(handleAccel(client,doc)) return;'),on.index('if(handleServo(client,doc)) return;'))
        self.assertLess(on.index('doc["stop"]'),on.index('handleAccel('))        # STOP still handled first
        self.assertIn('accSub(client->id(),false);stopNow("ws-disconnect")',on)
        self.assertIn('ws.availableForWrite(subs[i])',body(SKETCH,'void accStreamService(uint32_t now)'))   # never overfill a client queue
        self.assertIn('server.on("/api/accel/log.csv",HTTP_GET,sendAccLog);',SKETCH); self.assertIn('server.on("/api/accel",HTTP_GET,',SKETCH)
        self.assertLess(SKETCH.index('"/api/accel/log.csv"'),SKETCH.index('"/api/accel",'))
        self.assertIn('prefs.putBytes("acc"',SKETCH)
    def test_v028_autozero(self):
        b_=body(SKETCH,'void accAzService(uint32_t now)')
        for bad in ('tune.','stopNow(','oeLow(','oeHigh(','stateMux','ledcWrite','ledForceOff','state.','prefs.'): self.assertNotIn(bad,b_)
        self.assertIn('ws.availableForWrite(subs[i])',b_)
        t=body(SKETCH,'void accelTaskFn(void*)')
        self.assertIn('accAz.feed(',t); self.assertNotIn('prefs.',t)              # NVS only from loop()
        self.assertIn('if(done) accSaveReq.store(true);',t)
        self.assertIn('prefs.putBytes("acco"',SKETCH); self.assertIn('prefs.putBytes("acc",',SKETCH)   # v0.2.7 blob unchanged
        self.assertIn('if(accOpts.bootAz) accAzCmd.store(3);',SKETCH)
        st=body(SKETCH,'void setup()'); self.assertLess(st.index('accAzCmd.store(3)'),st.index('xTaskCreatePinnedToCore(accelTaskFn'))
        lp=body(SKETCH,'void loop()'); self.assertLess(lp.index('bool timedOut=tune.tick(tnow);'),lp.index('accAzService(now);'))
        self.assertIn('AZ_TIMEOUT_MS = 15000, AZ_BOOT_TIMEOUT_MS = 30000',ACC)
        for i in ('accaz','accazx','accazboot','accazs','accazbar'): self.assertIn('id="'+i+'"',PAGE)
    def test_page_no_external_urls(self):
        h=PAGE[PAGE.index('R"HTML(')+7:PAGE.rindex(')HTML"')]
        urls=re.findall(r'(?<!chrome:)(?:https?:|wss?:)?//[A-Za-z0-9.\-]+',h)
        self.assertEqual(sorted(set(u for u in urls if not u.startswith(('http://ROBOT_IP','http://SOFTAP_IP')))),[],urls)
        for bad in ('<script src','<link ','@import','cdn','googleapis','unpkg','jsdelivr','fetch(\'http','import('):
            self.assertNotIn(bad,h)
        self.assertIn("ws=new WebSocket('ws://'+location.host+'/ws')",h)
        acc=h[h.index('// ---- Accelerometer'):h.index('build();connect();')]
        self.assertEqual(set(re.findall(r'send\(\{(\w+):',acc)),{'accel','accel_cfg','accel_zero','accel_stream','accel_autozero','accel_az_boot'})
        self.assertNotIn('servo',re.sub(r'servos|Servo','',acc.split('function accOnOpen')[0]).replace('never servo','').replace('move a servo',''))
    def test_page_js_parses(self):
        node=shutil.which('node')
        if not node: self.skipTest('node not installed')
        js=PAGE[PAGE.index('<script>')+8:PAGE.index('</script>')]
        r=subprocess.run([node,'--check','-'],input=js,text=True,capture_output=True)
        self.assertEqual(r.returncode,0,r.stderr)
    def test_watchdog_boundary_model(self):
        limit=int(re.search(r'HOLD_MS\s*=\s*(\d+)',TUNER).group(1)); self.assertEqual(limit,1500)
        def expired(now,last):
            d=(now-last)&0xffffffff; d=d-0x100000000 if d>=0x80000000 else d; return d>=limit
        self.assertFalse(expired(1599,100)); self.assertTrue(expired(1600,100))
        self.assertFalse(expired(0x4db,0xffffff00)); self.assertTrue(expired(0x4dc,0xffffff00))
        self.assertFalse(expired(1004,1005))   # feed newer than loop timestamp is not a timeout (v0.2.2 bug)
if __name__=='__main__': unittest.main(verbosity=2)
