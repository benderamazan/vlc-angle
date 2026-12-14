"""Measure time to a responsive idle Qt window and verify the Windows DLL cache.

Run with a packaged vlc.exe, adding --baseline for an older build. This does
not flush the OS disk cache. Only behavior and module counts gate the test.
"""
import argparse
import ctypes as c
from ctypes import wintypes as w
import hashlib
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import tempfile
from time import perf_counter, sleep

from check_windows_controls import bind, post_message, windows


kernel = c.WinDLL("kernel32", use_last_error=True)


def kernel_api(name, result, *args):
    fn = getattr(kernel, name)
    fn.restype, fn.argtypes = result, args
    return fn


open_process = kernel_api("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
close_handle = kernel_api("CloseHandle", w.BOOL, w.HANDLE)
enum_modules = kernel_api("K32EnumProcessModules", w.BOOL, w.HANDLE,
                          c.POINTER(w.HMODULE), w.DWORD, c.POINTER(w.DWORD))
module_name = kernel_api("K32GetModuleBaseNameW", w.DWORD, w.HANDLE, w.HMODULE,
                         w.LPWSTR, w.DWORD)
root_window = bind("GetAncestor", w.HWND, w.HWND, w.UINT)
send_timeout = bind("SendMessageTimeoutW", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM,
                    w.LPARAM, w.UINT, w.UINT, c.POINTER(c.c_size_t))


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def count_plugins(pid):
    # PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, for this test's child only.
    handle = open_process(0x0400 | 0x0010, False, pid)
    if not handle:
        raise c.WinError(c.get_last_error())
    try:
        needed = w.DWORD()
        modules = (w.HMODULE * 1024)()
        name = c.create_unicode_buffer(512)
        error = 234  # ERROR_MORE_DATA if the module list keeps growing
        # A helper module can unload between enumeration and name lookup.
        for _ in range(8):
            if enum_modules(handle, modules, c.sizeof(modules), c.byref(needed)):
                n = needed.value // c.sizeof(w.HMODULE)
                if n > len(modules):
                    modules = (w.HMODULE * (n + 64))()
                    continue
                count = 0
                for module in modules[:n]:
                    if not module_name(handle, module, name, len(name)):
                        break
                    count += name.value.lower().endswith("_plugin.dll")
                else:
                    require(count > 0, "No VLC plug-in DLLs found in Qt process")
                    return count
            error = c.get_last_error()
            sleep(.02)
        raise c.WinError(error)
    finally:
        close_handle(handle)


def launch(exe, label, deadline, *flags):
    args = [str(exe), "--no-one-instance", "--no-one-instance-when-started-from-file",
            "--no-qt-privacy-ask", "--no-qt-updates-notif", "--no-qt-system-tray", *flags]
    env = os.environ.copy()
    env.pop("VLC_PLUGIN_PATH", None)
    start = perf_counter()
    require(start < deadline, "Startup test exceeded its overall watchdog")
    with subprocess.Popen(args, cwd=exe.parent, env=env) as process:
        try:
            while process.poll() is None and perf_counter() < min(deadline, start + 25):
                candidates = [(area, hwnd) for hwnd, kind, title, area, visible in windows(process.pid)
                              if visible and kind.startswith("Qt") and "VLC" in title
                              and area > 50000 and root_window(hwnd, 2) == hwnd]
                # A visible HWND alone does not mean its thread is processing
                # messages. Ping WM_NULL with SMTO_BLOCK | SMTO_ABORTIFHUNG.
                if candidates:
                    hwnd = max(candidates)[1]
                    if send_timeout(hwnd, 0, 0, 0, 3, 150, None):
                        break
                sleep(.01)
            else:
                raise RuntimeError(f"{label}: Qt not ready, exit={process.poll()}, "
                                   f"windows={windows(process.pid)}")
            elapsed = (perf_counter() - start) * 1000
            count = count_plugins(process.pid)
            print(f"{label}: {elapsed:.1f} ms to responsive Qt, {count} plug-in DLLs", flush=True)
            if not post_message(hwnd, 0x0010, 0, 0):  # WM_CLOSE
                raise c.WinError(c.get_last_error())
            require(process.wait(timeout=8) == 0, f"{label}: abnormal exit")
            return elapsed, count
        finally:
            if process.poll() is None:
                process.kill()


def fingerprint(cache):
    stat = cache.stat()
    require(stat.st_size > 0, "Empty plugins.dat")
    return stat.st_mtime_ns, hashlib.sha256(cache.read_bytes()).digest()


def verify(exe, baseline):
    deadline = perf_counter() + 150
    if baseline:
        launch(exe, "Baseline first launch", deadline)
        runs = [launch(exe, f"Baseline repeat {n}", deadline) for n in range(1, 4)]
        print(f"Baseline repeat median {median(ms for ms, _ in runs):.1f} ms")
        return

    cache = exe.parent / "plugins" / "plugins.dat"
    packaged = fingerprint(cache)

    def run(label, disabled=False):
        flags = ["--no-plugins-cache"] if disabled else []
        ms, count = launch(exe, label, deadline, *flags)
        leftovers = [p.name for p in cache.parent.glob("plugins.dat*") if p != cache]
        require(not leftovers, f"{label}: temporary cache files left behind: {leftovers}")
        return ms, count

    def cached(label, original):
        ms, count = run(label)
        require(count < 100, f"{label}: loaded {count} DLLs despite cache")
        require(fingerprint(cache) == original, f"{label}: valid cache rewritten")
        return ms

    cached("Packaged first launch", packaged)
    enabled, disabled = [], []
    for n in range(1, 4):
        ms, count = run(f"Cache disabled {n}", disabled=True)
        require(count >= 200, "Expected a full DLL scan with --no-plugins-cache")
        require(fingerprint(cache) == packaged, "Disabled cache was rewritten")
        disabled.append(ms)
        enabled.append(cached(f"Cached repeat {n}", packaged))
    print(f"Repeat medians: cached {median(enabled):.1f} ms, "
          f"cache disabled {median(disabled):.1f} ms", flush=True)

    cache.unlink()
    run("Disabled without cache", disabled=True)
    require(not cache.exists(), "Cache created despite --no-plugins-cache")
    run("Missing cache")
    rebuilt = fingerprint(cache)
    cached("Reuse regenerated cache", rebuilt)

    # Change one known plug-in by more than Windows ZIP timestamp granularity.
    mp4 = cache.parent / "demux" / "libmp4_plugin.dll"
    stat = mp4.stat()
    os.utime(mp4, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000_000))
    _, count = run("Changed MP4 DLL timestamp")
    require(count < 100, "A single stale entry triggered a full DLL scan")
    refreshed = fingerprint(cache)
    require(refreshed[1] != rebuilt[1], "Changed timestamp did not update the cache")
    cached("Reuse refreshed cache", refreshed)
    print("PASS: packaged cache, opt-out, regeneration and single DLL refresh")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--baseline", action="store_true", help="Measure only")
    args = parser.parse_args()
    source = args.exe.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="vlc-startup-") as folder:
        player = Path(folder) / "test player"
        shutil.copytree(source.parent, player, ignore=shutil.ignore_patterns("portable"))
        (player / "portable").mkdir()
        verify(player / source.name, args.baseline)


if __name__ == "__main__":
    main()
