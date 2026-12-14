# SPDX-License-Identifier: GPL-2.0-or-later
"""Check the ad hoc flag, code limits and SHA-256 page hashes in thin arm64 Mach-O files."""
import hashlib
from pathlib import Path
import struct
import sys


def check(path):
    data = path.read_bytes()
    head = struct.unpack_from('<8I', data)
    assert head[:2] == (0xfeedfacf, 0x100000c), path
    pos = 32
    for _ in range(head[4]):
        command, size = struct.unpack_from('<2I', data, pos)
        if command == 0x1d:
            start, capacity = struct.unpack_from('<II', data, pos+8)
            break
        pos += size
    else:
        raise ValueError(f"Missing code signature in {path}")
    magic, length, count = struct.unpack_from('>III', data, start)
    assert magic == 0xfade0cc0 and length <= capacity <= len(data)-start, path
    blobs = dict(struct.unpack_from('>II', data, start+12+8*i) for i in range(count))
    cd = start + blobs[0]
    magic, size, version, flags, offset, _, slots, pages, limit, width, algo, _, bits = \
        struct.unpack_from('>9I4B', data, cd)
    assert magic == 0xfade0c02 and flags & 2 and (width,algo)==(32,2), path
    stride = 1 << bits
    assert limit == start and pages == (limit+stride-1)//stride, path
    assert cd + size <= start + length and offset + width*pages <= size, path
    for i in range(pages):
        digest = hashlib.sha256(data[i*stride:min(limit,(i+1)*stride)]).digest()
        p = cd+offset+width*i
        assert digest == data[p:p+width], (path, i)
    return hashlib.sha256(data[cd:cd+size]).digest(), pages


if __name__ == '__main__':
    for name in sys.argv[1:]:
        digest, pages = check(Path(name))
        print(f'{name}  {digest.hex()}  {pages} verified code pages')
