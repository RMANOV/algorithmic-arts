# CHITIN extinction restart, instinct tournament and BUILD guard — 28 October 2026

## Scope and integrity

The native GUI automatically starts a **fresh separate world** at seed+1 after true total extinction, when the app is active and visible. The notice/title labels the prior world extinct and the new seed. Up to three terminal summaries are kept in memory and exported with the new world: seed, tick, measured elapsed time, final faction goals/reasons and bounded event/counter history. They are an archive, not surviving goals, agents, assets or a resumable save. Pause, minimized state and application errors do not silently restart the world. A separate manual N fix saves the terminal snapshot before old bases and stocks are cleared; the native reset appends it exactly once.

`START_INSTINCT_TOURNAMENT.cmd` defaults to a visible instinct competitor at position 0; the CLI permits positions 0–5. It uses local Reflex decisions, immediate-contact physical base/deposit/withdrawal rules, and the same physical ecology, but does not use mission selection, command target/bias, strategic forecast or option planning. Ordinary Reflex utility/ledger telemetry is still computed; there is no claim of zero CPU cost. The last-reproducer protection is an **opt-in** experiment: after native selection of BUILD it can preserve the choice if no other living member of that faction is physically eligible. It accesses exact current own-faction eligibility, a broader information contract than local sensing. The native hazard/low-health override remains first. The counter records guard activations, not confirmed prevented overrides or saved births.

## Tests and frozen replay

96/96 CHITIN tests passed in an isolated BelowNormal subprocess. They include fresh-world seed/state and bounded archive, 5 successive extinctions, no restart on pause, native Tk frame and 24-hour clock, visible instinct faction label, manual N snapshot with a real 4-metal core and 4-metal stock, actual BUILD and metal ledger, six role swaps, instinct with mission/command calls deliberately forbidden and physical construction at the shared 2.0 reach. A native canvas test is not a screenshot or independent visual inspection.

Independent final flags-off regression compared frozen e598 against final 2e05 code at every tick for 3/3 seeds 42, 24 and 77 × 1000 ticks. Physical snapshots, agents, nodes, hazards and both RNG states matched; only four new descriptive snapshot fields were excluded. Readback: `C:\Users\rmanov\Downloads\CHITIN_flags_off_regression_20261028\results.json`, SHA256 `e0e7d7c5e99e61c77efaaaa31e045a5a7454d1da47f3e8437f35e5174dcb8c99`. The separate world history and GUI failover are deliberately new, so this replay is a physics gate, not proof of identical GUI behavior.

## Registered descriptive tournament

48/48 worlds completed, PID 34772 observed BelowNormal. Two **seed clusters** (9501, 9502), 6 positions, horizon 2500; 24 guard worlds and 24 instinct/planner worlds. The paired role assignments match in 24/24 pairs, including the same Reflex↔focal position/policy swap in both instinct arms. A world still alive at 2500 is right-censored, not immortal. Food/metal/starvation are global measures. Maximum observed metal residual 4.55e−13, food-flow residual 5.43e−12; total CPU 144.80 seconds.

| Outcome through 2500 ticks | Result |
|---|---:|
| Total-world extinction, guard **on / off** | 5/12 / 8/12 |
| Guard activations | 161 across 12 on worlds |
| Total-world extinction, **instinct / planner-enabled Reflex** | 7/12 / 9/12 |
| Focal Reflex-faction extinction, **instinct / planner-enabled Reflex** | 10/12 / 11/12 |

These are different outcomes and denominators, not interchangeable. Surviving worlds/factions at the horizon are censored. The seeds are only two clusters; positions within a seed are not independent seed replications. Same seed matches initial setup, not realized counterfactual future: action changes can alter later random draws and ecology. The mixed outcomes do not establish causal benefit, equality, an extinction solution, or a universal winner. 161 activations are not 161 averted overrides or successful births. The control differs in whether focal agents may use missions and command targeting; these are intentional combined policy differences, not isolation of a single mechanism.

## Reproducibility

Raw per-world data, summary, frozen source copies and prelaunch manifest: `C:\Users\rmanov\Downloads\CHITIN_instinct_guard_tournament_20261028_141702\`. `results.json` SHA256 `c1c75bdecd00373d1955ee0552fd955e97a5b0c310461c34b3fa7f6842ff4575`; `summary.json` SHA256 `dcb3265c5c637cef1145a2a48f7aaafa7f5b2101aa850eb91ee03e46802d58bd`; `PRELAUNCH_MANIFEST.json` SHA256 `9b72c79648e523147e77a475adfb4fb2ed87ff863286ba1946a73f1e8015f4bd`. Four frozen pre/post hashes match: `imperial.py` `2e05d0615e5b8416298f23868d1343ccd4cd7898f67a3fc98f15f2f742284aaa`; baseline `battle_evolution.py` `e70d900e338550de3e301adfe4d9b3f20d5e5617f17b690cbc5de73a8f78922e`; `runner.py` `ed7cf5869e45f481e37c27fc46f16bedc353e6da4a2c970c36679ebb6373f4d1`; preregistration `e8fc2e3676d589af7b1793c8d962b1858838d753add4837fe5aa6597665ba274`.
