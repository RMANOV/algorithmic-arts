# Post-switch local hazard: development protocol

Registered before any natural run of this harness. This is a developmental
mechanism test, not a confirmation of general strategic advantage.

## Question and competing decisions

At a decision at or after tick 500, the agent may see the radius, position,
kind and warning state of a nearby flash. It does not receive the hidden age,
future discharge tick, future random numbers, or an unobserved trajectory.
All controllers receive the same immutable local observation, private history,
legal action set and per-actor RNG.

All five arms use the identical strong reflex during a shared 500-tick warm-up.
The experiment enables the alternative selector at the next decision after the
warm-up, identically in both stable and Tempest worlds. This is a controlled
experimental activation, not an observation of the hidden future regime or a
claim that a naturally running controller detects that a regime has changed.

The strong reactive reference immediately escapes when inside radius + 4. It
also escapes a visible warning if its native target's line segment enters the
visible flash radius within a conservative six-distance reach. This fixed bound
is a configured safety margin, not a learned speed nor a proven universal
maximum. Existing active-hazard and low-health survival responses take priority.
When no warning intersects, the underlying local reflex remains in control.

The candidate estimates displacement per tick from two of the actor's own
decision observations, multiplies it by a fixed ten-tick decision horizon and
compares the reachable segment against the same visible radius. It can keep a
native target where the reflex would retreat only when its estimated reach does
not enter the radius. That estimate is explicitly uncertain, may underestimate
the next movement, and does not predict whether a warning becomes harmful.
With no recent own movement history the candidate uses the same strong reflex.

Factorial arms: P0/P1 (fixed reach / observed displacement) × S0/S1 (strong
reactive selector / forecast selector). All four calculate both quantities;
only the selected arm changes the decision. A fifth pure-reflex arm does not
calculate the observed forecast and is timed separately. It is the practical
cost reference; equal nominal work in the four factorial arms does not imply
equal real CPU. The same output journal is kept in each arm.

## Outcomes, accounting and limits

Record every focal decision after 500, its local snapshot, preceding own
position/time or explicit unknown, visible warning, baseline and executed
action/target, decision change, actual movement, mining, flash contacts and
energy/health over 10 movement slots including the decision tick (t through
t+9), with position per executed tick and
subsequent replans. A physical call is not equated
with movement or benefit. Subsequent replans are separately recorded. Only the
selected action's outcome is factual; unselected alternatives remain unknown.
Death, missing actor, missed horizon, winner/extinction and end-of-run cutoff
are separate labels. Do not discard observed death or report censored outcomes
as successes. One world/seed is the inference unit, not repeated decisions.
The native-route forecast may be scored against a physical path only if its
action and target were actually selected, history was available, the full
window was observed, and there was no replan. A reflex retreat cannot supply
the factual outcome of the unchosen native route.

The preregistered development grid is seeds 25011–25014, roles 0 and 1,
stable versus a Tempest switch at 500, and five arms, 750 requested ticks: 80
worlds. These seeds were absent from the project lab and test sources when this
protocol was registered. The prior development diagnosis of 43 geometric
intersections is not treated as physical damage or independent events.

Report denominators for post-switch decisions, warning exposure, fresh history,
reactive interventions, changed decisions/targets, actual movement, flash
contact, death and all censoring. Report separate process CPU and wall time.
Measure focal post-switch decision CPU separately, using the same instrumentation
across arms; this timing still includes shared harness overhead and is not a
guaranteed production overhead measurement.
Decision windows can overlap: a contact can appear in multiple journals, so
world-level physical totals count each focal contact once rather than summing
over the overlapping decision records.
The health loss recorded for hazard contact is the net change across the entire
engine contact handler, which can mix hazard types or recovery. It is not an
attribution of gross damage to flash; flash contacts are a separate counter.
Do not select a winner from one run or claim that lower escape frequency is
useful; benefit requires a comparable reduction in cost without unacceptable
physical loss and with uncertainty. If natural eligible opportunities are zero,
record zero; a manually arranged scene is an explicitly controlled mechanism
test, not natural evidence.

Any later held-out comparison must freeze reviewed code and a new protocol and
use fresh seeds. This development exercise does not authorize tuning on the
previous 16001–16012 holdout or presenting its partial outcomes as new data.
