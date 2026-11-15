# CHITIN imperial experiment — evidence and limits, 28 October 2026

This is a separate opt-in `ImperialWorld` on the original CHITIN scene and 24-hour clock. It adds physical bases, locally accessed reserve, faction missions and two selectable site policies (`imperial` and `optionality`). The production `battle_evolution.py` remains byte-identical to the prior runtime. The change does **not** establish strategic superiority, fuel savings, an autonomous improvement loop or reliable victory. The original crowding problem remains open: tested steering alternatives had different material trade-offs: guard3 reduced very-close overlaps but increased backward movement, so no steering fix was adopted.

## Tests and controlled checks

The final source passed 83/83 CHITIN unittests in a BelowNormal subprocess. These include real-step hunger → actual local reserve withdrawal with metal/food invariants, real-step assigned-worker death, claim release and retained goal, controlled reassignment of a surviving faction goal to a descendant, expiry, competing claims and legal-action/override checks. The native Tk test checks 24-hour clock, actual base marker, bounded canvas pooling and no render-induced model mutation; no screenshot or independent visual inspection was performed. Natural inherited-goal continuations were observed in **0/12** trial worlds; the controlled inheritance test is not natural proof.

## Autoplay / same-physics reserve control

12/12 separately simulated exploratory worlds ran at PID 33280, verified BelowNormal: three seed/initial-mode pairs (42/Nugget rush, 24/Scarcity, 77/Siege) × two strategies × reserve on/off, 1000 ticks each. Seed and mode vary together; these runs do not isolate their effects. Automatic mode changes remain enabled. After divergent actions, same-seed worlds can consume different RNG paths; this is not a matched-world counterfactual, a confirmatory sample or proof of causal benefit. All 3/3 prelaunch hashes match postrun. Maximum metal residual ≤4.55e−13 and food-flow residual ≤9.21e−13.

Actual food rations occurred in **5/6 reserve-enabled worlds**. In seed 77/Siege with `imperial`, 12 units remained stored and four food-navigation decisions produced **0 ration**, so accessibility remains incomplete. The reserve-disabled controls produced 0 ration by definition. Starvation ticks with reserve enabled versus disabled are descriptive:

| Seed / initial mode | imperial on / off | optionality on / off |
|---|---:|---:|
| 42 / Nugget | 1250 / 2221 | 2857 / 2892 |
| 24 / Scarcity | 1773 / 1569 | 1883 / 2435 |
| 77 / Siege | 1627 / 1444 | 2240 / 2334 |

The mixed results and divergent trajectories do not establish the effect on starvation or energy cost. The free-pool floor limits **new reservation transfers**, not natural metabolic depletion; the aggregate stock cap is 12 units. Stored food comes from the existing abstract shared nutrient pool and is rationed only when an eligible living ally physically reaches the base: no food cargo, agent teleportation or synthetic fuel.

A witnessed autoplay sequence is seed 42, imperial, reserve on, faction 0: physical base 3 founded at tick 26; uid 4 deposited 15 metal at tick 102, withdrew 4 from base 3 at tick 104, and physical base 7 was founded with uid 4 at tick 208. The log also records interruptions/reassignments during that interval, so this is not claimed as an uninterrupted trip. The two surviving base coordinates are 10.21 units apart. In the same world uid 25 navigated towards friendly base 4 at tick 452 and received an actual 0.2 food ration at tick 460; the recorded positions are within the base reach at ration. These examples prove only the recorded physical transfers, not durable growth across all seeds.

The `optionality` policy estimates concrete legal wait, reported ore destinations and physically conditional same-faction base transfer opportunities; it does not add an indexed action or synthetic reward. An estimated destination/route and available energy are hypotheses; later actual legal actions and local physical conditions are logged separately at the reported coordinates, or the trace is marked as death/mission/timeout censored. It is not evidence that the predicted alternatives were executed, that an old ore report remained true, or that counting alternatives improves survival. In the six optionality worlds, 37 traces reached the reported coordinates and 9 were mission-censored; the runtime did not run a balanced policy-superiority experiment.

## Evidence

Immutable snapshot and complete event traces: `C:\Users\rmanov\Downloads\CHITIN_imperial_food_audit_20261028_v2\` (`PRELAUNCH_MANIFEST.json`, `source/`, `run.py`, `results.json`, stdout/stderr). Source SHA256: `e598658528c79ce1a97bf78c2abd45be55cb864aa7f067bb8549440d03f2d32c`; unchanged baseline runtime SHA256: `e70d900e338550de3e301adfe4d9b3f20d5e5617f17b690cbc5de73a8f78922e`; runner SHA256: `67b2e0e82aae43349f3384e75a17ac0e3a8fe7210ea381ad8bbd179487d88417`; `results.json` SHA256: `04614134d8c4929490308fe6d8d1a938ed2c18790c3706734a064484bd49f481`. A/B parameters and source hashes were fixed before the run; all three files matched afterward.
