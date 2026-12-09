import re, html, json, sys, time, urllib.parse, urllib.request
B="http://127.0.0.1:8090"
def get(u,t=60):
    with urllib.request.urlopen(u,timeout=t) as r: return r.read().decode("utf-8","replace")
def text(h):
    h=re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>"," ",h); h=html.unescape(re.sub(r"<[^>]+>"," ",h)); return re.sub(r"\s+"," ",h)
def retrieve(book,q,keys,n=2500):
    s=get(f"{B}/search?"+urllib.parse.urlencode({"books.name":book,"pattern":q,"pageLength":3}))
    hrefs=re.findall(r'<a href="(/content/[^"]+)"',s)
    if not hrefs: return None,""
    t=text(get(B+hrefs[0])); i=max(0,min([t.lower().find(k.lower()) for k in keys if t.lower().find(k.lower())>=0] or [0])-800)
    return hrefs[0], t[i:i+n]
Q=[("ranch-files_en_all","NOAA weather radio Stillwater","What NOAA Weather Radio frequency and station callsign serve Stillwater/Payne County?",["162.5","WNG654"]),
   ("wikipedia_en_all_nopic_2026-06","Water purification","Name three methods of water purification listed in the passage.",["boil","chlor","filt"]),
   ("ranch-files_en_all","whip tongue grafting pecans","According to the OSU pecan grafting sheet, when is whip and tongue grafting done (time of year)?",["spring","april","march","dormant"]),
   ("wikipedia_en_medicine_maxi_2026-10","Hypothermia","What core body temperature defines hypothermia?",["35"])]
models=sys.argv[1].split(",")
ctx=[]
for bk,q,question,keys in Q:
    t0=time.time(); h,p=retrieve(bk,q,keys); ctx.append((h,p,question,keys)); print(f"RETRIEVE {bk} '{q}' -> {h} {time.time()-t0:.1f}s passage_has={[k for k in keys if k.lower() in p.lower()]}")
for m in models:
    for h,p,question,keys in ctx:
        prompt=f"Answer ONLY from the passage. Cite the source path. If not in passage say 'not found'.\nSOURCE: {h}\nPASSAGE: {p}\nQUESTION: {question}"
        body={"model":m,"prompt":prompt,"stream":False,"options":{"temperature":0,"num_ctx":4096,"num_predict":200}}
        if m.startswith("qwen3"): body["think"]=False
        t0=time.time()
        try:
            r=json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:11434/api/generate",json.dumps(body).encode(),{"Content-Type":"application/json"}),timeout=600).read())
            a=r.get("response","").strip().replace("\n"," "); dt=time.time()-t0
            hit=[k for k in keys if k.lower() in a.lower()]; cite=("/content/" in a) or (h.split("/")[-1][:20] in a)
            print(f"{m} | {dt:.1f}s | evalTok/s {r.get('eval_count',0)/max(r.get('eval_duration',1)/1e9,0.01):.1f} | keys {hit} | cite {cite} | {a[:220]}")
        except Exception as e: print(m,"ERR",e)
