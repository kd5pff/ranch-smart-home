const a=require('assert'),M=require('../static/meshtool.js');
let m=M.parseMesh(M.SAMPLE);a.strictEqual(m.nx,5);a.strictEqual(m.ny,5);a.strictEqual(m.grid[0][0],75.21);a.strictEqual(m.grid[4][4],75.1); // ignores subdivided grid
const s=M.stats(m.grid);a.strictEqual(+s.range.toFixed(3),0.43);a.deepStrictEqual(s.pmax,[0,4]);a.deepStrictEqual(s.pmin,[4,0]);a.ok(!s.allDefault);
// Perfect plane: rises 0.2 mm left->right, 0 front->back (span 200 x 200)
const plane=[0,1,2,3,4].map(()=>[0,1,2,3,4].map(i=>10+0.05*i));
let f=M.fitPlane(plane,200,200);a.ok(Math.abs(f.tilt-0.2)<1e-9);a.ok(f.warp<1e-9);a.ok(Math.abs(f.slopeX-0.1)<1e-9);a.ok(Math.abs(f.slopeY)<1e-9);
a.ok(['FR','BR'].includes(f.highCorner));a.ok(['FL','BL'].includes(f.lowCorner));
// Back edge high
const back=[0,1,2].map(j=>[0,1,2].map(()=>j*0.1));f=M.fitPlane(back,100,100);a.ok(Math.abs(f.tilt-0.2)<1e-9);a.ok(['BL','BR'].includes(f.highCorner));
// Pure bowl (centre high): no tilt, warp>0
const bowl=[[0,0,0],[0,.3,0],[0,0,0]];f=M.fitPlane(bowl,100,100);a.ok(f.tilt<1e-9);a.ok(f.warp>0.2);
const txt=M.describe(M.stats(bowl),f).join(' ');a.ok(/WARP/.test(txt));
a.ok(/TILT/.test(M.describe(M.stats(plane),M.fitPlane(plane,200,200)).join(' ')));
// plain matrix (comma / space, no header, negatives)
m=M.parseMesh('0.1 -0.05 0.0\n0.2 0.0 -0.1\n0.0 0.1 0.2');a.strictEqual(m.nx,3);a.strictEqual(m.grid[1][2],-0.1);
m=M.parseMesh('0 1 2\n0.1,0.2,0.3\n0.2,0.3,0.4');a.strictEqual(m.ny,2);// index header skipped
a.ok(M.parseMesh('Invalid mesh.').error);a.ok(M.parseMesh('hello').error);a.ok(M.parseMesh('1 2 3\n4 5').error);
// "> M420 V" echo + echo: prefix as returned by the page's /api/gcode
m=M.parseMesh('> M420 V\necho:Bilinear Leveling Grid:\n      0      1\n 0 +1.000 +2.000\n 1 +3.000 +4.000\n');a.deepStrictEqual(m.grid,[[1,2],[3,4]]);
// unprobed default detection
a.ok(M.stats([[75,75],[75,75]]).allDefault);a.ok(M.stats([[9,9],[9,9]]).allDefault);
a.ok(/^rgb\(/.test(M.color(0))&&/^rgb\(/.test(M.color(1))&&M.color(-5)===M.color(0));
console.log('all meshtool tests passed');
