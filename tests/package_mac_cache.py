"""Build a relocatable VLC 3.0.24 plug-in cache in an ad hoc signed arm64 app."""

import argparse
import os
import platform
import struct
import subprocess
import tempfile
from pathlib import Path


def modules(app, *flags):
    env = os.environ.copy()
    for name in ("VLC_PLUGIN_PATH", "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH"):
        env.pop(name, None)
    env["VLC_DISABLE_BREAKPAD"] = "1"
    # Use the actual executable so @rpath and the bundle directory match a
    # normal launch. --list exits after module discovery, before opening a UI.
    result = subprocess.run(
        [app / "Contents/MacOS/VLC", "--ignore-config", "--no-metadata-network-access",
         *flags, "--list"], env=env, timeout=90, capture_output=True)
    if result.returncode or not result.stdout.strip():
        raise RuntimeError(f"VLC {flags} exited {result.returncode}: "
                           + result.stderr.decode(errors="replace")[-3000:])
    return sorted(result.stdout.splitlines())


def verify(app):
    subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)


def check_index(app):
    # src/modules/cache.c CacheSaveBank writes the relative name, one flag,
    # modification time in seconds, and file size at the end of each entry.
    folder = app / "Contents/MacOS/plugins"
    data = (folder / "plugins.dat").read_bytes()
    if not data.startswith(b"cache vlc 3.0.24"):
        raise RuntimeError("Unexpected VLC cache version")
    plugins = sorted(folder.rglob("*_plugin.dylib"))
    invalid = []
    for plugin in plugins:
        name = os.fsencode(plugin.relative_to(folder)) + b"\0"
        key = struct.pack("<H", len(name)) + name
        pos = data.find(key)
        info = plugin.stat()
        if pos < 0 or struct.unpack_from("<qQ", data, pos + len(key) + 1) != (
                info.st_mtime_ns // 1_000_000_000, info.st_size):
            invalid.append(plugin.name)
    if not plugins or invalid:
        raise RuntimeError(f"Missing or stale cache entries ({len(invalid)}/{len(plugins)}): {invalid[:8]}")
    print(f"Verified {len(plugins)} indexed plug-ins ({len(data)} bytes)")


def package(source, output, extracted):
    verify(source)
    if output.exists() or extracted.exists():
        raise FileExistsError("Use fresh paths for the output ZIP and extraction directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as staging:
        app = Path(staging) / source.name
        archive = Path(staging) / output.name
        subprocess.run(["ditto", source, app], check=True)
        expected = modules(app, "--reset-plugins-cache")
        check_index(app)
        # The dylibs were signed before indexing. Re-sign just the generated
        # resource and the enclosing app, following VLC's macOS codesign.sh.
        for item in (app / "Contents/MacOS/plugins/plugins.dat", app):
            subprocess.run(["codesign", "--force", "--sign", "-", item], check=True)
        verify(app)
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", app, archive], check=True)
        subprocess.run(["ditto", "-x", "-k", archive, extracted], check=True)
        shipped = extracted / source.name
        verify(shipped)
        check_index(shipped)
        # Disable the directory scan ONLY in this check. A broken index
        # must not pass by silently loading every library instead.
        indexed = modules(shipped, "--plugins-cache", "--no-plugins-scan")
        if indexed != expected:
            raise RuntimeError(f"Module lists differ: scan={len(expected)}, cache={len(indexed)}")
        print(f"Cache-only and full-scan lists match ({len(indexed)} lines)")
        archive.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("extracted", type=Path, help="new directory for testing the finished product")
    args = parser.parse_args()
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        parser.error("Run using native Apple Silicon Python")
    package(args.source.resolve(strict=True), args.output.resolve(), args.extracted.resolve())
