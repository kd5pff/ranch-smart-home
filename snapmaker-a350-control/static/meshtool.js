// Bed-mesh helpers (browser + node testable). No network, no printer access.
// Firmware facts (Snapmaker2-Controller, Marlin/src/gcode/bedlevel/M420.cpp, feature/bedlevel/bedlevel.cpp print_2d_array):
//  * "M420 V" prints "Bilinear Leveling Grid:" then a column-index line and one row per Y index:
//       "  0 +9.123 +9.234 ..."   (row label, then signed values). Row 0 = lowest Y (front), column 0 = lowest X (left).
//    It may then print a second, subdivided grid ("Subdivided with CATMULL ROM Leveling Grid:") which we ignore.
//    If no valid mesh it prints "Invalid mesh."
(function(root){
const DEFAULTS=[9,75]; // DEFAUT_LEVELING_HEIGHT (single), DEFAUT_LEVELING_HEIGHT_3DP2E (dual): "unprobed" placeholder values
const num=s=>/^[+-]?\d+(\.\d+)?$/.test(s);
function parseMesh(txt){
  if(!txt) return null;
  if(/Invalid mesh/i.test(txt)) return {error:'Printer says: Invalid mesh (no mesh stored / leveling not done).'};
  let lines=String(txt).replace(/\r/g,'').split('\n');
  // keep only the first grid block if the Marlin header is present
  const h=lines.findIndex(l=>/Bilinear Leveling Grid/i.test(l));
  let labeled=false;
  if(h>=0){ lines=lines.slice(h+1); labeled=true;
    const e=lines.findIndex(l=>/Subdivided|Catmull|Bed Level|^Bed Leveling|^ok\b/i.test(l)); if(e>=0) lines=lines.slice(0,e); }
  const rows=[];
  for(let raw of lines){
    let l=raw.replace(/^[>\s]*echo:\s*/i,'').trim(); if(!l||l.startsWith(';')||l.startsWith('>')) continue;
    const t=l.split(/[\s,;]+/).filter(Boolean);
    if(!t.length||!t.every(num)) continue;
    // header index row: 0 1 2 ... n-1 (unsigned consecutive ints)
    if(t.length>=2&&t.every((v,i)=>/^\d+$/.test(v)&&+v===i)&&!rows.length) continue;
    let vals=t;
    if(labeled&&t.length>=2&&/^\d+$/.test(t[0])&&/^[+-]/.test(t[1])) vals=t.slice(1);
    rows.push(vals.map(Number));
  }
  if(rows.length<2) return {error:'Could not find a mesh grid (need at least 2 rows of numbers).'};
  const nx=rows[0].length;
  if(nx<2||rows.some(r=>r.length!==nx)) return {error:'Rows have different lengths — not a rectangular mesh.'};
  return {grid:rows,nx,ny:rows.length}; // grid[y][x], y=0 front, x=0 left
}
function stats(grid){
  let min=Infinity,max=-Infinity,sum=0,n=0,pmin,pmax;
  grid.forEach((r,y)=>r.forEach((v,x)=>{if(v<min){min=v;pmin=[x,y]}if(v>max){max=v;pmax=[x,y]}sum+=v;n++}));
  return {min,max,range:max-min,mean:sum/n,n,pmin,pmax,allDefault:DEFAULTS.some(d=>grid.every(r=>r.every(v=>v===d)))};
}
// Least-squares plane z = a*X + b*Y + c over mm coordinates (X right, Y back). spanX/spanY = mesh extent in mm (assumed).
function fitPlane(grid,spanX,spanY){
  const ny=grid.length,nx=grid[0].length,P=[];
  grid.forEach((r,j)=>r.forEach((v,i)=>P.push([(i/(nx-1)-.5)*spanX,(j/(ny-1)-.5)*spanY,v])));
  // normal equations (centered coordinates -> sums of x,y,xy cross terms vanish for a full grid)
  let sxx=0,syy=0,sxz=0,syz=0,sz=0;
  P.forEach(([x,y,z])=>{sxx+=x*x;syy+=y*y;sxz+=x*z;syz+=y*z;sz+=z});
  const a=sxx?sxz/sxx:0,b=syy?syz/syy:0,c=sz/P.length;
  const res=grid.map((r,j)=>r.map((v,i)=>v-(a*((i/(nx-1)-.5)*spanX)+b*((j/(ny-1)-.5)*spanY)+c)));
  let rmin=Infinity,rmax=-Infinity,ss=0;res.forEach(r=>r.forEach(v=>{rmin=Math.min(rmin,v);rmax=Math.max(rmax,v);ss+=v*v}));
  const hx=a*spanX/2,hy=b*spanY/2; // plane height at the right / back edge relative to centre
  const corners={FL:c-hx-hy,FR:c+hx-hy,BL:c-hx+hy,BR:c+hx+hy};
  const cv=Object.values(corners),tilt=Math.max(...cv)-Math.min(...cv);
  const warp=rmax-rmin;
  return {a,b,c,tilt,warp,rms:Math.sqrt(ss/P.length),corners,residual:res,
    slopeX:a*100,slopeY:b*100, // mm per 100 mm
    highCorner:Object.entries(corners).sort((p,q)=>q[1]-p[1])[0][0],
    lowCorner:Object.entries(corners).sort((p,q)=>p[1]-q[1])[0][0]};
}
const NAMES={FL:'front-left',FR:'front-right',BL:'back-left',BR:'back-right'};
function describe(st,fit){
  const R=st.range,out=[];
  let kind;
  if(R<0.10) kind='flat (total range under 0.10 mm)';
  else{const share=fit.tilt/(fit.tilt+fit.warp);kind=share>0.65?'mostly TILT (a plane fits well)':share<0.35?'mostly WARP/bow (a plane fits poorly)':'a mix of tilt and warp';}
  out.push(`Range ${R.toFixed(3)} mm — ${kind}.`);
  out.push(`Tilt (best-fit plane, corner to corner): ${fit.tilt.toFixed(3)} mm. Highest values at ${NAMES[fit.highCorner]} (${(fit.corners[fit.highCorner]-fit.c>=0?'+':'')}${(fit.corners[fit.highCorner]-fit.c).toFixed(3)} mm vs centre), lowest at ${NAMES[fit.lowCorner]} (${(fit.corners[fit.lowCorner]-fit.c).toFixed(3)} mm).`);
  out.push(`Slope: ${fit.slopeX>=0?'+':''}${fit.slopeX.toFixed(3)} mm per 100 mm in X (left→right), ${fit.slopeY>=0?'+':''}${fit.slopeY.toFixed(3)} mm per 100 mm in Y (front→back).`);
  out.push(`Warp left after removing tilt: ${fit.warp.toFixed(3)} mm (RMS ${fit.rms.toFixed(3)} mm).`);
  return out;
}
// blue → cyan → green → yellow → red
function color(t){t=Math.max(0,Math.min(1,t));const s=[[33,102,172],[67,170,200],[102,194,120],[240,214,74],[215,48,39]],p=t*(s.length-1),i=Math.min(s.length-2,Math.floor(p)),f=p-i;
  return 'rgb('+[0,1,2].map(k=>Math.round(s[i][k]+(s[i+1][k]-s[i][k])*f)).join(',')+')'}
const SAMPLE=`Bilinear Leveling Grid:
      0      1      2      3      4
 0 +75.210 +75.150 +75.080 +75.030 +74.990
 1 +75.260 +75.190 +75.120 +75.060 +75.020
 2 +75.310 +75.230 +75.140 +75.090 +75.040
 3 +75.350 +75.280 +75.200 +75.130 +75.060
 4 +75.420 +75.340 +75.250 +75.170 +75.100
Subdivided with CATMULL ROM Leveling Grid:
      0      1
 0 +1.000 +2.000
 1 +3.000 +4.000
ok`;
const api={parseMesh,stats,fitPlane,describe,color,SAMPLE,NAMES};
if(typeof module!=='undefined')module.exports=api; else root.MT=api;
})(this);
