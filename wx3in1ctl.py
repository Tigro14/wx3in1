#!/usr/bin/env python3
"""WX3in1 Mini configurator for Linux (USB-HID, /dev/hidraw, stdlib only).

Protocol reverse-engineered from Microsat WX3in1 Mini Configurator v1.21 and
verified on real hardware (2026-12-01): 64-byte HID reports, no report id:
  read  request : 0xFC, page u16le
  read  response: 0xFC, page u16le, 32 data bytes, u16le checksum (sum of 32 data bytes)
  write request : 0xFD, page u16le, 32 data bytes, u16le checksum
  write ACK     : 0xFD in byte 1
  flash write   : 0xFE, page u16le, 32 data bytes, u16le checksum; ACK 0xFE (firmware
                  .hash uploaded as-is, max 240KB; device reboots itself on success)
  info request  : 0xFB; response: 0xFB, u32le firmware version * 100 at byte 1
Config = EEPROM image, 32-byte pages: Mini 192 pages = 6144 bytes, WX3in1 Plus 1.0
(0483:a04c) 64 pages = 2048 bytes, Plus 2.0 (0483:a124) also supported (unverified).
Put device in config mode: power off, plug USB, power on (PC/PACKET LED blinks).

usage:
  wx3in1ctl.py scan
  wx3in1ctl.py read  [-o config.bin] [--verify]
  wx3in1ctl.py write config.bin [--verify]
  wx3in1ctl.py dump  config.bin [--strings]
  wx3in1ctl.py put   config.bin <offset> <text>        # ASCII field edit
  wx3in1ctl.py puti  config.bin <offset> <value> [8|16|32]
  wx3in1ctl.py raw   <cmd> <arg>                      # debug: one HID exchange
"""
import argparse, hashlib, os, re, select, struct, sys

from wx3in1fw_extract import KNOWN_MD5

VID, PID = 0x0483, 0xA04B
NPAGES, PSIZE = 0xC0, 32
CONFIG_SIZE = NPAGES * PSIZE
READ, WRITE, FLASH, INFO = 0xFC, 0xFD, 0xFE, 0xFB
FW_MAX = 0x3C000


