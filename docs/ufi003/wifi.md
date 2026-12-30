# UFI003: join an existing Wi-Fi network

The image starts as a hotspot (SSID `Openstick`, stick at `192.168.4.1`). The dongle has one
radio, so it is **either a hotspot or a Wi-Fi client**: joining a network turns the hotspot off. The setup can give the
dongle [its own hotspot](#the-dongles-own-hotspot-when-your-wi-fi-is-not-there) for when that network is not there.

Run all of this over USB (`192.168.5.1`), which keeps working in both modes.

## Join a network

The easy way is the [setup](README.md#7-set-it-up-optional-one-step): answer yes to Wi-Fi.
The [web flasher](https://theriseandfallofitall.github.io/openstick-installer/) asks for it too, but there you type the name.
You pick the network by number from a list the PC makes, or `0` to type a name. The dongle
needs a 2.4 GHz network. On Windows, nearby networks are listed only with Location turned on;
otherwise the list shows the networks your PC has saved, the connected one first.

If joining fails during the setup and the hotspot was on, it comes back on (TODO-VERIFY). If
the dongle was already on Wi-Fi, it goes back to that network. Run `--setup` to try again.

By hand, from the repo folder on your PC:

```bash
ssh user@192.168.5.1 rm -rf openstick-setup
scp -r scripts/dongle user@192.168.5.1:openstick-setup
ssh -t user@192.168.5.1 sudo sh openstick-setup/wifi-client.sh
```

The script turns the hotspot off and lists the networks the dongle can see. Pick one by
number, or `0` to type a name (hidden network), then type the password at a hidden prompt. If
joining fails it asks again; press Enter at the number prompt to stop. It is safe to run again,
for example to join another network. It reloads NetworkManager rather than restarting it,
because a restart cut the USB SSH session.

Wi-Fi reconnects by itself after a reboot. Joining also turns off Wi-Fi power saving, which uses a
little more power: on a real dongle, answers from the router took 200 to 300 ms with it and 2 to 4 ms
without.

TODO-VERIFY: the dongle's own numbered list (the by-hand script).

## Back to the hotspot

```bash
ssh -t user@192.168.5.1 sudo sh openstick-setup/wifi-hotspot.sh
```

The script is there after the setup or the copy above.

## The dongle's own hotspot, when your Wi-Fi is not there

The [setup](README.md#7-set-it-up-optional-one-step) asks for a name (default `OpenStick`) and a password of 8 or more
characters, not `openstick`.

> [!WARNING]
> **Anyone with the hotspot password controls the dongle.** Its page opens the desktop without another password, and the
> desktop's user can become root.

**When it starts.** After about 90 seconds with no computer on USB, no Wi-Fi network and no SSH session, plus the time the
dongle needs to start. So plug it into a charger or power bank and give it a few minutes.

**What you see.** Join it with a phone or laptop and a page opens by itself. If it does not, go to `http://192.168.4.1`. The
page has:

- a link to the [desktop](desktop.md), if the desktop was installed
- the SSH command, `ssh user@192.168.4.1`
- a form to join another Wi-Fi network. This hotspot then turns off. If joining fails, it comes back after a few minutes,
  and the page says why.

There is **no internet** through this hotspot: every name leads to the page. A phone may then prefer mobile data, so you may
have to choose "use this network as is".

**Looking for your Wi-Fi.** The dongle has one radio, so about every 10 minutes it turns the hotspot off to try the usual
network, and the hotspot is gone for about two minutes. It stays on while you use it: an SSH or desktop session is open, or
the page was opened in the last 10 minutes.

**If you did not choose a Wi-Fi network,** the ordinary hotspot stays on all the time, with your name and password. The page
is at `http://192.168.4.1` but does not open by itself.

**Change or remove it.** To change the name or password, run `--setup` again. Answering no to the hotspot there leaves an
existing one as it is. [`--reset`](README.md#7-set-it-up-optional-one-step) removes it and restores the name `Openstick`.
To only turn it off, on the dongle:

```bash
sudo systemctl disable --now openstick-rescue
```

**Logs and files.** `journalctl -u openstick-rescue` shows the log.

| On the dongle | What it is |
|---|---|
| `/usr/local/lib/openstick-rescue/` | The program, and copies of the two Wi-Fi scripts |
| `/etc/systemd/system/openstick-rescue.service` | The service that runs it |
| `/etc/hostapd/hostapd.conf` | The hotspot's name and password |
| `/etc/openstick-rescue/hostapd.conf.original` | That file as it was, for `--reset` |

Tested on a real stick made to believe that it had no computer and no Wi-Fi: the hotspot started by itself after 106 seconds,
its page and the desktop answered, and after a failed join the stick went back to its usual Wi-Fi. TODO-VERIFY: joining the
hotspot with a real phone, and a stick on a real charger.

## Fix the clock before `apt`

The dongle has no clock battery, so it can be months behind. `apt-get update` then fails with
`Not live until` signature errors. The setup sets the clock from your PC. Otherwise,
time normally syncs once the dongle has internet:

```bash
timedatectl                       # check the date and "System clock synchronized"
```

If it is still wrong, set it by hand to the current **UTC** time and restart time sync:

```bash
sudo date -u -s "YYYY-MM-DD HH:MM:SS"
sudo systemctl restart systemd-timesyncd
```

## What the script changes

- Disables `hostapd.service` and `dnsmasq-hotspot.service`.
- Stops the NetworkManager `hotspot` profile connecting on its own.
- Moves `/etc/systemd/network/10-wlan0.network` and
  `/etc/NetworkManager/conf.d/99-unmanage-wlan0.conf` to `/root/hotspot-backup/`, so
  NetworkManager manages `wlan0`.

`wifi-hotspot.sh` puts all of this back. It also adds `except-interface=lo` to
`/etc/dnsmasq.d/hotspot.conf`, and logs to `/var/log/wifi-hotspot.log`.
