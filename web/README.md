# Web flasher

A page that backs up and flashes a UFI003 stick from Chrome or Edge, over WebUSB. Plain JavaScript, with no
packages and no build tools.

| File | Does |
| --- | --- |
| `index.html`, `style.css`, `app.js` | The page |
| `lib/flasher.js` | The whole job: connect, back up, flash, check |
| `lib/setup.js` | The setup answers for the stick's first start |
| `lib/freespace.js` | Finds free space in a full backup, for a fast flash |
| `lib/usb.js`, `lib/sahara.js`, `lib/firehose.js` | Talking to the stick |
| `lib/partitions.js`, `lib/zip.js` | Partition tables and zip files |

Try it on this computer, then open <http://127.0.0.1:8000>:

```bash
python scripts/build_web.py --image dist/openstick-ufi003-linux.zip
python -m http.server 8000 --bind 127.0.0.1 --directory dist/web
```

Test it, with a pretend stick: `node --test tests/web/*.test.js`

The *Publish Web Flasher* workflow puts it on GitHub Pages with the newest image from the releases.

**How it protects the stick.** The modem data is read from the stick, or from a backup, and written into the image.
The partition table is cleared first and written last, after everything else has been read back and compared. A flash that
stopped halfway therefore leaves no table, and the page then asks for the backup.

A backup from another stick cannot replace this stick's own modem data: if that is still readable, it has to be saved first and
is kept. After a flash that stopped halfway, the page knows the right backup by a hash it kept in the browser. In another browser
it can only ask.

**Tested:** on 2026-12-30 it made the same bytes as the Python installer from the real image and a real stick's modem data, and
it installed Linux on one UFI003_MB_V02 from Chrome on Windows 11, in under 15 minutes: the stick booted with its own IMEI and its
own SSH keys. The same day
the stick also set itself up from the answers on the page: Wi-Fi, desktop and USB drive, with no failed services and the answers
erased. **Not tested yet on a real stick:** the other extras, "Only change the settings", macOS, Linux, the full backup and putting
the original system back.

**What the real stick showed.** Its loader takes 16 KB at a time and reads at about 12 MB/s. Right after the loader starts, it can
miss the first message, so the page opens the connection again and repeats its settings.

**Setup.** The answers of step 4 go to sector 2048, which no partition uses. `openstick-web-setup` on the stick reads them at the
next start, runs the installer's own `setup-on-dongle.sh` and erases them. Until then the passwords are readable on the stick, so a
full backup made in between has them too. An image that can do this carries the word `OPENSTICK-SETUP-READY-2` in that sector.
The page refuses the hotspot answers for an older image. The differences from the installer: the browser cannot list the Wi-Fi networks, a backup
of the modem data cannot be skipped, and there is no `--reset`.

**Fast flash.** It leaves out free space, as the installer does, and old data there can still be recovered. The list for the Linux
image is made by `build_web.py`; for a full backup the page reads the file systems itself. Without it, the whole stick is
overwritten.
