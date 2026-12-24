# Telos attempt logs

## December 24 opening and prayer evidence

The [first staging file](telos-20261224T174244.065468Z.jsonl) reached the
diagonal starting tile. The [second staging file](telos-20261224T180807.160587Z.jsonl)
timed out on the ledge. The [combat recording](telos-20261224T181131.243296Z.jsonl)
starts on that ledge and includes the jump, staging, wake, seven swings and
death. These are two staging captures and **one** combat opening. The final
row of the combat recording has `result=incomplete` and `reason=player_hp_zero`.
The original recorder only set its engaged flag for live controls. New
observation runs also write `engaged` once an active Telos appears.

Schema 1 `state.changes.telos_targets` replaces the whole map when Telos
changes target, including samples without a new animation. It is indexed by
NPC instance and carries runtime ID, target and reason. A resolved target
of kind `none` differs from an unavailable pose. `combat_target` is the
player's own selection.

New schema 1 logs include `state.changes.telos_activation`. When valid, its
`sample_sequence`, attempt-relative `observed_ns`, `game_tick` and both actor
identities describe the original C form change. A later `valid=false` clears
it. On replay, `p1_wake_candidate.native_activation_matched` compares that
record with the independently reconstructed form and target. The field is
absent on older attempts. For a dispatched A/S/G batch, check
`p1_batch_sent.activation_frame`, `activation_tick`, `activation_age_at_send_ns`
and `deadline_margin_ns`, then inspect each `p1_action_confirmed` separately.

Run `python work/telos_zero.py --replay training-data/telos-20261224T181131.243296Z.jsonl`
with `PYTHONPATH=python`. Compare `forecast_tick` and `observed_tick` on
`p1_melee_candidate` and `p1_tendrils_candidate`. Join the melee candidate
to `p1_impact_candidate` by `cue_native_sequence`. The latter closes after
the whole next received tick to detect multiple type 133 marks. Inspect
`impact_tick` for the underlying sample. A gap or ambiguous mark produces
`p1_window_closed`. Neither the source of the damage nor the server prayer
deadline follows from these rows.

When the controller sends a prayer, `dispatch_started_ns` and
`dispatch_returned_ns` are relative to the attempt's monotonic origin.
`prayer_flick_outcome.acknowledgement_delay_ns` measures from dispatch
return to a later matching native frame. Hit rows may link to the
`prayer_request_sequence`, `prayer_ack_sequence` and `prayer_ack_observed_ns`
while the confirmed overhead is uninterrupted. A different session, skipped
sample, queue loss or intervening prayer breaks the link. NPC marks also
require an adjacent recipient sample. The baseline used a held overhead
and has no controller requests.

For `soul_split_evidence`, group by `source_frame_sequence` within the same
attempt and session. The recorder and replay reduce the whole frame to one
player HP interval, including all NPC and player mark sequences. The raw
`npc_hitmark` rows repeat shared HP differences. Never sum them. A delayed
drain, lost data, mismatched source fields or an invalid interval leaves the
group difference unknown. `isolated_positive_sample` selects increases below
the HP cap with Soul Split observed, one active NPC mark and no simultaneous
player mark or inventory change. Even this filter cannot identify the
attacker or exclude regeneration. `heal_verified` remains null. Older captures
without native HP endpoints provide no such interval.

## Manual preparation route

`telos-route-20261118-manual.jsonl` is a compact decoded record of the demonstrated
War's Retreat preparation and Telos practice entry. It retains semantic steps,
native timestamps and scene-scoped observed waypoints. It contains no raw
screenshots, chat or general keyboard stream. The full local recording remains
under `work/`. See the [capture report](../docs/validation/wars-retreat-telos-route-2026-11-18.json).
The endpoint is dormant Telos; no fight or successful automatic replay is claimed.

## Special effects and damage precast probes

