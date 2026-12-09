# -*- coding: utf-8 -*-
"""Build Payne County groundwater well map (HTML + PNG) for OfflineKit."""
import json, re, datetime
import os
from pathlib import Path
from collections import Counter

# Kit root: set OFFLINEKIT_ROOT to override (default C:\OfflineKit).
# Needs docs/wells/Payne_OWRB_Water_Wells.geojson (not in the repo; build it from the
# OWRB Groundwater_Wells service). If that file is missing, the script skips the build.
# docs/maps/Payne_Pin_Map.html is private and optional. If it is missing or unreadable,
# the script skips it and uses public Leaflet instead of failing.
# Generated popups never include third-party OWRB well owner names.
ROOT = Path(os.environ.get("OFFLINEKIT_ROOT", r"C:\OfflineKit"))
MAPS = ROOT / "docs" / "maps"
WELLS = ROOT / "docs" / "wells"
PIN = MAPS / "Payne_Pin_Map.html"
GEOJSON = WELLS / "Payne_OWRB_Water_Wells.geojson"
OUT_HTML = MAPS / "Payne_Groundwater_Wells_Map.html"
OUT_PNG = MAPS / "Payne_Groundwater_Wells_Map.png"
OUT_PDF = MAPS / "Payne_Groundwater_Wells_Map.pdf"

# Approximate Payne County view bounds (keep outliers in data but frame the county)
BOUNDS = dict(lat_min=35.85, lat_max=36.25, lon_min=-97.50, lon_max=-96.50)

USE_COLORS = {
    "Domestic": "#1f77b4",
    "Irrigation": "#2ca02c",
    "Agriculture (non irr)": "#98df8a",
    "Public Water Supply": "#d62728",
    "Industrial": "#ff7f0e",
    "Commercial": "#9467bd",
    "Observation Well": "#8c564b",
    "De-Watering": "#e377c2",
    "Institutional": "#7f7f7f",
    "Mining": "#bcbd22",
}
DEFAULT_COLOR = "#333333"

# Public Leaflet, used only when the private pin map is absent.
LEAFLET_CSS = (
    '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" '
    'integrity="sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=" crossorigin="">'
)
LEAFLET_JS_OPEN = (
    '<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" '
    'integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=" crossorigin=""></script>\n'
    "<script>\n"
)

def fmt_date(v):
    if v is None or v == "" or v == "None":
        return ""
    try:
        ms = int(float(v))
        # OWRB ArcGIS often stores epoch ms
        if ms > 1e11:
            dt = datetime.datetime.utcfromtimestamp(ms / 1000.0)
        elif ms > 1e9:
            dt = datetime.datetime.utcfromtimestamp(ms)
        else:
            return str(v)
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return str(v)

def slim_feature(f):
    p = f.get("properties") or {}
    # owner_name is third-party personal data from OWRB. Do not copy it into popups.
    props = {
        "well_id": p.get("well_id") or "",
        "use": p.get("use_class") or "",
        "work_type": p.get("work_type") or "Groundwater Well",
        "depth_ft": p.get("total_dpth") if p.get("total_dpth") is not None else "",
        "first_water_ft": p.get("first_wtr") if p.get("first_wtr") is not None else "",
        "approx_yield_gpm": p.get("approx_yld") if p.get("approx_yld") is not None else "",
        "plss": " ".join(str(x) for x in [
            p.get("quarter1") or "", p.get("quarter2") or "", p.get("quarter3") or "",
            "Sec", p.get("section") or "", p.get("township") or "", p.get("range") or "",
        ]).strip(),
        "ll_method": p.get("ll_method") or "",
        "constructed": fmt_date(p.get("const_date")),
        "aquifer": p.get("aquifer_code") or "",
        "note": "Location is approximate (often PLSS tract center), NOT an exact wellhead.",
    }
    return {
        "type": "Feature",
        "geometry": f.get("geometry"),
        "properties": props,
    }

