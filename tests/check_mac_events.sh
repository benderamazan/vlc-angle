#!/bin/bash
# Run against a private copy. Never replace or re-sign the delivered launcher.
set -euo pipefail
app=${1:?provide the packaged app}
clip=${2:?provide the numbered MP4 fixture}
tests=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/vlc-events.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
copy="$tmp/VLC Angle.app"
ditto "$app" "$copy"
cp "$clip" "$tmp/events.mp4"
mac="$copy/Contents/MacOS"
unset VLC_PLUGIN_PATH DYLD_LIBRARY_PATH DYLD_FRAMEWORK_PATH
xcrun clang -fobjc-arc -Wall -Wno-deprecated-declarations \
    -I"$mac/include" -L"$mac/lib" -lvlc -lvlccore -framework Cocoa -framework CoreGraphics \
    -Wl,-rpath,@executable_path/lib/ -Wl,-rpath,@executable_path/plugins/ \
    -Wl,-rpath,@executable_path/../Frameworks/ \
    "$tests/check_mac_events.m" -o "$tmp/probe"
mv -f "$tmp/probe" "$mac/VLC"
codesign --force --sign - "$copy"
codesign --verify --deep --strict "$copy"
PYTHONPATH="$tests" python3 -B - "$mac/VLC" "$tmp/events.mp4" <<'PY'
import subprocess
import sys
from check_mac_playback import mac_outputs

if mac_outputs()[1] == "dummy":
    print("SKIP Cocoa gestures. No usable OpenGL display on this runner.")
    sys.exit(0)
try:
    run = subprocess.run(sys.argv[1:], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, errors="replace", timeout=35)
except subprocess.TimeoutExpired as exc:
    print((exc.output or b"")[-8000:].decode(errors="replace"))
    raise
for line in run.stdout.splitlines():
    if "[event-test]" in line:
        print(line)
if run.returncode or not any(msg in run.stdout for msg in
                             ("[event-test] PASS", "[event-test] SKIP inactive AppKit session")):
    raise RuntimeError(f"Cocoa event test exited {run.returncode}\n{run.stdout[-8000:]}")
PY