`telos-special-effects-*.jsonl` uses schema 1, including failed and incomplete
dummy probes. These are not Telos encounters. Read `attempt_ended.result`,
`encounter_attempt` and `complete_kill` before interpreting them.
`calibration_input_requested` retains the exact native target, binding, resource
state and raw baseline. OS input acceptance never confirms a cast.
`calibration_basic_observed` records a changed action-specific cooldown start;
`special_effect_transition` pairs the input with its raw endpoint and logic clock.
Historical `semantics_validated: false` records remain unchanged; subsequent
analysis is in the [November 18 report](../docs/validation/telos-special-effects-and-precast-2026-11-18.json).

The November 18 `151718` trace contains an unintended physical special after
four basics due to a mode-isolation bug. It supports the first three 1800 ms
basic intervals, not a clean eight-cast cadence pass. The bug is fixed; the
later basic-only repeats completed but retained cooldown gaps. The wider
`154725` capture used Meteor Strike, Overpower, Hurricane and basics, with all
eight cast observations three received ticks apart. The other logs retain target-acquisition failures,
time limits and foreground refusal rather than hiding unsuccessful probes.

The `telos-20261118T155501.788252Z.jsonl` combined boss attempt failed after
Devotion: its input path rejected the Page Down binding before Berserk/renewal.
The opening stopped while the mechanic loop continued, and the player died
without damaging Telos. The failed record is retained alongside the
[transport failure report](../docs/validation/telos-combined-transport-failure-2026-11-18.json).
The fix preflights every opening key and ends the whole run on an opening fault.
`telos-preparation-*` retains bounded setup attempts, including a no-input
failure when the requested main-hand Leng was no longer in inventory.

## Current native P1 captures (schema 2)

`python -m rs3_reader.bot --mode supervised-p1` now also writes one
`training-data/telos-p1-*.jsonl` file automatically. It receives the controller's
owned native telemetry, including all four already-drained event streams. It
does not poll or drain the game again. A failed setup or interrupted run gets
an incomplete report when cleanup can write one. The earlier schema 1 logs and
standalone controller described below retain their own event format.

Schema 2 is a lossless delta format. The first `record_delta` contains `initial`,
the complete decoded controller record. Each later row has `set` pairs of
`[path, value]` and `remove` paths. A path is an array of object keys and array
indexes. Apply removals before replacements in their recorded order. Unknowns,
queue loss, list removals and controller events are preserved. `sequence` orders
records; a missing delta makes the file unsuitable for reconstruction past that
point. A normally interrupted final line may be incomplete and must be reported.

An opt-in `scene_locations` telemetry channel records raw C-acquired object IDs,
tiles, query interval, baseline sequence and dropped counts. Kinds, danger and
timing remain unknown. It is separate from classified hazard candidates and
does not establish an empty or safe arena. See the
[scene-location API](../docs/scene-locations.rst) for synchronous acquisition.

`timestamp_ms`, `observed_ns`, `client_logic_tick` and `game_tick` come from the
source observation when available. `recorded_at_ms` is the time of writing, which
can be much later for imported historical logs. Unknown source timestamps stay
null with a reason. Header ticks describe the sampled frame; stamped native
events inside it retain their original event timing and source identity.

Use the checked decoder rather than treating a delta packet as a native frame:

```python
from rs3_reader.bot.telemetry_attempt import read_attempt_records

with open("training-data/telos-p1-20261117-attempt02.jsonl", encoding="utf-8") as stream:
    for record in read_attempt_records(stream):
        for event in record.get("events", []):
            print(record.get("observed_ns"), event)
```

An `action_attempted` renewal means its input was accepted after Berserk. Only
`optional_item_outcome: consumption_confirmed` establishes a native dose
transition. A retained dose or 120% adrenaline does not prove a Relentless proc.
The corrected coordinator can continue without inventing consumption.

Historical decoded P1 files can be imported without sending input:

```powershell
$env:PYTHONPATH = 'python'
python work/import_p1_attempt.py LOCAL_CAPTURE.jsonl training-data/telos-p1-ATTEMPT.jsonl
```

## Current practice-controller transport and inventory records

