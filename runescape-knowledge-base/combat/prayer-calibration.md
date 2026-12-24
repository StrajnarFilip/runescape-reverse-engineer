# Soul Split and protection calibration

## 952-5 held Deflect Melee, 300% practice (2026-12-24)

The [staging log](../../training-data/telos-20261224T174244.065468Z.jsonl)
shows curse variable 3275 at 512 (row 687), 262144 (723) and zero (759).
The last decoded overhead remained unknown because 3273 was absent.
The [combat log](../../training-data/telos-20261224T181131.243296Z.jsonl)
shows Deflect Melee on every opening mark. No prayer toggle ran during combat.

| 28929 tick | Hit tick | Type 133 amount | Client ticks from animation stamp to mark start |
| --- | --- | --- | --- |
| 509 | 510 | 833 | 25 |
| 513 | 514 | 1137 | 30 |
| 517 | 518 | 682 | 29 |
| 521 | 522 | 803 | 30 |
| 525 | 526 | 939 | 30 |
| 529 | 530 | 878 | 30 |
| 533 | 534 | 1177 | 30 |

This trace has 28 NPC marks with adjacent player HP and source overhead.
On two of them HP increased by 20 while Deflect Melee was active. At tick
548 two NPC marks share one +4,993 HP change and a player type 143 mark.
Never count that increase twice or credit it to Soul Split. The four-tick
spacing is a forecast for this opening. Recheck every cue because beam
effects can alter cadence. The server check and earliest safe switch back
remain unmeasured on this build.

**Post-run check.** The client identified the 5,200 recovery as the Defence
skillcape revival and showed a shared 30-minute cooldown. This is a label
from the game interface, separate from the native observations. Do not infer
the source of every type 143 mark from it. In replay, the 28 marks yield 27
distinct HP intervals. The tick 548 interval has two player marks and two
NPC marks. No interval passes the isolated Soul Split gain filter.

## NPC hit timing and Soul Split evidence (2026-12-24)

**Observed in replay.** The [250% trace](../../training-data/telos-20261115T050912.459288Z.jsonl)
records two NPC marks and a single 302 HP increase at logic tick 11010.
It also records HP increases with protection active. Neither HP gain alone nor
the sum of mark amounts establishes Soul Split healing. The old NPC event clock
mixed Unix and monotonic time, so use client ticks for those rows.

**Native fixture check.** `rs3_npc_hit_events_since` retains the source sample's
monotonic time, local HP, previous adjacent HP, overhead, scene and received tick
in the existing NPC event ring. `Reader.drain_events()` reads this extended
record. Delaying the drain across a prayer switch preserved the original
overhead. A missing sample invalidated the HP difference. Verify these fields
in combat before assigning any healing outcome. Attacker identity, concurrent
damage, other heals and the server prayer check remain unresolved.

## 952-5 curse activation (2026-12-12)

**Observed, outside combat:** on the hash-pinned 952-5 client, fresh native UI
labels mapped Ctrl+F1/F2/F3/F4 to Magic/Ranged/Soul Split/Melee. Each issued chord
was followed by its matching C overhead state: curse variable 3275 held 128,
256, 262144 and 512 respectively. HP stayed at 10,400. The initial absent sparse
curse entry correctly remained unknown until activation populated it.

The continuous second capture contains Melee, Magic and Ranged. It ended before
Soul Split and the final Melee check; those two have separate native observations.
Exact input times were not instrumented. These checks establish activation,
not combat latency, server protection deadlines or attributable Soul Split healing.
No fight or automatic flicker ran. Prayer later drained while left active during
analysis; the Altar of War restored it to 990, with all overheads then off.
[Compact evidence](../../docs/validation/prayer-baseline-952-5.json)

A subsequent read-only, 40-frame readiness inspection found fresh resources,
pose, target, inventory/equipment, action-bar data and loss-free queue status in
every frame. The received ordinal became available after warm-up in 35 frames.
Idle GCD state was `not_set`; effect semantics and complete castability remain
unvalidated. Telos-specific fields were unobserved at War's Retreat, which does
not itself establish that their acquisition is missing. The combined full-fight
controller still refuses combat input on this build.
[Readiness report](../../docs/validation/telos-ladder-readiness-952-5.json)

## 952-4 repeated-action acquisition (2026-12-05)

**Static finding:** the hash-pinned 952-4 actor embeds its animation component
at `+0x310`, whose action slot is at `+0x788`. The application routine commits
the sequence at slot `+8`, then writes its supplied stamp at slot `+0x7c`:
actor `+0xb14`. Four loaded-code guards pin these field accesses. The C event
collector rechecks the stamp and retains new applications with an unchanged
sequence ID. Its existing Python binding and attempt-log fields carry this
raw stamp; no new public struct layout is needed.

**Observed, outside combat:** 1,605 native samples over 25 seconds stayed in
scene 30 on the intended account. Nine stamped events included one repeated
active sequence ID, with zero queue loss. The sampled logic clock was zero or
one count ahead of the stamp in these nine observations. The first, earlier
30-second check was in the lobby and produced no valid animation observations;
it does not count as validation.

