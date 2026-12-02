# V1.4.3
- Fix three Ruff E702 violations in tests/test_batch.py. Runtime changes limited to version strings.

# V1.4.2
- EN defaults ON; Fail-Stop and Fast default OFF.
- Header batch toggles and Start ALL / Stop ALL.
- Validate all selected settings and unique IPs before batch start; interlock with Cycle Mode.
- Preserve worker logic and report schema (version updated).

# Cycle V1.4.1
- Explicit UTF-8 in English UI source test; regression simulates CP1252 default.
- Close CSV reader using context manager; version metadata and artifact updated. No runtime test logic changes.

# Cycle V1.4
- Normal independent mode: exactly four single-packet calls, one round, any success passes; record counts, individual states and accumulated failures.
- DUT IP color: >5 red, completed <=5 green, incomplete/error yellow. Fail-Stop threshold changed to sixth failure; retain ON for investigation. Fast mode default OFF to select new normal standard.
- English interface, messages and reports; compact layout; native Consolas font.
- Unique CSV/log files under records next to executable, execution and debug logs.
- Main-thread UI updates, input snapshot and basic validation, independent MCU ACK gate, ping echo reply parsing, process timeout, guarded global commands during active tests.
- Fast and sequential ping policies retained; physical validation pending. Sequential stop no longer records an interrupted round as PASS.
