# Cycle V1.6

8-Port Power Cycle Test Tool for Windows 11. Use a private GitHub repository if the source is proprietary.

## GitHub build / 使用方式
1. Extract GitHub ZIP. Upload all files inside the folder to repository root, including hidden `.github/workflows/build-windows.yml`. Remove old V1.3 workflow/source from the active branch to avoid confusion.
2. Actions > Build Windows EXE > Run workflow (push also triggers build). Wait for compileall, critical Ruff checks and pytest to pass.
3. Download artifact `Cycle_V1.6`, extract and run `Cycle_V1.6.exe` in a writable folder. Python is not required on the factory PC.
4. Connect the MCU using the correct COM port (default 115200). Connect resets MCU as in V1.3; confirm safe fixture condition first.
5. Independent Port Test: select required ports (all enabled by default), enter DUT IP/name, OFF/ON seconds, cycles. Fast Mode defaults OFF. Fail-Stop defaults OFF. Use individual Start or Start ALL.
6. Normal: after ON wait, 4 single-packet pings, no retry. >=1 echo reply = cycle PASS. `Ping Info (OK/Lost)` e.g. `1 / 3`. 0/4 is FAIL. A completed DUT with <=5 failures is green; >5 failures red immediately and permanently for that run.
7. Fail-Stop ON: first five failures continue; sixth failure stops this DUT with relay ON retained for investigation (OFF interval skipped). Other ports continue. Fail-Stop OFF: run to requested count even after red.
8. Manual Stop: attempts confirmed OFF, incomplete results yellow unless already FAIL. Communication/software errors yellow unless already FAIL. Red has priority. Do not treat yellow as PASS. Verify actual relay state on equipment, especially after any communication error.
9. Enter PO No. before starting either test mode. Records are stored in records/<PO>/ beside EXE; CSV names include MAC (or UNKNOWN_MAC), start date/time, and numeric collision suffix if needed. Execution/Debug logs follow the active PO. Pre-PO application logs remain in records/. CSV written at normal/controlled exit, not crash-proof. Keep folder writable.
10. Fast Mode and sequential Cycle Mode retain their V1.3 ping policies; they do NOT use the 4-packet normal rule. Fast Mode uses 3 consecutive OK within ON setting +10s; sequential mode monitors consecutive losses. Do not use sequential mode for formal qualification before physical regression.

## Scope / limitations
- MCU command/ACK framing retained. Independent mode checks exact ACK; ACK is not physical AC voltage feedback.
- GUI uses Windows Consolas (no bundled font). Linux simulated GUI layout verified at 1300x780; Windows DPI/layout not verified.
- Sequential mode switching logic retained; legacy limitations include no full relay state feedback/ACK gating and no guaranteed all-off on stop. Use only supervised and verify final relay state. No new electrical safety guarantee.
- Do not close/disconnect or manually issue ALL/RESET during tests. Once fail-stop holds power ON, use ALL OFF after investigation when other tests have stopped, or use fixture controls under approved SOP.
- Local verification Python 3.13.5 with simulated serial (dependency unavailable). GitHub Python 3.11, actual Windows EXE, Ruff gate and fixture tests remain pending.

V1.4.2: batch controls. Header EN, Fast and Fail-Stop toggle all eight checkboxes; mixed selection becomes all checked. Start ALL validates all enabled ports first (including unique IPs), then launches independent workers; Stop ALL requests a controlled stop after confirmation. Batch parameter buttons are locked while running or in Cycle Mode. Keep the existing source filename `cycle_v1_4.py` and replace repository files with this package. No test judgment changes.

V1.4.3: split three E702 statements in batch regression tests; no runtime behavior changes.

## V1.5.2 operation
- Edit PB0 then click DUT Name, OFF(s), ON(s), Cycles to copy that value to all eight rows. DUT IP generates eight successive IPv4 addresses within the same /24 host range (last octet 1–247 at PB0). Invalid inputs do not partially update the table. Individual row edits remain possible.
- PO is required for individual, batch and sequential start; locked until all running workers finish. PO accepts ASCII letters, digits, dash, underscore and dot, up to 64 characters, excluding Windows reserved names. Reports include PO. A changed batch parameter clears the affected row’s previous result display.
- MAC is obtained using the existing ARP mechanism (not independently verified against DUT label); report names do not guarantee physical DUT identity.
- Local tests use simulated MCU/Ping; actual Ruff and Windows build remain pending.

## V1.5.2 CI verification
The Windows workflow checks Tcl/Tk initialization before running pytest. GUI tests share a session interpreter and create isolated Toplevel windows. GUI test failures are not skipped on Windows. If the preflight fails, retain the full runner log; the actual Windows Tcl installation or file access must be investigated.

## V1.6 Batch Summary (no new operator controls)
- Start ALL creates one XLSX in records/<PO>/; only enabled ports are included. Individual Start and Cycle Mode do not create a batch summary. CSV and logs are unchanged except version and summary messages.
- Summary contains the 19 metadata fields from each CSV; Version and PO are shared, Port is column header, Model name and Fast Mode are shared only if equal. No per-cycle records are duplicated. Batch Result is FAIL if any DUT fails, TESTING while any is unfinished otherwise, ERROR before ABORTED at finalization, PASS only if all PASS.
- The workbook is initialized before relay commands and updated when each port's CSV is finalized, not every cycle. If initial creation fails Start ALL is blocked before any relay starts. Close the workbook while tests run; if Excel locks it, a recovery workbook is created and its path logged. If final writes fail, an error is logged/displayed; do not use stale TESTING snapshots for release. No crash recovery guarantee.
- Build uses openpyxl 3.1.5; GitHub also runs the packaged EXE in a hardware-free XLSX smoke-test mode and reads back the generated workbook before artifact upload.
- Local validation: 138 cases x 3 rounds, no skipped tests; Linux Python 3.13.5, Tk 8.6, simulated serial/Ping. Ruff, Windows build and actual hardware remain unverified locally.