**Still unknown:** Telos repeated-attack coverage on 952-4, complete stamp clock
provenance, server protection deadlines and Soul Split healing attribution.
This finding changes acquisition only. It does not enable automatic prayer
switches or inherit older-build combat calibration.
[Compact evidence](../../docs/validation/npc-action-stamp-952-4.json)

## Current binding source (2026-11-17)

**Observed:** the original-profile native UI accessor resolved the current
account's Ctrl+F1/F2/F3/F4 chords for Magic/Ranged/Soul Split/Melee. It also
resolved Alt+G for Devotion and the P1 rotation's letter and Page Up/Down keys.
These decoded modifier masks differ from opaque VarClient modifier codes.

**Controller integration rule:** use the guarded C UI role/chord label, exact
consumer sample, process lifetime and selected preset. Re-read the role before
input. A failed native label must not fall back to the older Compatibility
Mode account's plain F1/F3/F4 or its guessed defensive and potion keys.
The old unmodified-key calibration remains a separately named opt-in research
source. It does not establish the current account's key or a prayer deadline.

## Earlier timing captures

The existing `rs3_reader.telos_prayer` prototype evaluates a melee-protection switch on sequence `28929` and an experimental return to Soul Split. The 600 ms hold is a replay parameter. The confirmed association for `28929` comes from 300% P1. Validate it at 0% and measure the intervening hits before trusting either transition.

Run a shadow capture before crossing onto the arena in Practice Mode. Keep Deflect Melee active as the P1 baseline. Manually use `Ctrl+F4` and `Ctrl+F3` for controlled switch observations when there is time to confirm the overhead. The shadow trial records hypothetical decisions, manual key edges, actual overheads, raw NPC action applications, and native player hitmarks in one clock domain.

```powershell
$env:PYTHONPATH = 'python'
python -m rs3_reader.telos_prayer --shadow-trial --enrage 0 --duration 300 --output outputs/telos/0-practice-01.jsonl
```

Record the visual phase and expected attack alongside the trace. Compare ordinary attacks and multi-hit specials separately. A hitmark lacks attacker identity, and a client overhead acknowledgement does not identify the server's protection deadline. Require repeatable results, zero event losses, and enough coverage to justify returning to Soul Split. Keep the trace local. [Planner and prior calibration](../../docs/prayer-flick.rst)

**Observed on 2026-11-14, 0% P2.** Both practice attempts entered P2 with Deflect Melee, sent Freedom for `28935`, and observed no cooldown acknowledgement. The overhead read `none` at 6,601 and 8,328 HP respectively, with 873.4 prayer points in both attempts. The traces preserve the overhead transitions and subsequent hitmarks. The cause of the overhead loss and the protection deadline remain open. [First attempt](../../training-data/telos-20261114T075101.613778Z.jsonl) · [Second attempt](../../training-data/telos-20261114T075957.862524Z.jsonl)

**Observed later on 2026-11-14, 0% P1 and P2.** In two tick-indexed Hold Still sequences, type `133` marks appeared two and four received ticks after `28935`. Deflect Melee changed to `none` eight received ticks after the cue, and a large type `144` mark followed one tick later. A Freedom input at the cue landed during an active GCD in both traces. The timing is client-side and the samples still need causal attribution and server protection-check measurements. [P2 sequence](../../training-data/telos-20261114T081053.312859Z.jsonl) · [P1 sequence](../../training-data/telos-20261114T081521.298786Z.jsonl)

**Practice controller logs.** `prayer_flick_outcome` records whether the requested overhead appeared in the client within the 1.2 s acknowledgement window. It refers back to the issued toggle and records both the issue and observation ticks. The acknowledgement window is the toggle retry timeout. The received hitmark and the server protection check require separate evidence. [Log format](../../training-data/README.md)

In the 500% run that ended in phase 2, 62 of 68 requested flicks were acknowledged. Four timed out in P1 and two in P2. The trace preserves the requested overhead, observed overhead and source animation for each. [500% attempt](../../training-data/telos-20261114T194114.813483Z.jsonl)

Five of those six timeouts followed the repeated transition animation `28963`. The last
followed the `28930` opener, four ticks after the phase field changed. The first accepted
request after the switch was issued at +15, on Tendrils. The controller pauses flick dispatch
from the transition cue until the first recognized attack. Other runs put the first observed
accepted request as early as +10, so the phase field alone cannot establish the input deadline.

In the [250% lockout trial](../../training-data/telos-20261114T194717.352574Z.jsonl), the
controller paused at 4995, the phase field changed at 5008, and the first recognized attack
at 5023 resumed flicking. Deflect Magic appeared at 5024. All 66 prayer requests in the run
were acknowledged. The player died to a later phase 2 barrage.

The [250% scaled-projection trial](../../training-data/telos-20261115T050912.459288Z.jsonl)
acknowledged all 103 flicks and recorded no event queue loss. Confirming the Walk destination
can take an extra native sample. The controller carries Telos animation cues from those samples
into its next poll, using the original received tick when available.
