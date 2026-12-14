"""Time a VLC launch without media until the first visible player window.

Use an isolated Mac user with the first-run and updater prompts handled.
The first launch of each app is recorded separately from warmed repeats.
No attempt is made to flush the OS file cache or simulate an idle drive.
"""

import argparse
import ctypes as c
import os
import platform
import subprocess
import tempfile
from pathlib import Path
from statistics import median
from time import monotonic, sleep


def bind(lib, name, result, *arguments):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, arguments
    return fn


class Rect(c.Structure):
    _fields_ = [(k, c.c_double) for k in ("x", "y", "width", "height")]


def window_probe():
    """Query only public window metadata. No window titles or pixels needed."""
    cg = c.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ptr = c.c_void_p
    copy_info = bind(cg, "CGWindowListCopyWindowInfo", ptr, c.c_uint, c.c_uint)
    release = bind(cf, "CFRelease", None, ptr)
    count = bind(cf, "CFArrayGetCount", c.c_long, ptr)
    entry = bind(cf, "CFArrayGetValueAtIndex", ptr, ptr, c.c_long)
    get = bind(cf, "CFDictionaryGetValue", ptr, ptr, ptr)
    number = bind(cf, "CFNumberGetValue", c.c_bool, ptr, c.c_long, ptr)
    boolean = bind(cf, "CFBooleanGetValue", c.c_bool, ptr)
    rect = bind(cg, "CGRectMakeWithDictionaryRepresentation", c.c_bool, ptr, c.POINTER(Rect))
    owner, layer, bounds, alpha, onscreen = (
        ptr.in_dll(cg, "kCGWindow" + k)
        for k in ("OwnerPID", "Layer", "Bounds", "Alpha", "IsOnscreen")
    )

    def value(window, key):
        data = get(window, key)
        result = c.c_double()
        if data and number(data, 6, c.byref(result)):  # kCFNumberFloat64Type
            return result.value
        return None

    def visible(pid):
        items = copy_info(1, 0)  # kCGWindowListOptionOnScreenOnly, kCGNullWindowID
        if not items:
            raise RuntimeError("WindowServer unavailable")
        try:
            for i in range(count(items)):
                window = entry(items, i)
                if value(window, owner) != pid or value(window, layer) != 0:
                    continue
                shown = get(window, onscreen)
                if shown and not boolean(shown):
                    continue
                size = Rect()
                data = get(window, bounds)
                if (data and rect(data, c.byref(size)) and size.width >= 400
                        and size.height >= 180 and (value(window, alpha) or 0) > 0):
                    return int(size.width), int(size.height)
        finally:
            release(items)
        return None

    visible(-1)  # Connect to WindowServer before starting either timer.
    return visible


def plugin_count(pid):
    """Count distinct mapped plug-in libraries after recording the timing."""
    try:
        result = subprocess.run(["/usr/sbin/lsof", "-nP", "-p", str(pid), "-Fn"], timeout=5, capture_output=True,
                                text=True, errors="replace")
        images = {line for line in result.stdout.splitlines()
                  if line.startswith("n") and "/plugins/" in line and line.endswith("_plugin.dylib")}
        if images:
            return len(images)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def measure(bundle, visible, label, indexed):
    executable = bundle / "Contents/MacOS/VLC"
    env = os.environ.copy()
    for key in ("DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH", "VLC_PLUGIN_PATH"):
        env.pop(key, None)
    command = [executable, "--ignore-config", "--no-metadata-network-access", "-I", "macosx", "-vv"]
    with tempfile.TemporaryFile() as log:
        start = monotonic()
        with subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT) as process:
            try:
                size = None
                while process.poll() is None and monotonic() - start < 30:
                    size = visible(process.pid)
                    if size:
                        break
                    sleep(.01)
                ms = (monotonic() - start) * 1000
                if size:
                    sleep(.25)  # Let the window finish initializing before inspection.
                    plugins = plugin_count(process.pid)
            finally:
                if process.poll() is None:
                    process.terminate()  # darwinvlc handles SIGTERM on its main loop.
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
        log.seek(0)
        output = log.read().decode(errors="replace")
    if not size or process.returncode != 0 or 'using interface module "macosx"' not in output:
        raise RuntimeError(f"{label} window={size}, exit={process.returncode}\n{output[-5000:]}")
    stale = output.count("stale plugins cache")
    print(f"{label} visible={ms:.1f} ms size={size} plug-ins={plugins} stale={stale}", flush=True)
    if indexed:
        bad = ("cache not loaded", "not a valid plugins cache", "doesn't look like a valid plugins cache",
               "ignoring plugins cache file")
        if (stale or "loading plugins cache file" not in output or any(x in output for x in bad)
                or any("cannot read" in line and "plugins.dat" in line for line in output.splitlines())
                or (plugins is not None and plugins >= 100)):
            raise RuntimeError(f"Unexpected cache behavior in {label}\n{output[:3500]}")
    return ms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--first", choices=["baseline", "candidate"], default="baseline")
    args = parser.parse_args()
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise RuntimeError("Run with native Apple Silicon Python")
    apps = {name: getattr(args, name).resolve(strict=True) for name in ("baseline", "candidate")}
    if apps["candidate"] == apps["baseline"]:
        raise RuntimeError("Expected two distinct VLC packages")
    visible = window_probe()
    order = sorted(apps, key=lambda name: name != args.first)
    times = {name: [] for name in apps}
    for trial in range(4):
        for name in order:
            phase = f"repeat {trial}" if trial else "first"
            ms = measure(apps[name], visible, f"{name} {phase}", name == "candidate")
            times[name].append(ms)
        order.reverse()
    for name, series in times.items():
        print(f"{name} first={series[0]:.1f} ms repeat median={median(series[1:]):.1f} ms")


if __name__ == "__main__":
    main()
