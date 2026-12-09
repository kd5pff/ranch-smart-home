# Builds C:\OfflineKit\zim\ranch-files.zim : a Kiwix library tile for every file in docs\ + INDEX/README.
# PDFs/text get a searchable wrapper page (extracted text) that links to the original file.
import logging; logging.disable(logging.WARNING)
import os, sys, html, zlib, struct, datetime, urllib.parse, mimetypes
from libzim.writer import Creator, Item, StringProvider, FileProvider, Hint
K = r"C:\OfflineKit"; DOCS = os.path.join(K, "docs")
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(K, "zim", "ranch-files.zim.new")
SKIP_EXT = {".bak", ".tmp", ".part"}
MIME = {".pdf":"application/pdf",".geojson":"application/geo+json",".kml":"application/vnd.google-earth.kml+xml",
        ".pbf":"application/octet-stream",".csv":"text/csv",".md":"text/plain",".txt":"text/plain",
        ".zip":"application/zip",".png":"image/png",".html":"text/html",".jpg":"image/jpeg"}
GIS = {".geojson",".kml",".pbf",".zip",".csv",".shp",".gpx"}
def png48():
    w=h=48; raw=b"".join(b"\x00"+bytes([46,110,60]*w) if 8<y<40 else b"\x00"+bytes([200,170,90]*w) for y in range(h))
    def ch(t,d): return struct.pack(">I",len(d))+t+d+struct.pack(">I",zlib.crc32(t+d)&0xffffffff)
    return b"\x89PNG\r\n\x1a\n"+ch(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+ch(b"IDAT",zlib.compress(raw))+ch(b"IEND",b"")
class It(Item):
    def __init__(s,path,title,mime,prov,front=False):
        super().__init__(); s.p,s.t,s.m,s.pr,s.f=path,title,mime,prov,front
    def get_path(s): return s.p
    def get_title(s): return s.t
    def get_mimetype(s): return s.m
    def get_contentprovider(s): return FileProvider(s.pr) if isinstance(s.pr,str) else StringProvider(s.pr)
    def get_hints(s): return {Hint.FRONT_ARTICLE: s.f, Hint.COMPRESS: s.m.startswith("text")}
def q(p): return urllib.parse.quote(p)
def pdftext(fp):
    try:
        from pypdf import PdfReader
        r=PdfReader(fp); out=[]; n=0
        for pg in r.pages[:400]:
            t=pg.extract_text() or ""; out.append(t); n+=len(t)
            if n>300000: break
        return "\n".join(out)
    except Exception as e: return ""
CSS="<style>body{font-family:sans-serif;max-width:1000px;margin:auto;padding:1em}td{padding:2px 8px}tr:nth-child(even){background:#f3f0e6}.n{color:#a33}</style>"
files=[]
for root,_,fs in os.walk(DOCS):
    for f in fs:
        ext=os.path.splitext(f)[1].lower()
        if ext in SKIP_EXT or ".bak" in f: continue
        files.append(os.path.join(root,f))
extra=[os.path.join(K,x) for x in ("INDEX.md","README.txt") if os.path.exists(os.path.join(K,x))]
c=Creator(OUT).config_indexing(True,"eng"); c.set_mainpath("index.html")
stats={"files":0,"textpages":0,"notext":0}
with c:
    for k,v in {"Name":"ranch-files_en_all","Title":"Ranch Offline Files","Language":"eng","Creator":"OfflineKit",
                "Publisher":"OfflineKit","Date":datetime.date.today().isoformat(),
                "Description":"All PDFs, maps, well data and notes from C:\\OfflineKit\\docs"}.items(): c.add_metadata(k,v)
    c.add_illustration(png48(),48,48)
    groups={}
    for fp in sorted(files+extra):
        rel=os.path.relpath(fp,DOCS).replace("\\","/") if fp.startswith(DOCS) else os.path.basename(fp)
        ext=os.path.splitext(fp)[1].lower(); mime=MIME.get(ext) or mimetypes.guess_type(fp)[0] or "application/octet-stream"
        zp="files/"+rel; title=os.path.basename(fp)
        c.add_item(It(zp,title,mime,fp,front=(ext in (".html",)))); stats["files"]+=1
        cat=rel.split("/")[0] if "/" in rel else "(top level)"
        text=""
        if ext==".pdf": text=pdftext(fp)
        elif ext in (".txt",".md"):
            text=open(fp,encoding="utf-8",errors="replace").read()[:300000]
        wrap=None
        if ext in (".pdf",".txt",".md"):
            wrap="about/"+rel+".html"
            if not text.strip(): stats["notext"]+=1
            body=f"<html><head><meta charset=utf-8><title>{html.escape(title)}</title>{CSS}</head><body><p><a href='../{'../'*rel.count('/')}index.html'>&larr; Ranch Offline Files</a></p><h1>{html.escape(title)}</h1><p><b><a href='{'../'*(rel.count('/')+1)}{q(zp)}'>Open the file</a></b> ({os.path.getsize(fp)/1e6:.1f} MB) &middot; folder: {html.escape(cat)}</p><h3>Extracted text (for search)</h3><pre style='white-space:pre-wrap'>{html.escape(text) if text.strip() else '(no extractable text - scanned PDF)'}</pre></body></html>"
            c.add_item(It(wrap,title,"text/html",body.replace("\x00","").encode("utf-8","replace"),front=True)); stats["textpages"]+=1
        groups.setdefault(cat,[]).append((rel,zp,wrap,ext,os.path.getsize(fp)))
    rows=[]
    for cat in sorted(groups):
        rows.append(f"<h2 id='{q(cat)}'>{html.escape(cat)}</h2><table>")
        for rel,zp,wrap,ext,sz in groups[cat]:
            note=""
            if ext in GIS: note="<span class=n>GIS/data file: download and open in QGIS, Google Earth or a spreadsheet</span>"
            elif ext==".html": note="<span class=n>map pins/search work offline; background map tiles need internet</span>"
            dl=f"<a href='{q(zp)}' download>download</a>"
            a=f" &middot; <a href='{q(wrap)}'>text</a>" if wrap else ""
            rows.append(f"<tr><td><a href='{q(zp)}'>{html.escape(os.path.basename(rel))}</a></td><td>{sz/1e6:.1f} MB</td><td>{dl}{a}</td><td>{note}</td></tr>")
        rows.append("</table>")
    toc=" | ".join(f"<a href='#{q(x)}'>{html.escape(x)}</a>" for x in sorted(groups))
    idx=f"<html><head><meta charset=utf-8><title>Ranch Offline Files</title>{CSS}</head><body><h1>Ranch Offline Files</h1><p>Built {datetime.datetime.now():%Y-%m-%d %H:%M}. {stats['files']} files. Use the Kiwix search box to search inside PDFs and notes. Back to <a href='/'>all libraries</a>.</p><p>{toc}</p>{''.join(rows)}</body></html>"
    c.add_item(It("index.html","Ranch Offline Files","text/html",idx.encode("utf-8","replace"),front=True))
print(stats)



