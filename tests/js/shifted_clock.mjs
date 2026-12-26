// Preload for node harnesses: `node --import ./shifted_clock.mjs harness.mjs`
// with PADSPAN_TEST_NOW=<ISO instant> starts the clock at that instant and
// lets it run on from there (Date.now and `new Date()` both move). Without
// the variable it does nothing. Tests use it to prove a harness passes on
// any day, not only on the day it was written: inside an offer's window,
// before it and after it.
const at = process.env.PADSPAN_TEST_NOW;
if (at) {
  const RealDate = Date;
  const offset = RealDate.parse(at) - RealDate.now();
  if (Number.isNaN(offset)) throw new Error(`PADSPAN_TEST_NOW is not a date: ${at}`);
  globalThis.Date = class extends RealDate {
    constructor(...a) { if (a.length) super(...a); else super(RealDate.now() + offset); }
    static now() { return RealDate.now() + offset; }
  };
}
