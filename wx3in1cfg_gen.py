#!/usr/bin/env python3
"""Generate a WX3in1 Mini config blob: patches the known fields on top of a
base blob (take yours with `wx3in1ctl.py read -o base.bin`, or start from the
shipped config_example.bin) and recomputes the header checksum. Feed the
result to `wx3in1ctl.py write out.bin --verify`.

Coordinates accept decimal degrees (49.1458) or APRS DDMM.MM (4908.75N);
the device only understands DDMM.MM, so decimal input is converted for you.

Usage example:
  python3 wx3in1cfg_gen.py -b base.bin -o new.bin --callsign F1ABC \
      --lat 49.1458 --lon -0.2265 --passcode 12345 --dhcp
"""
import argparse
import ipaddress
import re
import struct
import sys

# blob offsets confirmed on real devices (Mini v1.21, Plus 1.0 v1.41)
OFF_CALL1, OFF_CALL2 = 14, 106
OFF_LAT, OFF_LON = 29, 38
OFF_PASSCODE, OFF_IS_SERVER, OFF_NTP = 123, 140, 501
# (mode, ip, gw, mask, dns): Mini has a DHCP mode byte, Plus 1.0 is static-IP only
NET_MINI, NET_PLUS = (533, 534, 538, 542, 546), (None, 533, 537, 541, 545)
OFF_WWW_PASS, OFF_TEL_PASS = 1668, 1697


def fixsum(b):
    b[0:2] = struct.pack("<H", sum(b[4:]) & 0xFFFF)


def set_text(b, off, size, value, pattern):
    v = value.encode("ascii")
    if not re.fullmatch(pattern, value) or len(v) > size:
        raise SystemExit(f"invalid value {value!r} (max {size}, pattern {pattern})")
    b[off:off + size] = v + b"\0" * (size - len(v))


