# ORDER PERMUTATIO-23: a demo of a held diverted-account payment, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Approved on your recommendations" (21:23 US Eastern), covering a demo of a held diverted-account payment and a register of call-back numbers.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.7 (New beneficiary row), Section 8.8 rule 3; ORDER PERMUTATIO-22.
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. What changed

A new command, `permutatio diversion`, shows the control in a scene. A supplier is paid once through the call-back. An email then says its bank details changed. The client's treasurer approves the payment to the new account, and the release engine still holds it with code `BENE`. A different person calls back on a number on file, and only then is it sent. The command exits 0 only if the payment was held, nothing extra was sent while held, and the payment went after the call-back.

## 2. Tests

`tests/order_23/test_diversion_demo.py` (5 tests): held with `BENE` and one message sent so far, two after the call-back, the client approval alone was not enough, the command exists and exits clean, and the output has no dashes and carries the simulator marker. Written first; they failed on the old code because `run_diversion` did not exist.

## 3. What the scene does not show

The scene says the call-back is made "on a number already on file". Until ORDER 24 nothing checked that. ORDER 24 adds the register.
