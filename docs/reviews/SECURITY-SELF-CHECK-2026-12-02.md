# Security self-check, 2 Dec 2026

**SIMULATOR, NO REAL MONEY, NOT A BANK.**

**What this is:** an automated secure code check run by the builder (Claude) while an independent review is arranged. It is **not** independent assurance; the independent review uses `BRIEF-SECURE-CODE-REVIEW-v0_1.md`.

## Tools and results

| Tool | Version | Scope | Result |
|---|---|---|---|
| bandit (static analysis for Python) | 1.9.4 | `permutatio/`, `scripts/` | 1 medium, 16 low before fixes; 0 medium or high after |
| pip-audit (known vulnerabilities in dependencies) | 2.10.1 | every locked dependency | No known vulnerabilities |

## Findings and dispositions

| ID | Finding | Severity | Disposition |
|---|---|---|---|
| S-1 | Inbound XML parsed with the standard library parser and, for schema checks, lxml's default parser. Untrusted XML could carry a document type declaration with entities (entity expansion, external entity references). | Medium | **Fixed.** `check_untrusted_xml` refuses any DOCTYPE or ENTITY and any message over 1 MB before parsing; schema validation uses a parser with entities, DTD loading and network access off. Tests in `tests/security/test_untrusted_xml.py`. |
| S-2 | `assert` used in ten places; asserts are removed when Python runs with optimisation (`-O`). | Low | **Accepted, recorded.** Each is a type-narrowing invariant after an explicit check, not a control. No control depends on an assert. Revisit if any code runs with `-O`. |
| S-3 | "Possible hardcoded password" on the strings `TOKEN_TRANSFER` and `PASS`. | Low | **False positive.** They are a position state and a disposition name. |
| S-4 | `subprocess` in `scripts/check_no_dashes.py` runs `git ls-files`. | Low | **Accepted.** Fixed arguments, no shell, no user input. |

## Now in CI

Both scans run on every pull request (`.github/workflows/ci.yml`): bandit fails the build on any medium or high finding, and pip-audit fails it on any known vulnerability in a locked dependency.
