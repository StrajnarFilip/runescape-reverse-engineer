Client profiles and update evidence
==================================

The DLL supports the original 951-3 executable, its existing Compatibility Mode
variant and the independently mapped 951-4 and 952-4 acquisition builds. Each profile pins
the whole executable SHA-256, loaded instruction bytes, domain callbacks and
typed actor/context vtables. No runtime signature scanner guesses offsets.
The public C ABI and caller ownership are unchanged.

951-4 mapping
-------------

``profiles/profile_951_4.json`` pins SHA-256
``b0094eed5448b5bb805d9a9a6a13d4e685c341231071c2f5da07ee83118c80f9``.
``work/build_profile_951_4_candidate.py`` reproduces its static mappings from
the two hash-checked local executables. The old PE was recovered from the local
Ghidra project opened read-only; binaries and databases remain local.

The comparison retains member offsets and instruction order, masking only
relative branches and RIP-relative addresses. Vtable/data relocations come
from matching native references; their shifts are not uniform. The UI vector
lookup gained a negative-index check. Its new exact guard covers that check
and the inspected member loads. ``src/profile.c`` matches reviewed old/new
guards and returns zero for an unmapped update address. The generator rejects
changed shared layouts and duplicate mappings.

Core acquisition, inventory/equipment, ability timers, player/NPC poses, native
action labels, pointer candidates and the received-tick path are connected.
The new frame path requires an active scene before reading player variables
and checks the scene again before publication. A synthetic lobby retaining
old statistics must publish an unavailable, cleared frame.

Read-only evidence
------------------

``docs/validation/client-profile-951-4-porting.json`` preserves the initial
unsupported refusal, static reference mappings and the later 151-sample native
check. It observed HP 8800, a valid War's Retreat tile in all 151 samples,
advancing received ticks after baseline, and 13 readable main-bar action labels.
Median native snapshot duration was 2839.5 microseconds, maximum 3828.
This is a short acquisition check on the other account, not an intended-account
combat calibration, throughput guarantee or successful route replay.

The existing tracker and JSONL stream use the new C profile automatically::

    $env:PYTHONPATH = 'python'
    python -m rs3_reader.tracker --pid CURRENT_PID --native-hz 100

This command only observes. Use the intended account's current PID; process
lifetime, scene and frame freshness remain part of each observation.

Remaining combat evidence
-------------------------

The practice runner rejects 951-4 before creating live key controls. Its older
P1 policy and damage selector also retain their original executable hash.
Native effect candidates are available, but overload/special countdown
calibration is not inherited. Telos phase/enrage semantics remain unvalidated
on the new profile; raw variables retain their provenance. Scene-location
hazards and the cleanse message channel are not ported. The old location-vtable
constant is not a pointer table in the original PE, so it must not be reused as
an assumed 951-4 mapping.

The next live work needs the intended account: route reproduction with fresh
position/anchor checks, then actual Telos evidence for new-build mechanics,
prayers and special outcomes. No further dummy test is required by this port.
Full phase-5 handling, complete Soul Split healing attribution and final
zero-miss encounter verification remain outstanding.

Later route evidence and installed update
----------------------------------------

On 2026-11-27 the intended 10,400-HP account reached dormant Telos in an
assisted 300% practice route on 951-4. The corrected automatic diagonal reached
the recorded relative offset in a different instance, and the production
position gate passed on fresh native telemetry. This is a position check,
not combat validation. Input interruptions, operator assistance and capture
gaps prevent calling the whole route autonomous. See
``docs/validation/wars-retreat-telos-route-2026-11-27.json`` and its decoded log.

On 2026-12-05 the installed executable changed to 952-4, SHA-256
``3a85003c16ef5cdec79f8d5c22c1f39217c39a36b3ec817f9bbf671356892a52``.
The prior process no longer exists. Its route result remains scoped to the
executable and process lifetime recorded in that log.

952-4 acquisition port
---------------------

``profiles/profile_952_4.json`` now supplies a separate acquisition profile.
The initial builder checked the two domain callback prefixes, 28 module guards and
constructor references for relocated data. Three longer function comparisons
changed beyond the required member accesses; reviewed shorter windows still
match uniquely. The old hitmark forwarding wrapper was inlined. The new guard
pins the actor ``+0x78`` / ``+0xf18`` member loads, and the builder verifies
their call to the separately matched hitmark writer. It does not merely
replace a hash or apply a uniform address shift.

