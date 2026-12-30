# UFI003: light remote desktop

An optional extra: a small desktop (IceWM under TigerVNC) running on the dongle, viewed in
the web browser of the computer it is plugged into. The PC needs no extra software.

It is small on purpose: the dongle has only about 373 MiB of usable RAM, **too little for a
modern web browser** on the dongle itself. You get a terminal and a file manager.

![The desktop with its start menu open](../images/desktop-menu.png)

## Install

The easy way is the [setup](README.md#7-set-it-up-optional-one-step): answer yes to the
desktop and the USB drive. In the [web flasher](https://theriseandfallofitall.github.io/openstick-installer/) both are
ticked already.

### By hand

The dongle needs internet access for this step: see [wifi.md](wifi.md), and fix the clock
first if `apt` complains. From the repo folder on your PC:

```bash
ssh user@192.168.5.1 rm -rf openstick-setup
scp -r scripts/dongle user@192.168.5.1:openstick-setup
ssh -t user@192.168.5.1 sudo sh openstick-setup/detached.sh desktop/setup.sh
```

Then turn on the launcher drive. USB networking drops for a few seconds while the computer
sees the dongle again:

```bash
ssh -t user@192.168.5.1 sudo systemctl enable --now openstick-usb-drive
```

Both come back by themselves after a reboot (tested with a Windows 11 PC; about 33 seconds).

## Open the desktop

The dongle now also shows a small read-only USB drive, named `OPENSTICK` unless you chose
another name in the setup. Double-click the
file for your computer (Windows does not auto-run anything from a USB drive):

| Computer | File |
| --- | --- |
| Windows | `Open Desktop (Windows).cmd` |
| macOS | `Open Desktop (Mac).command` |
| Linux | `open-desktop-linux.sh` |
| Any | `Open Desktop (any computer).html` |

Only the Windows launcher has been tested. macOS may block the `.command` file, and many
Linux file managers will not run a script from a USB drive; use the `.html` file then.

The launchers open `http://192.168.5.1:6080/vnc.html` with the password filled in.

## Open automatically (optional, per computer)

The drive cannot do this by itself: computers do not run programs from a USB drive on their
own, which protects you from malicious drives. So you turn it on once on each computer:

- **Windows:** double-click `Open automatically (Windows).cmd` and type `on`. No
  administrator rights needed. To stop, run it again and type `off`.
- **Linux:** in a terminal in the drive's folder, `sh open-automatically-linux.sh on`
  (`off` to stop).
- **macOS:** not provided.

The helper is copied to your user account and starts when you sign in. It finds the drive by
its content, so any drive name works. It runs nothing from
the drive: it reads the password and opens the dongle's fixed address.

The Windows helper is tested on Windows 11, including `off` and a USB reconnect.

TODO-VERIFY: the Linux helper has not been run.

## Look

A plain dark theme for the windows, menu, terminal and file manager, with one of five wallpapers.
Change it under **Wallpaper** in the start menu. The theme is flat colours, and IceWM's wallpaper
program ends after drawing, so neither keeps extra memory in use.

- The look is in `/etc/X11/icewm`. The menu shows a web browser only with the NetSurf
  extra. Files of your own in `~/.icewm` go before it.
- To add a wallpaper to the setup, put a PNG in `scripts/dongle/desktop/wallpapers/` and add it to
  `scripts/dongle/desktop/icewm/menu`.

## How it behaves

- The desktop starts when a viewer connects and stops 10 minutes after the last one
  disconnects. The next viewer starts a fresh one, so save your work first.
- The browser page answers over USB, and on [the dongle's own hotspot](wifi.md#the-dongles-own-hotspot-when-your-wi-fi-is-not-there)
  if you set that up. It does not answer on your Wi-Fi. It starts when you open it, so the first page takes a few seconds.
- The desktop is always 1280x720 and the browser scales it, which keeps it quick in large windows.
- IceWM's own menu has a reboot entry, which reboots the dongle.
- zram (compressed swap in RAM) is added because memory is tight.

## Password

`setup.sh` makes a random password for each dongle, kept in
`/etc/openstick-desktop/password`. **The launcher drive contains it**, so anyone who can
read that drive can open the desktop, as can anyone with the password of the dongle's own hotspot. The desktop runs as `user`, who can become root, so
also change the default login password (`passwd`).

## Turn it off

To remove the desktop and the rest of the setup, run `run.bat --reset` or `./run.sh --reset`
(see [the setup](README.md#7-set-it-up-optional-one-step)). To only switch it off,
on the dongle:

```bash
sudo systemctl disable --now openstick-usb-drive openstick-novnc.socket openstick-desktop-proxy.socket
sudo systemctl stop openstick-novnc openstick-desktop-proxy openstick-desktop
```

USB networking drops for a few seconds, then comes back without the drive.
