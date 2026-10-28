# Local imperial discovery — development experiment

`DiscoveryImperialWorld` is an opt-in adapter, not the running integrated GUI.
Its policy receives the same immutable local observations and personal memory
as the local world. It does not read the engine's founding cost, spacing, or
link distance when it chooses a site, gathers resources, or saves a reserve.

Initially the founding cost is **unknown**. After an actual successful local
founding, the same actor receives only its own immediately measured metal
before and after that action. The bounded, expiring median is an **estimate**,
not a guarantee about another location, actor, or future regime. A rejected
attempt identifies no cause; the actor temporarily avoids a repeated point.
If it returns after the cooldown, a bounded local fingerprint must have changed
at selection and again at actual physical contact, or the attempt is suppressed
without being logged as a physical failure. The fingerprint deliberately uses
quantized local inputs; it can miss subtle relevant changes or treat an
irrelevant visible change as sufficient. After the memory expires it may try
again. This is a design tradeoff, not proof of optimal exploration.

A goal received from a recorded, physically contacted base is labelled
`base_contact`; no goal is transmitted by death alone. The alternative
`optionality` policy uses only a visible-position proximity proxy. It does not
claim that nearby candidate sites will actually be legally buildable; future
feasibility remains unknown until physically tested. The engine still supplies
the legal action list, and configured safety/reproduction preferences and
memory bounds are engineered. No prediction of offspring energy is provided.

Controlled tests cover a modified physical founding cost of seven with the
metal carrier changed consistently, equal initial decisions before the hidden
change becomes observable, learning the actual cost after success, a real
step with hidden world changes, local goal inheritance, conservation, and
identity/safety/retry handling. They do not establish all possible histories or
isolate arbitrary hostile Python from the process.

Two exploratory runs of 1,000 ticks each on previously used development seeds
24511/24512 had 698 physical rejections before the contact recheck versus 695
after it, and three unchanged-context retries were suppressed. Both runs had
33 successful foundings and 35 births in total. These are descriptive runs,
not a randomized comparative or held-out result; the recheck reduces only a
small part of the observed 695 failures and does not establish improved
survival or strategic value. The detailed inputs, hashes and event records are
`C:\Users\rmanov\Downloads\CHITIN_discovery_retry_before_20261028.json` and
`C:\Users\rmanov\Downloads\CHITIN_discovery_retry_contact_20261028.json`.

For composition, a per-actor policy wrapper must delegate `bind`,
`observe_founding`, `observe_rejection`, `_can_try`, `cancel_stale_intent`, and
`found_result` to that actor's private discovery policy. The engine callback
remains one-way, and an overridden imperial intent must not execute afterward.
This adapter has not yet been integrated into the learned-OODA GUI.
