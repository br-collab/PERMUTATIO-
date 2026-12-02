# RAIL-HOURS: when each rail is open, with sources

**Purpose:** the single, verifiable reference for the operating days and cut-off times the simulator's clock uses. Every window in `data/windows.json` points to a row here by its `source` ID, and a test fails the build if a window marked SOURCED has no row, or if a row disagrees with the data.
**Last verified:** 2 Dec 2026, 06:45 US Eastern.
**Rule:** a time is SOURCED only when an operator's or central bank's own page states it and the page is linked here. Anything else stays SYNTHETIC (a labelled simulator assumption) or UNVERIFIED (treated as closed). The clock fails closed: UNVERIFIED gives UNRESOLVED, never "open".

## Acronyms

| Short form | Meaning |
|---|---|
| RTGS | Real-time gross settlement: each payment settles individually, in central bank money, during the system's hours |
| ET, CET, UK time | US Eastern, Central European and UK local time, with daylight saving |
| CTRC, BTRC | Fedwire business function codes for a customer transfer and a bank transfer |
| NSS | National Settlement Service (Federal Reserve) |
| TIPS | TARGET Instant Payment Settlement (Eurosystem) |
| SCT Inst | SEPA Instant Credit Transfer (Single Euro Payments Area) |
| PvP | Payment versus payment (both currencies settle together, as in CLS) |
| CLS | CLS Bank, the foreign exchange settlement system |

## 1. The rails

