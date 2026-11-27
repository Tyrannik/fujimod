"""Build ROM-start application plans for the GFX 50R 3.11 emulator run.

Usage: python3 scripts/emulator/gfx50r_rom_start_plan.py GXUP0002.DAT ROM.BIN OUTDIR

ROM.BIN is the 64 KiB X-Processor Pro capture of 0xfff00000..0xfff10000
(SHA-256 781bd91b...). It is not distributed with FujiMod.

Both cores start in the boot ROM, as on the camera. The first 32 KiB of the
capture (the 16 KiB "Agate Ver1.3" code and the 16 KiB translation table its
TTBR of 0x4000 selects) are mapped read-only at 0xfff00000 and at physical 0
until the ROM writes 1 to the remap register 0xff000000. The ROM's stack and
ffsys.bin buffer live in on-chip SRAM at 0xfff0d000.

Writes ``flash.bin``, ``rom.bin`` and two plans:

- ``plan-flash.json``: the boot source reads 0x18 (serial flash), as measured
  on a stock start; the ROM jumps to 0xf0000010, which this model does not
  execute yet (the flash aperture is not executable memory);
- ``plan-card.json``: the boot-source contact is held, so the source reads 0
  (SD card slot 1). On the camera this is the Fn1 plus rear command dial chord
  held while the battery goes in: the lamp lights from the ffsys.bin pairs at
  once and the ROM loads ffboot.bin (20-30 s). The loaded firmware then reads
  the power switch: with it ON the card firmware runs; with it OFF it powers
  down, and switching on later gives a stock start. These runs model the
  switch ON. The same chord held only at switch-on is read by
  the stock firmware instead, which starts slowly (about 30 s) and never
  reaches the ROM's card loader. Run start here is battery insertion. Pass the
  card with ``--card-file ffsys.bin=PATH --card-file ffboot.bin=PATH``; the
  ROM applies the ffsys.bin register pairs and DRAM tables, reads ffboot.bin to
  0x40000000, remaps and jumps to 0. A missing file takes the ROM's failure
  path, which releases the power hold.

- ``plan-card-switch-off.json``: the same card start with the power switch
  off while the card loads. The loaded firmware reads the power-on cause from
  the sub-CPU (register 0x60): 0x10, measured on a switch-on start, selects the
  full startup; 0x40 selects boot reason 1, the reduced start that ends in
  power-off (table 0x104e8dc row 2). That 0x40 is the battery-insertion cause
  is inferred from the camera, which powers the card firmware down in this
  case; the run stays dark and never draws a screen.

Card timing: the ROM reads ffboot.bin one 512-byte block per command. The
camera loads the 48 MB startup ffboot.bin in 20-40 s (owner runs, 2026-10-29
and 2026-11-27); SD_TRANSFER_TICKS puts the emulated load at about 30 s. The
SoC profile's own SD timing is an assumption shared with the X-T20 and is left
unchanged outside these plans.

Not modeled: the serial-flash start (plan-flash.json stops where the ROM jumps
to 0xf0000010, because the flash aperture is a device, not executable memory),
and SD slot 2.

Confirmed on the camera with these card starts (owner, 2026-11-27): EXIF
Software "SD-boot Camera", the lens metadata patch (lens name in the photo's
EXIF), and 1080p video at 43.1 Mbps from the bitrate patch.

Then: ``fujimod-emulator boot --configuration gfx50r-311 --update GXUP0002.DAT
--application-plan OUTDIR/plan-card.json --card-file ffsys.bin=... --card-file
ffboot.bin=... --seconds 25 --screenshot lcd.png``.
"""

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gfx50r_application_plan import (
    FLASH_BYTES,
    FLASH_OFFSET,
    UPDATE_SHA256,
    inverted,
)

ROM_SHA256 = "781bd91b2fd60f659016f9070bc03dec5e0325064d649d00f8016f38ead9c1e6"
ROM_BASE = 0xFFF00000
ROM_WINDOW = 0x8000
SRAM = (0xFFF0D000, 0x1000)
REMAP = 0xFF000000
SERIAL_FLASH_SOURCE = 0x18
CARD_SOURCE = 0
# The ffsys.bin pairs select ports on these bus pages (+0x100).
BUS_PAGES = [0xFF242000 + 0x1000 * n for n in range(7)]
# The ROM writes ffboot.bin through the uncached DRAM view at 0x40000000.
DRAM_VIEW = (0x40000000, 1 << 30)
DRAM_SETTLE_TICKS = 1000
# 54 MHz board ticks per SD host event during ROM starts (see the module notes).
SD_TRANSFER_TICKS = 16300
POWER_ON_CAUSE = 0x60
SWITCH_ON_CAUSE = 0x10
BATTERY_INSERTION_CAUSE = 0x40
# SVC mode, A, I and F masked: the Cortex-A7 reset state.
RESET_PSTATE = 0x1D3


def build(update: bytes, rom: bytes, out: Path) -> None:
    if not hashlib.sha256(update).hexdigest().startswith(UPDATE_SHA256):
        raise SystemExit("not the GFX 50R 3.11 GXUP0002.DAT")
    if hashlib.sha256(rom).hexdigest() != ROM_SHA256:
        raise SystemExit("not the 64 KiB X-Processor Pro boot ROM capture")
    flash = inverted(update[FLASH_OFFSET:])
    flash += b"\xff" * (FLASH_BYTES - len(flash))
    window = rom[:ROM_WINDOW]
    out.mkdir(parents=True, exist_ok=True)
    (out / "flash.bin").write_bytes(flash)
    (out / "rom.bin").write_bytes(window)
    starts = (
        ("flash", False, SWITCH_ON_CAUSE),
        ("card", True, SWITCH_ON_CAUSE),
        ("card-switch-off", True, BATTERY_INSERTION_CAUSE),
    )
    for name, strap, cause in starts:
        plan = {
            "configuration_id": "gfx50r-311",
            "flash": "flash.bin",
            "images": [
                {
                    "address": ROM_BASE,
                    "file": "rom.bin",
                    "sha256": hashlib.sha256(window).hexdigest(),
                }
            ],
            "board": {
                "kind": "xpp",
                "registers": [[["Pc", ROM_BASE], ["Pstate", RESET_PSTATE]]] * 2,
                "rom_start": {
                    "window": ROM_BASE,
                    "window_bytes": ROM_WINDOW,
                    "sram": [list(SRAM)],
                    "remap": REMAP,
                    "normal_selector": SERIAL_FLASH_SOURCE,
                    "card_selector": CARD_SOURCE,
                    "settle_ticks": DRAM_SETTLE_TICKS,
                    "bus_bases": BUS_PAGES,
                    "writable": [list(DRAM_VIEW)],
                    "dma_aliases": [[DRAM_VIEW[0], 0, DRAM_VIEW[1]]],
                    "sd_transfer_ticks": SD_TRANSFER_TICKS,
                },
                "sub_cpu_registers": [[POWER_ON_CAUSE, cause]],
                "boot_card_strap": strap,
            },
        }
        (out / f"plan-{name}.json").write_text(json.dumps(plan, indent=1) + "\n")


def main(argv: list[str]) -> None:
    if len(argv) != 4:
        raise SystemExit(__doc__)
    build(Path(argv[1]).read_bytes(), Path(argv[2]).read_bytes(), Path(argv[3]))


if __name__ == "__main__":
    main(sys.argv)
