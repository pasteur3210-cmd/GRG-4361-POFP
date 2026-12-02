# Cycle V1.4
- Normal independent mode: exactly four single-packet calls, one round, any success passes; record counts, individual states and accumulated failures.
- DUT IP color: >5 red, completed <=5 green, incomplete/error yellow. Fail-Stop threshold changed to sixth failure; retain ON for investigation. Fast mode default OFF to select new normal standard.
- English interface, messages and reports; compact layout; native Consolas font.
- Unique CSV/log files under records next to executable, execution and debug logs.
- Main-thread UI updates, input snapshot and basic validation, independent MCU ACK gate, ping echo reply parsing, process timeout, guarded global commands during active tests.
- Fast and sequential ping policies retained; physical validation pending. Sequential stop no longer records an interrupted round as PASS.
