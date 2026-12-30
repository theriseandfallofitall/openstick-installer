# Troubleshooting

## Windows: `NotImplementedError: Operation not supported or unimplemented on this platform`
This happens when `edl.py` attempts to connect via PyUSB / `libusb`, but Windows has assigned the default serial driver (`Qualcomm HS-USB QDLoader 9008` / `qcser`) instead of a generic USB driver.

**Fix:**
1. Download [Zadig](https://zadig.akeo.ie/).
2. Run `zadig.exe` as Administrator.
3. Click **Options** -> **List All Devices**.
4. Select `QUSB_BULK` or `Qualcomm HS-USB QDLoader 9008` (`VID: 05C6, PID: 9008`).
5. Select **WinUSB** (or **libusb-win32**) in the target driver field and click **Replace Driver**.
6. Reconnect the stick and re-run `run.bat`.

## Windows: Fastboot `05C6:9091` Missing Driver
When using `adb reboot edl`, some sticks reboot into Fastboot bootloader mode (`05c6:9091` or `18d1:d00d`). If Windows does not have an Android bootloader driver installed, `fastboot devices` will remain empty.
- **Fix**: The simplest and most reliable method is hardware EDL: unplug the stick, hold down the physical recovery/reset button, and plug it into USB. This enters Qualcomm 9008 mode directly and bypasses all Fastboot driver issues.

## Windows: Wi-Fi disconnects when the dongle is plugged in
Windows 11 can drop Wi-Fi about 30 seconds after the dongle's USB network appears. The [UFI003 setup](ufi003/README.md#7-set-it-up-optional-one-step) avoids this by default. If it still happens, this optional change (PowerShell as Administrator) stopped it on the test PC:

```powershell
reg add "HKLM\SOFTWARE\Policies\Microsoft\Windows\WcmSvc\GroupPolicy" /v fMinimizeConnections /t REG_DWORD /d 0 /f
Set-NetIPInterface -InterfaceAlias "Wi-Fi" -InterfaceMetric 10   # your Wi-Fi adapter's name
```

To undo:

```powershell
reg delete "HKLM\SOFTWARE\Policies\Microsoft\Windows\WcmSvc\GroupPolicy" /v fMinimizeConnections /f
Set-NetIPInterface -InterfaceAlias "Wi-Fi" -AutomaticMetric Enabled
```

## Windows: Qualcomm Sahara `Mode detected: error`
If an EDL operation is interrupted or immediately after a full dump completes, the device remains executing the Firehose loader in RAM and will not respond to a new Sahara handshake.
- **Fix**: Unplug the stick from USB, hold down the reset button, and plug it back in to reboot into a fresh 9008 state.
