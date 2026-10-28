# Local observation and causal OODA experiment

## Purpose and boundaries

The existing unified runtime has no observed natural OODA intervention in the
two recorded smoke worlds. Its inherited controller reads world-wide state.
The new, separately labelled experimental runtime must make decisions using
only the actor's local observations and its own accessible history. It is not
an assertion that a predictive policy wins, nor a replacement for the accepted
unified build until the evidence supports that decision.

## Observation contract

The physical engine may inspect the whole world to simulate consequences.
The controller receives immutable local values, an actor-specific bounded
history and an actor-specific random stream. Information absent from the local
observation is unknown, not zero. A received report may enter memory only via
an explicitly simulated delivery; there is no implicit faction-wide memory.
Legacy global missions, command and predictor remain disabled in this mode
until an equivalent local implementation has been validated. In particular,
disabled imperial missions are not a completed local empire implementation.

The decisive test changes hidden objects or undelivered information while
holding the actor's observation, accessible history and its random stream
fixed. The real decision path must give the same action, target and forecast.
Positive controls change a visible observation or a delivered observation and
check that a policy can respond. Test the native step as well as the isolated
controller. The Python policy interface is a contract for inspected policies,
not a security sandbox for hostile Python code.

## Measured decision chain

Record the observation and own history, candidate-specific predictions,
selected action and target, whether the physical engine attempted and actually
executed it, subsequent replanning, and the observed outcome. A changed
proposal is not an intervention; a selected action is not evidence of physical
execution. Only an executed action's outcome is paired with an observation in
that world. Unchosen alternatives are not silently treated as observed.

Death, a genuinely interrupted observation, a missing actor, a missed horizon,
and a live observation are separate outcomes. Bounded in-memory history must
retain cumulative category counts even when individual entries are evicted;
an actual extinction restart preserves those counts. Such counts do not make
the in-memory history durable across process termination.

## Experiments and claim rules

The registered factorial design separately tests forecast input and the
forecast-sensitive selector, as well as their interaction. Controls receive
the same information and candidate opportunities; measure actual CPU and
wall time rather than inferring equality from nominal operation counts.
Fresh seeds and balanced roles are clustered by world, not by tick. Keep the
pilot distinct from frozen held-out evaluation. Explicitly report which
environmental regimes and opponents were actually covered.

A reproducible controlled branch can establish a concrete chain of information
to selection, execution and measured consequences; its branch worlds are not
observations of the alternative in the original world. A prediction error on
surviving actors is accompanied by death and censoring counts. Neither a
lower prediction error nor a higher number of interventions proves useful
strategic improvement. A claim of advantage requires meaningful outcomes,
credible uncertainty, fair information and comparable compute, and performance
across relevant novel settings. The reference to RSI-Anything motivates
independent component and compatibility checks; it does not establish that
this experiment implements or reproduces that framework. Primary reference:
[RSI-Anything, arXiv:2610.13912](https://arxiv.org/abs/2610.13912).

## Release gates

1. Independent review of the local boundary and accounting, including hidden
   inputs, RNG, buffer overflow and real transitions.
2. Focused regression and native UI tests, then the complete CHITIN suite.
3. Freeze source and preregistration before held-out runs; keep raw evidence,
   all unsuccessful outcomes and version hashes.
4. Independently audit the runner, comparison and result interpretation.
5. Integrate only a demonstrably functioning experimental loop into the GUI,
   with clear limitations and without claiming unmeasured advantage.
