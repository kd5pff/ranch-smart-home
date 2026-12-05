// Feeds firmware message-arrival times (ms) into the REAL tuner::Tuner and the loop tick cadence.
// stdin: lines "<arrival_ms> <E|H|S>"; enable ch0 at first E. Loop ticks every 3 ms; first apply stalls 40 ms (configurePca+readback).
// Output: first timeout ms (or -1), number of timeouts if user immediately re-enables after each one.
#include "servo_tuner.h"
#include <cstdio>
#include <vector>
#include <algorithm>
int main(){
  struct M{double t;char k;}; std::vector<M> v; double t; char k;
  while(std::scanf("%lf %c",&t,&k)==2) v.push_back({t,k});
  std::sort(v.begin(),v.end(),[](const M&a,const M&b){return a.t<b.t;});
  tuner::Tuner tu; size_t i=0; long first=-1; int timeouts=0; double end=v.empty()?0:v.back().t+50;
  bool stalled=false;
  for(double now=0; now<=end; now+=3){
    while(i<v.size() && v[i].t<=now){
      uint32_t ms=uint32_t(v[i].t);
      if(v[i].k=='E') tu.enable(0,true,ms,true);
      else if(v[i].k=='H') tu.hold(ms);
      else if(v[i].k=='S') tu.setUs(0,1600,ms);
      i++;
    }
    if(!tu.anyEnabled()){ // user re-enables right away (as the owner did repeatedly)
      if(first>=0){ tu.enable(0,true,uint32_t(now),true); stalled=false; }
    }
    if(tu.anyEnabled() && !stalled){ now+=40; stalled=true; }  // configurePca blocks the loop once
    if(tu.tick(uint32_t(now))){ if(first<0) first=long(now); timeouts++; }
  }
  std::printf("%ld %d\n",first,timeouts);
}
