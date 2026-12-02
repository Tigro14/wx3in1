# WX3in1 Mini under Linux — CLI configurator & reverse-engineering notes

The [Microsat WX3in1 Mini](http://www.microsat.com.pl/) APRS digipeater/weather station is
configured with a Windows-only tool ("WX3in1 Mini Configurator"). This project is a
**Linux CLI replacement** (`wx3in1ctl.py`, Python 3 stdlib only, talks to `/dev/hidraw`)
plus fully reverse-engineered protocol/firmware/config notes, validated on real hardware.

Everything below was RE'd statically from `WX3in1 Mini Configurator.exe` v1.21
(pefile + capstone) and **confirmed against a real device**.

## Usage

```
python3 wx3in1ctl.py scan                      # list WX3in1 devices
python3 wx3in1ctl.py read -o cfg.bin --verify  # dump 6144-byte config EEPROM
python3 wx3in1ctl.py write cfg.bin --verify    # write it back (header checksum auto-fixed)
python3 wx3in1ctl.py fwver                     # firmware version (config mode only)
python3 wx3in1ctl.py upload fw.hash            # flash firmware (0xFE pages)
python3 wx3in1ctl.py dump cfg.bin --strings    # human-readable fields
python3 wx3in1ctl.py raw 0xfb 0                # send any raw command
```

Device access without root (ACL is lost on every USB replug):

```
sudo setfacl -m u:<user>:rw /dev/hidrawN
```

**Config mode** = USB cable already plugged in *at power-up* (PC/PACKET LED blinks).
The device does not run normally while USB is connected. Unplug USB and power-cycle
to return to normal operation.

## USB-HID protocol

- USB `0483:A04B` "Microsat WX3in1 Mini Digipeater". 64-byte HID reports, no report ID.
- Config EEPROM = 192 pages × 32 bytes = 6144 bytes.

| Operation | Request | Reply |
|---|---|---|
| Read page | `0xFC, page u16le` | `0xFC, page u16le, 32 bytes, u16le sum of the 32 bytes` |
| Write page | `0xFD, page u16le, 32 bytes, u16le sum` | ACK `0xFD` in byte 0 |
| Write firmware flash | `0xFE, page u16le, 32 bytes, u16le sum` | ACK `0xFE` |
| Firmware version | `0xFB` | `0xFB, u32le version×100` (config mode → `121` = v1.21) |

## Firmware

Since v1.11 the firmware blob is **embedded in the configurator EXE** as RT_RCDATA
resource `#1` (219 136 bytes = 6848 pages of 32). Extraction recipe (pefile):

```python
import pefile
pe = pefile.PE("WX3in1 Mini Configurator.exe")
for st in pe.DIRECTORY_ENTRY_RESOURCE.entries:
    if st.name == "RT_RCDATA" or st.id == 10:
        for e in st.directory.entries:
            for lang in e.directory.entries:
                d = lang.data.struct
                data = pe.get_data(d.OffsetToData, d.Size)   # <-- OffsetToData, not raw arithmetic
```

Upload = raw write of pages 0..6847 with `0xFE`, **no transformation, no finalize
command**. Max size 0x3C000 (240 KiB). The blob is encrypted; only the device can apply it.

⚠ **Real-world pitfall (this is what bricked-then-unbricked the device):** extracting the
resource with a hand-computed offset shifted the blob by **0x60 bytes**. The device
ACKed all pages and reported "upgrade success", but the shifted encrypted image left the
application dead at boot (no LED, no traffic). Re-extracting with the exact
`OffsetToData` and re-flashing fixed it completely. Reference hashes:

- `wx3in1mini_fw_v1.21.hash` md5 `27ff070b616c50f2e2aff4e0e3ce17e7`
- `wx3in1mini_fw_v1.20.hash` md5 `bec5596dff5d24c8608314a24d2ab5aa`

The device cannot be bricked (manual §10.3): USB config mode and page R/W survive
a bad application, so a correct re-upload always recovers it.

## Config blob layout (6144 bytes)

- **Bytes 0..1 = checksum: plain u16le sum of bytes 4..6144.** A stale checksum makes
  the device reject the config at boot: **all LEDs blink**. Any hand-patched blob must
  recompute this (`_fixsum()` in wx3in1ctl.py does it automatically on `write`).
- Version string at page 6 (`v1.21`); it must match the firmware version or **all LEDs
  blink** (manual §10.3).
- Known fields: page 6 fw version, page 14 & 106 callsign, p28 lat, p38 lon, p53 path,
  p123 APRS-IS passcode, p140 APRS-IS server, p501 NTP, p528-552 network block
  (mode byte @533: **0 = Static IP, 1 = DHCP**; IP @534, gateway @538, mask @542,
  DNS @546 — ignored when DHCP), p1668+ telnet/WWW user/pass/port.
- Per-message path strings repeat every ~116 bytes from 556.
- GPS position: ASCII strings in APRS `DDMM.MM` format at offsets 29 (latitude, e.g.
  `4908.75N`) and 38 (longitude, e.g. `00013.59E`). Decimal degrees do not work: the dot
  must separate minutes from their hundredths (`49.1458°` → `4908.75N`, otherwise the
  device re-reads the digits and gives back a ×100 value).

## LED diagnostic

| LED state | Meaning |
|---|---|
| Green slow blink | running normally |
| All LEDs blinking | config rejected: fw/config version mismatch or stale header checksum |
| Red power only, nothing else, no USB enum | hardware (supply/RTC battery short) — check 3.3 V rail first |

## Case study: "invisible device" after factory config

The factory config ships with `192.168.2.2/24` static *but* mode byte @533 = 1 = **DHCP**,
so on a `192.168.1.0/24` LAN the device simply takes a DHCP lease and is found via the
router's lease list / `nmap -sn` (mDNS name `wx3in1mini`). The static fields are red
herrings unless @533 is set to 0. Verified working: ping + telnet (port 23) + WWW (port 80).

🇫🇷 [Version française](README.fr.md)

## Files

| File | Description |
|---|---|
| `wx3in1ctl.py` | the CLI tool |
| `config_example.bin` | anonymized 6144 B config example (fake callsign/password) |
| `NOTES.md` | full debug journal (FR), incl. the failed/incorrect phases |

Vendor binaries (configurator EXE, manuals, firmware `.hash` blobs) are © Microsat and
are not redistributed here — download them from Microsat's site and extract the firmware
with the recipe above (reference md5 given in the Firmware section for verification).

## Legal

Unofficial project, not affiliated with Microsat. Microsat is a trademark of its owner.
