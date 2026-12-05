// Host tests for gate_controller/opto_logic.h (debounce + edge-only trigger).
#undef NDEBUG
#include <cassert>
#include <cstdio>
#include "../gate_controller/opto_logic.h"
#include "../gate_controller/gate_logic.h"
using opto::EdgeDebounce;
static int n = 0;
#define CHECK(x) do { assert(x); n++; } while (0)

// Feed a constant level for `ms` milliseconds (1 ms steps); return number of fires.
static int hold(EdgeDebounce& d, uint32_t& t, bool level, uint32_t ms) {
  int f = 0; for (uint32_t i = 0; i < ms; i++) { if (d.update(t, level)) f++; t++; } return f;
}

int main() {
  // clean press after idle start
  { EdgeDebounce d(50); uint32_t t = 0;
    CHECK(hold(d, t, false, 100) == 0); CHECK(d.armed() && !d.stableActive());
    CHECK(hold(d, t, true, 49) == 0);            // not yet debounced
    CHECK(hold(d, t, true, 2) == 1);             // fires once at 50 ms
    CHECK(d.stableActive() && !d.armed());
    CHECK(hold(d, t, true, 5000) == 0);          // level held: no repeat (edge, not level)
    CHECK(hold(d, t, false, 100) == 0 && d.armed());
    CHECK(hold(d, t, true, 100) == 1);           // second press fires again
    CHECK(d.edges() == 2); }

  // bounce shorter than debounce never fires
  { EdgeDebounce d(50); uint32_t t = 0; hold(d, t, false, 100);
    int f = 0; for (int k = 0; k < 40; k++) { f += hold(d, t, true, 10); f += hold(d, t, false, 10); }
    CHECK(f == 0 && d.edges() == 0); }

  // contact bounce at the start of a real press: fires exactly once
  { EdgeDebounce d(50); uint32_t t = 0; hold(d, t, false, 100);
    int f = 0; for (int k = 0; k < 5; k++) { f += hold(d, t, true, 3); f += hold(d, t, false, 2); }
    f += hold(d, t, true, 200);
    CHECK(f == 1); }

  // input already active at boot: never fires until released and pressed again
  { EdgeDebounce d(50); uint32_t t = 0;
    CHECK(hold(d, t, true, 3000) == 0); CHECK(!d.armed());
    CHECK(hold(d, t, false, 60) == 0); CHECK(d.armed());
    CHECK(hold(d, t, true, 60) == 1); }

  // short glitch to inactive while held does not re-arm
  { EdgeDebounce d(50); uint32_t t = 0; hold(d, t, false, 100); CHECK(hold(d, t, true, 100) == 1);
    CHECK(hold(d, t, false, 20) == 0); CHECK(hold(d, t, true, 500) == 0); CHECK(!d.armed()); }

  // millis() wrap
  { EdgeDebounce d(50); uint32_t t = 0xFFFFFFA0u; CHECK(hold(d, t, false, 100) == 0);
    CHECK(hold(d, t, true, 100) == 1); CHECK(t < 0x1000); }

  // edges + shared cooldown: a second press inside 10 s is an edge but the cooldown refuses it
  { EdgeDebounce d(50); gate::Cooldown cd(10000); uint32_t t = 0; int pulses = 0, refused = 0;
    hold(d, t, false, 100);
    for (int press = 0; press < 3; press++) {
      for (uint32_t i = 0; i < 200; i++) { if (d.update(t, true)) { if (cd.ready(t)) { cd.mark(t); pulses++; } else refused++; } t++; }
      hold(d, t, false, 2000);
    }
    CHECK(pulses == 1 && refused == 2);
    hold(d, t, false, 10000);
    for (uint32_t i = 0; i < 200; i++) { if (d.update(t, true)) { if (cd.ready(t)) { cd.mark(t); pulses++; } else refused++; } t++; }
    CHECK(pulses == 2); }

  printf("opto_logic: %d checks passed\n", n);
  return 0;
}
