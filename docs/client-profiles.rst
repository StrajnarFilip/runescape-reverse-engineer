Client profiles and update evidence
==================================

The DLL supports the original 951-3 executable, its existing Compatibility Mode
variant and the independently mapped 951-4 acquisition build. Each profile pins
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
The prior process no longer exists. Static comparisons are local research;
952-4 is not a supported acquisition or combat profile. Whole-window matches
are missing for several callbacks/guards, so copying the earlier profile and
replacing its hash would be incorrect. The earlier route result remains
scoped to the executable and process lifetime recorded in its log.