The standalone controller supports explicit `--input-backend win32` or
`--input-backend arduino --port COM8`. Live input requires `--pid` for the intended
client; `--port` also selects Arduino. Omitting both transport options observes
only. F12 stops the practice controller; its stop key is separate from the
supervised pilot's Ctrl+Shift+F12. Focus loss pauses input and the native process
lifetime remains pinned. The current machine has no detected Leonardo, so
Win32 support removes that transport dependency. `--ordered-p1` now composes
the ordered opening with the mechanic/prayer path and uses one balanced Win32
call per batch. See the [combined controller](../docs/telos-combined-controller.rst)
for preparation, event names and special-effect gaps. P5 combat and full live
verification remain incomplete.

For example, after replacing `CURRENT_PID` with the intended process:

```powershell
$env:PYTHONPATH = 'python'
python work/telos_zero.py --pid CURRENT_PID --record-attempt --duration 30
```

This command records without input. Selecting `--input-backend win32` enables
the experimental practice controller. A live-input session always writes a
versioned attempt file and records its selected backend.

Schema 1 initial state and deltas now include native inventory/equipment slots
and acquisition status. `inventory_change` retains the native event sequence,
process lifetime, original Unix `event_timestamp_ns` and before/after item
records. The outer sequence remains the attempt's sequence. `queue_loss` reports
inventory loss explicitly. Each queue is drained once and the same owned
inventory events feed the potion outcome monitor.

`potion_use_sent` records the fresh native chord, family, candidate tokens and
pre-dispatch monotonic time; it does not assert consumption. A later
`potion_use_outcome` may identify the exact token, slots and dose transition.
Prayer-point increase is reported separately. Timeouts, queue loss, session
changes and an unfinished attempt preserve unconfirmed outcomes. Inventory
event wall timestamps must not be subtracted from input monotonic timestamps.

## Earlier standalone controller and schema 1

The fallback-key descriptions in this section apply only to the explicit
`--legacy-unmodified-bar-keys` option on the calibrated Compatibility Mode
executable. They are not current-account defaults. Native UI labels now retain
the Ctrl+F prayer chords and Alt/Shift ability chords on the original profile.

Run the Practice Mode controller from the repository root. Stage the character across the gap
with Telos dormant, the melee action bar selected and auto-retaliate active. The controller
uses Telos's animations and phase for prayer flicks, special responses and P4 font and golem
handling. See the coverage table for the evidence and open timing questions. [Setup and bindings](../runescape-knowledge-base/bosses/telos/animation-cues.md) · [Mechanic coverage](../runescape-knowledge-base/bosses/telos/mechanic-coverage.md)

### Running it yourself

Stand on the staging platform with Telos dormant and Revolution on bar 18. Put Freedom,
Anticipation, Escape, Resonance, Dive and the Deflect Magic, Deflect Melee and Soul Split prayers on
any displayed action bar. Reflect is optional. Devotion falls back to `F7` and Surge to `K`
when no bar shows them, and super restores go on the `L` keybind (`--super-restore` changes
it).
For Uppercut the controller sends one jump: Escape (7 tiles back) or Surge (10 tiles forward).
It projects both along the facing direction, snapped to eight directions, within the bounds of
the floor seen this phase. Facing is Telos's centre while attacking, otherwise the last walking
step. Escape is used if it moves the player at least 3 tiles and does not land under Telos,
otherwise Surge if Surge does. The `uppercut_dodge_choice` row records both landings next to
`surge_displacement`. The controller reads their keys from game memory
(`rs3_reader.action_bar_keys`) and logs them as `keys_resolved`; a key passed on the command line
takes precedence. Start the script, click into RuneScape, and wake Telos yourself. After engagement,
leaving the encounter closes its attempt log. Losing focus pauses input until RuneScape is focused
again, stale samples are skipped, and F12 stops the script.
The controller turns on Deflect Melee and takes over when the fight starts. It checks for
the Hold Still stomp at +3 to +6 received ticks, after checking the cursor's landing tile
at +2. Up to two targets are tried per tick when a hover is rejected. At +3 the dodge waits
for a Resonance press due before it could finish. If the player needs to dodge, Dive
prefers the green strip in P1 or red strip in P3 within ten tiles and clear of Telos.
The binding `rs3_snapshot_pointer_walk` confirms the current ground tile under the pointer
before the click. `rs3_snapshot_npc_spatial`, `rs3_snapshot_hazards`,
`rs3_hazard_terrain_height` and `rs3_project_tile` supply the footprint, beam location,
terrain height and screen projection.

