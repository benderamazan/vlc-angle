#!/bin/bash
# Rebuild the Apple Silicon preview from a checkout or a GitHub source ZIP.
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd -P)"
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
    echo "Run this script natively on a Mac with Apple Silicon." >&2
    exit 1
fi
for tool in xcodebuild xcrun git curl brew python3 zstd; do
    if ! command -v "$tool" >/dev/null; then
        echo "Missing $tool. Install Xcode and the Homebrew packages pkgconf and zstd first." >&2
        exit 1
    fi
done
xcrun --sdk macosx --find clang >/dev/null
macros="$(brew --prefix pkgconf)/share/aclocal"
if [[ ! -f "$macros/pkg.m4" ]]; then
    echo "Install pkgconf with Homebrew before starting." >&2
    exit 1
fi
if [[ ! -f "$root/tests/Frame_ID_VFR.mp4.b64" || ! -d "$root/patches" ]]; then
    echo "Keep this file in the repository alongside patches and tests." >&2
    exit 1
fi
export ACLOCAL_PATH="$macros${ACLOCAL_PATH:+:$ACLOCAL_PATH}"
export VLC_PATH="$PATH"
export VLC_FORCE_KERNELVERSION=19
work="$(mktemp -d /tmp/vlc-angle.XXXXXXXX)"
echo "Temporary build folder: $work"
trap 'rm -rf -- "$work"' EXIT
cd "$work"
git clone --filter=blob:none --branch 3.0.24 https://github.com/videolan/vlc.git vlc
cd vlc
git -c user.name="VLC Angle build" -c user.email=build@localhost -c commit.gpgsign=false am "$root"/patches/*.patch
revision="$(git rev-list -1 HEAD -- extras/tools contrib extras/ci extras/package/macosx)"
curl --fail --location --retry 5 --retry-all-errors --connect-timeout 30 \
    -o "$work/contribs.tar.zst" \
    "https://artifacts.videolan.org/vlc-3.0/macos-arm64/vlc-contrib-aarch64-apple-darwin19-${revision}.tar.zst"
zstd -t "$work/contribs.tar.zst"
export VLC_PREBUILT_CONTRIBS_URL="file://$work/contribs.tar.zst"
# Upstream defaults to an Intel-era deployment target even for arm64.
sed -i '' 's/^MINIMAL_OSX_VERSION="10.7"/MINIMAL_OSX_VERSION="11.0"/' extras/package/macosx/build.sh
grep -q '^MINIMAL_OSX_VERSION="11.0"' extras/package/macosx/build.sh
mkdir build && cd build
../extras/package/macosx/build.sh -a aarch64
app="VLC Angle.app"
mv VLC.app "$app"
for binary in VLC lib/libvlccore.dylib plugins/libdvdnav_plugin.dylib plugins/libmacosx_plugin.dylib plugins/libcaopengllayer_plugin.dylib; do
    lipo "$app/Contents/MacOS/$binary" -verify_arch arm64
done
codesign --verify --deep --strict "$app"
out="$(mktemp -d "$root/Apple-Silicon.XXXXXXXX")"
archive="$out/VLC-Angle-3.0.24-Mac-Apple-Silicon-FastStart.zip"
python3 "$root/tests/package_mac_cache.py" "$app" "$archive" "$work/extracted"
app="$work/extracted/VLC Angle.app"
base64 -D -i "$root/tests/Frame_ID_VFR.mp4.b64" -o "$work/timing.mp4"
DYLD_LIBRARY_PATH="$app/Contents/MacOS/lib" python3 "$root/tests/check_dvd_iso.py" "$app" "$root/tests/interactive-udf-root-menu.iso.gz"
DYLD_LIBRARY_PATH="$app/Contents/MacOS/lib" python3 "$root/tests/check_mac_playback.py" "$app" "$work/timing.mp4"
codesign --verify --deep --strict "$app"
echo "Passed DVD and playback checks. Built $archive"
