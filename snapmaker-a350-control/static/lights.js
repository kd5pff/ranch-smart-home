// Lights & Fans helpers (Snapmaker2-Controller semantics). Works in browser (window.LF) and node.
(function (root) {
  const clampPct = p => { p = Math.round(Number(p)); return isNaN(p) ? 0 : Math.max(0, Math.min(100, p)); };
  // M106 S is 0-255 PWM
  const pctToPwm = p => Math.round(clampPct(p) * 255 / 100);
  const pwmToPct = s => { s = Number(s); if (isNaN(s)) return 0; return Math.round(Math.max(0, Math.min(255, s)) * 100 / 255); };
  // Dual extruder: P0 = left (T0) part fan, P1 = right (T1); firmware clamps P to 0..1 (0 only on single head)
  function fanGcode(index, pct) {
    const i = Math.max(0, Math.min(1, index | 0)), s = pctToPwm(pct);
    return s === 0 ? 'M107 P' + i : 'M106 P' + i + ' S' + s;
  }
  // Enclosure: M1010 S3 P<0-100> light, S4 P<0-100> fan (percent, no conversion). Rejected if enclosure offline.
  const enclosureLightGcode = pct => 'M1010 S3 P' + clampPct(pct);
  const enclosureFanGcode = pct => 'M1010 S4 P' + clampPct(pct);
  const fanCount = headType => headType === 5 ? 2 : headType === 1 ? 1 : 0;
  const api = { clampPct, pctToPwm, pwmToPct, fanGcode, enclosureLightGcode, enclosureFanGcode, fanCount };
  if (typeof module !== 'undefined') module.exports = api; else root.LF = api;
})(this);
