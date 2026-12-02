# WX3in1 under Linux — CLI configurator & reverse-engineering notes

The [Microsat WX3in1](http://www.microsat.com.pl/) APRS digipeater/weather station —
Mini, Plus 1.0 and Plus 2.0 — is configured with Windows-only tools
("WX3in1 Mini Configurator", "WX3in1 Plus Configurator"). This project is a
**Linux CLI replacement** (`wx3in1ctl.py`, Python 3 stdlib only, talks to `/dev/hidraw`)
plus fully reverse-engineered protocol/firmware/config notes, validated on real hardware.

Everything below was RE'd statically from `WX3in1 Mini Configurator.exe` v1.21
(pefile + capstone) and **confirmed against a real device**. The tools also support
the older **WX3in1 Plus 1.0** — see the compatibility section near the end.

## Usage

```
python3 wx3in1ctl.py scan                      # list WX3in1 devices
python3 wx3in1ctl.py read -o cfg.bin --verify  # dump config EEPROM (6144 B Mini / 2048 B Plus 1.0)
python3 wx3in1ctl.py write cfg.bin --verify    # write it back (header checksum auto-fixed)
python3 wx3in1ctl.py fwver                     # firmware version (config mode only)
python3 wx3in1ctl.py upload fw.hash            # flash firmware (0xFE pages)
python3 wx3in1ctl.py dump cfg.bin --strings    # human-readable fields
python3 wx3in1ctl.py raw 0xfb 0                # send any raw command
python3 wx3in1fw_extract.py "WX3in1 Mini Configurator.exe"  # pull the firmware out of the EXE
python3 wx3in1cfg_gen.py -b base.bin -o new.bin ...          # generate a config blob from options
```

### Generating a config blob

Start from a blob read off the device (keeps all fields untouched by the generator):

```
python3 wx3in1ctl.py read -o base.bin
python3 wx3in1cfg_gen.py -b base.bin -o new.bin \
    --callsign F1ABC --lat 49.1458 --lon -0.2265 \
    --passcode 12345 --dhcp
python3 wx3in1ctl.py write new.bin --verify
```

`--lat/--lon` accept decimal degrees (converted for you) or native APRS `DDMM.MM`
(`4908.75N`). `--static --ip A --gw B --mask C --dns D` switches to static IP instead
of `--dhcp`. The header checksum is recomputed automatically. SSID is not covered
(set it in the WWW UI); its blob offset is not confirmed.

Device access without root (ACL is lost on every USB replug):

```
sudo setfacl -m u:<user>:rw /dev/hidrawN
```

**Config mode** = USB cable already plugged in *at power-up* (PC/PACKET LED blinks).
The device does not run normally while USB is connected. Unplug USB and power-cycle
to return to normal operation.

## USB-HID protocol (verified on Mini and Plus 1.0)

- USB: Mini `0483:A04B` "Microsat WX3in1 Mini Digipeater", Plus 1.0 `0483:A04C`,
  Plus 2.0 `0483:A124`. 64-byte HID reports, no report ID.
- Config EEPROM = 32-byte pages: Mini 192 pages = 6144 bytes, Plus 1.0 64 pages = 2048 bytes.

| Operation | Request | Reply |
|---|---|---|
| Read page | `0xFC, page u16le` | `0xFC, page u16le, 32 bytes, u16le sum of the 32 bytes` |
| Write page | `0xFD, page u16le, 32 bytes, u16le sum` | ACK `0xFD` in byte 0 |
| Write firmware flash | `0xFE, page u16le, 32 bytes, u16le sum` | ACK `0xFE` |
| Firmware version | `0xFB` | `0xFB, u32le version×100` (config mode → `121` = v1.21) |

## Firmware (Mini)

Since v1.11 the firmware blob is **embedded in the configurator EXE** as RT_RCDATA
resource `#1` (219 136 bytes = 6848 pages of 32). Extract it with the included tool
(stdlib-only, checks the result against the official reference md5s):

```
python3 wx3in1fw_extract.py "WX3in1 Mini Configurator.exe"
# -> wx3in1mini_fw_v1.21.hash (219136 bytes, md5 27ff070b616c50f2e2aff4e0e3ce17e7)
```

Upload = raw write of pages 0..6847 with `0xFE`, **no transformation, no finalize
command**. Max size 0x3C000 (240 KiB). The blob is encrypted; only the device can apply it.

The device cannot be bricked (manual §10.3): USB config mode and page R/W survive
a bad application, so a correct re-upload always recovers it.

## Config blob layout — Mini (6144 bytes)

- **Bytes 0..1 = checksum: plain u16le sum of bytes 4..6144.** A stale checksum makes
  the device reject the config at boot: **all LEDs blink**. Any hand-patched blob must
  recompute this (`_fixsum()` in wx3in1ctl.py does it automatically on `write`).
- Version string at offset 6 (`v1.21`); it must match the firmware version or **all LEDs
  blink** (manual §10.3).
- Known fields (byte offsets): fw version 6, callsign 14 & 106, lat 29, lon 38, path 53,
  APRS-IS passcode 123, APRS-IS server 140, NTP 501, network block 528-552
  (mode byte @533: **0 = Static IP, 1 = DHCP**; IP @534, gateway @538, mask @542,
  DNS @546 — ignored when DHCP), telnet/WWW user/pass/port from 1668.
- Per-message path strings repeat every ~116 bytes from 556.
- GPS position: ASCII strings in APRS `DDMM.MM` format at offsets 29 (latitude, e.g.
  `4908.75N`) and 38 (longitude, e.g. `00013.59E`). Decimal degrees do not work: the dot
  must separate minutes from their hundredths (`49.1458°` → `4908.75N`, otherwise the
  device re-reads the digits and gives back a ×100 value).

## LED diagnostic (observed on Mini)

| LED state | Meaning |
|---|---|
| Green slow blink | running normally |
| All LEDs blinking | config rejected: fw/config version mismatch or stale header checksum |
| Red power only, nothing else, no USB enum | hardware (supply/RTC battery short) — check 3.3 V rail first |

## Case study: "invisible device" after factory config (Mini)

The factory config ships with `192.168.2.2/24` static *but* mode byte @533 = 1 = **DHCP**,
so on a `192.168.1.0/24` LAN the device simply takes a DHCP lease and is found via the
router's lease list / `nmap -sn` (mDNS name `wx3in1mini`). The static fields are red
herrings unless @533 is set to 0. Verified working: ping + telnet (port 23) + WWW (port 80).

## WX3in1 Plus 1.0 compatibility

Verified on a real WX3in1 **Plus 1.0** with firmware **v1.41** (the last official
version, 2013). This is the discontinued Plus 1.0, *not* the newer Plus 2.0.

- Config mode enumerates as USB `0483:A04C` "Microsat WX3in1 Digipeater (HID
  Bootloader)"; `scan`/`read`/`write`/`fwver` work unchanged (auto-detected). Units
  sold before January 2013 enumerate as a CDC-ACM serial modem instead — not
  supported by these tools.
