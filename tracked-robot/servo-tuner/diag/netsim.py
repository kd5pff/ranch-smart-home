"""Phone -> ESP32 WebSocket arrival model. Page sends: E at t=0, then H every `interval` ms (+ S bursts if drag).
Network: base one-way 5-40 ms; phone PSM adds 0-120 ms; ESP32 modem sleep (Arduino default WiFi.setSleep(true))
delivers buffered frames only at DTIM wake (beacon 102.4 ms * DTIM); TCP loss p -> retransmit after RTO (200-600 ms),
head-of-line blocking delays every later message until the retransmit lands."""
import os
import random, subprocess, sys, statistics, pathlib
def arrivals(interval, dur, modem_sleep, dtim, loss, rng, drag=False):
    sends=[(0.0,'E')]; t=interval
    while t<dur: sends.append((t,'H')); t+=interval
    if drag:
        t=1000.0
        while t<dur:
            for j in range(25): sends.append((t+j*40,'S'))
            t+=4000
    sends.sort()
    out=[]; hol=0.0
    for st,k in sends:
        a=st+rng.uniform(5,40)+rng.uniform(0,120)
        if rng.random()<loss: a+=rng.uniform(200,600)
        a=max(a,hol); hol=a                                   # TCP in-order delivery
        if modem_sleep:
            per=102.4*dtim; a=(int(a//per)+1)*per
        out.append((a,k))
    return out
def run(header_dir, cfg, runs=200, dur=60000, seed=1):
    exe=f'/tmp/hh_{pathlib.Path(header_dir).parent.name}'
    subprocess.run(['/usr/bin/python3','-m','ziglang','c++','-std=c++17','-O2','-I',header_dir,'hold_harness.cpp','-o',exe],check=True,capture_output=True)
    rng=random.Random(seed); firsts=[]; tos=[]
    for _ in range(runs):
        arr=arrivals(rng=rng,dur=dur,**cfg)
        r=subprocess.run([exe],input='\n'.join(f'{a:.1f} {k}' for a,k in arr),capture_output=True,text=True).stdout.split()
        f,n=int(r[0]),int(r[1]); tos.append(n); firsts.append(f if f>=0 else None)
    hit=[f for f in firsts if f is not None]
    return dict(runs=runs, runs_with_timeout=len(hit), median_first_timeout_ms=(statistics.median(hit) if hit else None), mean_timeouts_per_min=sum(tos)/runs)
if __name__=='__main__':
    base=os.environ.get('SERVO_TUNER_DIR', '.')
    v22=f'{base}/servo-tuner-v0.2.2/tracked-bot-servo-tuner'; v23=f'{base}/servo-tuner-v0.2.3/tracked-bot-servo-tuner'
    cases=[('v0.2.2 page 100ms, hold 500, ESP modem sleep DTIM1, loss 1%',v22,dict(interval=100,modem_sleep=True,dtim=1,loss=0.01)),
           ('v0.2.2 page 100ms, hold 500, ESP modem sleep DTIM3, loss 1%',v22,dict(interval=100,modem_sleep=True,dtim=3,loss=0.01)),
           ('v0.2.2 page 100ms, hold 500, no modem sleep, loss 1%',v22,dict(interval=100,modem_sleep=False,dtim=1,loss=0.01)),
           ('v0.2.2 page 100ms, hold 500, no sleep, loss 0%',v22,dict(interval=100,modem_sleep=False,dtim=1,loss=0.0)),
           ('v0.2.3 page 200ms, hold 1500, no modem sleep, loss 1%',v23,dict(interval=200,modem_sleep=False,dtim=1,loss=0.01)),
           ('v0.2.3 page 200ms, hold 1500, modem sleep DTIM3 (worst case), loss 2%',v23,dict(interval=200,modem_sleep=True,dtim=3,loss=0.02)),]
    for name,h,c in cases: print(name,'->',run(h,c,runs=int(sys.argv[1]) if len(sys.argv)>1 else 100))
