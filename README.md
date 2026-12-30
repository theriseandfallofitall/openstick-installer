<p align="center">
  <img src="docs/images/banner.webp" alt="OpenStick: Debian Linux on a cheap 4G USB stick" width="100%">
</p>

<p align="center">
  <a href="https://theriseandfallofitall.github.io/openstick-installer/"><img src="docs/images/button-web-flasher.svg" alt="Open the web flasher" width="760"></a>
</p>

<h1 align="center">OpenStick Installer</h1>

<p align="center">
  Turn a cheap 4G USB stick into a small Linux computer, from your web browser.<br>
  The sticks are easy to find in southern Africa.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-0b6e4f" alt="Licence: MIT"></a>
  <a href="https://github.com/theriseandfallofitall/openstick-installer/actions/workflows/tests.yml"><img src="https://github.com/theriseandfallofitall/openstick-installer/actions/workflows/tests.yml/badge.svg" alt="Test results"></a>
</p>

## Quick Start

### In your browser

You need a **UFI003** stick, and **Chrome** or **Edge** on a computer. Open the
[web flasher](https://theriseandfallofitall.github.io/openstick-installer/) and it guides you through this:

1. **Check your stick.** Slide the cover off. The board [must say UFI003_MB](#check-your-stick-first).
2. **Plug it in with its button held,** and save a backup.
3. **Choose what you want and install.** Pick a desktop, your Wi-Fi and a new password. The stick sets itself up the first
   time it starts.

Flashing takes about half an hour, or about 10 minutes with a fast flash. On Windows you install [one driver](docs/troubleshooting.md) first, and the page shows you how.

> [!WARNING]
> Flashing can break a stick for good. Make a backup first and keep it safe, on more than your computer if you can. It holds
> your stick's IMEI and radio data, so do not share it. Read the [disclaimer](#%EF%B8%8F-disclaimer--warning).

> [!NOTE]
> The web flasher is **new**: it has worked on one real stick, from Windows. Not tested from macOS or Linux.
> For another board, or if you prefer a program, use [the installer](#with-the-installer).

## Screenshots

This is the optional desktop. It runs on the stick, and you see it in your computer's browser.

<p align="center">
  <img src="docs/images/desktop-apps.png" alt="The desktop with a system monitor and the file manager open" width="100%">
</p>
<p align="center">
  <img src="docs/images/desktop.png" alt="The empty dark desktop with the OpenStick wallpaper" width="49%">
  <img src="docs/images/desktop-menu.png" alt="The desktop with its start menu open" width="49%">
</p>

## Check your stick first

<p align="center">
  <img src="docs/images/ufi003-find-the-button.jpg" alt="The circuit board. The name UFI003_MB_V02 is at the top, and the button is at the top right, beside the SIM slot" width="100%">
</p>

Sticks that look the same outside can hold another board, and the wrong image will break them. The stick here is a white
["4G LTE WIFI MODEM"](docs/images/ufi003-closed.jpg). There are more photos in the [UFI003 guide](docs/ufi003/README.md).

## What you get

- **Debian Linux** that you control, with SSH and `sudo`.
- **Its own Wi-Fi:** join your network, or use the stick's hotspot.
- **Reachable away from home:** with no computer and no Wi-Fi, it can start
  [its own hotspot](docs/ufi003/wifi.md#the-dongles-own-hotspot-when-your-wi-fi-is-not-there) (UFI003).
- **Its own modem data:** the stick's IMEI and radio settings are put back when you flash.
- **A [light desktop](docs/ufi003/desktop.md)** in your browser, if you want it: a terminal and a file manager.
- **[Extras](docs/ufi003/extras.md)** to choose from in the installer's setup: basic tools, security updates, a shared folder,
  Tailscale and a light web browser.
- **A way back:** with a full backup you can put the original system back.

The choices for desktop, Wi-Fi and extras are for UFI003. It is a small computer: a Snapdragon 410 chip, 512 MB of memory and 4 GB of storage. That is too little for a modern web
browser on the stick itself.

## With the installer

This works with all the [supported models](#supported-models), and runs on Windows, macOS or Linux. You need
[Python 3](https://www.python.org/downloads/). On Windows, tick **Add Python to PATH** when you install it.

1. Download [the installer ZIP](https://github.com/theriseandfallofitall/openstick-installer/archive/HEAD.zip).
2. Unzip it.
3. Start it:
   - **Windows:** double-click `run.bat`
   - **macOS:** double-click `run.command`
   - **Linux:** run `./run.sh` in a terminal
4. Follow the questions. Say yes to the backup.
5. Keep the `backups/` folder somewhere safe.

The first start installs what it needs by itself. It needs an internet connection. On Windows, the stick also needs
[a USB driver](docs/troubleshooting.md), once.

<p align="center">
  <img src="docs/images/installer-start.png" alt="The installer's start screen with the board menu" width="49%" align="top">
  <img src="docs/images/installer-flash.png" alt="The installer flashing a stick, with a progress bar" width="49%" align="top">
</p>

If you use Git, you can clone instead:

```bash
git clone https://github.com/theriseandfallofitall/openstick-installer.git
cd openstick-installer
```

## Supported Models

All of them use the Qualcomm Snapdragon 410 (MSM8916) chip. The web flasher is for UFI003 only.

- **UZ801** (`UZ801` / `UZ801-V3`) — Qualcomm MSM8916 4G LTE USB Modem Dongle
- **HMUF02** (`HMUF02` / `HMUF02-V05` / `zbx002` / `UF05`) — Qualcomm MSM8916 4G LTE Wi-Fi USB Modem Dongle
- **HM-MIFIB** (`HM-MIFIB` / `MF800`) — Qualcomm MSM8916 4G LTE Mobile Wi-Fi Router with Battery & 128×128 LCD
- **JZ08V51** (`JZ08V51` / `JZ08`) — Qualcomm MSM8916 4G LTE Mobile Wi-Fi Router with Battery & 128×128 ST7735S LCD (no image is published in the releases yet)
- **UFI003** (`UFI003_MB_V01` / `UFI003_MB_V02`) — Qualcomm MSM8916 4G LTE Wi-Fi USB Modem Dongle (see [UFI003](docs/how-it-works.md#ufi003-local-image) and its [photos](docs/ufi003/README.md))

Not sure which one you have? See [how to tell UZ801 and HMUF02 apart](docs/boards.md). For any other MSM8916 board, there is
[custom image support](docs/how-it-works.md#custom-image-support).

## Connecting to Your Linux Stick

Once the flashing process finishes and the device reboots:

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
   - If you set up [the stick's own hotspot](docs/ufi003/wifi.md#the-dongles-own-hotspot-when-your-wi-fi-is-not-there), use the name
     and password you chose instead.

**Everyone knows these passwords, so change both** if you did not choose your own during the setup.

![The installer's success screen with the ways to connect](docs/images/installer-done.png)

HM-MIFIB and JZ08V51 also have [battery, screen and modem commands](docs/boards.md#hm-mifib-mf800-and-jz08v51-built-in-hardware--lcd-tools).

## Troubleshooting

[Troubleshooting](docs/troubleshooting.md) covers the Windows USB driver, Fastboot, and a stick that stops answering.

### Windows: Wi-Fi disconnects when the dongle is plugged in

Windows 11 can drop Wi-Fi about 30 seconds after the stick's USB network appears.
[Here is the fix](docs/troubleshooting.md#windows-wi-fi-disconnects-when-the-dongle-is-plugged-in).

## ⚠️ Disclaimer & Warning

Flashing Linux or custom firmware onto your device is an inherently risky process that writes directly to low-level eMMC partitions via Qualcomm Emergency Download (9008 EDL) mode. While this installer takes extensive precautions (such as backing up raw partitions and unique cellular calibration data), there is always a risk of hardware damage, lost cellular connectivity, or permanent bricking.

The script authors and contributors assume **no responsibility or liability** for any bricked devices, lost data, hardware damage, or other outcomes resulting from using this software. Proceed entirely at your own risk.

## Learn more

| Page | What is in it |
|---|---|
| [UFI003 guide](docs/ufi003/README.md) | Photos, hardware facts, backup and flashing step by step, the setup |
| [Wi-Fi](docs/ufi003/wifi.md), [desktop](docs/ufi003/desktop.md), [extras](docs/ufi003/extras.md) | Each part of the UFI003 setup |
| [How the installer works](docs/how-it-works.md) | Features, flashing process, calibration files, custom images, maintainer tools |
| [Board notes](docs/boards.md) | Telling boards apart, HMUF02 quirks, screen commands |
| [Troubleshooting](docs/troubleshooting.md) | Windows driver and connection problems |
| [Web flasher](web/README.md) | How the page works and what has been tested |

### Directory Structure

<details>
<summary>Show the files in this repository</summary>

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
├── docs/                    # Guides and pictures
│   ├── boards.md            # Telling boards apart, and board quirks
│   ├── how-it-works.md      # Installer features, flashing process, custom images
│   ├── troubleshooting.md   # Windows driver and connection problems
│   ├── ufi003/              # UFI003 guide, Wi-Fi, desktop and extras
│   └── images/              # Photos and screenshots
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

</details>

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
