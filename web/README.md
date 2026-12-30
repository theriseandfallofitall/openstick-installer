# Web flasher

A page that backs up and flashes a UFI003 stick from Chrome or Edge, over WebUSB. Plain JavaScript, with no
packages and no build tools.

| File | Does |
| --- | --- |
| `index.html`, `style.css`, `app.js` | The page |
| `lib/flasher.js` | The whole job: connect, back up, flash, check |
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
the page ran from start to end in Chrome with the pretend stick. **Not tested yet: a real stick**, macOS and Linux.

Space after the end of the image is not overwritten, so old data there can still be recovered.
