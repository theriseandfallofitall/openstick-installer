# OpenStick Installer

This tool turns a cheap 4G USB stick into a small Linux (Debian) computer. It works with sticks built on the Qualcomm Snapdragon 410 (MSM8916) chip.

These sticks are sold cheaply in southern Africa.

> [!WARNING]
> Flashing can break a stick for good. Make a backup first and keep it safe, on more than your computer if you can. It holds your stick's IMEI and radio data. Read the [disclaimer](#%EF%B8%8F-disclaimer--warning).

---

## Quick Start

There are two ways. Check your board in [Supported Models](#supported-models) first.

### In your browser

Open **<https://theriseandfallofitall.github.io/openstick-installer/>** in Chrome or Edge on a computer.

- For UFI003 sticks only.
- **New:** it has worked on one real stick, from Windows. Not tested from macOS or Linux.

### With the installer

This runs on Windows, macOS or Linux. You need [Python 3](https://www.python.org/downloads/). On Windows, tick **Add Python to PATH** when you install it.

1. Download [the installer ZIP](https://github.com/theriseandfallofitall/openstick-installer/archive/HEAD.zip).
2. Unzip it.
3. Start it:
   - **Windows:** double-click `run.bat`
   - **macOS:** double-click `run.command`
   - **Linux:** run `./run.sh` in a terminal
4. Follow the questions. Say yes to the backup.
5. Keep the `backups/` folder somewhere safe.

The first start installs what it needs by itself. It needs an internet connection.

If you use Git, you can clone instead:

```bash
git clone https://github.com/theriseandfallofitall/openstick-installer.git
cd openstick-installer
```

> [!NOTE]
> **Windows Users (EDL USB Driver)**: If Windows attaches a default serial COM port driver to the stick in Qualcomm 9008 EDL mode, Python's `libusb` will throw `NotImplementedError: Operation not supported`. To fix this, bind the generic **WinUSB** (or **libusb-win32**) driver with [Zadig](https://zadig.akeo.ie/):
> 1. Download and run **Zadig** as Administrator.
> 2. Go to **Options** -> check **List All Devices**.
> 3. Select **QUSB_BULK** or **Qualcomm HS-USB QDLoader 9008** (`VID: 05C6, PID: 9008`).
> 4. Choose **WinUSB** (or **libusb-win32**) and click **Replace Driver**.
> 5. Unplug and replug the stick, then re-run `run.bat`.

---

## Screenshots

| The installer | The optional desktop, in your browser |
|---|---|
| ![Start screen with the board menu](docs/images/installer-start.png) | ![Dark desktop with the OpenStick wallpaper](docs/images/desktop.png) ![Terminal and file manager](docs/images/desktop-apps.png) |

---

## Supported Models

- **UZ801** (`UZ801` / `UZ801-V3`) — Qualcomm MSM8916 4G LTE USB Modem Dongle
- **HMUF02** (`HMUF02` / `HMUF02-V05` / `zbx002` / `UF05`) — Qualcomm MSM8916 4G LTE Wi-Fi USB Modem Dongle
- **HM-MIFIB** (`HM-MIFIB` / `MF800`) — Qualcomm MSM8916 4G LTE Mobile Wi-Fi Router with Battery & 128×128 LCD
- **JZ08V51** (`JZ08V51` / `JZ08`) — Qualcomm MSM8916 4G LTE Mobile Wi-Fi Router with Battery & 128×128 ST7735S LCD (no image is published in the releases yet)
- **UFI003** (`UFI003_MB_V01` / `UFI003_MB_V02`) — Qualcomm MSM8916 4G LTE Wi-Fi USB Modem Dongle (see [UFI003](#ufi003-local-image) and its [photos](docs/ufi003/README.md))

### Device Identification: UZ801 vs. HMUF02-V05 (`zbx002`)

Many white 4G LTE USB dongles share identical casing, MSM8916 Snapdragon 410 SoC, 512 MB RAM, and 4 GB eMMC. When reading properties from stock Android over ADB (`adb shell getprop`):

| Property | UZ801 | HMUF02-V05 (`zbx002`) |
| --- | --- | --- |
| `ro.product.model` | `UZ801` | `UFI` |
| `ro.product.manufacturer` | `Qualcomm Technology` | `HiMI` |
| PCB Silkscreen | `UZ801_...` | `UF05 251208V05` / `zbx002` |
| Build Target | `msm8916_32_512-userdebug` | `msm8916_32_512-userdebug` |
| Target Profile | `uz801` | `hmuf02` |

> [!TIP]
> Notice that HMUF02 reports `ro.product.model = UFI`, **not** `HMUF02`. The reliable software differentiator is `ro.product.manufacturer = HiMI`. Stock firmware often has ADB enabled out of the box (no web toggle required).

---

## Features

- **Zero-Fuss Setup**: Automatically initializes a local Python virtual environment (`.venv`) and installs all required dependencies (`pyusb`, `pyserial`, `bkerler/edl`, etc.) with zero user intervention.
- **Double-Click Launchers**: Native one-click launchers for **Windows** (`run.bat`), **macOS** (`run.command`), and **Linux** (`run.sh`).
- **Automated EDL Transition**: Reboots sticks into Qualcomm 9008 EDL mode automatically via Fastboot (`fastboot oem reboot-edl`), ADB (`adb reboot edl`), or Linux SSH (`sudo systemctl reboot --reboot-argument=bootloader`), avoiding the need to dismantle casings, hold recovery buttons, or short EDL pins whenever possible. On Windows the installer can log in over SSH by itself, but that route ends in a bootloader that needs its own driver (USB `18D1:D00D`), so the button is still the reliable way. Over ADB it skips devices that report a chipset other than `msm8916` and stops if several could be the stick. It also stops if more than one device is in Fastboot mode, and asks you to confirm that the device is the stick, not a phone. Unplug your phones anyway.
- **Full eMMC Clone**: Dumps a complete 1:1 raw eMMC image (`full_emmc.bin`) into `backups/` for 100% brick-proof local recovery.
- **Dedicated `calibration/` Folder**: Automatically extracts your stick's unique cellular IMEI and radio calibration partitions (`modemst1`, `modemst2`, `fsg`, `fsc`, `persist`, `sec`) into the top-level `calibration/` directory. Also accepts user-provided partition dumps (`.bin` or `.img`).
- **Instant In-Place Calibration Injection (< 0.1s)**: Reads GPT offsets directly from the downloaded universal Linux image and writes your unique calibration data directly into the raw image on disk without slow multi-gigabyte file duplication.
- **Single-Step EDL Flashing**: Flashes the complete personalized system via `edl wf` and reboots the device with `edl reset`. A [fast flash](docs/ufi003/README.md#fast-or-full-flash) that skips empty space is optional.
- **Automatic Network Discovery**: Automatically scans USB Ethernet and Wi-Fi to confirm Debian has booted and displays SSH login details.

---

## ⚠️ Disclaimer & Warning

Flashing Linux or custom firmware onto your device is an inherently risky process that writes directly to low-level eMMC partitions via Qualcomm Emergency Download (9008 EDL) mode. While this installer takes extensive precautions (such as backing up raw partitions and unique cellular calibration data), there is always a risk of hardware damage, lost cellular connectivity, or permanent bricking.

The script authors and contributors assume **no responsibility or liability** for any bricked devices, lost data, hardware damage, or other outcomes resulting from using this software. Proceed entirely at your own risk.

---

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

---

## Directory Structure

```text
openstick-installer/
├── run.command              # macOS double-clickable launcher
├── run.bat                  # Windows double-clickable launcher
├── run.sh                   # Linux launcher (auto-attaches terminal emulator)
├── main.py                  # CLI entry point
├── requirements.txt         # Dependencies
├── backups/                 # Full raw eMMC dumps (backups/<board>_<timestamp>_<imei>/full_emmc.bin)
├── calibration/             # Dedicated folder for unique device calibration files (*.bin or *.img)
│   └── README.md
├── docs/                    # Board guides (docs/ufi003/) and pictures (docs/images/)
├── scripts/                 # Image builders and on-dongle extras (scripts/dongle/)
├── web/                     # Web flasher, see web/README.md
├── loaders/                 # Qualcomm Firehose programmers (prog_emmc_firehose_8916.mbn)
├── openstick/               # Core engine
│   ├── adb.py               # ADB management and reboot helper
│   ├── bootstrap.py         # Automatic .venv creation & dependency manager
│   ├── devices.py           # Supported device definitions
│   ├── dongle_setup.py      # Starts the optional on-dongle setup
│   ├── edl.py               # Qualcomm 9008 runner, GPT parser, sanitizer & flasher
│   ├── edl_fast_helper.py   # Fast flash: writes and checks many parts in one EDL session
│   ├── fast_flash.py        # Fast flash: finds the empty space to skip
│   ├── fastboot.py          # Fastboot detection and reboot to EDL
│   ├── network.py           # Post-flash network & SSH discovery
│   ├── releases.py          # GitHub Releases downloader
│   ├── style.py             # Terminal look: titles, colour, progress lines
│   └── ui.py                # User interface and prompts
└── tests/                   # Automated unit test suite
```

---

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

---

## Connecting to Your Linux Stick

Once the flashing process finishes and the device reboots:

![The success screen with the ways to connect](docs/images/installer-done.png)

1. **USB Network Adapter (CDC-ECM / RNDIS)**:
   - Stick IP: `192.168.5.1` (or `192.168.68.1`)
   - SSH Command: `ssh user@192.168.5.1`
   - Default Password: `1`
   - Root Privileges: `sudo su` (passwordless)
2. **Wi-Fi Access Point (Fallback)**:
   - SSID: `Openstick`
   - Password: `openstick`
   - Stick IP: `192.168.4.1`
   - SSH Command: `ssh user@192.168.4.1`
3. **HM-MIFIB (`MF800`) and JZ08V51 Built-In Hardware & LCD Tools**:
   - `battery`: Show battery capacity %, voltage, and USB/battery power status.
   - `lcd-show <status|glosos|wave|on|off>` (or `lcd_ctl`): Control the 128×128 ST7735S color LCD and backlight (short-pressing the physical power button also toggles the screen).
   - `lte`: Query SIM card state, operator, signal strength, and LTE IP.
   - `usb-mode <status|gadget|host>`: Switch USB port between gadget (network) and host mode.

---

## Troubleshooting

### Windows: `NotImplementedError: Operation not supported or unimplemented on this platform`
This happens when `edl.py` attempts to connect via PyUSB / `libusb`, but Windows has assigned the default serial driver (`Qualcomm HS-USB QDLoader 9008` / `qcser`) instead of a generic USB driver.

**Fix:**
1. Download [Zadig](https://zadig.akeo.ie/).
2. Run `zadig.exe` as Administrator.
3. Click **Options** -> **List All Devices**.
4. Select `QUSB_BULK` or `Qualcomm HS-USB QDLoader 9008` (`VID: 05C6, PID: 9008`).
5. Select **WinUSB** (or **libusb-win32**) in the target driver field and click **Replace Driver**.
6. Reconnect the stick and re-run `run.bat`.

### Windows: Fastboot `05C6:9091` Missing Driver
When using `adb reboot edl`, some sticks reboot into Fastboot bootloader mode (`05c6:9091` or `18d1:d00d`). If Windows does not have an Android bootloader driver installed, `fastboot devices` will remain empty.
- **Fix**: The simplest and most reliable method is hardware EDL: unplug the stick, hold down the physical recovery/reset button, and plug it into USB. This enters Qualcomm 9008 mode directly and bypasses all Fastboot driver issues.

### Windows: Wi-Fi disconnects when the dongle is plugged in
Windows 11 can drop Wi-Fi about 30 seconds after the dongle's USB network appears. The [UFI003 setup](docs/ufi003/README.md#7-set-it-up-optional-one-step) avoids this by default. If it still happens, this optional change (PowerShell as Administrator) stopped it on the test PC:

```powershell
reg add "HKLM\SOFTWARE\Policies\Microsoft\Windows\WcmSvc\GroupPolicy" /v fMinimizeConnections /t REG_DWORD /d 0 /f
Set-NetIPInterface -InterfaceAlias "Wi-Fi" -InterfaceMetric 10   # your Wi-Fi adapter's name
```

To undo:

```powershell
reg delete "HKLM\SOFTWARE\Policies\Microsoft\Windows\WcmSvc\GroupPolicy" /v fMinimizeConnections /f
Set-NetIPInterface -InterfaceAlias "Wi-Fi" -AutomaticMetric Enabled
```

### Windows: Qualcomm Sahara `Mode detected: error`
If an EDL operation is interrupted or immediately after a full dump completes, the device remains executing the Firehose loader in RAM and will not respond to a new Sahara handshake.
- **Fix**: Unplug the stick from USB, hold down the reset button, and plug it back in to reboot into a fresh 9008 state.

---

## HMUF02-V05 (`zbx002`) Hardware Quirks & Debian Post-Install

1. **No RTC Clock Skew (`apt` signature verification failure)**:
   The dongle has no real-time clock (RTC) battery, causing its clock to initialize in 1970 or weeks in the past. On first boot, `apt-get update` may fail with:
   ```text
   Sub-process /usr/bin/sqv returned an error code (1) ... Verifying signature: Not live until ...
   ```
   **Fix**: Set the current UTC date and time manually or connect to Wi-Fi/NTP:
   ```bash
   sudo date -u -s "2026-11-18 12:00:00"
   sudo apt-get update
   ```

2. **Safe Shutdown: Use `halt`, not `poweroff`**:
   Because the stick is bus-powered, running `systemctl poweroff` instructs the PMIC to cut power, but continuous USB 5V VBUS causes the SoC to reboot ~15 seconds later. If you unplug the stick after `poweroff`, you risk pulling the stick while Debian is booting with a read-write filesystem.
   - **Always run `sudo systemctl halt`** to cleanly unmount filesystems and halt the SoC before unplugging.

3. **LED Sysfs Inversion & State Service**:
   - Physical LEDs are connected to GPIO 71 (Green), GPIO 72 (Red), GPIO 73 (Blue). Shipped `/usr/local/bin/led-test` verifies this routing.
   - In the device tree, labels are semantically inverted: `green:wlan` actually maps to the mobile cellular network (WAN), and `blue:wan` maps to WiFi (WLAN).
   - Shipped Debian images do not auto-drive LEDs by default. You can deploy a systemd service that monitors NetworkManager device states to drive steady red for power, blue for WiFi AP, and green for 4G LTE.

---

## UFI003 Local Image

The installer looks for a UFI003 image in this fork's [releases](https://github.com/theriseandfallofitall/openstick-installer/releases) and downloads it. If it finds none, or cannot reach GitHub, it uses `dist/openstick-ufi003-linux.zip`. To build that file yourself, before plugging in the stick:

```bash
python scripts/build_ufi003_image.py   # writes dist/openstick-ufi003-linux.zip
python main.py --board ufi003          # backup, then install
```

The script downloads the pinned [joe12801/openstick-debian](https://github.com/joe12801/openstick-debian) `v6.12.1-openstick` files, checks their SHA-256, and places them on the OpenStick partition table. That project's own flash script needs a stick that already has a `rootfs` partition, which factory Android does not have. Before flashing, the installer injects the stick's own calibration and grows `rootfs` to its real eMMC size.

Full background, verified hardware facts and a step-by-step backup/flash guide: [`docs/ufi003/README.md`](docs/ufi003/README.md).

For UFI003 the installer also asks, before the backup and flash, whether to [join your Wi-Fi](docs/ufi003/wifi.md), add a [light remote desktop](docs/ufi003/desktop.md) or install [extras](docs/ufi003/extras.md), then sets them up unattended. See [the setup](docs/ufi003/README.md#7-set-it-up-optional-one-step). Later, `run.bat --setup` (`./run.sh --setup`) asks again and `--reset` undoes it.

---

## Custom Image Support

If you have another MSM8916 board or want to flash a custom Linux image:
1. Select **`[6] Custom image`** in the main menu (or run with `--custom-image <path>` or `--board custom`).
2. The installer will prompt you to create a stock partition backup (`backups/custom_<ts>_<imei>/full_emmc.bin`) and extract unique calibration partitions (`calibration/`).
3. When choosing **Install Linux**, the installer will ask for the path to your raw eMMC image (`.bin`, `.img`) or firmware archive (`.zip`).
4. Your unique cellular calibration partitions will be injected in-place and flashed via Qualcomm 9008 EDL mode.

---

## Maintainer Tools

### Sanitize Raw Image (`--sanitize-image`)

To prepare a universal image for distribution on GitHub Releases, dump a working stick (`edl rf full_emmc.bin`) and run:

```bash
python3 main.py --sanitize-image backups/uz801_dump/full_emmc.bin
```

This zeroes out `modemst1`, `modemst2`, `fsg`, `fsc`, `persist`, `sec`, `misc`, and `ssd` in-place, making the image safe to compress and share publicly without leaking personal IMEI or security keys.

---

## Credits

This is a fork by **TRAFOIA** ([@theriseandfallofitall](https://github.com/theriseandfallofitall)) of [Basistiy/openstick-installer](https://github.com/Basistiy/openstick-installer).

**Contributors**

- [Evgeny Basistiy](https://github.com/Basistiy): original author and maintainer.
- [egor-denysenko](https://github.com/egor-denysenko): safer backup checks and clean EDL shutdown.
- [crxssrazr93](https://github.com/crxssrazr93): image size check and read-back after flashing.
- [TRAFOIA](https://github.com/theriseandfallofitall): UFI003 support, optional dongle setup, desktop, fast flash and the terminal look. Written with Claude (Anthropic). The wallpapers were made with Codex (OpenAI).

**Projects it builds on**

| Project | Used for | Licence |
|---|---|---|
| [bkerler/edl](https://github.com/bkerler/edl) by B. Kerler | Talking to the stick in EDL mode. Downloaded on first run, not included here | GPL-3.0 |
| [bkerler/Loaders](https://github.com/bkerler/Loaders), [hoplik/Firehose-Finder](https://github.com/hoplik/Firehose-Finder) | Sources for the Firehose loader, which is Qualcomm's | See each project |
| [joe12801/openstick-debian](https://github.com/joe12801/openstick-debian) | UFI003 Debian image, itself based on the community's OpenStick-Builder images | None stated |
| [OpenStick](https://github.com/OpenStick/OpenStick) | The original work on Debian for MSM8916 sticks | None stated |
| [Debian](https://www.debian.org/) | The system, and the packages the setup installs, such as IceWM, TigerVNC, noVNC, PCManFM, NetSurf and Samba | Each package's own |
| [Tailscale](https://tailscale.com/) | Optional remote access, from Tailscale's own package source | BSD-3-Clause |

## Licence

The installer is under the [MIT License](LICENSE), copyright Evgeny Basistiy. Projects above keep their own licences.