```powershell
$env:PYTHONPATH = 'python'
python work/telos_zero.py --port COM8 --legacy-unmodified-bar-keys
```

The enrage is read from memory (low 12 bits of VARP 6359) and logged as `enrage_resolved`;
`--practice-enrage` overrides it. Prayer flicking, timed Freedom, the attempt log and recording
after input ends are always on. Game key codes and slot contents were calibrated
against this account's bars on 2026-11-14. Raw modifier bits are logged but not used: Soul Split
reported a modifier while plain F4 works. An unexpected key shows up in `keys_resolved`.

### Automatic approach

```powershell
$env:PYTHONPATH = 'python'
$frame = Join-Path $env:TEMP 'telos-practice.png'
python work/game_console.py shot $frame
python work/telos_zero.py --port COM8 --practice-0-confirmed --frame $frame `
    --melee $meleeX $meleeY --approach $approachX $approachY `
    --freedom Z --anticipation T --displayed-keys --observe-transition
```

The practice controller relies on Revolution for normal damage. It uses client samples and deterministic Python for the experimental special responses. The separate `python -m rs3_reader.bot` entry point runs the integrated decision stack in shadow mode. The Python prayer planner requires measured protection windows and complete incoming coverage before offering a return to Soul Split. The attack catalogue currently has zero validated protection windows.

## Inspecting an attempt

Confirm the actual ability tooltips before using the example keys. `--displayed-keys` resolves the client window's keyboard layout to physical Arduino keys. `configured_abilities` records the displayed labels and resolved keys.

The practice controller flicks by Telos animation and phase. It uses the measured distance
bands for `28959` and holds melee through the unanimated follow-up from Tendrils release.
For Hold Still, the controller deflects the small hit from +0 through +2 after `28935`, using
Deflect Magic in P3 and Deflect Melee otherwise. If Resonance will take the heavy +4 hit,
Soul Split returns from the start of the tick in which Resonance is due or was pressed, so that
Resonance heals the full hit. `prayer_window_released` records this. Otherwise Deflect Melee
stays for the heavy hit. If Resonance cannot take it, Disruption Shield is cast: Spellbook Swap
(`I`) and then the spell (`O`), both off the GCD. It goes right after the small hit when
Resonance is cooling, otherwise at +3 unless Resonance is pressed or due in that tick, since
the two must never be up together. Its 60 s cooldown is timed by the controller. Devotion
remains the fallback while the shield is not ready. It is pressed when it is bound, ready and
affordable (50% adrenaline), and the GCD slot is one Resonance cannot use.
For the P4 anima bomb, the typeless hit started 2.26–2.32 s after `28942` was observed in all
four logged bombs, at the start of cue tick +4. Resonance and Disruption Shield block one hit
only, so they are pressed 1.75–2.05 s after the cue, during tick +3. Resonance is used if its
GCD slot falls in that window, otherwise the shield. Reflect may go from 0.6 s while the shield
is not ready. Golem hits can still use the shield up first. GCD abilities are pressed only in the last 200 ms of the GCD because
ability queueing is off. `ability_sent.gcd_at_press_ms` records the time left, and
`ability_press_skipped` marks a GCD window that passed while deciding.
In P1 the controller keeps the player on the green strip, using only tiles in melee reach of
Telos; auto-attack undid every landing out of reach. In P3 it blocks the red strip at all
times. It walks onto the nearest strip tile even out of reach, since a walk drops the attack
target and the player stays. Once on a strip, in P1 or P3, the player only moves for mechanics.
The reader lists a moving window of strip tiles, so the arrival tile stays anchored after it
leaves that list. The anchor ends when a mechanic moves the player or the listed strip runs
along a line that misses the player's tile. A hover on a tile listed in the last two ticks
still validates, and a rejected hover is retried once in the same tick. After walking onto a
tile in reach it clicks Telos again. When every listed P3 strip tile is under Telos, he is
standing on the beam at the wall. The player then Dives onto the strip end farther from his
centre to displace him (`beam_under_telos_dive`), because a walk click there would attack him.
`beam_under_telos_waiting` marks a tick when Dive is cooling or kept for the Hold Still stomp. It never lands under Telos. Dive is
used only for tiles in reach and within Dive range, while it is ready and Hold Still is not the
forecast special. Its cooldown is read from Bladed Dive's shared timer. `beam_feeding` rows
show whether the meter still rises in P3. The stomp dodge treats 5 tiles from Telos's centre
as unsafe. Each attempt is a `beam_keep_move` row with the verified
hover. `beam_keep_arrival` and `beam_keep_departure` mark changes in standing on the strip.
Moves wait for a tick with no protection press and yield to Escape, the stomp dodge and the P3
virus walk. In P4 the anima bomb `28942` gets Resonance, or Reflect if bound with `--reflect`
or on a bar. Its `ability_sent` reason is `Anima bomb`.
Uppercut and the phase cues `28963` and `28930` do not schedule protection. A
`prayer_transition_lockout` row marks when prayer inputs pause at a phase handoff or resume
on the first recognized attack. A toggle is only resent after its overhead appears or 1.2 s
passes. Server protection deadlines remain unmeasured.

