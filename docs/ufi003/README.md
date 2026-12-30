# UFI003 — OpenStick / Debian conversion

How this repo gained UFI003 support, and a step-by-step guide to repeat the backup +
flash on another UFI003 dongle. Written after a successful flash of a real unit on
2026-12-29 (Windows 11).

The UFI003 is a white "LTE 4G Wifi Dongle" with **`UFI003_MB_V02`** on the PCB. Inside it
is the same Qualcomm **MSM8916 (Snapdragon 410)**, 512 MB RAM, 4 GB eMMC as the other
boards this tool supports. It is software-compatible with the UFI001C.

| The stick | Its box |
|---|---|
| ![Closed stick, marked 4G LTE WIFI MODEM](../images/ufi003-closed.jpg) ![Back without its cover: label, SIM slot and the button's round hole](../images/ufi003-back.jpg) | <img src="../images/ufi003-box-front.jpg" alt="Box front: 3in1 LTE 4G USB modem with Wi-Fi hotspot" width="220"> <img src="../images/ufi003-box-back.jpg" alt="Box back with the specifications" width="190"> |

Sticks that look the same can hold another board, so check the name on the PCB.

**The easy way is the [web flasher](https://theriseandfallofitall.github.io/openstick-installer/)**, in Chrome or Edge. It asks the same setup questions, and the stick sets itself up at
its first start. The rest of this page is about the installer. How the page works: [web/README.md](../../web/README.md).

---

## Why UFI003 needs its own image

The original project's releases have no UFI003 image, so this fork builds one and puts it in its own
[releases](https://github.com/theriseandfallofitall/openstick-installer/releases). The installer and the web flasher both use it.
The community
[joe12801/openstick-debian](https://github.com/joe12801/openstick-debian) project ships a
UFI003 package, **but its own `flash.py` only writes `aboot`, `boot` and `rootfs` and keeps
the dongle's existing partition table.** That assumes the dongle already has an OpenStick
`rootfs` partition. A dongle with **factory Android has no `rootfs` partition** (see the
stock layout below), so that script would overwrite the bootloader and then fail — a likely
brick.

This repo instead builds **one full-disk raw image** (`full_emmc.bin`: protective MBR + GPT
+ all bootloaders + `boot` + `rootfs`, with the calibration slots left blank) and flashes the
whole eMMC in EDL mode, exactly like the other boards. The installer then:

1. takes a full backup of the dongle first,
2. injects the dongle's own calibration partitions into the image,
3. grows `rootfs` to the real eMMC size,
4. size-checks, writes with `edl wf`, reads back to verify, and resets.

## How the image is built

`scripts/build_ufi003_image.py` downloads the pinned joe12801 `v6.12.1-openstick` files,
verifies their SHA-256, lays the per-partition files onto the OpenStick partition table taken
from that project's `gpt_both0.bin`, grows `rootfs`, and writes
`dist/openstick-ufi003-linux.zip`. The image in the releases is made by the *Build UFI003 Image* workflow, which first adds the
desktop, the basic tools and the services for the first start (`scripts/add_packages_to_rootfs.sh`). You only need this to build
a plain image yourself:

```bash
python scripts/build_ufi003_image.py
```

| Source file | SHA-256 |
| --- | --- |
| `openstick-debian-13.8-6.12.1-ufi003.zip` | `28164dbb0409cb2c81569b89ac9c4d8cf968658c24b0957e6a19f0a09d842c1a` |
| `gpt_both0.bin` | `ffc7bd063be34a3e06f78d0c80eb86b38c5c00a80a86cbb628e0ca9064d7d28c` |

The resulting image's `rootfs` is PARTUUID `a7ab80e8-e9d1-e8cd-f157-93f69b1d141e` (the
kernel command line in `boot.img` roots on this), DTB
`msm8916-thwc-ufi001c.dtb`. A `grow-rootfs.service` resizes the filesystem to fill the
partition on first boot, so `rootfs` must be the **last** partition (p14) and be extended to
near the eMMC end — the installer does this per-dongle (`edl.expand_rootfs_to_device`).

## What changed in this repo (for reviewers)

- `openstick/devices.py` — added the `ufi003` board and aliases; new `expand_rootfs` flag.
- `openstick/edl.py` — `expand_rootfs_to_device()` grows the last partition (rootfs) to the
  stick's eMMC size and rewrites both GPT copies + CRCs.
- `main.py` — `handle_linux_install` fits the image to the stick before flashing when
  `expand_rootfs` is set.
- `scripts/build_ufi003_image.py` — the image builder (new).
- `tests/test_expand_rootfs.py` — tests for the resize/refit (new).
- `tests/test_dongle_scripts.py` — tests for the shell scripts that run on the dongle (new).
- `openstick/dongle_setup.py` and `scripts/dongle/` — the optional setup and reset (step 7).
- `openstick/adb.py` — on Windows, finds `adb`/`fastboot` in the Android Studio SDK folder
  when they are not on PATH, and skips devices that report another chipset.
- README + this folder.

---

## Verified hardware facts (the unit flashed on 2026-12-29)

![Board, button side, with the metal shield covers off](../images/ufi003-board-button-side.jpg)

The board name is at the top. The EDL button is at the top right, beside the SIM slot.

![Board, chip side, with the metal shield covers off](../images/ufi003-board-chip-side.jpg)

<img src="../images/ufi003-chips.jpg" alt="Close-up of the two main chips" width="420">

The processor is marked `QUALCOMM MSM8916`, the memory chip `SK hynix H9TP32A4GDCC`, and the power
chip on the button side `QUALCOMM PM8916`. Other batches may use other memory.

Read from stock Android over ADB (`adb shell getprop` / `/proc/partitions`):

- `ro.board.platform = msm8916`, `ro.product.model = msm8916_32_512`, Android 4.4.4.
- eMMC: **7 634 944 sectors** (3.91 GB) of 512 bytes.
- Stock Android GPT (27 partitions): `modem`(p1) `sbl1` `aboot` `rpm` `tz` `hyp` `modemst1`(p13)
  `modemst2`(p14) `misc` `fsc`(p16) `fsg`(p20) `sec`(p21) `boot`(p22) `system`(p23)
  `persist`(p24) `cache` `recovery` `userdata`(p27) and backups — **no `rootfs`**.
- Calibration backed up and re-injected: `fsc fsg modem modemst1 modemst2 persist sec`
  (these hold the unique IMEI and RF calibration — never flash someone else's copy).

---

## Step-by-step: back up and flash another UFI003 (Windows)

A factory restore and a full reflash starting from Android have been done on Windows.

Needs: Python 3.12, git, the Android SDK platform-tools, and
[Zadig](https://github.com/pbatard/libwdi/releases) once for the EDL USB driver.

1. **Build the image** (once): `python scripts/build_ufi003_image.py`.
2. **Identify the dongle.** Plug it in normally, wait ~60 s. `adb shell getprop
   ro.board.platform` should print `msm8916`. (Factory firmware exposes ADB.) Unplug phones
   first. Before rebooting a device in Fastboot mode, the installer asks whether it is the
   stick and not a phone.
3. **Enter EDL (9008) mode.** Unplug, **hold the button next to the SIM slot**
   ([photo](../images/ufi003-board-button-side.jpg)), plug back in.
   Windows shows `QHSUSB__BULK` under USB ID `05C6:9008` with no driver.
4. **Install the EDL driver (first time only).** Open Zadig → Options → *List All Devices* →
   pick `QHSUSB__BULK` → confirm the ID is `05C6 9008` → driver **WinUSB** → *Install Driver*.
   PyUSB/edl then sees it.
5. **Run the installer:** `run.bat --board ufi003` (or `python main.py --board ufi003`).
   It asks everything first (backup, action, fast or full flash, then the
   [setup questions](#7-set-it-up-optional-one-step)),
   so the backup, flash and setup need no more answers.
   - Say **yes** to the backup. It writes `backups/ufi003_<timestamp>/` (plus `_<imei>` if known) with `full_emmc.bin`
     (a full clone, ~3.9 GB) and a `calibration/` sidecar folder. The run stops if the backup
     does not verify.
   - Skipping the backup reuses saved calibration (`calibration/`, or your latest UFI003
     backup). **It must come from this same dongle**, so with a second dongle, take the backup.
   - **Copy that backup folder to another drive** — it is the only way back to factory, and it
     contains that dongle's unique modem data (do not share it).
   - Choose **Install Linux**. The installer fits the image to this dongle, injects its
     calibration, flashes, reads back to verify, and reboots.
   - Flashing and backup show a percentage bar with an estimated time left, and the check after a
     full flash counts its parts. On the test PC a full stock restore took about 22 minutes,
     menus and check included.
   - A failed install, setup or restore ends with an error code.
6. **After boot:** the dongle appears as a USB network adapter. `ssh user@192.168.5.1`
   (password `1` unless you chose another in setup; `sudo su` for root). Wi-Fi fallback SSID
   `Openstick` / `openstick`, or the name and password you chose for the hotspot. **Change any default password.** With a SIM in, check the modem with `mmcli -L` then
   `mmcli -m 0`.

### 7. Set it up (optional, one step)

The installer asks these before the backup and flash (UFI003 only), then does them unattended.
Each is optional; the setup step itself runs after every flash (see SSH keys below).

- [join your Wi-Fi network](wifi.md)
- give the dongle [its own hotspot](wifi.md#the-dongles-own-hotspot-when-your-wi-fi-is-not-there), with a name and password, for
  when that network is not there
- install a [light desktop](desktop.md)
- show a USB drive that opens it, and its name (up to 11 characters, capitals; default
  `OPENSTICK`)
- install [extras](extras.md): basic tools (default), security updates, a shared folder,
  Tailscale, a light browser
- use the dongle for this PC's internet over USB
- change the login password

Wi-Fi, hotspot, login and shared-folder passwords go to the dongle over SSH and are not saved on the PC.

On the dongle, package installs show progress bars; the full output is in
`/var/log/openstick-setup.log`. The setup and reset are made to finish even if the SSH
connection drops, and only one can run at a time. Ctrl-C on the PC does not stop the work on
the dongle: **leave it plugged in for 15 minutes** before unplugging it or starting again.

Right after flashing, the dongle still offers itself to the PC as an internet connection, so
**Windows may drop its own Wi-Fi until the setup has run.**

**On a dongle already running Linux:**

```bash
run.bat --setup          # Windows: asks the same questions
run.bat --reset          # Windows: undoes the setup, no reflash
./run.sh --setup         # Linux (macOS: ./run.command --setup)
./run.sh --reset
```

These need a git clone, with the dongle on USB. Both accept `--dry-run`. If your PC has an old SSH identity saved for the dongle, they ask
whether you flashed it, then remove it. If you changed the login password, SSH asks for it
twice. Answers are not remembered, so each question starts at its default. `--setup` without
the desktop leaves an existing USB drive as it is.

`--reset` asks first, then removes the desktop, the [extras](extras.md) and their packages, the
USB drive and saved Wi-Fi networks, turns the hotspot on under the name `Openstick` and sets the login password to `1`.
**This includes basic tools the setup installed, even if you use them yourself.** Packages that
something else now needs are kept. Your own files stay. As after flashing, Windows may then
drop its Wi-Fi. If you turned on automatic opening on a PC,
[turn it off there](desktop.md#open-automatically-optional-per-computer). The next setup gives the
dongle a new SSH identity again.

The dongle's clock is set from the PC. If a Wi-Fi join fails, the hotspot comes back on if it
was on; a dongle that was already on Wi-Fi goes back to that network. If a login password
change you asked for fails, the setup stops before joining Wi-Fi. If Wi-Fi, the desktop or an
extra fails, the rest still runs and the end says so.

**Internet over USB is off by default.** On a Windows 11 PC, a dongle that offered a gateway
made Windows disconnect its own Wi-Fi. With "no" the dongle gives the PC an address only.
Answer **yes** if you want to use it as a 4G modem over USB.

**SSH keys and machine id.** The UFI003 image is a public download, so it starts with the same
SSH host keys and machine id on every stick. Newly built images give each stick its own at first
start, before SSH starts (the new machine id is fully in use from the next start). Checked on one
real stick on 2026-12-30. Older images need the setup step: after every flash through the
installer it runs, even if you answer no to everything, and does the same. SSH then asks you to
trust the stick again. This needs an SSH client on the PC; if the step did not finish, run
`--setup`.

**If you flash an older image another way,** change both by hand, on the dongle, then restart it:

```bash
sudo sh -c 'rm -f /etc/ssh/ssh_host_* /etc/machine-id /var/lib/dbus/machine-id &&
  ssh-keygen -A && systemctl restart ssh && systemd-machine-id-setup &&
  cp /etc/machine-id /var/lib/dbus/machine-id'
```

If SSH then says the host key changed (also after a re-flash), run
`ssh-keygen -R 192.168.5.1` on the PC.

If Windows still drops its Wi-Fi, see
[Troubleshooting](../../README.md#windows-wi-fi-disconnects-when-the-dongle-is-plugged-in).

Tested from a Windows 11 PC: a full run from flash to desktop with every question asked first,
the unattended setup (Wi-Fi, desktop, USB drive with a custom
name), the Wi-Fi list on the PC, per-dongle SSH keys, changing the login password, the Samba
shared folder, installing Tailscale, a wrong Wi-Fi password (back to the previous network), an
install finishing after the connection was cut, a second run being refused meanwhile,
`--reset`, and everything returning after a restart.

TODO-VERIFY: a Linux PC or a Mac; using the dongle for the PC's internet; signing in to
Tailscale; the new machine id; the hotspot coming back after a failed join; background updates
waiting until the setup has finished.

### Fast or full flash

For both the Linux install and the stock restore the installer asks whether to do a fast flash.
The default is a full one. `--fast-flash` chooses fast without asking.

![Choosing a fast flash, and its progress bar](../images/installer-flash.png)

| | Full | Fast |
|---|---|---|
| Written, stock restore | 3909 MB | 784 MB (one real backup) |
| Written, Linux install | 3909 MB | 1587 MB (image with desktop) |
| Checked afterwards | the start and end of each partition | every written sector |
| Old data on the stick | overwritten | **can still be recovered** from the skipped space |

**Use a full flash before you sell or give away a stick.** After a fast one, old files, such as
saved Wi-Fi passwords, can remain in the space that was skipped.

A fast flash skips only space that is empty in the image and that the file system either marks
as free or does not reach, and only in `system`, `cache`, `userdata` and `rootfs`. Everything else, such as the boot chain,
modem and calibration, is written in full. If a check fails, the stick is not restarted and stays in
EDL mode, so you can flash again.

Tested from a Windows 11 PC on a real stick: a fast Linux install took 11 minutes (9 to write, 2 to
check), and the dongle started and set itself up. TODO-VERIFY: a fast stock restore.

### Recovery

- **Restore factory:** re-enter EDL and use the installer's *Restore Stock Backup* with the
  saved `full_emmc.bin`.
  Only a backup of the stock Android firmware is used, and never one known to be from another
  stick. If the installer cannot tell, it asks.
- **If it won't boot / no ADB:** the button beside the SIM slot held while plugging in is the
  EDL fallback, so the dongle can almost always be re-flashed.

## Credits

Partition images and GPT from
[joe12801/openstick-debian](https://github.com/joe12801/openstick-debian) (`v6.12.1-openstick`).
Full-disk packaging, calibration handling and per-dongle resize are this repo's.
