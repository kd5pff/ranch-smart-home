# Tailscale Funnel example (draft only — do not run until the owner approves)

ranch-bridge already runs Tailscale. Funnel is the recommended ingress in PLAN.md.
It is still beta, public to the internet, and only serves `*.ts.net` on ports 443, 8443, or 10000.
The webhook must stay on 127.0.0.1; Funnel is only the TLS front door. Keep the Bearer secret.

Requirements (from https://tailscale.com/docs/features/tailscale-funnel):
Tailscale 1.38.3+, MagicDNS, HTTPS certificates, and a `funnel` node attribute in the tailnet policy.

Once approved, on ranch-bridge (not executed in this research pass):

```bash
# After arrival_webhook.py is listening on 127.0.0.1:8780
sudo tailscale funnel 8780
# Advertises https://<machine>.<tailnet>.ts.net  →  http://127.0.0.1:8780
```

IFTTT then POSTs to `https://<machine>.<tailnet>.ts.net/arrival` with the Authorization header.
Do not also bind the webhook to 0.0.0.0, and do not Funnel OTA port 8266 or the gate's port 80.
