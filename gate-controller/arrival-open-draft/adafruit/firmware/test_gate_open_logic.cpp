// Host-side tests for gate_open_logic.h. No board, no flash.
#undef NDEBUG
#include <cassert>
#include <cstdio>
#include "gate_open_logic.h"
using namespace gateopen;
static int n = 0;
#define CHECK(x) do { assert(x); n++; } while (0)

int main() {
  Inputs ok{true, true, true, false, true, true};
  CHECK(decide(ok) == Verdict::OPEN);

  Inputs open = ok; open.confirmedClosed = false;
  CHECK(decide(open) == Verdict::ALREADY_OPEN);

  Inputs unk = ok; unk.stateKnown = false;
  CHECK(decide(unk) == Verdict::UNKNOWN_STATE);

  Inputs lan = ok; lan.ipOk = false;
  CHECK(decide(lan) == Verdict::NOT_LAN);

  Inputs nr = ok; nr.ready = false;
  CHECK(decide(nr) == Verdict::NOT_READY);

  Inputs busy = ok; busy.relayAlreadyOn = true;
  CHECK(decide(busy) == Verdict::BUSY);

  Inputs cd = ok; cd.arrivalCooldownReady = false;
  CHECK(decide(cd) == Verdict::COOLDOWN);

  // Priority: not-closed is checked before busy/cooldown so we never pulse an open gate.
  Inputs mixed = ok; mixed.confirmedClosed = false; mixed.relayAlreadyOn = true; mixed.arrivalCooldownReady = false;
  CHECK(decide(mixed) == Verdict::ALREADY_OPEN);

  CHECK(stateName(true, true)[0] == 'c');   // closed
  CHECK(stateName(true, false)[0] == 'n');  // not_closed
  CHECK(stateName(false, true)[0] == 'u');  // unknown

  std::printf("ok %d checks\n", n);
  return 0;
}
