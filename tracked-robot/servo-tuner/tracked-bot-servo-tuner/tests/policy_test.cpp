#include "../safety_policy.h"
#undef NDEBUG   // some toolchains (zig c++ -O1+) define NDEBUG; these asserts must always run
#include <cassert>
int main(){
 safety::State s;
 assert(s.failsafe && s.age(0)==-1);
 assert(!s.drive(10)); assert(!s.everAcceptedDrive && s.acceptedCommands==0);
 s.ping(100); s.tick(10000); assert(s.age(10000)==-1 && s.failsafe);
 s.stop("http-stop"); assert(s.failsafe);
 // Synthetic accepted-drive state tests future watchdog boundary and rollover only.
 s.everAcceptedDrive=true; s.lastDriveMs=100; s.failsafe=false;
 s.ping(599); s.tick(599); assert(!s.failsafe && s.lastDriveMs==100);
 s.tick(600); assert(s.failsafe);
 s.lastDriveMs=0xffffff00u; s.failsafe=false; s.tick(0x000000f4u); assert(s.failsafe);
 static_assert(!safety::CAN_ARM && !safety::CAN_DRIVE, "no actuation");
}
