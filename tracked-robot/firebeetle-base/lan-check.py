import urllib.request,urllib.error,json,socket,asyncio,pathlib,sys
import websockets
host=sys.argv[1] if len(sys.argv)>1 else 'TRACKEDBOT_HOST'
ip=socket.gethostbyname(host)
base='http://'+ip
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def req(path,method='GET'):
 try:
  with opener.open(urllib.request.Request(base+path,method=method),timeout=8) as r:return r.status,r.read().decode()
 except urllib.error.HTTPError as e:return e.code,e.read().decode()
def valid(s):
 assert s['fw']=='0.1.0-firebeetle-logic-only', 'Not expected firmware; stop testing'
 assert not s['armed'] and not s['can_arm'] and not s['drive_available']
 assert s['l_us']==0 and s['r_us']==0 and s['failsafe'] and s['cmd_count']==0
 assert s['last_cmd_age_ms']==-1
 assert s['oe_gpio_readback_high']
 assert s['network_mode']=='STA-only' and s['ap_clients']==0 and not s['ap_ip']
code,body=req('/api/status');assert code==200
s=json.loads(body);valid(s)
print('URL',base); print('STATUS',json.dumps(s))
code,page=req('/');assert code==200 and 'PERMANENTLY DISARMED' in page
assert req('/api/drive?l=0&r=0')[0]==503
assert req('/api/drive')[0]==400
assert req('/api/stop','POST')[0]==200
assert req('/update')[0]==403
async def checks():
 async with websockets.connect('ws://'+ip+'/ws',open_timeout=8) as w:
  async def until(kind):
   for i in range(12):
    d=json.loads(await asyncio.wait_for(w.recv(),3))
    if d.get('type')==kind:return d
   raise AssertionError('expected response absent')
  valid(await until('status'))
  await w.send(json.dumps({'l':0,'r':0}));assert 'drive_unavailable' in (await until('error'))['error']
  await w.send(json.dumps({'x':0,'y':0}));assert 'drive_unavailable' in (await until('error'))['error']
  await w.send(json.dumps({'status':True}));valid(await until('status'))
  await w.send(json.dumps({'ping':1}));valid(await until('status'))
  await asyncio.sleep(.7)
  await w.send(json.dumps({'status':True}));valid(await until('status'))
  await w.send(json.dumps({'stop':True}));valid(await until('status'))
 await asyncio.sleep(.7)
 code,body=req('/api/status');assert code==200
 s=json.loads(body);valid(s)
 print('FINAL_STATUS',json.dumps(s))
asyncio.run(checks())
print('PASS HTTP root/status/STOP/drive-rejection/update-disabled; WS tank/arcade rejection/status/ping/STOP/disconnect; >500ms remains disarmed. This cannot validate timeout-after-accepted-drive because no drives are accepted.')