- The HID protocol is byte-for-byte identical. Verified on the device: `0xFC`,
  `0xFD`, `0xFB`. Flash (`0xFE`) untested on the Plus — and unneeded: the official
  v1.41 package ships the firmware already in the clear as
  `wx3in1plus_firmware_v141.hash` (155 648 B, md5 `064df124585fcf030e6f690128fa88f5`),
  no EXE extraction required.
- Config EEPROM is **2048 bytes** (64 pages; the device replies `0xAA` past the end
  and `read` stops automatically). The header checksum rule is identical and
  `wx3in1cfg_gen.py` detects the blob size on its own.
- Shared field offsets: callsign 14/106, latitude 29, longitude 38, APRS-IS
  passcode 123, APRS-IS server 140. Key differences: the Plus 1.0 has **no DHCP**
  (static IP only) and its network block is shifted one byte: IP @533, gateway
  @537, mask @541, DNS @545. `--dhcp` is rejected on 2048-byte blobs;
  `--ip/--gw/--mask/--dns` work. WWW/telnet password offsets differ (unmapped).
- Its WWW admin UI differs from the Mini's: only `/` and `/radio.shtml` respond.
- End-to-end verified: patched the static IP with the generator, wrote over USB,
  power-cycled without USB → device boots and runs normally (ping + telnet :23 +
  WWW :80 reachable).
- **WX3in1 Plus 2.0** (USB `0483:A124`, firmware embedded in its configurator EXE
  like the Mini's) looks like the same design but is untested here.

🇫🇷 [Version française](README.fr.md) · 🇵🇱 [Wersja polska](README.pl.md)

## Files

| File | Description |
|---|---|
| `wx3in1ctl.py` | the CLI tool |
| `wx3in1fw_extract.py` | extracts the firmware blob from the official configurator EXE |
| `wx3in1cfg_gen.py` | generates a config blob from CLI options (checksum auto-fixed) |
| `config_example.bin` | anonymized 6144 B config example (fake callsign/password) |

Vendor binaries (configurator EXE, manuals, firmware `.hash` blobs) are © Microsat and
are not redistributed here — download them from Microsat's site and run them through
`wx3in1fw_extract.py` (reference md5 given in the Firmware section for verification).

## Acknowledgements

Thanks to Microsat (design: Mateusz Płociński SQ3PLX) for the quality of this
well-designed and long-supported device. Official WX3in1 Mini product page:
https://microsat.com.pl/product_info.php?products_id=62

## Legal

Unofficial project, not affiliated with Microsat. Microsat is a trademark of its owner.

Source code and documentation in this repository are licensed under the MIT
License (see [LICENSE](LICENSE)). Microsat's proprietary files (configurator
EXE, manuals, firmware `.hash` blobs) are not covered by this license.
