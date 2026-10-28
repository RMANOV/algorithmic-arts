# OODA outcome accounting audit — 28 October 2026

The retained natural-smoke file is `C:\Users\rmanov\Downloads\CHITIN_unified_smoke_20261028_v5.json`, whose recorded original unified source SHA-256 is `c06d5824a6052558206b5cd465269192bf21e91cb3de633917c37e99b8c37014`. Its two seeds recorded 39 and 22 total evaluations, with no dropped records, no pending records at cutoff, and no reported winner/extinction transition.

| seed | excluded unchosen | excluded with proposal != actual | excluded with actual energy | observed alive | observed alive with proposal = actual |
| --- | ---: | ---: | ---: | ---: | ---: |
| 9761 | 31 | 31 | 0 | 8 | 8 |
| 9762 | 16 | 16 | 0 | 6 | 6 |

The 47 are excluded predictions for actions not selected, not observed deaths or censored chosen-action outcomes. The historical file did not follow outcomes for those unchosen predictions, so it cannot establish their later survival or death. The 14 selected and observed alive cases are a selective descriptive sample, not an unbiased efficacy or survival estimate. This retrospective audit does not manufacture unobserved counterfactual outcomes.

## Reproduced flaw and correction

Before the correction, `python -m unittest tests.test_chitin_unified.UnifiedTests.test_death_is_recorded_at_death_before_epoch_change tests.test_chitin_unified.UnifiedTests.test_unobserved_actor_removal_is_not_inferred_to_be_death tests.test_chitin_unified.UnifiedTests.test_death_after_missed_horizon_is_not_backdated` produced two failures: actual death remained pending until the horizon and an unobserved removal was asserted as death. A subsequent epoch transition could therefore censor a death that had already occurred. These are controlled reproductions; the old 61 retained records do not prove such a historical occurrence.

The actual `_die` event now records death immediately when the selected actor dies before or at its forecast deadline, in the same world and epoch, preserving its actual tick even if the episode ends. An actor missing without a recorded death is `unresolved_actor_missing`; if the horizon was missed, a later death cannot establish survival status at the deadline and remains `unresolved_missed_horizon`. Living actors with an episode transition before the deadline remain censored. Unchosen predictions remain explicitly excluded.

Verification after correction: `python -m unittest tests.test_chitin_unified` passed 25/25. This proves the controlled accounting paths exercised, not strategic utility or the absence of unrecorded historical deaths. Do not evaluate energy forecast accuracy on deaths as though a numeric energy at the horizon were observed.

## Independent follow-up review

The bounded 256-record deque originally discarded the only per-outcome counts when older entries overflowed. The world now maintains cumulative `outcomes_total` across its retained and discarded records, including observed deaths, explicit censoring and unchosen proposals. These counts cover recorded sampled evaluations across the running session, not all decisions. `recorded_total` and `records_dropped` retain their existing meanings.

Also, `advance_episode()` previously censored pending records before its superclass rejected a transition requested during a native simulation step. It now returns before altering pending outcomes or memory when `_in_native_step` prevents the transition. The two focused regression tests first failed with missing `outcomes_total` and a prematurely removed pending record; after correction, `python -m unittest tests.test_chitin_unified` passed 27/27.

A further independent check found that extinction restart copied retained records and record counts while silently resetting the new outcome counts and the existing evaluation, intervention, opportunity and fallback counters. The restart now copies these cumulative accounting counters alongside the preserved history, with a separate dictionary in the new world; it still creates fresh agents, ecology and knowledge. A focused overflow-and-restart test first failed because the outcome counts were empty; after correction, `python -m unittest tests.test_chitin_unified` passed 28/28. These totals persist only while the simulation session itself remains alive; they are not durable storage across process restarts.
