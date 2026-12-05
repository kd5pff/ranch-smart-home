// Host-side tests for gate_controller/gate_logic.h. Build: g++ -std=c++17 -Wall -Wextra -UNDEBUG
#undef NDEBUG
#include <cassert>
#include <cstdio>
#include <cstring>
#include "../gate_controller/gate_logic.h"
using namespace gate;
static int n = 0;
#define CHECK(x) do { assert(x); n++; } while (0)

int main() {
  // IP allow-list
  const Net nets[] = { makeNet(203,0,113,0,24), makeNet(198,51,100,0,24) };
  CHECK(ipAllowed(ip4(203,0,113,36), nets, 2));
  CHECK(ipAllowed(ip4(198,51,100,212), nets, 2));
  CHECK(ipAllowed(ip4(198,51,100,255), nets, 2));
  CHECK(!ipAllowed(ip4(192,0,2,10), nets, 2));
  CHECK(!ipAllowed(ip4(192,0,2,2), nets, 2));     // other private subnet
  CHECK(!ipAllowed(ip4(198,18,0,5), nets, 2));
  CHECK(!ipAllowed(ip4(8,8,8,8), nets, 2));
  CHECK(!ipAllowed(0, nets, 2));
  CHECK(!ipAllowed(ip4(203,0,113,1), nets, 0));        // empty list fails closed
  const Net zero[] = { makeNet(0,0,0,0,0) };
  CHECK(!ipAllowed(ip4(1,2,3,4), zero, 1));            // /0 ignored
  CHECK(makeNet(203,0,113,77,24).base == ip4(203,0,113,0));
  CHECK(prefixMask(32) == 0xFFFFFFFFu && prefixMask(24) == 0xFFFFFF00u);

  // constant-time compare (helpers kept; this firmware no longer uses a token)
  const char* tok = "AbC123xyz";
  CHECK(ctEquals("AbC123xyz", 9, tok, 9));
  CHECK(!ctEquals("AbC123xyZ", 9, tok, 9));
  CHECK(!ctEquals("AbC123xy", 8, tok, 9));
  CHECK(!ctEquals("AbC123xyzz", 10, tok, 9));
  CHECK(!ctEquals("", 0, tok, 9));
  CHECK(!ctEquals("", 0, "", 0));                      // empty secret never matches
  CHECK(!ctEquals("AbC123xyzAbC123xyz", 18, tok, 9));  // repeated prefix must not match

  // bearer parsing
  const char* p; size_t l;
  CHECK(bearerToken("Bearer AbC123xyz", &p, &l) && l == 9 && !strncmp(p, "AbC123xyz", 9));
  CHECK(bearerToken("bearer   AbC123xyz \r\n", &p, &l) && l == 9);
  CHECK(!bearerToken("Basic Zm9vOmJhcg==", &p, &l));
  CHECK(!bearerToken("Bearer ", &p, &l));
  CHECK(!bearerToken("Bear", &p, &l));

  // cooldown, incl. millis() wrap
  Cooldown cd(10000);
  CHECK(cd.ready(0) && cd.remainingSec(0) == 0);
  cd.mark(1000);
  CHECK(!cd.ready(1001) && cd.remainingSec(1001) == 10);
  CHECK(cd.remainingSec(10500) == 1);
  CHECK(!cd.ready(10999) && cd.ready(11000));
  Cooldown w(10000); w.mark(0xFFFFF000u);
  CHECK(!w.ready(0x00000100u));                        // after wrap, 4352 ms elapsed
  CHECK(w.remainingSec(0x00000100u) == 6);
  CHECK(w.ready(0xFFFFF000u + 10000u));

  // auth limiter helper (unused by firmware since gate-1.0.0; still tested)
  AuthLimiter al(5, 60000, 60000);
  for (int i = 0; i < 5; i++) { al.fail(1000 + i); CHECK(!al.locked(1000 + i)); }
  al.fail(2000); CHECK(al.locked(2000)); CHECK(al.lockRemainingSec(2000) == 60);
  CHECK(al.locked(61999) && !al.locked(62000));
  CHECK(al.totalBad() == 6);
  AuthLimiter a2(5, 60000, 60000);                     // failures spread out never lock
  for (int i = 0; i < 20; i++) { a2.fail(i * 20000u); CHECK(!a2.locked(i * 20000u)); }
  AuthLimiter a3(5, 60000, 60000);                     // success resets the count
  for (int i = 0; i < 5; i++) a3.fail(i);
  a3.success(); a3.fail(10); CHECK(!a3.locked(10));

  // pulse: 500 ms, hard max 2000 ms
  Pulse pu(500, 2000);
  CHECK(!pu.update(0));
  CHECK(pu.start(100)); CHECK(!pu.start(150));         // no re-entry
  CHECK(pu.update(100) && pu.update(599) && !pu.update(600));
  CHECK(pu.start(700)); pu.forceOff(); CHECK(!pu.update(701));
  Pulse capped(5000, 2000); CHECK(capped.pulseMs() == 2000);   // pulse can never exceed max-on
  CHECK(capped.start(0) && capped.update(1999) && !capped.update(2000));
  Pulse pw(500, 2000); CHECK(pw.start(0xFFFFFF00u)); CHECK(pw.update(0x00000010u)); CHECK(!pw.update(0x000000F4u)); // wrap

  // decision order (no token / auth lockout)
  TriggerInputs ok{true, true, true, false};
  CHECK(decide(ok) == Verdict::OK);
  TriggerInputs t = ok; t.ipOk = false; CHECK(decide(t) == Verdict::NOT_LAN);
  t = ok; t.ipOk = false; t.cooldownReady = false; CHECK(decide(t) == Verdict::NOT_LAN);  // IP first
  t = ok; t.ready = false; CHECK(decide(t) == Verdict::NOT_READY);
  t = ok; t.ready = false; t.relayAlreadyOn = true; CHECK(decide(t) == Verdict::NOT_READY);
  t = ok; t.relayAlreadyOn = true; CHECK(decide(t) == Verdict::BUSY);
  t = ok; t.relayAlreadyOn = true; t.cooldownReady = false; CHECK(decide(t) == Verdict::BUSY);  // busy before cooldown
  t = ok; t.cooldownReady = false; CHECK(decide(t) == Verdict::COOLDOWN);

  printf("gate_logic: %d checks passed\n", n);
  return 0;
}
