# idotmatrix-upload

Upload animated GIFs to an **iDotMatrix** LED pixel panel over Bluetooth LE, and save them so they
**survive a power cycle**, just like the official app does.

Most open-source iDotMatrix tools send a GIF the "show now" way. The panel plays it, but after a restart
it falls back to whatever was last *saved* from the phone app. This script can also do the save.

## Usage

```sh
python -m venv .venv && .venv/bin/pip install -r requirements.txt

.venv/bin/python idm_upload.py animation.gif              # show now (lost on restart)
.venv/bin/python idm_upload.py animation.gif --slot 0     # save permanently in slot 0
.venv/bin/python idm_upload.py animation.gif --slot 0 --brightness 80
```

Options:

| option | |
| --- | --- |
| `--slot 0-11` | save in this slot; saved slots play in turn after the panel starts |
| `--brightness 0-100` | set the panel brightness |
| `--name` | Bluetooth name or prefix of the panel (default `IDM-`, the first one found) |
| `--address` | Bluetooth address (Windows/Linux) or device UUID (macOS) |

**Close the iDotMatrix phone app first** (or turn Bluetooth off on the phone). The panel accepts one
connection at a time and does not show up in scans while the app holds it.

The GIF should already have the panel's size (e.g. 32×32) and loop forever. The script sends the file
as it is.

Tested on macOS with a 32×32 panel; `bleak` also runs on Windows and Linux.

## How it works

Everything below was read from Bluetooth HCI logs of the official app talking to a 32×32 panel.

**Media packets.** The GIF is sent in 4096-byte chunks to characteristic `fa02`. Each chunk starts with a
16-byte header:

```
len16  01 00  flag  size32  crc32  05 00  index   <up to 4096 bytes of the GIF>
```

- `len16`: chunk length including the header, little endian
- `flag`: `00` for the first chunk, `02` for the rest
- `size32`, `crc32`: size and CRC32 of the whole GIF, little endian
- `05`: carousel interval in seconds
- `index`: `0d` (13) = show now without saving; `00`–`0b` = the slot to save into

**Pacing.** After every chunk the panel sends a notification on `fa03`: `05 00 01 00 01`, or
`05 00 01 00 03` after the last one. Each chunk is written *with response*, and the next one waits for
that notification. Writing chunks back to back makes the panel drop data and sometimes hang until it
is power cycled.

**Saving.** To make a GIF survive a restart, the app first sends:

```
04 00 0a 01                                   -> 05 00 0a 01 01   slot mode on
11 00 02 01 0c 00 01 02 03 04 05 06 07 08 09 0a 0b
                                              -> 05 00 02 01 01   slot list: 12 slots, 0..11
```

and then the whole GIF with `index` set to the slot number instead of `0d`.

**Duplicates.** The panel skips a GIF whose CRC it already holds, so the script adds a small GIF comment
block with a timestamp to every upload. Pixels and timing stay the same.

Other commands seen in the app's traffic:

| bytes | meaning |
| --- | --- |
| `05 00 04 80 xx` | brightness, `xx` = 0–100 |
| `05 00 07 01 01` | screen on |
| `0b 00 01 80 YY MM DD wd hh mm ss` | set the clock (sent by the app on every connect) |

## Making GIFs that look good on the panel

LEDs are linear: a value of 64/255 looks much brighter on the panel than on a monitor. Dark and pastel
colours come out washed out. Before saving the GIF, boost saturation and darken the mid-tones, for example
with Pillow:

```python
from PIL import Image

def for_leds(im, sat=1.5, gamma=1.7):
    h, s, v = im.convert("HSV").split()
    im = Image.merge("HSV", (h, s.point(lambda x: min(255, int(x * sat))), v)).convert("RGB")
    return im.point(lambda x: int(255 * (x / 255) ** gamma + 0.5))
```

Use a black background where you can (black pixels are off). Use one global palette for all frames:
per-frame palettes add 768 bytes to every frame.

## Credits

Earlier reverse-engineering work this builds on:
[derkalle4/python3-idotmatrix-library](https://github.com/derkalle4/python3-idotmatrix-library),
[8none1/idotmatrix](https://github.com/8none1/idotmatrix),
[tukies/iDotMatrix-HomeAssistant](https://github.com/tukies/iDotMatrix-HomeAssistant),
[Wolphwood/js-idotmatrix-library](https://github.com/Wolphwood/js-idotmatrix-library).

Not affiliated with the makers of iDotMatrix.

## License

MIT