`--practice-enrage N` runs above 0%. It locks the first observed Telos maximum HP and assumes the
quarter phase split. See the coverage table and individual traces for timing evidence by enrage.

`--timed-freedom` trials the first clear GCD at received-tick offsets +4 through +7 after `28935`. The observed cast acknowledged one tick after dispatch at +4. This measures the cast path and leaves the landing response unverified.

Each file starts with `attempt_started`. The first `state` row includes the initial `changes` object. Apply subsequent state changes as top-level field replacements. `sequence` orders rows, `timestamp_ms` is Unix time, and `elapsed_ns` and `observed_ns` are relative to the same attempt origin. `client_logic_tick` is the client clock. `game_tick` carries the client's received server-tick counter when valid. `received_tick` rows mark observed counter changes and loss of validity. Receipt time has no calibrated relation to the server's protection check.
In captures made before the prayer outcome timestamp fix, use `sequence` to order a prayer
outcome and the immediately following request or attempt end. Their `elapsed_ns` values can
appear a few microseconds out of order.

`actors` maps attempt-local instance IDs to `[config_id, current_hp, max_hp, action_animation, movement_animation]`. `actor_tiles` maps the same IDs to `[x, y, plane, same_world_confirmed]` when the reader has a tile. `ability_cooldowns` maps ability struct IDs to `[reason, start_client_tick, end_client_tick, active]`. A missing timer stays unknown. NPC and player hitmark rows retain native timing and recipient evidence. Hitmarks lack an attacker field.

`effects` records the native player-effect entries, validated presence and raw candidates.
The raw expiry stamp is logged on change. For an entry with validated expiry, compare
that stamp to `client_logic_tick` to reconstruct the countdown.

