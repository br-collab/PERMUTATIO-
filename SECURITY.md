# Security and data policy

PERMUTATIO is a simulator. **SIMULATOR, NO REAL MONEY, NOT A BANK.** It holds no money, no credentials and no real customer data, and nothing in it connects to a payment system, bank, fund or market data source.

## What counts as a security defect here

Treat any of these as a defect and report it privately:

- Real data of any kind: a real person's or company's details, a real account number, IBAN or card number, or a live BIC (a BIC whose eighth character is not `0`).
- Anything that could reach a real system: a network call to a payment, banking or market endpoint, or a credential, token or key, even an expired one.
- A way to make a simulator output lose its marker, so that it could be mistaken for a real message, statement or screen.
- A way around a control the tests claim to enforce (for example, paying a payment twice, releasing held cash with one person's approval, or a resend after the Fed settled the original).

## How to report

Use GitHub's private vulnerability reporting on this repository (**Security**, then **Report a vulnerability**) if it is shown. Otherwise email the maintainer at br@ravelobizdev.com with "PERMUTATIO security" in the subject. Please do not open a public issue for these.

You will get an acknowledgement within five business days. This is an individual's open-source project, so there is no bounty.

## Not in scope

Weaknesses in the simulated bank's policy choices are design discussions, not vulnerabilities. Open an issue for those.
