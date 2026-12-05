const a=require('assert'),Z=require('../static/zoffset.js');
const m503="  M206 X-32.00 Y-23.00 Z0.00\n  M218 T1 X26.00 Y0.00 Z-1.400\n  M851 Z0.00\nok";
a.deepStrictEqual(Z.parseOffsets(m503),{homeZ:0,t1Z:-1.4,probeZ:0});
a.deepStrictEqual(Z.parseOffsets("echo:Hotend offsets: 0.00,0.00,0.000 26.00,0.00,-1.400\nok"),{t1Z:-1.4});
a.strictEqual(Z.parseOffsets("ok"),null);
const c={homeZ:0,t1Z:-1.4};
// raise both by 0.05 -> M206 Z more negative
a.deepStrictEqual(Z.applyRaise(c,'all',0.05),{homeZ:-0.05});
a.strictEqual(Z.gcodeFor({homeZ:-0.05}),'M206 Z-0.050');
// lower both by 0.02 -> M206 Z positive
a.deepStrictEqual(Z.applyRaise(c,'all',-0.02),{homeZ:0.02});
// raise T1 only by 0.02 -> M218 T1 Z more negative
a.deepStrictEqual(Z.applyRaise(c,'t1',0.02),{t1Z:-1.42});
a.strictEqual(Z.gcodeFor({t1Z:-1.42}),'M218 T1 Z-1.420');
a.deepStrictEqual(Z.applyRaise(c,'t1',-0.01),{t1Z:-1.39});
// limits
a.throws(()=>Z.applyRaise(c,'all',1.01)); a.throws(()=>Z.applyRaise(c,'t1',0));
a.doesNotThrow(()=>Z.applyRaise(c,'all',-1.0));
a.throws(()=>Z.gcodeFor({homeZ:-3.5})); a.throws(()=>Z.gcodeFor({t1Z:-6}));
// relative: raising all by .05 and T1 by .02 -> T0 +.05, T1 +.07
a.deepStrictEqual(Z.relRaise(c,{homeZ:-0.05,t1Z:-1.42}),{t0:0.05,t1:0.07});
console.log('zoffset tests ok');
