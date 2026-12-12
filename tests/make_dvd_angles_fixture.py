"""Build a synthetic three-view DVD using the menu in effects.iso.xz.

Run with ffmpeg, dvdauthor, isoinfo and genisoimage on PATH. This is a
small libdvdnav playback fixture with interleaved video, not a DVD
conformance test or a general-purpose DVD authoring utility.
"""
import argparse
import lzma
import os
from pathlib import Path
from struct import unpack_from, pack_into
import subprocess
import tempfile


BLOCK = 2048
PCI = 45
DSI = 1031
ANGLES = ("f01414", "14f014", "1414f0")
SOURCE = """<dvdauthor>
  <vmgm>
    <menus>
      <video format="pal" aspect="4:3"/>
      <pgc entry="title">
        <vob file="menu.mpg" pause="inf"/>
        <button name="red">jump title 1;</button>
        <button name="green">jump title 2;</button>
      </pgc>
    </menus>
  </vmgm>
  <titleset>
    <titles>
      <video format="pal" aspect="16:9" widescreen="nopanscan"/>
      <pgc><vob file="first.mpg"/><post>call vmgm menu;</post></pgc>
      <pgc>
        <vob file="angle1.mpg"/>
        <vob file="angle2.mpg"/>
        <vob file="angle3.mpg"/>
        <post>call vmgm menu;</post>
      </pgc>
    </titles>
  </titleset>
</dvdauthor>
"""


def u16(data, offset):
    return unpack_from(">H", data, offset)[0]


def u32(data, offset):
    return unpack_from(">I", data, offset)[0]


def p16(data, offset, value):
    pack_into(">H", data, offset, value)


def p32(data, offset, value):
    pack_into(">I", data, offset, value)


def table(ifo, offset):
    return BLOCK * u32(ifo, offset)


def seed(work, fixture):
    def extract(filename):
        return subprocess.check_output(
            ["isoinfo", "-i", "input.iso", "-x", f"/VIDEO_TS/{filename};1"], cwd=work)

    (work / "input.iso").write_bytes(lzma.decompress(fixture.read_bytes()))
    manager = extract("VIDEO_TS.IFO")
    menu = extract("VIDEO_TS.VOB")
    old_vts = extract("VTS_01_0.IFO")
    # The second cell address in VTS_C_ADT marks the end of title 1.
    boundary = u32(old_vts, table(old_vts, 0xe0) + 24)
    (work / "first.mpg").write_bytes(extract("VTS_01_1.VOB")[:boundary*BLOCK])
    (work / "menu.mpg").write_bytes(menu)
    for i, color in enumerate(ANGLES, 1):
        # All views share the same color-coded corners to detect flips.
        video = ("color=c=0xf01414:s=720x576:r=25,"
                 "drawbox=360:0:360:288:color=0x14f014:t=fill,"
                 "drawbox=0:288:360:288:color=0x1414f0:t=fill,"
                 "drawbox=360:288:360:288:color=0xf0f014:t=fill,"
                 f"drawbox=216:176:288:224:color=0x{color}:t=fill")
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", video,
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "24",
            "-target", "pal-dvd", "-aspect", "16:9", "-g", "15", "-bf", "0",
            "-flags", "+cgop", "-sc_threshold", "1000000000", "-q:v", "3",
            "-threads", "1", f"angle{i}.mpg"], cwd=work, check=True)
    (work / "source.xml").write_text(SOURCE, encoding="utf-8")
    subprocess.run(["dvdauthor", "-o", "disc", "-x", "source.xml"], cwd=work,
                   env={**os.environ, "VIDEO_FORMAT": "PAL"}, check=True)
    # Preserve the original highlighted button regions and commands.
    folder = work / "disc" / "VIDEO_TS"
    assert (folder / "VIDEO_TS.VOB").stat().st_size == len(menu)
    assert (folder / "VIDEO_TS.IFO").stat().st_size == len(manager)
    (folder / "VIDEO_TS.VOB").write_bytes(menu)
    (folder / "VIDEO_TS.IFO").write_bytes(manager)
    return folder