class HidDevice:
    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDWR)

    def _frame(self, payload):  # 64-byte payload, no report id on this device
        assert len(payload) == 64
        os.write(self.fd, payload)

    def _recv(self, timeout=2.0):
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            raise IOError("timeout waiting for HID report from device")
        rep = os.read(self.fd, 65)
        if len(rep) == 65 and rep[0] == 0:  # some kernels prepend report id
            rep = rep[1:]
        if len(rep) != 64:
            raise IOError(f"short HID report: {len(rep)} bytes")
        return rep

    def read_page(self, page):
        req = bytes([READ]) + struct.pack('<H', page) + b'\x00' * 61
        self._frame(req)
        rep = self._recv()
        if rep[0] != READ:
            raise IOError(f"page {page}: bad response marker 0x{rep[0]:02x}")
        data = rep[3:3 + PSIZE]
        cksum = struct.unpack_from('<H', rep, 3 + PSIZE)[0]
        if sum(data) & 0xFFFF != cksum:
            raise IOError(f"page {page}: checksum mismatch")
        return data

    def write_page(self, page, data):
        assert len(data) == PSIZE
        cksum = sum(data) & 0xFFFF
        req = bytes([WRITE]) + struct.pack('<H', page) + data + struct.pack('<H', cksum) + b'\x00' * 27
        self._frame(req)
        rep = self._recv()
        if rep[0] != WRITE:
            raise IOError(f"page {page}: bad ACK marker 0x{rep[0]:02x}")

    def read_config(self):
        out = b''
        for p in range(NPAGES):
            try:
                out += self.read_page(p)
            except IOError as e:
                if '0xaa' in str(e):  # end of this model's EEPROM (Plus=64 pages)
                    return out
                raise
        return out

    def flash_version(self):
        self._frame(bytes([INFO]) + b'\x00' * 63)
        rep = self._recv()
        if rep[0] != INFO:
            raise IOError(f"bad INFO response marker 0x{rep[0]:02x}")
        return struct.unpack_from('<I', rep, 1)[0]

    def upload_firmware(self, blob, progress=None):
        if len(blob) > FW_MAX:
            raise SystemExit(f"firmware too long: {len(blob)} > {FW_MAX}")
        npages = (len(blob) + PSIZE - 1) // PSIZE
        for p in range(npages):
            chunk = blob[p * PSIZE:(p + 1) * PSIZE].ljust(PSIZE, b'\xff')
            ck = sum(chunk) & 0xFFFF
            self._frame(bytes([FLASH]) + struct.pack('<H', p) + chunk +
                        struct.pack('<H', ck) + b'\x00' * 27)
            rep = self._recv()
            if rep[0] != FLASH:
                raise IOError(f"flash page {p}: bad ACK marker 0x{rep[0]:02x}")
            if progress:
                progress(p + 1, npages)

    def write_config(self, blob):
        if len(blob) % PSIZE or not PSIZE <= len(blob) <= CONFIG_SIZE:
            raise SystemExit(f"config must be a multiple of {PSIZE} bytes, max {CONFIG_SIZE}, got {len(blob)}")
        for p in range(len(blob) // PSIZE):
            self.write_page(p, blob[p * PSIZE:(p + 1) * PSIZE])


def find_devices():
    out = []
    base = '/sys/class/hidraw'
    if not os.path.isdir(base):
        return out
    for h in sorted(os.listdir(base)):
        try:
            uev = open(f'{base}/{h}/device/uevent').read()
        except OSError:
            continue
        m = re.search(r'HID_ID=(\w+):(\w+):(\w+)', uev)
        n = re.search(r'HID_NAME=(.*)', uev)
        # match any Microsat device (Mini=a04b, Plus1.0=a04c, Plus2.0=a124)
        if m and int(m.group(2), 16) == VID and n and 'Microsat' in n.group(1):
            out.append(f'/dev/hidraw{h[6:]}')
    return out


def open_device():
    devs = find_devices()
    if not devs:
        raise SystemExit(f"No WX3in1 Mini (vid {VID:04x} pid {PID:04x}) found. "
                         "Is it in config mode (USB plugged while powering up, PC/PACKET LED blinking)? "
                         "If permission is denied, add a udev rule or run as root.")
    if len(devs) > 1:
        raise SystemExit("multiple Microsat devices found:\n  " + "\n  ".join(devs) +
                         "\nleave only one in config mode")
    print(f"using {devs[0]}")
    return HidDevice(devs[0])


class FakeDev(HidDevice):
    """Simulated device for selftest: stores config, answers 0xFC/0xFD/0xFE/0xFB frames."""
    def __init__(self):
        self.cfg = bytes((i * 7 + 3) & 0xFF for i in range(CONFIG_SIZE))
        self.flash = {}
        self.last = None

    def _frame(self, payload):
        self.last = payload
        if payload[0] == WRITE:
            page = struct.unpack_from('<H', payload, 1)[0]
            data = payload[3:3 + PSIZE]
            if sum(data) & 0xFFFF == struct.unpack_from('<H', payload, 3 + PSIZE)[0]:
                self.cfg = (self.cfg[:page * PSIZE] + data +
                            self.cfg[(page + 1) * PSIZE:])
        elif payload[0] == FLASH:
            page = struct.unpack_from('<H', payload, 1)[0]
            data = payload[3:3 + PSIZE]
            if sum(data) & 0xFFFF == struct.unpack_from('<H', payload, 3 + PSIZE)[0]:
                self.flash[page] = data

    def _recv(self, timeout=2.0):
        p = self.last
        page = struct.unpack_from('<H', p, 1)[0]
        if p[0] == READ:
            data = self.cfg[page * PSIZE:(page + 1) * PSIZE]
            return (bytes([READ]) + p[1:3] + data +
                    struct.pack('<H', sum(data) & 0xFFFF) + b'\x00' * 27)
        if p[0] == INFO:
            return bytes([INFO]) + struct.pack('<I', 121) + b'\x00' * 59
        if p[0] == FLASH:
            return bytes([FLASH]) + p[1:3] + b'\x00' * 61
        return bytes([WRITE]) + p[1:3] + b'\x00' * 61


def cmd_selftest(_):
    d = FakeDev()
    r = d.read_page(5)
    assert r == d.cfg[5 * PSIZE:6 * PSIZE], "read mismatch"
    d._frame(bytes([READ]) + struct.pack('<H', 5) + b'\x00' * 61)
    rep = d._recv()
    assert rep[0] == READ and rep[1:3] == struct.pack('<H', 5)
    assert rep[35:37] == struct.pack('<H', sum(rep[3:35]) & 0xFFFF), "checksum placement wrong"
    assert d.read_config() == d.cfg, "read_config mismatch"
    new = bytes(((255 - (i * 3)) & 0xFF) for i in range(CONFIG_SIZE))
    d.write_config(new)
    assert d.cfg == new, "write_config mismatch"

    class Bad(FakeDev):  # response with corrupted checksum must raise
        def _recv(self, timeout=2.0):
            r = bytearray(FakeDev._recv(self, timeout))
            r[36] ^= 0xFF
            return bytes(r)

    try:
        Bad().read_page(0)
        raise AssertionError("bad checksum not detected")
    except IOError:
        pass
    assert d.flash_version() == 121, "fwver mismatch"
    fw = b'\x11' * 100  # 4 pages, last one partial -> padded 0xff
    d.upload_firmware(fw)
    assert d.flash[0] == b'\x11' * 32 and d.flash[3] == b'\x11' * 4 + b'\xff' * 28
    tmp = 'selftest_put.bin'
    open(tmp, 'wb').write(b'F1XXX\0abc')
    cmd_put(argparse.Namespace(file=tmp, offset=0, value='F1AB'))
    assert open(tmp, 'rb').read() == b'F1AB\0\0abc', "put left stale field tail"
    try:
        cmd_puti(argparse.Namespace(file=tmp, offset=999, value=1, width=16))
        raise AssertionError("out-of-bounds puti accepted")
    except SystemExit:
        pass
    os.remove(tmp)
    print("selftest OK")
    return 0


def cmd_fwver(_):
    dev = open_device()
    v = dev.flash_version()
    print(f"device firmware: {v // 100}.{v % 100:02d}")
    return 0


def cmd_upload(args):
    blob = open(args.file, 'rb').read()
    md5 = hashlib.md5(blob).hexdigest()
    if md5 not in KNOWN_MD5 and not args.yes:
        print(f"WARNING: md5 {md5} is not an official firmware image.")
        try:
            ok = input("flash it anyway? [y/N] ").strip().lower() == 'y'
        except EOFError:
            raise SystemExit("aborted: unknown md5 and no terminal to confirm (use --yes)")
        if not ok:
            raise SystemExit("aborted")
    dev = open_device()
    def prog(done, total):
        if done % 256 == 0 or done == total:
            print(f"\rpage {done}/{total}", end='', flush=True)
    dev.upload_firmware(blob, progress=prog)
    print("\nFirmware upgrade success (device reboots)")
    print("if the firmware version changed, write the config again: wx3in1ctl.py write cfg.bin --verify (manual §10.3)")
    return 0


def cmd_scan(_):
    devs = find_devices()
    for d in devs:
        print(d)
    if not devs:
        print("no WX3in1 Mini found")
        return 1
    return 0


def cmd_read(args):
    dev = open_device()
    blob = dev.read_config()
    out = args.output or 'wx3in1_config.bin'
    open(out, 'wb').write(blob)
    print(f"read {len(blob)} bytes -> {out}")
    if args.verify:
        if dev.read_config() != blob:
            raise SystemExit("verify FAILED: second read differs")
        print("verify OK")
    return 0


def _fixsum(blob):
    # bytes 0..1 = sum of bytes 4..6144 as u16le; stale value = all LEDs blink (verified)
    b = bytearray(blob)
    b[0:2] = struct.pack('<H', sum(b[4:]) & 0xFFFF)
    return bytes(b)


def _patch_net(blob):
    b = bytearray(blob)
    # static IP 192.168.2.2 -> 192.168.1.46, gw/dns 192.168.2.1 -> 192.168.1.1
    assert b[534:538] == bytes([192,168,2,2]), b[534:538]
    b[534:538] = bytes([192,168,1,46])
    for off in (538, 546):
        assert b[off:off+4] == bytes([192,168,2,1]), (off, b[off:off+4])
        b[off:off+4] = bytes([192,168,1,1])
    return bytes(b)


def cmd_writenet(args):
    import shutil
    shutil.copy(args.file, args.file + ".pre-writenet")
    blob = _fixsum(_patch_net(open(args.file, 'rb').read()))
    dev = open_device()
    dev.write_config(blob)
    rb = dev.read_config()
    if rb != blob:
        raise SystemExit("verify FAILED")
    print("wrote 6144 bytes (IP 192.168.1.46) verify OK")
    return 0


def cmd_write(args):
    blob = _fixsum(open(args.file, 'rb').read())
    dev = open_device()
    dev.write_config(blob)
    print(f"wrote {len(blob)} bytes")
    if args.verify:
        rb = dev.read_config()
        if rb != blob:
            for i in range(len(blob)):
                if rb[i] != blob[i]:
                    raise SystemExit(f"verify FAILED at offset {i}: device has {rb[i]:#02x} "
                                     f"(first diff near page {i // PSIZE})")
        print("verify OK")
    return 0


def cmd_dump(args):
    blob = open(args.file, 'rb').read()
    if args.strings:
        for m in re.finditer(rb'[\x20-\x7e]{3,}', blob):
            print(f"{m.start():5d}  {m.group().decode('ascii')}")
        return 0
    for off in range(0, len(blob), 16):
        row = blob[off:off + 16]
        text = ''.join(chr(b) if 32 <= b < 127 else '.' for b in row)
        print(f"{off:5d}  {' '.join(f'{b:02x}' for b in row):<47}  {text}")
    return 0


def cmd_put(args):
    blob = bytearray(open(args.file, 'rb').read())
    val = args.value.encode('ascii')
    end = args.offset + len(val)
    if args.offset < 0 or end > len(blob):
        raise SystemExit("value does not fit in blob")
    old = blob.find(b'\0', args.offset)  # clear old field tail so shorter values don't leave stale chars
    blob[args.offset:end] = val
    if old > end:
        blob[end:old] = b'\0' * (old - end)
    open(args.file, 'wb').write(blob)
    print(f"set [{args.offset}:{end}] = {args.value!r} in {args.file}")
    return 0


def cmd_puti(args):
    blob = bytearray(open(args.file, 'rb').read())
    fmt = {8: '<B', 16: '<H', 32: '<I'}[args.width]
    if args.offset < 0 or args.offset + args.width // 8 > len(blob):
        raise SystemExit("value does not fit in blob")
    blob[args.offset:args.offset + args.width // 8] = struct.pack(fmt, args.value)
    open(args.file, 'wb').write(blob)
    print(f"set {args.width}-bit int at {args.offset} = {args.value} in {args.file}")
    return 0


def cmd_raw(args):
    dev = open_device()
    payload = bytes([args.cmd]) + struct.pack('<H', args.arg) + b'\x00' * 61
    dev._frame(payload)
    rep = dev._recv()
    print(' '.join(f'{b:02x}' for b in rep))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('scan').set_defaults(fn=cmd_scan)
    p = sub.add_parser('read')
    p.add_argument('-o', '--output')
    p.add_argument('--verify', action='store_true')
    p.set_defaults(fn=cmd_read)
    p = sub.add_parser('write')
    p.add_argument('file')
    p.add_argument('--verify', action='store_true')
    p.set_defaults(fn=cmd_write)
    p = sub.add_parser('writenet', help='write config with IP patched to 192.168.1.46/gw .1.1')
    p.add_argument('file')
    p.set_defaults(fn=cmd_writenet)
    p = sub.add_parser('dump')
    p.add_argument('file')
    p.add_argument('--strings', action='store_true')
    p.set_defaults(fn=cmd_dump)
    p = sub.add_parser('put', help='write ASCII text at offset')
    p.add_argument('file')
    p.add_argument('offset', type=int)
    p.add_argument('value')
    p.set_defaults(fn=cmd_put)
    p = sub.add_parser('puti', help='write integer at offset')
    p.add_argument('file')
    p.add_argument('offset', type=int)
    p.add_argument('value', type=int)
    p.add_argument('width', type=int, choices=[8, 16, 32], default=16, nargs='?')
    p.set_defaults(fn=cmd_puti)
    p = sub.add_parser('raw', help='debug: send one HID command')
    p.add_argument('cmd', type=lambda s: int(s, 0))
    p.add_argument('arg', type=lambda s: int(s, 0))
    p.set_defaults(fn=cmd_raw)
    sub.add_parser('fwver', help='query device firmware version').set_defaults(fn=cmd_fwver)
    p = sub.add_parser('upload', help='upload firmware (.hash)')
    p.add_argument('file')
    p.add_argument('--yes', action='store_true', help="skip confirmation for unknown-md5 files")
    p.set_defaults(fn=cmd_upload)
    sub.add_parser('selftest').set_defaults(fn=cmd_selftest)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == '__main__':
    sys.exit(main())