`beam_tiles` contains `[kind, x, y, plane, config_id]` tuples for the green, black and red
streams. `beam_ground_heights` adds `[x, y, plane, fine_height]` for tiles the reader can project.
`camera_viewport` records the render width and height followed by the physical width and height.
The practice controller reads encounter VARP `6362` in P2 and P3. Join `anima_virus_detected`,
`anima_virus_move`, `anima_virus_beam_arrival` and `anima_virus_outcome` by `onset_tick` in
the same phase. The outcome `cleanse_confirmed` requires the countdown reset and a matching
`anima_stream_cleanse_observed` message ID. `timer_cleared` means the countdown ended without
the message. The nearest logged beam row can be one tile away when a cleanse occurs.
Movement rows include the projected target, the observed default action and tile in `hover`,
and the verified `walk_target` and `dispatch_tick` when a click is sent.
At 50 prayer points or fewer the controller drinks one super restore dose with `L`
(`--super-restore` changes the key). It waits for the points to rise, or for 2.4 s, before
the next dose. Each dose is a `super_restore_sent` row.
At the first Telos attack of each phase, after any handoff lockout, the up arrow is held for
3 s to raise the camera fully (`camera_lift_started`, `camera_lift_ended`). Each prayer or
ability chord releases every key, so the arrow is pressed again until the 3 s have passed.
During P2 Onslaught the controller always walks into the black stream while it feeds Telos;
the old `--block-black-stream` switch is accepted as a no-op. Read `beam_feeding` and
`beam_move` alongside player tiles, VARP `6363` and successive `28959` cues to verify the
player blocked the stream and the meter drained.
A log with no `attempt_ended` was interrupted before the writer could record its outcome.

For `npc_hitmark` rows with `event_timestamp_ns`, that field is Unix time and
`observed_ns` is the monotonic sample start relative to this attempt. Older NPC
hit rows mistakenly subtracted the monotonic origin from Unix time. Ignore their
`observed_ns` when comparing with switches. Use the original client tick fields.

New NPC hits carry `source_frame_sequence`, `source_scene_epoch`, `source_game_tick`,
`observed_client_tick` and `overhead_at_sample` from the C queue. The row header
describes the drain frame, which can be later. Check `same_session`, queue loss,
`adjacent_recipient_sample` and `sample_interval_ns` before using a sample.
`sample_hp_delta` is the difference between `player_hp_at_sample` and
`previous_player_hp`. Group by session and source frame. A multi-hit attack
repeats the same change on every recipient record. Count it once. Missing HP,
an initial observation or a gap leaves the difference null. Even a positive
delta with Soul Split active does not identify the source of the healing.

Join `prayer_flick_outcome.request_sequence` to the original `prayer_flick_sent` row. An
`acknowledged` outcome confirms the overhead observed in the client and records the sampling
tick. Compare it with the recipient's hitmark and its client clock to assess the window.
The switch carries the cue of the protection window that selected it, including during an
overlap. `overhead_at_sample` gives the prayer from the hitmark's native frame when it was
available, including intermediate cursor checks sampled by the controller.
For Hold Still, compare `stomp_preflight`, `stomp_dodge` and `stomp_walk_fallback` with
`stomp_dodge_result`. The preflight only records a cursor check at +2.
Join the response to `npc_animation` by `cue_native_sequence`. `hover` records the sampled
Walk tile, MiniMenu cycle, and source frame and client logic tick. In P1 and P3, a verified
beam destination also carries `hover.beam_config`. `clear_of_stomp` records displacement
outside the estimated radius, and `landed_on_beam` confirms that the observed player tile
was on the strip. `observed_tick_delta` gives the position sample's offset from the cue.
Check it against the hitmark. In one live P3 attempt, Dive moved the player at +8 and the
stomp still landed at +9.

For P4 fonts, follow `font_charge_started`, `font_arrival`, `font_charged` and
`font_released` by `font_instance_id`. The charge must reach a charged actor config.
At release, `in_range` and `player_hp` report the position and HP when the actor
changes to a released config (`22902`–`22904`) or disappears after the measured hold.
`font_lost` records an earlier disappearance. Use the surrounding hitmarks to
check the damage outcome.

A `font_move` row with `waypoint` records an intermediate destination toward an
off-screen font. Its native hover must resolve to a nearer tile on the same plane.
Join its `received_tick` or game tick to `font_waypoint_outcome.sent_tick`, then
compare `distance_before` and `distance_after`. `font_arrival` confirms the actual
charging ring was reached.

`font_charge_pulse` pairs the charging actor's health decrease with a nearby type 144
`player_hitmark` from the existing native hit queue. Match `player_hit_sequence` to the
hitmark's `native_sequence`. `font_resonance` records the cue and predicted hit ticks,
the press tick and the GCD at press. Match it to `font_resonance_outcome` by font instance
and expected hit tick. The outcome records the observed cooldown and the paired pulse
damage. A missing damage field means the charge decrease and hitmark could not be paired.

