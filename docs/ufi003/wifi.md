# UFI003: join an existing Wi-Fi network

The image starts as a hotspot (SSID `Openstick`, stick at `192.168.4.1`). The dongle has one
radio, so it is **either a hotspot or a Wi-Fi client**: joining a network turns the hotspot off.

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