def extract_leaflet(pin_html: str):
    # Keep style block + leaflet script up to first data var
    m_style = re.search(r"(<style>.*?</style>)", pin_html, re.S)
    # script starts after style; data starts at var KP=
    idx_script = pin_html.find("<script")
    idx_data = pin_html.find("var KP=")
    if not m_style or idx_script < 0 or idx_data < 0:
        raise ValueError("Could not extract Leaflet from Payne_Pin_Map.html")
    style = m_style.group(1)
    leaflet_js = pin_html[idx_script:idx_data]  # includes <script ...> and leaflet body, no closing
    # leaflet_js currently ends mid-script before var KP; ensure we don't leave broken tag
    if not leaflet_js.strip().endswith("\n"):
        leaflet_js += "\n"
    return style, leaflet_js

def build_html(fc, style, leaflet_js, counts, n_total, n_in_view):
    colors_json = json.dumps(USE_COLORS)
    data_json = json.dumps(fc, separators=(",", ":"))
    legend_rows = "".join(
        f'<div class="leg"><span class="sw" style="background:{USE_COLORS.get(u, DEFAULT_COLOR)}"></span>{u} ({c})</div>'
        for u, c in counts.most_common()
    )
    extra_css = """
html,body{height:100%;margin:0;font-family:Segoe UI,Arial,sans-serif}
#banner{background:#0b3d5c;color:#fff;padding:10px 14px;line-height:1.35}
#banner h1{margin:0 0 4px;font-size:18px}
#banner .warn{background:#fff3cd;color:#664d03;padding:6px 8px;border-radius:4px;margin-top:6px;font-size:13px}
#banner .meta{font-size:12px;opacity:.95;margin-top:4px}
#wrap{display:flex;height:calc(100% - 110px)}
#m{flex:1;height:100%}
#side{width:260px;overflow:auto;background:#f7f7f7;border-left:1px solid #ccc;padding:10px;font-size:13px}
.leg{margin:3px 0}.sw{display:inline-block;width:12px;height:12px;border-radius:50%;margin-right:6px;border:1px solid #333;vertical-align:middle}
.filt label{display:block;margin:2px 0}
button{margin:4px 0;padding:6px 10px;cursor:pointer}
.leaflet-popup-content{font-size:12px;line-height:1.35;max-width:280px}
.badge{display:inline-block;background:#cce5ff;color:#004085;padding:1px 6px;border-radius:3px;font-weight:600}
"""
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Payne County Groundwater Wells (OWRB) - Offline Kit</title>
{style}
<style>{extra_css}</style>
</head>
<body>
<div id="banner">
  <h1>Payne County Groundwater Wells (OWRB) - NOT oil/gas</h1>
  <div class="meta">
    {n_total:,} OWRB-reported groundwater wells | Source: Oklahoma Water Resources Board Groundwater_Wells service (pulled 2026-11-02) |
    Map framed on Payne County (~{n_in_view:,} points in view; outliers kept in data).
  </div>
  <div class="warn">
    <b>Approximate locations:</b> many pins are PLSS tract centers (10-160 acres), not exact wellheads.
    Do not use for digging or staking without field verification. This map shows <b>water/groundwater wells only</b>
    (OWRB). Oil and gas wells are separate (OCC) - see Payne_Pin_Map.html or Payne_OCC_Oil_Gas_Wells.*.
  </div>
</div>
<div id="wrap">
  <div id="m"></div>
  <div id="side">
    <b>Use class</b>
    <div id="legend">{legend_rows}</div>
    <hr>
    <b>Filter</b>
    <div class="filt" id="filters"></div>
    <button type="button" id="allOn">Show all</button>
    <button type="button" id="domOnly">Domestic only</button>
    <hr>
    <div style="font-size:11px;color:#444">
      Street tiles need internet (same as Payne_Pin_Map.html). Points and popups work offline.<br>
      Data files: docs\\wells\\Payne_OWRB_Water_Wells.csv / .geojson
    </div>
  </div>
