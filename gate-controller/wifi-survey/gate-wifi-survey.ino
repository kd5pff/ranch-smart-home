// Gate Wi-Fi signal survey - read-only, no GPIO outputs/control.
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <ESP8266mDNS.h>
#include "secrets.h"   // PC-local copy only; never committed or printed
#ifndef WIFI_PASS
#define WIFI_PASS WIFI_PASSWORD
#endif
const char* HOST = "gate-wifi";
ESP8266WebServer srv(80);
long rMin = 0, rMax = -200; double rSum = 0; uint32_t nS = 0;
uint32_t lastSample = 0, lastPrint = 0, discSince = 0, discTotalMs = 0, reconnects = 0;
bool wasUp = false, mdnsUp = false;

String quality(long r) {
  if (r >= -55) return "EXCELLENT"; if (r >= -65) return "GOOD";
  if (r >= -72) return "FAIR"; if (r >= -80) return "WEAK"; return "POOR";
}
int pct(long r) { int p = 2 * (r + 100); return p < 0 ? 0 : (p > 100 ? 100 : p); }

void handleJson() {
  bool up = WiFi.status() == WL_CONNECTED;
  long r = up ? WiFi.RSSI() : 0;
  String j = "{";
  j += "\"connected\":" + String(up ? "true" : "false");
  j += ",\"rssi\":" + (up ? String(r) : String("null"));
  j += ",\"quality\":\"" + (up ? quality(r) : String("DISCONNECTED")) + "\"";
  j += ",\"percent\":" + String(up ? pct(r) : 0);
  j += ",\"ssid\":\"" + (up ? WiFi.SSID() : String("")) + "\"";
  j += ",\"bssid\":\"" + (up ? WiFi.BSSIDstr() : String("")) + "\"";
  j += ",\"channel\":" + String(up ? WiFi.channel() : 0);
  j += ",\"min\":" + (nS ? String(rMin) : String("null"));
  j += ",\"max\":" + (nS ? String(rMax) : String("null"));
  j += ",\"avg\":" + (nS ? String(rSum / nS, 1) : String("null"));
  j += ",\"samples\":" + String(nS);
  j += ",\"uptime_s\":" + String(millis() / 1000);
  j += ",\"disconnected_s\":" + String(up ? 0 : (millis() - discSince) / 1000);
  j += ",\"disconnected_total_s\":" + String((discTotalMs + (up ? 0 : millis() - discSince)) / 1000);
  j += ",\"reconnects\":" + String(reconnects);
  j += ",\"ip\":\"" + WiFi.localIP().toString() + "\"";
  j += ",\"mac\":\"" + WiFi.macAddress() + "\"";
  j += ",\"hostname\":\"" + String(HOST) + "\"}";
  srv.sendHeader("Cache-Control", "no-store");
  srv.send(200, "application/json", j);
}

const char PAGE[] PROGMEM = R"HTML(<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>GATE WI-FI</title>
<style>body{background:#000;color:#5f5;font-family:ui-monospace,Menlo,Consolas,monospace;margin:0;padding:14px}
.box{border:1px solid #2f2;box-shadow:0 0 8px #0f0a,inset 0 0 6px #0f04;border-radius:6px;padding:12px;margin-bottom:12px}
h1{font-size:16px;letter-spacing:3px;margin:0 0 8px;color:#8f8;text-shadow:0 0 6px #0f0}
#rssi{font-size:64px;font-weight:bold;color:#cfc;text-shadow:0 0 10px #0f0;line-height:1}
#q{font-size:26px;margin:6px 0}.bar{height:22px;border:1px solid #2f2;border-radius:4px;overflow:hidden}
#fill{height:100%;background:#2f2;box-shadow:0 0 10px #0f0;width:0}
table{width:100%;font-size:17px}td{padding:3px 0}td:last-child{text-align:right;color:#cfc}
.bad{color:#f55!important;text-shadow:0 0 8px #f00!important}</style></head><body>
<div class="box"><h1>RANCH // GATE WI-FI</h1><div id="rssi">--</div><div>dBm</div>
<div id="q">...</div><div class="bar"><div id="fill"></div></div></div>
<div class="box"><table>
<tr><td>MIN / AVG / MAX</td><td id="mm">-</td></tr><tr><td>SAMPLES</td><td id="n">-</td></tr>
<tr><td>SSID</td><td id="ssid">-</td></tr><tr><td>BSSID</td><td id="bssid">-</td></tr>
<tr><td>CHANNEL</td><td id="ch">-</td></tr><tr><td>UPTIME</td><td id="up">-</td></tr>
<tr><td>DISCONNECTED</td><td id="dc">-</td></tr><tr><td>IP</td><td id="ip">-</td></tr></table></div>
<script>function f(s){s=Math.floor(s);return Math.floor(s/3600)+'h '+Math.floor(s%3600/60)+'m '+s%60+'s'}
async function t(){try{const d=await (await fetch('/json',{cache:'no-store'})).json();
const R=document.getElementById('rssi'),Q=document.getElementById('q');
R.textContent=d.connected?d.rssi:'---';Q.textContent=d.quality;
R.className=Q.className=(!d.connected||d.percent<40)?'bad':'';
document.getElementById('fill').style.width=d.percent+'%';
document.getElementById('mm').textContent=d.samples?d.min+' / '+d.avg+' / '+d.max:'-';
for(const[k,v]of[['n',d.samples],['ssid',d.ssid],['bssid',d.bssid],['ch',d.channel],['ip',d.ip]])document.getElementById(k).textContent=v;
document.getElementById('up').textContent=f(d.uptime_s);
document.getElementById('dc').textContent=d.connected?('now OK, total '+f(d.disconnected_total_s)):('DOWN '+f(d.disconnected_s));
}catch(e){document.getElementById('q').textContent='NO RESPONSE';document.getElementById('q').className='bad'}}
setInterval(t,1000);t();</script></body></html>)HTML";

void setup() {
  Serial.begin(115200); delay(200);
  Serial.println(F("\n[gate-wifi] survey firmware, read-only"));
  WiFi.mode(WIFI_STA); WiFi.persistent(false);
  WiFi.hostname(HOST); WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  discSince = millis();
  srv.on("/", []() { srv.send_P(200, "text/html", PAGE); });
  srv.on("/json", handleJson);
  srv.begin();
}

void loop() {
  srv.handleClient();
  if (mdnsUp) MDNS.update();
  bool up = WiFi.status() == WL_CONNECTED;
  if (up && !wasUp) {
    discTotalMs += millis() - discSince;
    if (lastSample) reconnects++;
    if (!mdnsUp) mdnsUp = MDNS.begin(HOST); else MDNS.notifyAPChange();
    if (mdnsUp) MDNS.addService("http", "tcp", 80);
  }
  if (!up && wasUp) discSince = millis();
  if (!up && millis() - discSince > 20000 && (millis() - discSince) % 20000 < 20) WiFi.reconnect();
  wasUp = up;
  if (up && millis() - lastSample >= 1000) {
    lastSample = millis(); long r = WiFi.RSSI();
    if (r < 0 && r > -127) { if (!nS || r < rMin) rMin = r; if (r > rMax) rMax = r; rSum += r; nS++; }
  }
  if (millis() - lastPrint >= 5000) {
    lastPrint = millis();
    Serial.printf("[gate-wifi] %s ip=%s mac=%s host=%s rssi=%d\n", up ? "UP" : "DOWN",
                  WiFi.localIP().toString().c_str(), WiFi.macAddress().c_str(), HOST, up ? WiFi.RSSI() : 0);
  }
}
