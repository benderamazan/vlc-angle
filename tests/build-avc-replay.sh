#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Build a disposable Linux LibVLC with the Mac AVC cache and MP4 edit
# handling for local testing. No sample or personal path goes into CI.
set -euo pipefail
root=$PWD
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
git clone --depth 1 --branch 3.0.24 https://github.com/videolan/vlc.git vlc
cd vlc
git -c user.name=ci -c user.email=ci@localhost am "$root"/patches/*.patch
python3 - <<'PY'
from pathlib import Path
p=Path('modules/demux/mp4/mp4.c')
s=p.read_text()
key='#ifdef __APPLE__\n    /* A leading edit'
assert s.count(key)==1
p.write_text(s.replace(key,'#if defined(__APPLE__) || defined(MAC_AVC_HISTORY)\n    /* A leading edit'))
PY
python3 "$root/tests/check_mac_avc_history.py" .
python3 "$root/tests/check_mac_modifier_taps.py" .
./bootstrap > ../bootstrap.log 2>&1 || { tail -100 ../bootstrap.log; exit 1; }
CPPFLAGS="-DMAC_AVC_HISTORY=1" CFLAGS="-O2 -g0" CXXFLAGS="-O2 -g0" \
  ./configure --prefix="$work/inst" --disable-nls --disable-qt --disable-skins2 --disable-xcb \
  --disable-wayland --disable-glx --disable-egl --disable-lua --disable-dbus --disable-libplacebo \
  --disable-dvdread --disable-dvdnav --disable-live555 --disable-srt --disable-chromecast \
  --disable-postproc --disable-chromaprint --disable-update-check --disable-libva --disable-vdpau \
  --disable-alsa --disable-pulse --disable-jack --disable-ncurses --disable-notify \
  --disable-aom --disable-flac --disable-vorbis --disable-sdl-image --disable-samplerate \
  --enable-avcodec --enable-avformat --enable-swscale --disable-vlc \
  > ../configure.log 2>&1 || { tail -80 ../configure.log; exit 1; }
make -j4 > ../build.log 2>&1 || { grep -iE '(error:|undefined reference|No rule to make)' ../build.log | head -40 || true; tail -60 ../build.log; exit 1; }
mkdir -p ../bundle/plugins
cp -L lib/.libs/libvlc.so.5 src/.libs/libvlccore.so.9 ../bundle/
find modules -type f -name '*_plugin.so' -path '*/.libs/*' -exec cp {} ../bundle/plugins/ \;
# Keep the exact core, generated headers and link inputs for offline
# differential tests. The working tree is temporary and contains no media.
# Bundle the matching link driver for incremental Darwin and ELF builds.
cp -L /usr/lib/llvm-19/bin/lld .
./lld -flavor darwin --version
tar czf "$root/avc-source.tar.gz" lld --exclude=.git --exclude=.deps --exclude='*.a' \
  --exclude='*/.libs/*.so*' --exclude='*/.libs/*.la*' \
  config.h include src compat lib/libvlc_internal.h modules/demux/asf modules/meta_engine/*.h modules/demux/mp4 modules/Makefile modules/demux/Makefile.am \
  modules/packetizer/*.h modules/packetizer/*.c modules/demux/*.h \
  modules/codec/*.h modules/codec/avcodec/*.h modules/mux/mp4/*.h \
  modules/gui/macosx/VLCApplication.m COPYING*
cd ../bundle
for name in mp4 avcodec avformat vmem filesystem; do test -f "plugins/lib${name}_plugin.so"; done
tar czf "$root/avc-replay.tar.gz" libvlc.so.5 libvlccore.so.9 plugins