def interleave(folder):
    vmg = bytearray((folder / "VIDEO_TS.IFO").read_bytes())
    vts = bytearray((folder / "VTS_01_0.IFO").read_bytes())
    old = (folder / "VTS_01_1.VOB").read_bytes()

    # Describe title 2 as a single chapter with three angles.
    tt = table(vmg, 0xc4)
    assert u16(vmg, tt) == 2
    vmg[tt+21] = 3
    p16(vmg, tt+22, 1)
    ptt = table(vts, 0xc8)
    assert u32(vts, ptt+12) == 20
    p32(vts, ptt+4, 23)
    vts[ptt+24:ptt+32] = bytes(8)

    # Convert the second program chain into a three-cell angle block.
    pgct = table(vts, 0xcc)
    pg = pgct + u32(vts, pgct+20)
    assert vts[pg+2:pg+4] == bytes((3, 3))
    cells = pg + u16(vts, pg+232)
    mapping = pg + u16(vts, pg+230)
    vts[pg+2] = 1
    vts[mapping+1:mapping+3] = bytes(2)
    vts[pg+4:pg+8] = vts[cells+4:cells+8]

    # Locate each original VOBU via the title set address map.
    admap = table(vts, 0xe4)
    sector = [u32(vts, admap+i) for i in range(4, u32(vts, admap), 4)]
    start = [u32(vts, cells+24*i+8) for i in range(3)]
    end = [u32(vts, cells+24*i+20) for i in range(3)]
    angles = [[s for s in sector if start[i] <= s <= end[i]] for i in range(3)]
    assert all(len(track) == 40 for track in angles)

    def size(s):
        return 1 + u32(old, s*BLOCK+DSI+8)

    # Reorder by presentation time, preserving the first title.
    groups = list(zip(*angles))
    positions = {}
    offset = start[0]
    for group in groups:
        clocks = [old[s*BLOCK+PCI+12:s*BLOCK+PCI+20] for s in group]
        assert len(set(clocks)) == 1
        for s in group:
            positions[s] = offset
            offset += size(s)
    assert offset*BLOCK == len(old)
    new = bytearray(old[:start[0]*BLOCK])
    for n, group in enumerate(groups):
        for a, s in enumerate(group):
            unit = bytearray(old[s*BLOCK:(s+size(s))*BLOCK])
            here = positions[s]
            assert u32(unit, PCI) == s and u32(unit, DSI+4) == s
            p32(unit, PCI, here)
            p32(unit, DSI+4, here)
            # One VOBU per interleaved unit. At its last VOBU, point to
            # every view at the next presentation time using SML_AGLI.
            p16(unit, DSI+32, 0x5000)  # ILVU_BLOCK | ILVU_LAST
            p32(unit, DSI+34, size(s)-1)
            if n+1 < len(groups):
                targets = groups[n+1]
                p32(unit, DSI+38, positions[targets[a]]-here)
                p16(unit, DSI+42, size(targets[a]))
                for target_index, t in enumerate(targets):
                    pack_into(">IH", unit, DSI+180+6*target_index, positions[t]-here, size(t))
            # Relocate forward and backward search references in VOBU_SRI.
            for j in range(42):
                addr = DSI+234+4*j
                raw = u32(unit, addr)
                distance = raw & 0x3fffffff
                if distance in (0, 0x3fffffff):
                    continue
                target = s+distance if j <= 20 else s-distance
                assert target in positions
                p32(unit, addr, (raw & 0xc0000000) | abs(positions[target]-here))
            assert here*BLOCK == len(new)
            new.extend(unit)

    # Rewrite sorted VOBU addresses, VOB sector ranges and PGC angle cells.
    cadt = table(vts, 0xe0)
    for n, s in enumerate(sorted(positions.get(s, s) for s in sector)):
        p32(vts, admap+4+n*4, s)
    for a, track in enumerate(angles):
        b = cells+24*a
        vts[b] = ((a+1) << 6) | 0x10 | 0x04 | 0x01 | 0x02
        first = positions[track[0]]
        last = positions[track[-1]]
        finish = last+size(track[-1])-1
        pack_into(">IIII", vts, b+8, first, first+size(track[0])-1, last, finish)
        pack_into(">II", vts, cadt+8+12*(a+1)+4, first, finish)

    # Reduce the time map of three consecutive clips to one 24-second view.
    tmap = table(vts, 0xd4)
    second = tmap + u32(vts, tmap+12)
    assert vts[second] == 1 and u16(vts, second+2) == 71
    p16(vts, second+2, 23)
    p32(vts, tmap+4, second-tmap+4+23*4-1)
    for j in range(23):
        addr = second+4+4*j
        value = u32(vts, addr)
        p32(vts, addr, (value & 0x80000000) | positions[value & 0x7fffffff])
    vts[second+4+4*23:second+4+4*71] = bytes((71-23)*4)
    for name, buf in (("VIDEO_TS", vmg), ("VTS_01_0", vts)):
        for ext in ("IFO", "BUP"):
            (folder / f"{name}.{ext}").write_bytes(buf)
    (folder / "VTS_01_1.VOB").write_bytes(new)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path, help="effects.iso.xz")
    parser.add_argument("output", type=Path, help="angles.iso.xz")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="dvd-angles-") as d:
        work = Path(d)
        interleave(seed(work, args.fixture))
        subprocess.run(["genisoimage", "-quiet", "-dvd-video", "-o", "angles.iso", "disc"],
                       cwd=work, check=True)
        args.output.write_bytes(lzma.compress((work / "angles.iso").read_bytes()))


if __name__ == "__main__":
    main()
