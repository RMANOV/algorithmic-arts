# Strict-local factorial pilot registration

This is a development pilot, not a registered confirmatory test of strategic
advantage. Registration precedes any execution of this harness.

## Question and four arms

Use the same CHITIN physical world and strict-local observation/memory policy
in all arms. A two-by-two intervention combines predictor input (constant
energy trend versus the agent's observed trend) and selector (reactive reserve
versus action-conditioned forecast). The trend model is calculated in every
arm; the control masks its result. Operation counts are shared by design, but
measured process CPU remains an outcome and is not assumed identical.

Forecasts predict the actor's energy five ticks after either BUILD or the
locally available non-BUILD alternative, including the observed instant cost
of BUILD. They are hypotheses, not calibrated probabilities or clairvoyance.
Only the selected action's outcome is observed in a world. The nonselected
forecast is explicitly unobserved. Future replanning and intervening physics
remain part of the measured outcome; any missed deadline, interruption, death,
or incomplete horizon is categorized separately.

The reactive control first responds to nearby threats and otherwise uses a
fixed 76 energy reserve before BUILD. The forecast selector only changes this
choice at a real BUILD opportunity, requiring predicted parent energy >= 36.
This is a candidate mechanism, not a hand-tuned claim of superiority.
Immediate danger is an enemy within 3 units or the existing visible-hazard
rule; a distant visible enemy does not by itself suppress a BUILD opportunity.
This criterion was adopted after a 12001/role-0 development diagnostic exposed
that excluding every enemy within the 18-unit sensor radius produced zero
opportunities despite actual BUILD decisions. That diagnostic is not a holdout.

## Evidence and stopping rules

Each focal BUILD-gate opportunity records initial observation identity, offered
action-specific forecasts, the actually chosen action and target, and the
physically observed BUILD attempt/success, movement, or ore transfer; decisions
outside this gate are counted by reason and do not have outcome records. Death, missing agent,
episode change, and administrative cutoff are not discarded as successes.
Compare predictor absolute energy errors on the selected action with both
survivor counts and deaths/censoring; do not attribute unobserved alternatives.
Report decision changes, execution rates, fixed-window faction populations,
surviving offspring, deaths, and CPU/wall time by world/seed. A world/seed,
not a tick or agent, is the independent clustering unit. Equal seed provides
matched starting conditions only; actions can cause RNG and worlds to diverge.

The primary endpoint is focal descendants first observed alive at the end of a
tick at age >=110, divided by the actual initial focal founder count. Age 110
is the minimum reproductive age, not proof that every other condition for
reproduction is satisfied. The target observation window is 1,000 ticks. A
world ending early on a winner or global extinction is a competing termination:
record its time and partial count, and mark the 1,000-tick rate censored.
Complete-case-only comparisons are conditional and can be biased; missing
windows preclude a claim that the primary endpoint was fully observed.

Before holdout, this experiment's practical target is an improvement of at
least 0.25 age-110 descendants per original founder for P1S1 versus P0S0,
equivalent to one additional descendant per four founders. Require a lower
95% seed-cluster bootstrap bound of at least 0.25 and full paired 1,000-tick coverage to
claim that endpoint passed. Also report focal extinction difference with its
interval and require no higher observed rate as a safeguard; this does not
establish equivalence. Mean actual process CPU per executed tick <=110% of
P0S0 is an operational target, not an already established equal budget: report
the seed-cluster interval, total CPU and ticks executed, including setup cost,
and do not claim equal or bounded cost if uncertainty does not support it.
If any requirement is unobserved or fails, report the outcome as inconclusive
or target not established, not proof that no benefit is possible.

On each matched seed/role/regime/opponent unit evaluate P1S1-P0S0, predictor
main effect ((P1S0-P0S0)+(P1S1-P0S1))/2, selector main effect
((P0S1-P0S0)+(P1S1-P1S0))/2, and their interaction
(P1S1-P1S0)-(P0S1-P0S0). For forecast error, exclude an unexecuted BUILD from
the executed-action MAE but retain it in the opportunity denominator; similarly,
unavailable or stale prior energy is labelled unknown and uses a reference
fallback, never a measured zero trend.

Default run is development seeds 12001-12004, 1,000 ticks, each of six faction
roles as focal in all four arms, rotating run order. Two conditions cross this
design: a stable regime or a switch to Scarcity after tick 500; and opponents
using the same local reactive policy or a cautious variant that retreats from
visible enemies within 8 units and reserves energy before birth. All arms in
each matched condition use the same opponents. Record switches that never
occur because a world terminates early. These seeds are separate
from previous 3001-3195 and 9761-9762. They are still a pilot, not a protected
confirmatory holdout; no inferential or superiority claim is made from them.
The held-out evaluation uses 16001-16012, a preregistered independent set,
and must be run once on frozen sources after pilot design is fixed, under all
pilot regime/opponent combinations plus a previously unseen Tempest-switch at
tick 500 against both opponents; this is an additional, separate generalization
stratum, never a post-hoc substitution. Any software smoke test of that path
uses a different seed and is not scored or used to tune strategy. Report the
unseen stratum separately as well as the overall analysis. The holdout may run
as two BelowNormal processes with disjoint seeds 16001-16006 and 16007-16012;
the frozen merge script verifies the complete factorial matrix, matching
source/protocol hashes, no overlap, raw hashes and counts, before producing a
deterministically ordered merged dataset. Stop on
source hash drift, exceptions, inconsistent counts, or invalid output; never
silently discard runs. Expensive runs are executed BelowNormal.

Prediction accuracy is separately measured as reference absolute error minus
measured-trend absolute error on exactly the same selected, observed and
physically executed records with available history. Report count by action and
resample seed clusters for an interval. This does not infer performance for
unchosen actions or all possible actions.

World results are appended as durable JSONL records to a new file; the small
progress manifest is atomically replaced. A completed manifest records the
JSONL hash and count plus source hashes before and after. An interrupted run
is not complete and is never overwritten. A completed test shows behavior and its
measured consequence, not strategic success unless differences and cost are
both credible across held-out worlds, positions and regimes. This pilot does
not by itself cover unknown adversaries or equal wall clock budget. Do not claim
the broader goal is established from it alone.