To suspend auto-retaliate during font charging, add `--auto-retaliate X Y` to the
automatic approach command. Use the centre of the auto-retaliate icon in the same
`--frame` PNG and hover it in staging to confirm its label. On Compatibility Mode,
`auto_retaliate` in the state reflects the `rs3_snapshot_auto_retaliate` result.
Compare the requested `auto_retaliate_sent.enabled` value with
`auto_retaliate_outcome.observed`. The controller restores an initially enabled
setting after charging or when the attempt ends with the game in focus. A
`auto_retaliate_restore_deferred` row means the final setting needs checking.

`phase_5_handoff_started` records the old Telos actor at zero HP. The controller
waits for the new actor and packed phase to agree, then records `phase_5_observed` and
keeps logging native state in the same file. Reaching the handoff alone leaves the
attempt incomplete.

The read-only recorder also waits up to 18 seconds across the P4 actor gap
after observing zero HP. Replay a compact attempt without a client or input
device from the repository root in PowerShell.

```powershell
$env:PYTHONPATH = 'python'
python work/telos_zero.py --replay training-data/telos-20261114T173454.045394Z.jsonl
```

`replay_finished.complete_log` indicates that an end record was present.
The attempt's own result remains authoritative. P5 candidates require
the instance bit, packed stage and a unique actor 22908. Match
`p5_attack_candidate.cue_native_sequence` to `npc_animation.native_sequence`.
`target_at_sample` is available only on a matching native source frame.
`hit_offsets_client_ticks` are possible impact intervals relative to the
application stamp. `overlapping_other_style` lists competing cues.
Join `p5_impact_candidate.player_hit_sequence` to the corresponding
`player_hitmark.native_sequence`. Multiple matching cues remain ambiguous.
`p5_window_closed` retains unresolved cues on expiry, queue loss or interruption.
These observations send no input and establish no server check deadline.

For phase 4 golems, join `golem_prayer_cue.cue_native_sequence` to the stamped
`npc_animation` and any associated `prayer_flick_sent`. Inspect `prayer_flick_outcome`
and the overhead on nearby player hitmarks within `first_hit_client_tick` through
`last_hit_client_tick`. Two golems can swing together. A player hitmark gives the
recipient and timing, so use nearby cues to assess attribution.

`anima_bomb_observed` records a phase 4 cue and the response window in milliseconds from
its observation. The opener sequence `28930`, three `28929` melee attacks, then `28959`
has a later impact than `28942`. Match the cue, defensive press, cooldown or spell
acknowledgement, and nearby type 144 hitmarks to check the outcome.

`anima_bomb_preceding_hit` links the ordinary `28942` bomb cue to an earlier melee,
magic or blocked hitmark by `player_hit_sequence`. With a complete NPC sample free
of golems and no Disruption Shield available, this can open the preceding GCD slot
for Resonance. Use `ability_sent.gcd_at_press_ms`, the `state` GCD fields and the
cue timestamp to check where the press fell.

Join an `ability_sent` row to the `npc_animation` row whose `native_sequence` matches `cue_native_sequence`. Use `cooldown_acknowledgement` and `surge_displacement` for later observations. A cooldown acknowledges a cast. Dodge success, damage prevention and healing each require their own evidence. Inspect `queue_loss` and `attempt_ended` before interpreting a run. The first practice trace predates NPC tile and NPC hitmark logging and has no explicit Anticipation acknowledgement at the phase boundary.

```powershell
$attempt = Get-ChildItem training-data/telos-*.jsonl | Sort-Object Name | Select-Object -Last 1
Get-Content $attempt | ForEach-Object { $_ | ConvertFrom-Json } |
    Where-Object event -In 'ability_sent','cooldown_acknowledgement','queue_loss','attempt_ended'
```

These logs contain decoded encounter fields and local event numbers. Keep images, chat, account names, process-memory dumps and executable files out of this directory.
