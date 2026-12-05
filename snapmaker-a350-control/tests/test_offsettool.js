const a=require('assert'),O=require('../static/offsettool.js');
// parse
a.deepStrictEqual(O.parseHotendOffset('echo: Hotend offsets: 0,0,0.000 26.12,0.05,-1.500\nok'),{x:26.12,y:0.05,z:-1.5});
a.deepStrictEqual(O.parseHotendOffset('echo:  M218 T1 X26.00 Y-0.20 Z-1.500'),{x:26,y:-0.2,z:-1.5});
a.strictEqual(O.parseHotendOffset('ok'),null);
// vernier tables
let v=O.vernierOffsets(0.1);a.strictEqual(v.length,11);a.strictEqual(v[0].d,-0.5);a.strictEqual(v[5].d,0);a.strictEqual(v[10].d,0.5);
v=O.vernierOffsets(0.05);a.strictEqual(v.length,21);a.strictEqual(v[10].d,0);a.strictEqual(v[1].d,-0.45);
// generate defaults, both steps
for(const step of [0.1,0.05]){
  const r=O.generate({step}),val=O.validate(r.gcode);
  a.ok(val.ok,JSON.stringify(val.errors));a.strictEqual(r.N,step===0.1?11:21);
  a.ok(val.bbox.minX>=100&&val.bbox.maxX<=220,JSON.stringify(val.bbox));a.ok(val.bbox.minY>=90&&val.bbox.maxY<=215);a.ok(val.bbox.maxZ<=20);
  a.ok(/M104 T0 S205/.test(r.gcode)&&/M109 T1 S205/.test(r.gcode)&&/\nG28\n/.test(r.gcode));
  a.ok(r.gcode.indexOf('\nT0\n')<r.gcode.indexOf('\nT1\n'));
  a.ok(!/M500|M218|M92|M206|G1029|G91/.test(r.gcode));
  a.strictEqual(r.segments.filter(s=>s.tool===0&&s.blk==='X').length,r.N);
  a.ok(r.segments.filter(s=>s.tool===1&&s.blk!=='purge').every(s=>Math.abs(s.d)<=0.5+1e-9));
}
// T1 centre line is not offset; extreme lines are
let r=O.generate({step:0.1});const x1=r.segments.filter(s=>s.tool===1&&s.blk==='X'),x0=r.segments.filter(s=>s.tool===0&&s.blk==='X');
a.ok(Math.abs(x1[5].x1-x0[5].x1)<1e-9);a.ok(Math.abs((x1[0].x1-x0[0].x1)+0.5)<1e-9);a.ok(Math.abs((x1[10].x1-x0[10].x1)-0.5)<1e-9);
// T0/T1 halves abut (continuous line when aligned) and tails: centre 6, fifth 3
a.strictEqual(x0[5].y2,x1[5].y1);a.strictEqual(x0[5].y2-x0[5].y1,15+6);a.strictEqual(x0[0].y2-x0[0].y1,15+3);a.strictEqual(x0[1].y2-x0[1].y1,15);
// extrusion math: 0.45*0.2/(pi*0.875^2)=0.03741 mm/mm
a.ok(Math.abs(r.epm-0.0374)<0.0002);
// option validation
a.throws(()=>O.generate({t0:300}));a.throws(()=>O.generate({bed:120}));a.throws(()=>O.generate({step:0.2}));a.throws(()=>O.generate({layer:0.8}));a.throws(()=>O.generate({cx:5}));
// validator catches problems
a.ok(!O.validate('G28\nG1 X400 Y10 F1000\n').ok);a.ok(!O.validate('G1 X10 Y10\nT0\nT1').ok);a.ok(!O.validate('G28\nT0\nT1\nM104 S300\n').ok);
a.ok(!O.validate('G28\nT0\nT1\nM500\n').ok);a.ok(!O.validate('G28\nT0\nT1\nT2\n').ok);a.ok(!O.validate('G28\nT0\nT1\nG1 Z90\n').ok);a.ok(!O.validate('G28\nG1 X10 Y10\n').ok);
// edge placement flagged: centre at limit still inside bed => warnings or errors, never silent overflow
a.ok(!O.validate(O.generate({cx:60,cy:100}).gcode.replace(/X(\d)/g,'X-$1')).ok);
// correction maths: new = current - d ; range limits from firmware
let c=O.correct({x:26,y:0},'x',7,0.1);a.strictEqual(c.d,0.2);a.strictEqual(c.value,25.8);a.strictEqual(c.delta,-0.2);
c=O.correct({x:26.1,y:0.1},'y',2,0.1);a.strictEqual(c.d,-0.3);a.strictEqual(c.value,0.4);
c=O.correct({x:26,y:0},'x',5,0.1);a.strictEqual(c.value,26);
c=O.correct({x:26,y:0},'y',20,0.05);a.strictEqual(c.value,-0.5);
a.throws(()=>O.correct({x:26,y:0},'x',11,0.1));a.throws(()=>O.correct({x:26,y:0},'x',-1,0.1));a.throws(()=>O.correct({x:26,y:0},'x',1.5,0.1));a.throws(()=>O.correct({x:null,y:0},'x',3,0.1));
a.throws(()=>O.correct({x:27.0,y:0},'x',0,0.1)); // 27.5 > 27.2
a.strictEqual(O.m218(25.8,0.4),'M218 T1 X25.80 Y0.40');a.strictEqual(O.m218(25.8,null),'M218 T1 X25.80');a.throws(()=>O.m218(null,null));
console.log('all offsettool tests passed');
