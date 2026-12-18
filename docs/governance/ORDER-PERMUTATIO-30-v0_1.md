# ORDER PERMUTATIO-30: the model-call record and citation checking, v0.1

**Status:** ISSUED and built. Bill's direction, 17 Dec 2026: "Approved the next steps" (21:55 US Eastern), covering the model-call record that ORDER PERMUTATIO-16 and 20 deferred.
**Source:** charter PERMUTATIO-POL-001 v0.12, Section 8.5 (explainability), decision type 3, language model outputs; Section 8.9; ORDER PERMUTATIO-20, section 4 (the check belongs to the host).
**Builder:** Claude. **Merges:** automated once CI is green.

SIMULATOR, NO REAL MONEY, NOT A BANK.

## 1. What the charter says

Section 8.5, item 3: "every statement cites the record it came from (a message, a ledger entry, a statement line). A claim with no citation is removed before anyone sees it." The examiner row says model outputs are "retained as recorded (never regenerated)".

## 2. What was built

`permutatio/model_record.py`. It calls no model. Whatever produced the text, the text is recorded, then judged by rules, so the check does not rest on the model's word.

| Item | Rule |
|---|---|
| `ModelLog.record(...)` | Appends a `MODEL_CALL` event: case, model, model version, prompt version, a SHA-256 digest of the prompt, the record numbers the model was given, the raw output exactly, and its digest. A blank case, model, version or prompt is refused |
| `retained(call_id)` | The output exactly as recorded. If it no longer matches its digest, `RecordTampered` is raised. Nothing is repaired or regenerated |
| `review(call_id)` | Pure. A statement is shown only if every citation passes four checks. Anything else is removed with its reason |
| `source_check(call_id)` | A host-side check for ORDER 20: true only for the text the review kept, false if nothing survived |

**The four checks:** (1) the cited record was one of the inputs the model was given; (2) it exists; (3) it is not itself a model output; (4) the quote is in the record, and the statement says what it quotes. A statement with no citation is removed. Output that cannot be read shows nothing.

The query layer gains the view `v_model_calls` and the example `model-calls`. The demo day holds one scripted stand-in call: one cited statement and one uncited.

## 3. Tests

`tests/order_30/test_model_record.py` (17 tests), written first. They cover a kept and a removed statement, a quote the record does not hold, a record not given to the model, a record that does not exist, a model output cited as evidence, a statement that does not say what it quotes, unreadable output, exact retention and digests, tamper detection (the test drops the store's append-only guard first, as someone with file access would), repeatable review, the source check, five blank-field refusals, and the query view.

## 4. What this does not do

- It does not check that a quote means what the statement says, only that the quote is in the record and in the statement. A model can quote true words and draw a false conclusion. Only a person or a stronger check catches that.
- It is not wired to a real model-backed worker. The Know Your Agent (KYA) `Handoff.complete(source_check=...)` accepts the check, and a test of the two together needs a model-backed worker.
- "The model never explains a rule; it quotes the rule's own text" (8.5 item 3) is not enforced. The rules' texts are strings inside the release engine, not a register a statement can be matched to.
- A statement that asserts release authority is not detected. The treasury orchestration draft asks for that to fail the evaluation. Detecting it by text is fragile, so it is left for a design decision.
