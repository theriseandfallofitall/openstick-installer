# Board notes

How to tell similar boards apart, and what is special about some of them. The list of supported boards is in the
[README](../README.md#supported-models). UFI003 has [its own guide](ufi003/README.md).

## Device Identification: UZ801 vs. HMUF02-V05 (`zbx002`)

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

## HM-MIFIB (`MF800`) and JZ08V51 Built-In Hardware & LCD Tools

- `battery`: Show battery capacity %, voltage, and USB/battery power status.
- `lcd-show <status|glosos|wave|on|off>` (or `lcd_ctl`): Control the 128×128 ST7735S color LCD and backlight (short-pressing the physical power button also toggles the screen).
- `lte`: Query SIM card state, operator, signal strength, and LTE IP.
- `usb-mode <status|gadget|host>`: Switch USB port between gadget (network) and host mode.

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
