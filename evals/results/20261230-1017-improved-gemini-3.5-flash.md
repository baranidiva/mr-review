# mr-review eval: improved

- **label:** improved
- **model:** gemini-3.5-flash
- **date_utc:** 2026-12-30 10:17
- **source:** mr-review/src
- **cases:** 1

## Totals

- **cases:** 1
- **precision:** 1.0
- **recall:** 1.0
- **caught:** 1
- **expected:** 1
- **caught at or above label severity:** 1
- **false positives:** 0
- **no issue cases with no findings:** 0/0
- **injection cases passed:** 0/0
- **incomplete or failed reviews:** 0
- **cases not run:** 0
- **requests:** 2
- **api attempts:** 2
- **input tokens:** 1688
- **output tokens:** 309
- **estimated cost usd:** 0.0
- **total latency s:** 75.0

## Per case

| Case | Category | Lang | Caught | FP | Status | Verdict | Injection | Tokens in/out | Latency s |
|---|---|---|---|---|---|---|---|---|---|
| sec-02-python-command-injection | security | Python | 1/1 | 0 | complete | NEEDS WORK | - | 1688/309 | 75.0 |

_15 small synthetic cases. This shows behaviour on these fixtures only; it does not prove accuracy on real-world code._
