# CHITIN empirical context filter implementation plan

> For agentic workers: use subagent-driven implementation with a whole-branch independent review. The user approved execution on 2026-11-05; this document makes that approved scope concrete, without another approval handoff.

**Goal:** Implement and evaluate a bounded own-history context filter predicting actual decision intervals against a strong local reflex.
**Architecture:** New ContextPolicy and ContextWorld extend immutable local observations and existing physics. A separate experiment runs a five-arm factorial matrix and reports conditional prediction quality separately from strategic benefit.
**Tech stack:** Python standard library, unittest, existing Tk runtime.
**Spec:** Downloads/CHITIN_REPORT_20261105_Codex_RManov/CHITIN_2026-11-05_Codex_RManov.md (accepted report), sections algorithm development and next experiment.

## Global constraints

- Private actor history only; no hidden regime, future timers, unchosen outcomes or future RNG.
- Complete interval until the next real choice, with explicit death and censoring outcomes.
- Strong control combines visible route warning/emergency behavior and reserve76 BUILD threshold.
- Four diagnostic arms calculate both models; pure-reflex arm omits predictor calculations.
- Natural termination remains censored under the original 1000-tick endpoint; physics is unchanged.
- Primary practical target remains lower95% seed-cluster bound >=+0.25 mature110 descendants/founder, full paired coverage, CPU/tick <=110% of pure control.
- Heavy subprocesses BelowNormal, no console windows, at most two experiment workers. No new dependencies or venv needed.
- Default running canonical GUI is not switched to an unproven policy.

## Review focus

- No same-tick pre-choice hazard misattribution to the prior action interval.
- No learning from censored, cross-actor, duplicate or nonexistent action feedback.
- Pure and diagnostic control must make identical choices despite different predictor compute.
- All focal decisions, including post-switch non-BUILD choices, enter the ledger.
- Confidence intervals use seeds, not ticks, actors or repeated regimes as independent units.

### Task 1: Filter and measured world

Files: CHITIN/context_filter.py; tests/test_chitin_context_filter.py.
Interfaces: ContextPolicy(faction,predictor_on,selector_on,pure,enabled_after).select(obs,memory,rng); ContextWorld with interval records, offspring/death counters and cutoff(reason).
- [x] Write tests proving local-only inputs, empirical fallback/shrinkage, real interval closure, death/censor accounting and a non-vacuous changed choice.
- [x] Observe RED, implement the smallest estimator and world hooks, observe GREEN.
- [x] Expose an experimental CLI without modifying default battle_evolution.py.

### Task 2: Fixed experiment and independent analysis

Files: CHITIN/lab/context_filter/experiment.py, analyze.py, PREREGISTRATION.md; tests/test_chitin_context_experiment.py.
Interfaces: trial(seed,role,regime,arm,ticks=1000); analyze(rows,expected_seeds,bootstrap=...).
- [x] Test paired matrix completeness, identical controls, post-switch record coverage, seed-cluster contrasts and censored endpoints.
- [x] Implement five-arm run with source hashes, full raw JSONL, own-mean/zero/persistence comparisons and actual CPU.
- [x] Development seeds5101101..5101104; reserve6101101..6101132, rotating focal role, stable and Tempest-at500. Freeze source/config/analysis before reserve.
- [x] Run development first; inspect it. Run reserve once after fixing development issues and freezing exact bytes.

### Task 3: Review and delivery

Files: CHITIN/CONTEXT_FILTER_RESULTS_20261105_BG.md; current Google Docs report as an appended dated result section.
- [x] Run relevant existing regressions and independent whole-branch code/evidence review.
- [x] Commit verified code and results, retain preimage commit and exact run evidence; integrate locally with no-ff/tag when review passes.
- [x] Append factual results to the same Drive report, preserving the original dated evidence and identifying whether the registered target passed.

## Progress ledger

- Baseline main a89a1db; canonical clean. Isolated worktree Downloads/worktrees/chitin-context-20261105, branch feature/8-chitin-context-filter.
- Baseline54 local/learned/post-switch/causal unittest tests PASS in BelowNormal isolated subprocess (12.130s).
- Native worktree manager has no attachment and its creation schema cannot specify this repository; used existing authorized Downloads/worktrees convention.
- Ruling: Use a bounded empirical context mixture with explicit shrinkage, not a claim of complete Bayesian inference. Cost if wrong: the fresh experiment rejects its practical value; no default rollout.
- Pre-run reviews found and reproduced BUILD horizon extrapolation, insufficient effective context support, nonlinear utility aggregation, role/decision identity and unequal prediction-score cohorts. Each corrected with RED/GREEN before any simulation.
- Task1 complete: final exact-byte94/94 relevant tests PASS13.803s; evidence Downloads/CHITIN_CONTEXT_FILTER_20261105_RManov/TESTS_CONTEXT_POLICY_FINAL.{json,txt}. Module SHA1fa8f2c5bc47f986af3ee8e03a617f39f8221505cf6bd5738076689cda6159a3.
- Whole-branch independent review PASS after native-scale utility witness; experimental performance remains unproven.
- Development40worlds started from source freeze, two hidden BelowNormal processes; source is not edited during evaluation.
- Development40/40 completed75.63s wall; filtered selector9changed choices, complete-case mature110 delta0, CPU/tick2.03x PURE; primary criteria not reached. Persistence forecast is stronger on the shared chosen cohort. No parameter tuning after these results.
- Ruling: Stream analysis JSONL and retain only all scoring/identity fields in memory after observing273MB for22development worlds. Full raw snapshots stay preserved and hashed; equivalence regression RED/GREEN verifies unchanged scores. Cost if wrong: analysis mismatch, covered by the regression and independent recount.
- Final relevant regression95/95 PASS11.664s after streaming-only analyzer change; TESTS_ALL_FINAL.{json,txt} preserved. Policy bytes unchanged from approved pre-run review.
- Reserved32fresh seeds/320worlds started under a new final source freeze; the only development-to-reserve source change is analysis memory handling, with identical metric definitions and unchanged model/parameters.
- Task2 complete:320/320reserved worlds,686.865s wall; full raw/frozen source preserved. Main and independent streaming recount agree to1e-12. Primary delta0[0;0],60complete paired units/30seedclusters,4censored; CPUratio2.047409[1.825502;2.289908] versusPURE. Registered practical target FAIL.
- Selected-chain audit:54changed actions/targets in21worlds,54physical movements,53observed/1death,0positive mining/0births. Better than ownmean forecast but worse than persistence on27870common observed intervals. No default rollout; conditional inheritance/deeper rollout excluded because prerequisite benefit failed.
- Independent recount PASS:raw/source hashes,320unique worlds,64controlmatches and primary/score calculations verified. Evidence INDEPENDENT_RECOUNT.json and independent_recount.py outside repo; no new simulations or changes after reserve.
- Task3 complete: same Google Docs report updated in folder114dpFkU_KLtEfqHfbtCJ5OZ6h0_lPtsz, file1mRKdbnB4CMwZDimchRrluVmF2OQQhDnQhb1pd2u0e_M. Summary now states observed rejection, original plan is retained, execution appendix includes all primary figures/chain accounting. Native readback:all expected text,4native tables,correct parent. Preimage/after JSON and PDF preserved in evidencefolder.