| Source ID | Rail and currency | Type | Days | Hours (local) | Last customer payment | Value cap | Status | Source |
|---|---|---|---|---|---|---|---|---|
| RH-FEDWIRE | Fedwire Funds, USD | RTGS | Fed business days | Opens 21:00 ET on the preceding calendar day, closes 19:00 ET | Core customer transfer (CTRC) 19:00 ET; special account customer transfers 17:00 ET | None | SOURCED | [Fedwire operating hours](https://frbservices.org/resources/financial-services/wires/operating-hours.html) |
| RH-FEDNOW | FedNow, USD | Instant, settles in central bank money | Every day | 24 hours | Any time | USD 10m network limit since 12 Nov 2025 (participants may set lower) | SOURCED | [FedNow limit increase](https://frbservices.org/news/communications/111225-fednow-transaction-limit-increase) |
| RH-RTP | RTP network, USD | Instant | Every day | 24 hours, 365 days | Any time | USD 10m since February 2025 | SOURCED | [The Clearing House, RTP USD 10m limit](https://www.theclearinghouse.org/payment-systems/Articles/2025/06/RTP-10m-Limit) |
| RH-TIPS | TIPS and SCT Inst, EUR | Instant, settles in TIPS cash accounts funded from TARGET | Every day, including TARGET holidays | 24 hours, 365 days | Any time | Scheme rules (not verified here) | SOURCED | [Bundesbank, TIPS services](https://www.bundesbank.de/en/tasks/payment-systems/tips/services) |
| RH-CHAPS | CHAPS, GBP | RTGS | Working days in England and Wales | 06:00 to 18:00 UK time | 17:40 UK time; bank-to-bank until 18:00 | None | SOURCED | [Bank of England, CHAPS](https://www.bankofengland.co.uk/payments/chaps) |
| RH-T2 | T2 (RTGS), EUR | RTGS | TARGET opening days | Not yet retrieved | Believed 17:00 CET for customer payments, 18:00 CET interbank | None | **SYNTHETIC until retrieved** | [ECB, TARGET operating schedule](https://www.ecb.europa.eu/paym/target/shared/pdf/TARGET_System_operating_schedule.en.pdf) (times are in a figure the text extract cannot read) |
| RH-CHIPS | CHIPS, USD | Private large-value, prefunded | Fed business days | Not yet retrieved | Not yet retrieved | None | SYNTHETIC | To source from The Clearing House |
| RH-ACH | FedACH and EPN, USD | Batch | Fed business days | Not yet retrieved | Same-day windows not yet retrieved | Same-day ACH cap not verified here | SYNTHETIC | To source from Nacha and the Federal Reserve |
| RH-SCT | SEPA Credit Transfer, EUR | Batch | TARGET opening days | Not yet retrieved | Not yet retrieved | None | SYNTHETIC | To source from the European Payments Council |
| RH-FPS | Faster Payments, GBP | Instant for the customer; interbank settlement is deferred to Bank of England settlement cycles | Every day | 24 hours | Any time | Scheme and bank limits not verified here | SYNTHETIC | To source from Pay.UK |
| RH-BACS | Bacs, GBP | Three-day batch cycle | UK working days | Not yet retrieved | Not yet retrieved | None | SYNTHETIC | To source from Pay.UK |
| RH-EURO1 | EURO1, EUR | Private large-value | TARGET opening days | Unknown | Unknown | None | UNVERIFIED (treated as closed) | To source from EBA Clearing |
| RH-CLS | CLS pay-ins, USD, EUR, GBP | PvP | Days when both currencies' RTGS systems are open | Settlement and funding window in Central European time | Pay-in deadline modelled at 10:00 CET | None | SYNTHETIC | To source from CLS Group |
| RH-JPY, RH-CHF | BOJ-NET, Zengin, SIC | | | | | | DISABLED (JPY and CHF are off in the simulator) | |

## 2. Internal windows (the bank's own policy, not a market fact)

| Source ID | Window | Days and hours | Why it is 24 hours | Status |
|---|---|---|---|---|
| RH-ONUS | On-us book transfer, any enabled currency | Every day, 24 hours | Both accounts sit on Talvane's own ledger, so no interbank settlement is needed | POLICY |
| RH-ONUS-TOKEN | On-us tokenized deposit transfer, any enabled currency | Every day, 24 hours | The same as an on-us book transfer, recorded as a token on the bank's own ledger | POLICY |
| RH-CLIENT | Client cut-offs (CLIENT_CUTOFF_USD, EUR, GBP) | Set before each rail's cut-off | Leaves time to screen, approve and release before the rail closes | POLICY |
| RH-FUND | Fund dealing cut-offs | Per fund prospectus (fictional funds) | Fictional fund terms | SYNTHETIC |

## 3. What is really 24/7, and what is changing

1. **Instant fiat rails are already 24/7 for value under their caps.** FedNow and RTP run every day, each with a USD 10m limit; TIPS runs 24/7/365 including TARGET holidays. Faster Payments is 24/7 for the customer, but its interbank settlement happens in Bank of England cycles.
2. **High-value RTGS systems are bound to business days, and that is changing.** The Federal Reserve decided to run Fedwire Funds and NSS Sunday through Friday, including weekday holidays (22 hours a day, six days a week), expected in 2028 or 2029. Saturdays stay closed, and seven-day operation would need a separate proposal no sooner than two years after launch ([Federal Register, 17 Nov 2025](https://www.federalregister.gov/documents/2025/11/17/2025-19942/federal-reserve-action-to-expand-fedwirer-funds-service-and-national-settlement-service-operating)). The Bank of England plans to open CHAPS at 01:30 instead of 06:00, targeted for September 2027 under optional participation, and is consulting on near 24x7 settlement ([Bank of England, early morning extension](https://www.bankofengland.co.uk/paper/2026/ps/extending-rtgs-and-chaps-settlement-hours-early-morning-extension)).
3. **The only rail that is 24/7 at any value with no interbank step is on-us.** What makes it 24/7 is that both accounts sit on the same bank's ledger, not tokenization itself. A tokenized deposit sent to another bank still needs interbank settlement, and so does a stablecoin when it is turned back into bank money. Public blockchains run 24/7, but the money going on and off them is bound to banking hours.

## 4. How this file is kept true

- When a row is verified, its status becomes SOURCED, its link is added, the matching window in `data/windows.json` is updated with the same times and `source` ID, and the version of `windows.json` goes up.
- `tests/reference/test_rail_hours.py` fails the build if a SOURCED window has no SOURCED row here, if its cut-off is not written in its row, or if any window lacks a source ID.
- Dated changes (Fedwire 22x6, CHAPS 01:30) enter the data only once a go-live date is confirmed by the operator, with an effective date.
