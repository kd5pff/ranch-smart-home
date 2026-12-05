#!/bin/bash
# Build RanchFace.prg for fenix5 once the Garmin device profile is installed.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
OUT="$ROOT/bin/RanchFace.prg"
KEY="$ROOT/keys/developer_key.der"
SDK="${CIQ_SDK:-}"

find_sdk() {
  if [[ -n "$SDK" && -x "$SDK/bin/monkeyc" ]]; then
    echo "$SDK"
    return
  fi
  if [[ -x "$HOME/ciq-sdk/bin/monkeyc" ]]; then
    echo "$HOME/ciq-sdk"
    return
  fi
  local d
  for d in "$HOME/.Garmin/ConnectIQ/Sdks/"*; do
    if [[ -x "$d/bin/monkeyc" ]]; then
      echo "$d"
      return
    fi
  done
  return 1
}

if ! SDK="$(find_sdk)"; then
  echo "Connect IQ SDK not found. Set CIQ_SDK to the SDK root (the folder that contains bin/monkeyc)." >&2
  exit 1
fi

DEVICES="${CIQ_DEVICES:-$HOME/.Garmin/ConnectIQ/Devices}"
if [[ ! -f "$DEVICES/fenix5/compiler.json" ]]; then
  echo "fenix5 device profile not found at $DEVICES/fenix5/compiler.json" >&2
  echo "The SDK itself does not need a Garmin login, but device profiles do." >&2
  echo "Install them with the Connect IQ SDK Manager (or connect-iq-sdk-manager-cli login && device download -d fenix5)." >&2
  exit 2
fi

mkdir -p "$ROOT/bin"
export CIQ_DEVICES="$DEVICES"
"$SDK/bin/monkeyc" -f "$ROOT/monkey.jungle" -o "$OUT" -y "$KEY" -d fenix5 -w
echo "wrote $OUT"