Reproduce the candidate from hash-pinned local executables::

    python work/build_profile_951_4_candidate.py --reference work/profile-951-3.original.exe --version 952-4 --output work/profile-952-4-candidate.json --evidence work/profile-952-4-evidence.json

The generator accepts ``--additional-profile`` while preserving the previous
profiles, rejects shared-layout/variable-ID changes and duplicate identities,
and emits independent guard tables. Native lifecycle checks exercise both
update profiles against changed code, wrong vtables and cached lobby values.
The public C ABI did not change.

The read-only live check observed 201 available samples on one process
lifetime: 10,400/10,400 HP, War's Retreat tile ``(3294,10127,0)``, valid camera
and NPC channels, an advancing received-tick counter, and 56 complete native
action labels. All four configured curses were readable. This short stationary
check issued no game inputs. See
``docs/validation/client-profile-952-4-porting.json``.

952-4 combat timing, phase semantics and successful ability outcomes remain
unvalidated. Overload and special-effect endpoints stay raw; neither update
inherits the old duration calibration. The practice runner continues to reject
952-4 combat input. Missing signals and encounter verification still need work.

The subsequent repeated-action port adds four independent loaded-code guards
and the actor's application stamp at ``+0xb14``. A 25-second world capture
recorded nine stamped events with no queue loss, including a repeated sequence
ID. The existing 80-byte C event and Python binding expose the stamp without
an ABI change. Static provenance, the earlier lobby-only failed check and the
successful nearby-NPC acquisition check are recorded in
``docs/validation/npc-action-stamp-952-4.json``. Telos-specific coverage and
protection deadlines remain unvalidated.

The subsequent scene-location port uses its own profile addresses for the
location class, map iterator, coordinate getter and terrain predicate. It does
not reuse Compatibility Mode's constants through original-profile RVA aliases.
The explicit C/Python query also retains unclassified object IDs for later P5
research and optional decoded attempt logging. Ten normal-world queries acquired
two stable config/tile pairs with no overflow. See ``docs/scene-locations.rst``
and ``docs/validation/scene-locations-952-4.json`` for API contracts and limits.

952-5 acquisition port
---------------------

The 2026-12-12 executable is 952-5, SHA-256
``8e09772dd20f3526b7c58775a8b32363064a28200c319ba82dae4222b33e3b2d``.
``profiles/profile_952_5.json`` pins its own 49 loaded-code guards and relocated
data. None of the 952-4 guards remain at their old addresses. The builder checks
the original reference plus the preserved, hash-pinned 952-4 PE: all 49 guarded
windows and four supporting function entries must have unique matches that
preserve member accesses. Five constructor references resolve the scene class.
The previous profiles remain available; the public C ABI is unchanged.

Reproduce the candidate using the two private reference executables::

    python work/build_profile_951_4_candidate.py --reference work/profile-951-3.original.exe --adjacent-reference work/profile-952-4.original.exe --version 952-5 --output work/profile-952-5-candidate.json --evidence work/profile-952-5-evidence.json

The short read-only world check retained 256 available frames across 399 native
sample sequences, with 10,400 HP, 120% adrenaline, a consistent player tile,
camera and NPC channels, an advancing received tick and two stamped NPC actions.
It also read inventory/equipment, 169 ability records, 63 displayed labels and
the four configured Ctrl+F prayer bindings. Five scene queries returned the same
two unclassified config/tile pairs with no overflow. Active prayer was unknown
in this check; readable key labels do not establish prayer activation.
``profiles/rotations/observations/current_ui_bindings_952_5.json`` retains the
63 role/chord observations for review. Dispatch must still reread the current
native label; this historical file grants no input or castability permission.

This evidence supports acquisition only. No inputs or encounter were recorded,
no server prayer-check deadline was measured, and the runner still refuses the
build before constructing input controls. Effect units and ability outcomes do
not inherit older calibration. See
``docs/validation/client-profile-952-5-porting.json``.

On 2026-12-24 the installed executable retained version 952-5 and reported
SHA-256 ``fafe5ae097beb659fb7167f762a406270a958e9592b5a6a7f35ed3c473c57ca8``.
The original reader rejected this digest. Re-running the command above on the
revision reproduced all 49 guards, four supporting function matches, 25 code
overrides and 14 data relocations. The builder requires an identical layout
for this revision. Both exact hashes select that guard table. Snapshots retain
the actual executable digest so consumers can distinguish the builds.

The revised DLL returned 72 available samples in scene 30 on one process
lifetime. The only character observed had 9,000 max HP. No input was sent.
This confirms attachment and basic acquisition only. The December 12 prayer
and route checks refer to the earlier digest.
