# UFI003: optional extras

The [setup](README.md#7-set-it-up-optional-one-step), before a flash or with `--setup`, asks
which extras to install. Type numbers with spaces between; Enter installs the basic tools, `0`
installs none. The dongle needs internet access (Wi-Fi or a SIM with data).

The packages for the desktop and all chosen extras are downloaded and installed in one go. If that
fails, each part is installed by itself, so one bad package does not stop the others. Tailscale is
a second, small install, because it has its own package source. Measured on a
dongle: desktop, basic tools and NetSurf (234 packages, 160 MB) took 6 min 41 s, of which 1 min was
downloading and 4 min 49 s installing.

Basic tools, security updates, NetSurf, Samba and Tailscale have been installed on hardware.
**TODO-VERIFY: signing in to Tailscale.**

| Extra | What you get |
| --- | --- |
| Basic tools (default) | `htop`, `tmux`, `git`, `curl`, `nano`, `rsync` |
| Automatic security updates | `unattended-upgrades`, run daily; a shutdown does not wait for a running update |
| Shared folder (Samba) | `/home/user/Shared` on your network |
| Tailscale | reach the dongle from anywhere (needs an account) |
| NetSurf | a light web browser; offered only with the [desktop](desktop.md) |

## Shared folder

Open `\\<dongle address>\Shared` (Windows) or `smb://<dongle address>/Shared` (macOS, Linux).
The user name is `user`; the password is the one the setup asks you for. It is separate from
the login password. Only `Shared` is offered; home folders are not shared.

Only home network addresses (`172.16-31.x`, `192.168.x`) and the Wi-Fi network the dongle is on
during setup are allowed. `10.x` is otherwise left out, because mobile carriers use it too. Tailscale addresses
are not on the list, so the folder cannot be opened over Tailscale. These address limits apply
to every Samba share on the dongle, including ones you add.

## Tailscale

This adds Tailscale's own package source to the dongle. It is off until you sign in, which saves
21 MB of memory. On the dongle:

```bash
sudo systemctl enable --now tailscaled && sudo tailscale up
```

## Removing them

`run.bat --reset` or `./run.sh --reset` removes the extras and the packages the setup
installed, along with [the rest of the setup](README.md#7-set-it-up-optional-one-step).

- This includes the basic tools, if the setup installed them, even if you use them yourself.
- Packages that something else now needs are kept.
- Files in `/home/user/Shared` stay.

## Having them in the image

`scripts/add_packages_to_rootfs.sh` puts the desktop's packages and the basic tools in the image, so
the setup downloads nothing for them. It needs Linux; the GitHub workflow *Build UFI003 Image*
(`.github/workflows/ufi003-image.yml`) runs it and adds the image to a pre-release. Put its
`openstick-ufi003-linux.zip` in `dist/` to flash it. `--reset` keeps packages that came with the image.

An image built this way has been flashed and set up on a real dongle.
