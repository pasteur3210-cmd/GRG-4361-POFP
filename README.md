# Cycle V1.3 — GitHub Actions baseline

This package preserves the user's uploaded `cycle_v1.3.py` source without functional modifications. It adds GitHub Actions CI to build a Windows executable.

## GitHub upload
Upload all files and the `.github/workflows/build-windows.yml` folder into the root of a GitHub repository. Do **not** upload the original `dist` folder or old executable.

## Build
Go to **Actions > Build Windows EXE > Run workflow** (or push a commit). Download the artifact named `Cycle_V1.3` after it succeeds; it contains `Cycle_V1.3.exe`.

## Hardware
The EXE uses COM/UART to control PB0-PB7. Actual relay/MAC/Ping functionality must be verified on the physical MCU and DUT. A successful GitHub build **does not** mean hardware testing passed.

## Known issues requiring follow-up
- Tkinter updates from worker threads may be unsafe.
- MCU command replies are not fully ACK-validated.
- Single-port CSV report file names can overwrite an earlier run.
- Power-off state on interruption and Fail-Stop should be formally specified.
- Logging currently requires manual save and report paths depend on working directory.
- Bundled font lookup may not resolve under PyInstaller's onefile runtime.

Python 3.11, PyInstaller, and pyserial are used for Windows builds. This first package is a baseline for future V1.4 changes.
