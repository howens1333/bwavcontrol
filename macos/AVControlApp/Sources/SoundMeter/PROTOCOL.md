# Galaxy Audio CM170: USB protocol (reverse engineered)

Source material: `SE323_V45` (Windows software for the Center 323 / CM170 family):
`SE323.exe` (Delphi/C++Builder GUI) and `HTUSB.dll` (Holtek Semiconductor "HIDDLL" v2.0.0.1).
Method: static analysis only (PE imports/exports, x86 disassembly, Delphi DFM + RTTI field table).
**Nothing here has been verified against a physical meter yet.** Use `CM170Meter --probe`.

## 1. Transport: standard USB HID
* `HTUSB.dll` imports `SETUPAPI` + `HID.DLL` + `ReadFile/WriteFile`: a wrapper over the Windows HID stack.
* Device is selected by **VID `0x04D9` (Holtek), PID `0xE000`** (words at `SE323.exe` `.data` 0x522628/0x52262A;
  never modified, only passed to `HTUSB_Open`). The finder matches VID/PID only (`HidD_GetAttributes`).
* All reports use **report ID 0**; payload is 8 bytes (chunking is `HIDP_CAPS` length - 2/-1, i.e. 7 data bytes).

## 2. Holtek "HTUSB" framing (from `HTUSB_WriteCmd` @0x62001d70, `HTUSB_ReadData` @0x62002330)

| Step | HID call | Bytes |
|---|---|---|
| Announce command of n bytes | `HidD_SetFeature` (feature report) | `43 01 nLo nHi 00 00 00 00` |
| Send command data | `WriteFile` (output report), per chunk | `[count][up to 7 bytes][0xFF pad]` |
| Drop stale input | `HidD_FlushQueue` | |
| Request n bytes | `HidD_SetFeature` | `43 04 nLo nHi 00 00 00 00` |
| Receive | `ReadFile` (input report), repeated | `[count][up to 7 bytes]` until n collected |

Write errors are retried (up to 1000x in the DLL). Windows app timeouts: 100 ms (real-time), 1000 ms (other commands).

## 3. Meter command layer
Commands are 7 bytes: `02 <cmd> a b c d 03` (STX/ETX). Replies are 32 bytes: `02 ... 03`.

| Cmd | Meaning (evidence) | Used by this app |
|---|---|---|
| `A` 0x41 | Live reading. Byte 5 = rolling sequence; reply byte 0x1E echoes it. Used by both the real-time recorder (0x41C2D7) and Control Panel (0x41B1C0). | yes |
| `K` 0x4B | Identify: reply bytes 0x17-0x19 compared with "323" (0x41B33E). | probe mode only |
| `P` 0x50, `p` 0x70, `q` 0x71 | Data-logger memory download | no |
| `Q` 0x51 | Sent at end of memory download and on sequence mismatch. Exact meaning unclear. | **no** |
| `"erase"` | `02 65 72 61 73 65 03`, **erases meter memory** | **never** |

### Reply to `A` (32 bytes)
| Byte | Meaning |
|---|---|
| 0 | `0x02` STX (Control Panel treats anything else as failure) |
| 1 | flags: `0x01` REC, `0x04` MAX/MIN mode, `0x08` dBA (clear = dBC), `0x10` FAST (clear = SLOW), `0x40` UNDER, `0x80` OVER |
| 2 | flags: `0x10` memory FULL |
| 5-6 | **level, big-endian, tenths of dB**: `dB = ((b5<<8)|b6) * 0.1` (constant 0.1 = 80-bit float at 0x41D014) |
| 0x0B-0x0E | stored max/min style pairs shown in MAX/MIN mode (not used here) |
| 0x0F-0x11, 0x13-0x15 | BCD-ish clock fields (not used) |
| 0x1E | echo of command byte 5 |
| 0x1F | `0x03` ETX |

Flag-bit meanings come from the Control Panel's visibility toggles mapped through the Delphi published-field
table (`lblFAST` 0x390, `lbldBA` 0x398, `lblSLOW` 0x3CC, `lbldBC` 0x3D0, `imgUNDER` 0x3A4, `imgOVER` 0x3A8, `lblFULL` 0x3D4, `lblREC` 0x404).

Poll cadence in Windows: real-time recorder selectable 0.1-30 s; Control Panel polls and shows "No Connection" after 5 consecutive failures.
This app polls at 4 Hz and flags "not responding" after 4 failures.

## 4. Open questions to confirm on hardware
1. Real report sizes (assumed 8/8/8; the macOS transport reads them from the device).
2. Whether the CM170 answers `A` exactly as the SE323 does (the repo's software is for the "323").
3. Which HID interface macOS exposes first, if there are several.
4. Whether macOS needs Input Monitoring permission for this interface.

## 5. Seen on hardware
* A stuck CM170 stays connected but stalls every feature report (`0xe0005000`, pipe stalled). Restarting the Mac doesn't
  clear it. On a KVM's hub it took the keyboard and mouse down too. So `MeterMonitor` waits longer after each silent round.
