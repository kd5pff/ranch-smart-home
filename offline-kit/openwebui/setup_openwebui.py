r"""Wire the OfflineKit into Open WebUI.
Run AFTER you have created your admin account at http://localhost:8081
  %USERPROFILE%\open-webui-venv\Scripts\python.exe C:\OfflineKit\openwebui\setup_openwebui.py
It asks for your Open WebUI email/password (not stored), then:
  1. sets document embeddings to Ollama nomic-embed-text
  2. creates Knowledge collection "Offline Survival Library" from C:\OfflineKit\docs\**\*.pdf
  3. installs the "Offline Library (Kiwix)" tool
"""
import os, sys, glob, json, time, getpass, requests

BASE = os.environ.get("OWUI_URL", "http://localhost:8081")
DOCS = os.environ.get("OWUI_DOCS", r"C:\OfflineKit\docs")
TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kiwix_search_tool.py")
KNAME = "Offline Survival Library"

email = os.environ.get("OWUI_EMAIL") or input("Open WebUI email: ")
pw = os.environ.get("OWUI_PASSWORD") or getpass.getpass("Open WebUI password: ")
r = requests.post(f"{BASE}/api/v1/auths/signin", json={"email": email, "password": pw}); r.raise_for_status()
H = {"Authorization": "Bearer " + r.json()["token"]}

def call(m, p, **kw):
    x = requests.request(m, BASE + p, headers=H, timeout=900, **kw)
    if x.status_code >= 400: print("  !", m, p, x.status_code, x.text[:300])
    return x

print("1) Embedding -> ollama / nomic-embed-text")
call("POST", "/api/v1/retrieval/embedding/update", json={
    "RAG_EMBEDDING_ENGINE": "ollama", "RAG_EMBEDDING_MODEL": "nomic-embed-text", "RAG_EMBEDDING_BATCH_SIZE": 8,
    "ollama_config": {"url": "http://127.0.0.1:11434", "key": ""}})

print("2) Knowledge collection")
ks = call("GET", "/api/v1/knowledge/").json()
ks = ks.get("items", ks) if isinstance(ks, dict) else ks
k = next((x for x in ks if x.get("name") == KNAME), None)
if not k:
    k = call("POST", "/api/v1/knowledge/create", json={"name": KNAME,
        "description": "Survival, food preservation, water, plants and medical PDFs from C:\\OfflineKit\\docs"}).json()
kid = k["id"]
have = {f.get("meta", {}).get("name") or f.get("filename") for f in (call("GET", f"/api/v1/knowledge/{kid}").json().get("files") or [])}
files = sorted(glob.glob(os.path.join(DOCS, "**", "*.pdf"), recursive=True))
for i, f in enumerate(files, 1):
    n = os.path.basename(f)
    if n in have: print(f"  [{i}/{len(files)}] skip {n}"); continue
    print(f"  [{i}/{len(files)}] {n}")
    with open(f, "rb") as fh:
        up = call("POST", "/api/v1/files/?process=true", files={"file": (n, fh, "application/pdf")})
    if up.status_code >= 400: continue
    fid = up.json()["id"]
    for _ in range(180):   # wait for text extraction
        s = call("GET", f"/api/v1/files/{fid}/process/status")
        st = s.json().get("status") if s.ok else "completed"
        if st in ("completed", "failed", None): break
        time.sleep(2)
    call("POST", f"/api/v1/knowledge/{kid}/file/add", json={"file_id": fid})

print("3) Kiwix tool")
code = open(TOOL, encoding="utf-8-sig").read()
body = {"id": "offline_library", "name": "Offline Library (Kiwix)", "content": code,
        "meta": {"description": "Search/read the offline Kiwix library at http://localhost:8090"}}
if call("GET", "/api/v1/tools/id/offline_library").status_code == 200:
    call("POST", "/api/v1/tools/id/offline_library/update", json=body)
else:
    call("POST", "/api/v1/tools/create", json=body)
print("Done. In a chat: type # and pick", repr(KNAME), "or enable the tool via the + / tools button.")
