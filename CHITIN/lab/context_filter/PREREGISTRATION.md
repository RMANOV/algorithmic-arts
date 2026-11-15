# CHITIN own-history context filter: frozen experiment contract

Created2026-11-05 before development simulations. User accepted the report's algorithm development and evaluation recommendation.

## Hypothesis and evidence boundary

An empirical mixture over own completed action intervals, with shrinkage to own action mean, improves the real decisions made by a strong local reflex. It is inspired by the low-cost STRIX filtering result, but makes no claim that STRIX transfers or that this estimator is a full Bayesian model.

## Matrix

Development seeds5101101,5101102,5101103,5101104. Reserved seeds6101101..6101132; these were absent from the local checked CHITIN corpus before development, not asserted unused on every other machine.
One focal role per seed: (seed-base_seed)%6. Regimes stable and tempest_switch. Base seed is5101101 for development,6101101 for reserve. Every world starts with the same native initial conditions for its seed and actor assignment.
Five arms: P0S0, P1S0, P0S1, P1S1, PURE. Four diagnostic arms calculate empirical and own-mean reference predictions and mask use. PURE skips predictor work and must match P0S0 in physical choices. Every arm uses the same strong reserve76 + local route/emergency reflex as its fallback. No selector changes until tick>500; history learns from actual own experience throughout.
All worlds request1000ticks. tempest_switch applies Tempest at tick500; stable remains in native initial mode. The regime itself is never an input to policy. No artificial resources, forced history, agent revival or cleared terminal flags are used in this natural matrix.

## Primary endpoint and target

Focal descendants first observed alive at age>=110 at end-of-tick, divided by original focal founders, over1000ticks. This is a minimum age endpoint, not proof of reproductive capability. Early winner/extinction is explicitly censored with time and partial count, not silently carried to1000 or imputed zero. Complete-case means remain conditional.
Primary contrast P1S1-P0S0. Practical target lower95% seed-cluster bootstrap bound>=+0.25 mature descendants/founder; all paired windows complete; no higher observed focal extinction; CPU/tick ratio P1S1/PURE upper95% bound<=1.10. Partial or failed requirements mean target not established. They do not establish absence of every possible future benefit.
Additional contrasts P1S0-P0S0, P0S1-P0S0, P1S1-P0S1, factorial interaction and P0S0-PURE. These are diagnostics, not substitute primary endpoints. Report separate stable/tempest strata and cluster across both regimes by seed.
Record actual descendants that themselves reproduce separately from mature110; do not replace primary endpoint after inspecting outcomes.

## Forecast and accounting

Each executed focal decision has exactly one interval result: observed until the next actual choice, death, or explicit terminal/cutoff censor. Its forecast is fixed at decision time. Choice at tick t occurs after native pre-choice hazard/metabolism; the following interval closes on the saved post-tick snapshot before the next decision tick. Unknown alternative outcomes remain unknown.
Scores include filtered versus own-action-mean, zero-change and prior same-action outcome for the chosen candidate, with eligibility denominators. Unsupported hypotheses use an explicitly labelled fallback. No death/censored records are dropped from accounting totals or treated as successful forecasts.
Post500 decision counts cover every focal action, without the old BUILD-eligibility gate. Record changed action OR target, physical movement/mining/birth and unique lineage maturity; decision counts are not independent trials.

## Resources, freeze and analysis

At most two BelowNormal workers, no visible console. Measure process CPU and wall time including setup; separately report policy elapsed timing if present. Preserve complete raw trials, source SHA-256 for transitive CHITIN runtime imports and analysis/config hashes, process priority, and selection metadata. No editing frozen source during evaluation.
Bootstrap by seed, resampling seed-level regime-averaged paired differences; fixed deterministic analysis seed20261105,10000 bootstrap draws, percentile2.5/97.5 bounds. CPU ratio is bootstrap ratio of aggregate process CPU/actual ticks. Individual decision or actor rows are not bootstrap units. Assert exactly one row per seed/regime/arm; fail incomplete matrices.
Development may inform implementation corrections before a new final source freeze. Reserved outcomes remain unread until the frozen run ends. No tuning/re-running the reserved set after its result is inspected; a failed criterion is reported.

## Exclusions

Inheritance and deeper rollout are deferred until the predictor/selector combination establishes benefit. No default canonical GUI switch is authorized by passing tests alone.
