# CHITIN Predictive Lab Implementation Plan

**Goal:** Build a reproducible, isolated experiment for decisions where anticipation may outperform a reserve-aware reactive policy.

**Architecture:** `CHITIN/lab/predictive_lab.py` provides a shadow GUI and paired experimental worlds; `CHITIN/lab/PREREGISTRATION.md` fixes the trial protocol before execution. `CHITIN/lab/START_SHADOW.cmd` launches the unchanged live policy with shadow instrumentation. `tests/test_chitin_predictive_lab.py` verifies action contracts, information boundaries, accounting and reproducibility.

**Constraints:** Keep physics, eligible actions and emergency overrides unchanged; candidates use only actual observations and own history. Never interpret a cloned hidden world or future RNG as an information-equivalent forecast. Fresh seeds exclude 3001–3195 and 8101–8108. Preserve early termination, censoring and seed-level clustering. Measure CPU; do not call it equalized without an enforced budget. Launch heavy tests BelowNormal.

**Review focus:** Shadow changes no selected action; baseline is reserve-aware; paired runs can diverge after different decisions; offspring maturity is not the 45-tick survival proxy; absence of an observed effect is not proof of a mathematical ceiling.

## Tasks

1. Register arms, fields, seed allocation, budgets and analysis before execution. Have an independent skeptic audit observation and action boundaries.
2. Implement and test the isolated reactive and predictive policies, trace decisions and consequences, and provide the shadow entry point. Use controlled mocks and reproducible replay tests.
3. Run a bounded pilot only after the audit. Save partial failures, execution priority, per-seed outcomes and raw hashes; distinguish exploratory results from evidence of general advantage.
4. Independently review the results and compare the candidate with the specified baseline. Keep the live policy unchanged unless a sufficiently strong result passes its separate acceptance gate.
