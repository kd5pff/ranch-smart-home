# Adafruit IO arrival drafts (gate)

Chosen path (25 Nov 2026, t564u): IFTTT Location → Adafruit IO feed `gate-arrival` → Pi MQTT subscriber (TLS 8883) → `POST /api/open` only if the gate is closed.

**Drafts only.** Nothing is installed on ranch-bridge, nothing is flashed, and no Adafruit/IFTTT account was created here.

| File | Role |
|---|---|
| `SETUP.md` | What the owner does in Adafruit IO and IFTTT, plus later approved Pi/firmware steps |
| `arrival_logic.py` | Timestamp, secret, cooldown, and closed-check logic |
| `aio_arrival.py` | MQTT client + gate HTTP + optional outbound IFTTT notify |
| `config.env.example` | Placeholders only (`AIO_USERNAME`, `AIO_KEY`, …) |
| `aio_arrival.service.example` | systemd unit (not installed) |
| `tests/test_arrival_logic.py` | Mocked MQTT payloads and HTTP |
| `firmware/` | gate-1.0.1 notes and host-tested `decide()` (live board is still 1.0.0) |
| `run_tests.sh` | Local tests, no network |

Run `sh run_tests.sh` in this folder. Start with `SETUP.md`.
