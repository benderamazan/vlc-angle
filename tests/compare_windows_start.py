"""Compare the exact delivered builds on fresh Windows workers in both orders.

This measures first interaction on a new desktop, not hours of physical disk
inactivity. Keep security settings and OS memory management unchanged.
"""
from pathlib import Path
import sys
from time import perf_counter, sleep
from check_windows_startup import launch, require

players = {}
for label in ("Stepping", "FastStart"):
    (exe,) = Path(label).resolve().glob("*/vlc.exe")
    (exe.parent / "portable").mkdir()
    players[label] = exe

first = sys.argv[1]
other, = set(players) - {first}
deadline = perf_counter() + 150
sleep(4)
for phase, order in (("First", (first, other)), ("Repeat", (other, first))):
    for label in order:
        elapsed, plugins = launch(players[label], f"{phase} {label}", deadline)
        require(plugins < 100 if label == "FastStart" else plugins >= 200,
                f"Unexpected plug-in count for {label}: {plugins}")
        sleep(1)
