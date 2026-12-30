# How the installer works

Details about the Python installer. To just use it, see the [README](../README.md#with-the-installer).

## Features

- **Zero-Fuss Setup**: Automatically initializes a local Python virtual environment (`.venv`) and installs all required dependencies (`pyusb`, `pyserial`, `bkerler/edl`, etc.) with zero user intervention.
- **Double-Click Launchers**: Native one-click launchers for **Windows** (`run.bat`), **macOS** (`run.command`), and **Linux** (`run.sh`).
- **Automated EDL Transition**: Reboots sticks into Qualcomm 9008 EDL mode automatically via Fastboot (`fastboot oem reboot-edl`), ADB (`adb reboot edl`), or Linux SSH (`sudo systemctl reboot --reboot-argument=bootloader`), avoiding the need to dismantle casings, hold recovery buttons, or short EDL pins whenever possible. On Windows the installer can log in over SSH by itself, but that route ends in a bootloader that needs its own driver (USB `18D1:D00D`), so the button is still the reliable way. Over ADB it skips devices that report a chipset other than `msm8916` and stops if several could be the stick. It also stops if more than one device is in Fastboot mode, and asks you to confirm that the device is the stick, not a phone. Unplug your phones anyway.
- **Full eMMC Clone**: Dumps a complete 1:1 raw eMMC image (`full_emmc.bin`) into `backups/` for 100% brick-proof local recovery.
- **Dedicated `calibration/` Folder**: Automatically extracts your stick's unique cellular IMEI and radio calibration partitions (`modemst1`, `modemst2`, `fsg`, `fsc`, `persist`, `sec`) into the top-level `calibration/` directory. Also accepts user-provided partition dumps (`.bin` or `.img`).
- **Instant In-Place Calibration Injection (< 0.1s)**: Reads GPT offsets directly from the downloaded universal Linux image and writes your unique calibration data directly into the raw image on disk without slow multi-gigabyte file duplication.
- **Single-Step EDL Flashing**: Flashes the complete personalized system via `edl wf` and reboots the device with `edl reset`. A [fast flash](ufi003/README.md#fast-or-full-flash) that skips empty space is optional.
- **Automatic Network Discovery**: Automatically scans USB Ethernet and Wi-Fi to confirm Debian has booted and displays SSH login details.

## Flashing Process

```mermaid
flowchart TD
    A["Launch run.command / run.bat / run.sh"] --> B["Select Board:\n[1] UZ801  |  [2] HMUF02  |  [3] HM-MIFIB  |  [4] JZ08V51  |  [5] UFI003  |  [6] Custom image  |  [7] Create Release Image"]
    B -->|"[1-5] Supported Boards\nor [6] Custom image"| E{"Backup Original Partitions?"}
    B -->|"[7] Create Release Image"| R["Select target board [1-6]\nDump eMMC, strip calibration, & package dist/openstick-<board>-linux.zip"]
    E --> H["Choose Action:\n[1] Install Linux (Debian) [Recommended]\n[2] Restore Stock Backup\n[3] Exit"]
    H --> Q["UFI003 install only: setup questions\n(Wi-Fi, desktop, USB drive, PC internet, password)"]
    Q --> D["Automatic Transition to EDL Mode\n(via fastboot oem reboot-edl, adb, or SSH)"]
    D -->|"Backup"| F["Full dump -> backups/<board>_<ts>_<imei>/full_emmc.bin\n+ Slices calibration sidecars -> calibration/*.bin"]
    D -->|"Skip"| G["Use existing calibration/*.bin"]
    F --> I{"Board Type?"}
    G --> I
    I -->|"[1-5] Official Boards"| J["Download image from GitHub Releases\n(this fork first, then the original project)\nNone found: local dist/ package"]
    I -->|"[6] Custom image"| K["Prompt user for custom image path\n(.bin, .img, or .zip)"]
    J --> L["Inject calibration/*.bin into raw image in-place\nFlash (full or fast) & reboot ('edl reset')"]
    K --> L
    L --> M["Stick boots into Debian Linux!\nAuto-detects IP: ssh user@192.168.5.1 (Password: 1)"]
    M --> S["UFI003: the chosen setup runs unattended"]
```

## Manual Calibration Files (`calibration/`)

If you previously dumped your partitions using QFIL, Qualcomm EDL (`edl r`), or Android `dd`, simply drop your files into the `calibration/` folder before flashing:

- `modemst1.bin` (or `modemst1.img`)
- `modemst2.bin` (or `modemst2.img`)
- `fsg.bin` (or `fsg.img`)
- `fsc.bin` (or `fsc.img`)
- `persist.bin` (or `persist.img`)
- `sec.bin` (or `sec.img`)
- `modem.bin` (or `modem.img`, optional)

> [!WARNING]
> If you skip the backup, the installer reuses the files in `calibration/` (or takes them from your latest backup). They hold one stick's IMEI and radio calibration, so they **must come from the stick you are flashing**.

## UFI003 Local Image

The installer looks for a UFI003 image in this fork's [releases](https://github.com/theriseandfallofitall/openstick-installer/releases) and downloads it. If it finds none, or cannot reach GitHub, it uses `dist/openstick-ufi003-linux.zip`. To build that file yourself, before plugging in the stick:

```bash
python scripts/build_ufi003_image.py   # writes dist/openstick-ufi003-linux.zip
python main.py --board ufi003          # backup, then install
```

The script downloads the pinned [joe12801/openstick-debian](https://github.com/joe12801/openstick-debian) `v6.12.1-openstick` files, checks their SHA-256, and places them on the OpenStick partition table. That project's own flash script needs a stick that already has a `rootfs` partition, which factory Android does not have. Before flashing, the installer injects the stick's own calibration and grows `rootfs` to its real eMMC size.

Full background, verified hardware facts and a step-by-step backup/flash guide: [`docs/ufi003/README.md`](ufi003/README.md).

For UFI003 the installer also asks, before the backup and flash, whether to [join your Wi-Fi](ufi003/wifi.md), add a [light remote desktop](ufi003/desktop.md) or install [extras](ufi003/extras.md), then sets them up unattended. See [the setup](ufi003/README.md#7-set-it-up-optional-one-step). Later, `run.bat --setup` (`./run.sh --setup`) asks again and `--reset` undoes it.

## Custom Image Support

If you have another MSM8916 board or want to flash a custom Linux image:
1. Select **`[6] Custom image`** in the main menu (or run with `--custom-image <path>` or `--board custom`).
2. The installer will prompt you to create a stock partition backup (`backups/custom_<ts>_<imei>/full_emmc.bin`) and extract unique calibration partitions (`calibration/`).
3. When choosing **Install Linux**, the installer will ask for the path to your raw eMMC image (`.bin`, `.img`) or firmware archive (`.zip`).
4. Your unique cellular calibration partitions will be injected in-place and flashed via Qualcomm 9008 EDL mode.

## Maintainer Tools

### Sanitize Raw Image (`--sanitize-image`)

To prepare a universal image for distribution on GitHub Releases, dump a working stick (`edl rf full_emmc.bin`) and run:

```bash
python3 main.py --sanitize-image backups/uz801_dump/full_emmc.bin
```

This zeroes out `modemst1`, `modemst2`, `fsg`, `fsc`, `persist`, `sec`, `misc`, and `ssd` in-place, making the image safe to compress and share publicly without leaking personal IMEI or security keys.