def aprs_coord(value, kind):
    """Return exactly 8 (lat) or 9 (lon) ASCII chars in DDMM.MM+hemi form."""
    m = re.fullmatch(r"(\d{2,5}\.\d{1,2})([NSWE])", value)
    if m:
        out = m.group(1) + m.group(2)
    else:
        m = re.fullmatch(r"(-?\d{1,3}(?:\.\d+)?)", value)
        if not m:
            raise SystemExit(f"unparsable coordinate {value!r} "
                             "(use decimal degrees or DDMM.MM+N)")
        deg = float(m.group(1))
        hemi = ("NS"[deg < 0]) if kind == "lat" else ("EW"[deg < 0])
        deg = abs(deg)
        dd, mm = int(deg), round((deg - int(deg)) * 60, 2)
        if mm >= 60:  # 49.9999 deg rounds up to 60 minutes
            dd, mm = dd + 1, 0.0
        out = "%0*d%02d.%02d%s" % (2 if kind == "lat" else 3, dd,
                                   int(mm), round((mm - int(mm)) * 100), hemi)
    need = 8 if kind == "lat" else 9
    if len(out) != need:
        raise SystemExit(f"coordinate {value!r} -> {out!r} does not fit")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-b", "--base",
                    help="base 6144-byte blob (device read or config_example.bin)")
    ap.add_argument("-o", "--output", help="output blob")
    ap.add_argument("--callsign", help="up to 5 chars A-Z0-9")
    ap.add_argument("--ssid", help="not supported yet (offset not confirmed)")
    ap.add_argument("--lat", help="decimal degrees or DDMM.MM+N")
    ap.add_argument("--lon", help="decimal degrees or DDDMM.MM+E")
    ap.add_argument("--passcode", help="APRS-IS passcode, 5 digits")
    ap.add_argument("--is-server", help="APRS-IS server, max 16 chars")
    ap.add_argument("--ntp", help="NTP server, max 16 chars")
    ap.add_argument("--dhcp", action="store_true", help="force network mode DHCP")
    ap.add_argument("--static", action="store_true", help="force network mode static IP")
    ap.add_argument("--ip", help="static IP (implies --static)")
    ap.add_argument("--gw", help="gateway")
    ap.add_argument("--mask", help="netmask")
    ap.add_argument("--dns", help="DNS server")
    ap.add_argument("--www-pass", help="WWW password, max 10 chars")
    ap.add_argument("--telnet-pass", help="telnet password, max 10 chars")
    ap.add_argument("--selftest", action="store_true", help="check coordinate conversion and exit")
    args = ap.parse_args()

    if args.selftest:
        assert aprs_coord("49.1458", "lat") == "4908.75N"
        assert aprs_coord("-0.2265", "lon") == "00013.59W"
        assert aprs_coord("4908.75N", "lat") == "4908.75N"
        assert aprs_coord("89.99999", "lat") == "9000.00N"  # minutes roll over to the degree
        try:
            aprs_coord("12345.67N", "lat")
            raise AssertionError("oversize coordinate accepted")
        except SystemExit:
            pass
        print("selftest OK")
        return

    if not args.base or not args.output:
        ap.error("-b and -o are required")

    b = bytearray(open(args.base, "rb").read())
    if len(b) == 6144:
        net = NET_MINI
    elif len(b) == 2048:
        net = NET_PLUS
    else:
        raise SystemExit("base blob must be 6144 bytes (Mini) or 2048 bytes (Plus 1.0)")

    if args.callsign:
        cs = args.callsign.upper()
        set_text(b, OFF_CALL1, 5, cs, r"[A-Z0-9]{1,5}")
        set_text(b, OFF_CALL2, 5, cs, r"[A-Z0-9]{1,5}")
    if args.ssid is not None:
        raise SystemExit("--ssid is not supported yet: its blob offset is not "
                         "confirmed; set it in the WWW UI instead")
    if args.lat:
        set_text(b, OFF_LAT, 8, aprs_coord(args.lat, "lat"), r"[\d.]{7}[NS]")
    if args.lon:
        set_text(b, OFF_LON, 9, aprs_coord(args.lon, "lon"), r"[\d.]{8}[EW]")
    if args.passcode:
        set_text(b, OFF_PASSCODE, 5, args.passcode, r"\d{5}")
    if args.is_server:
        set_text(b, OFF_IS_SERVER, 16, args.is_server, r"[\w.-]{1,16}")
    if args.ntp:
        set_text(b, OFF_NTP, 16, args.ntp, r"[\w.-]{1,16}")
    if args.www_pass:
        set_text(b, OFF_WWW_PASS, 10, args.www_pass, r"\S{1,10}")
    if args.telnet_pass:
        set_text(b, OFF_TEL_PASS, 10, args.telnet_pass, r"\S{1,10}")

    if (args.www_pass or args.telnet_pass) and net is NET_PLUS:
        raise SystemExit("www/telnet password offsets not yet confirmed for the Plus")
    mode = None
    if args.dhcp:
        mode = 1
    if args.static or args.ip or args.gw or args.mask or args.dns:
        mode = 0
    if mode is not None and net[0] is not None:
        b[net[0]] = mode
    if args.dhcp:
        if net[0] is None:
            raise SystemExit("this model (2048-byte blob) has no DHCP, use --ip/--gw/--mask/--dns")
        if args.ip or args.gw or args.mask or args.dns:
            raise SystemExit("--dhcp conflicts with static --ip/--gw/--mask/--dns")
    for off, name in zip(net[1:], ("ip", "gw", "mask", "dns")):
        v = getattr(args, name)
        if v:
            b[off:off + 4] = ipaddress.IPv4Address(v).packed
    if mode == 0 and net[0] is not None and not args.ip:
        print("WARNING: static mode without --ip keeps the base blob's address",
              file=sys.stderr)

    fixsum(b)
    open(args.output, "wb").write(b)
    print(f"{args.output}: written, checksum now {struct.unpack_from('<H', b, 0)[0]:#06x}")


if __name__ == "__main__":
    main()
