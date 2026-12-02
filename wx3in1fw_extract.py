#!/usr/bin/env python3
"""Extract the firmware blob (RT_RCDATA resource #1) from a
"WX3in1 Mini Configurator.exe". Stdlib-only. Output .hash is ready for
`wx3in1ctl.py upload`.

Usage: python3 wx3in1fw_extract.py "WX3in1 Mini Configurator.exe" [-o fw.hash]
"""
import argparse
import hashlib
import struct

# known-good reference blobs (md5 of the extracted firmware)
KNOWN_MD5 = {
    "27ff070b616c50f2e2aff4e0e3ce17e7": "v1.21",
    "bec5596dff5d24c8608314a24d2ab5aa": "v1.20",
    "064df124585fcf030e6f690128fa88f5": "wx3in1plus v1.41",
}

RT_RCDATA = 10
RESOURCE_DIR = 2


def extract_firmware(pe):
    """Return the RT_RCDATA #1 bytes. Borland EXEs advertise magic 0x10b but
    keep the PE32 data-directory layout, so probe both candidate offsets."""
    e_lfanew = struct.unpack_from("<I", pe, 0x3C)[0]
    if pe[e_lfanew:e_lfanew + 4] != b"PE\0\0":
        raise SystemExit("not a PE (EXE) file")
    nsec = struct.unpack_from("<H", pe, e_lfanew + 6)[0]
    optsize = struct.unpack_from("<H", pe, e_lfanew + 20)[0]
    opt = e_lfanew + 24
    for dirs in (opt + 96, opt + 112):  # PE32 vs PE32+ data-dir layouts
        rsrc_rva, rsrc_size = struct.unpack_from("<II", pe, dirs + RESOURCE_DIR * 8)
        if not rsrc_rva:
            continue
        base = None
        for i in range(nsec):
            ent = opt + optsize + i * 40
            vsize = struct.unpack_from("<I", pe, ent + 8)[0]
            va = struct.unpack_from("<I", pe, ent + 12)[0]
            rawsz = struct.unpack_from("<I", pe, ent + 16)[0]
            raw = struct.unpack_from("<I", pe, ent + 20)[0]
            if va <= rsrc_rva < va + max(vsize, rawsz):
                base = raw - va  # rva -> file offset delta for this section
                break
        if base is None:
            continue
        rs = pe[rsrc_rva + base:rsrc_rva + base + rsrc_size]

        def walk(off, ids):
            n1, n0 = struct.unpack_from("<HH", rs, off + 12)
            for i in range(n1 + n0):
                name, data = struct.unpack_from("<II", rs, off + 16 + i * 8)
                # entries [0,n1) are named, [n1,n1+n0) are ids (no high-bit flag)
                entry = ids + [(name & 0xFFFF) if i >= n1 else None]
                if data & 0x80000000:
                    yield from walk(data & 0x7FFFFFFF, entry)
                else:
                    yield entry, data

        for ids, dataoff in walk(0, []):
            if ids[0] == RT_RCDATA and len(ids) > 1 and ids[1] == 1:
                rva, size = struct.unpack_from("<II", rs, dataoff)
                # shortcut: one language per resource id holds; first hit is correct
                return pe[rva + base:rva + base + size]
    raise SystemExit("RT_RCDATA #1 not found - is this the configurator EXE "
                     "(not the installer)?")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("exe", help="WX3in1 Mini Configurator.exe")
    ap.add_argument("-o", "--output", help="default: wx3in1mini_fw_<ver>.hash")
    args = ap.parse_args()

    blob = extract_firmware(open(args.exe, "rb").read())
    md5 = hashlib.md5(blob).hexdigest()
    ver = KNOWN_MD5.get(md5)
    out = args.output or ("wx3in1mini_fw_%s.hash" % ver if ver else "firmware.hash")
    open(out, "wb").write(blob)
    print(f"{out}: {len(blob)} bytes, md5 {md5}")
    if ver:
        print(f"matches official {ver} reference OK")
    else:
        print("WARNING: unknown md5 (unofficial or newer configurator?)")


if __name__ == "__main__":
    main()
