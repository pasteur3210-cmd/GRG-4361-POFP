# Cycle V1.4.3

8-Port Power Cycle Test Tool for Windows 11. Use a private GitHub repository if the source is proprietary.

## GitHub build / 使用方式
1. Extract GitHub ZIP. Upload all files inside the folder to repository root, including hidden `.github/workflows/build-windows.yml`. Remove old V1.3 workflow/source from the active branch to avoid confusion.
2. Actions > Build Windows EXE > Run workflow (push also triggers build). Wait for compileall, critical Ruff checks and pytest to pass.
3. Download artifact `Cycle_V1.4.3`, extract and run `Cycle_V1.4.3.exe` in a writable folder. Python is not required on the factory PC.
4. Connect the MCU using the correct COM port (default 115200). Connect resets MCU as in V1.3; confirm safe fixture condition first.
5. Independent Port Test: select required ports (all enabled by default), enter DUT IP/name, OFF/ON seconds, cycles. Fast Mode defaults OFF. Fail-Stop defaults OFF. Use individual Start or Start ALL.
6. Normal: after ON wait, 4 single-packet pings, no retry. >=1 echo reply = cycle PASS. `Ping Info (OK/Lost)` e.g. `1 / 3`. 0/4 is FAIL. A completed DUT with <=5 failures is green; >5 failures red immediately and permanently for that run.
7. Fail-Stop ON: first five failures continue; sixth failure stops this DUT with relay ON retained for investigation (OFF interval skipped). Other ports continue. Fail-Stop OFF: run to requested count even after red.
8. Manual Stop: attempts confirmed OFF, incomplete results yellow unless already FAIL. Communication/software errors yellow unless already FAIL. Red has priority. Do not treat yellow as PASS. Verify actual relay state on equipment, especially after any communication error.
9. Records folder is beside EXE; CSV and automatic Execution/Debug logs have unique filenames. CSV written at normal/controlled exit, not crash-proof. Keep folder writable.
10. Fast Mode and sequential Cycle Mode retain their V1.3 ping policies; they do NOT use the 4-packet normal rule. Fast Mode uses 3 consecutive OK within ON setting +10s; sequential mode monitors consecutive losses. Do not use sequential mode for formal qualification before physical regression.

## Scope / limitations
- MCU command/ACK framing retained. Independent mode checks exact ACK; ACK is not physical AC voltage feedback.
- GUI uses Windows Consolas (no bundled font). Linux simulated GUI layout verified at 1300x780; Windows DPI/layout not verified.
- Sequential mode switching logic retained; legacy limitations include no full relay state feedback/ACK gating and no guaranteed all-off on stop. Use only supervised and verify final relay state. No new electrical safety guarantee.
- Do not close/disconnect or manually issue ALL/RESET during tests. Once fail-stop holds power ON, use ALL OFF after investigation when other tests have stopped, or use fixture controls under approved SOP.
- Local verification Python 3.13.5 with simulated serial (dependency unavailable). GitHub Python 3.11, actual Windows EXE, Ruff gate and fixture tests remain pending.

V1.4.2: batch controls. Header EN, Fast and Fail-Stop toggle all eight checkboxes; mixed selection becomes all checked. Start ALL validates all enabled ports first (including unique IPs), then launches independent workers; Stop ALL requests a controlled stop after confirmation. Batch parameter buttons are locked while running or in Cycle Mode. Keep the existing source filename `cycle_v1_4.py` and replace repository files with this package. No test judgment changes.

V1.4.3: split three E702 statements in batch regression tests; no runtime behavior changes.