</div>
{leaflet_js}
var WW={data_json};
var USE_COLORS={colors_json};
var DEFAULT_COLOR={json.dumps(DEFAULT_COLOR)};
var m=L.map('m').setView([36.08,-97.05],10);
L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{
  maxZoom:18,
  attribution:'(c) OpenStreetMap'
}}).addTo(m);
m.fitBounds([[{BOUNDS['lat_min']},{BOUNDS['lon_min']}],[{BOUNDS['lat_max']},{BOUNDS['lon_max']}]]);
function popupHtml(p){{
  function row(k,v){{ if(v===null||v===undefined||v==='') return ''; return '<b>'+k+':</b> '+v+'<br>'; }}
  return '<span class="badge">GROUNDWATER (OWRB)</span><br>'+
    row('Well ID',p.well_id)+
    row('Use',p.use)+
    row('Work type',p.work_type)+
    row('Depth (ft)',p.depth_ft)+
    row('First water (ft)',p.first_water_ft)+
    row('Approx yield (gpm)',p.approx_yield_gpm)+
    row('PLSS',p.plss)+
    row('Loc method',p.ll_method)+
    row('Constructed',p.constructed)+
    row('Aquifer',p.aquifer)+
    '<i style="color:#664d03">'+p.note+'</i>';
}}
var layersByUse={{}};
var group=L.layerGroup().addTo(m);
function addAll(allowed){{
  group.clearLayers();
  WW.features.forEach(function(f){{
    var p=f.properties||{{}};
    var u=p.use||'Unknown';
    if(allowed && allowed.indexOf(u)<0) return;
    var c=f.geometry && f.geometry.coordinates;
    if(!c) return;
    var color=USE_COLORS[u]||DEFAULT_COLOR;
    var cm=L.circleMarker([c[1],c[0]],{{radius:4,color:color,weight:1,fillColor:color,fillOpacity:0.75}});
    cm.bindPopup(popupHtml(p));
    cm.addTo(group);
  }});
}}
var uses={json.dumps([u for u,_ in counts.most_common()])};
var filt=document.getElementById('filters');
uses.forEach(function(u){{
  var lab=document.createElement('label');
  var cb=document.createElement('input');
  cb.type='checkbox'; cb.checked=true; cb.value=u; cb.className='ucb';
  lab.appendChild(cb); lab.appendChild(document.createTextNode(' '+u));
  filt.appendChild(lab);
  cb.addEventListener('change', function(){{
    var allowed=[];
    document.querySelectorAll('.ucb').forEach(function(x){{ if(x.checked) allowed.push(x.value); }});
    addAll(allowed);
  }});
}});
document.getElementById('allOn').onclick=function(){{
  document.querySelectorAll('.ucb').forEach(function(x){{ x.checked=true; }});
  addAll(null);
}};
document.getElementById('domOnly').onclick=function(){{
  document.querySelectorAll('.ucb').forEach(function(x){{ x.checked=(x.value==='Domestic'); }});
  addAll(['Domestic']);
}};
addAll(null);
</script>
</body>
</html>
"""
    return html

def build_static(fc, counts, n_total):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    xs, ys, cols = [], [], []
    for f in fc["features"]:
        g = f.get("geometry") or {}
        c = g.get("coordinates")
        if not c:
            continue
        lon, lat = c[0], c[1]
        if not (BOUNDS["lon_min"] <= lon <= BOUNDS["lon_max"] and BOUNDS["lat_min"] <= lat <= BOUNDS["lat_max"]):
            continue
        u = (f.get("properties") or {}).get("use") or "Unknown"
        xs.append(lon); ys.append(lat); cols.append(USE_COLORS.get(u, DEFAULT_COLOR))

    fig, ax = plt.subplots(figsize=(11, 8.5), dpi=150)
    ax.scatter(xs, ys, c=cols, s=8, alpha=0.75, linewidths=0, zorder=3)
    ax.set_xlim(BOUNDS["lon_min"], BOUNDS["lon_max"])
    ax.set_ylim(BOUNDS["lat_min"], BOUNDS["lat_max"])
    ax.set_aspect(1.0 / abs(__import__("math").cos(__import__("math").radians(36.08))))
    ax.grid(True, linestyle=":", alpha=0.4)
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    ax.set_title(
        "Payne County Groundwater Wells (OWRB) - NOT oil/gas wells\n"
        f"{n_total:,} reported wells | locations often approximate PLSS tract centers",
        fontsize=12,
    )
    # Published location of the city of Stillwater, Oklahoma (a public place), not a private site.
    ax.plot([-97.058], [36.1156], marker="*", markersize=12, color="black", zorder=5)
    ax.annotate("Stillwater", (-97.058, 36.1156), textcoords="offset points", xytext=(6, 4), fontsize=8)

    handles = [
        Line2D([0], [0], marker="o", color="w", markerfacecolor=USE_COLORS.get(u, DEFAULT_COLOR),
               markersize=8, label=f"{u} ({c})")
        for u, c in counts.most_common()
    ]
    ax.legend(handles=handles, loc="upper left", fontsize=7, framealpha=0.92, title="Use class")
    fig.text(
        0.5, 0.01,
        "Source: Oklahoma Water Resources Board Groundwater_Wells (pulled 2026-11-02). "
        "Pins are often tract centers (10-160 acres), not exact wellheads. Offline Kit.",
        ha="center", fontsize=8, color="#333",
    )
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(OUT_PNG, dpi=150)
    fig.savefig(OUT_PDF)
    plt.close(fig)
    print("Wrote", OUT_PNG, OUT_PNG.stat().st_size)
    print("Wrote", OUT_PDF, OUT_PDF.stat().st_size)

def resolve_leaflet():
    """Use the private pin map only to borrow its Leaflet copy. Skip it if absent."""
    if not PIN.is_file():
        print(f"Private pin map not found ({PIN}); skipping it and using public Leaflet.")
        return LEAFLET_CSS, LEAFLET_JS_OPEN
    try:
        pin_html = PIN.read_text(encoding="utf-8")
        style, leaflet_js = extract_leaflet(pin_html)
    except (OSError, ValueError, UnicodeError) as exc:
        print(f"Could not extract Leaflet from {PIN} ({exc}); skipping that file and using public Leaflet.")
        return LEAFLET_CSS, LEAFLET_JS_OPEN
    print(f"Using Leaflet extracted from {PIN} (library only; pin data is not copied).")
    return style, leaflet_js

def main():
    if not GEOJSON.is_file():
        print(f"OWRB well file not found ({GEOJSON}).")
        print("Skipping map build. Place Payne_OWRB_Water_Wells.geojson under the kit root; nothing was written.")
        return
    style, leaflet_js = resolve_leaflet()
    raw = json.loads(GEOJSON.read_text(encoding="utf-8"))
    features = [slim_feature(f) for f in raw["features"]]
    fc = {"type": "FeatureCollection", "features": features}
    uses = [(f.get("properties") or {}).get("use") or "Unknown" for f in features]
    counts = Counter(uses)
    n_total = len(features)
    n_in_view = 0
    for f in features:
        c = (f.get("geometry") or {}).get("coordinates")
        if c and BOUNDS["lon_min"] <= c[0] <= BOUNDS["lon_max"] and BOUNDS["lat_min"] <= c[1] <= BOUNDS["lat_max"]:
            n_in_view += 1
    html = build_html(fc, style, leaflet_js, counts, n_total, n_in_view)
    MAPS.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text(html, encoding="utf-8")
    print("Wrote", OUT_HTML, OUT_HTML.stat().st_size)
    try:
        build_static(fc, counts, n_total)
    except ImportError as exc:
        print(f"Static PNG/PDF skipped ({exc}). HTML map was still written.")
    print("DONE wells:", n_total, "in_view:", n_in_view)
    print("Use counts:", dict(counts))

if __name__ == "__main__":
    main()
