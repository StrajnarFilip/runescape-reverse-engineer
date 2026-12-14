Fishing trainer
================

Use the English Compatibility Mode client, the local JS5 cache and the rebuilt
Release DLL. Keep the minimap Home button visible. Close unrelated dialogs
and chat input, then check the route, supplies and fish keys from the project
folder.

.. code-block:: powershell

    python fishing.py --check
    python fishing.py

The second command enables travel, foreground clicks and **drops raw fish, including
matching fish already in the backpack**. Use ``--keep`` to keep catches and
stop when full. Focus RuneScape and leave the pointer free. **F12 stops**,
including while paused. Switching away releases held keys and pauses input.
An action already accepted by the client can continue.

* ``--method auto`` follows the level route by default. Use ``--local`` to fish
  nearby without changing areas. A specific ``--method lure``, ``--method bait``
  or ``--method net`` also stays local.
* ``--no-camera`` keeps the current angle. By default the trainer can use
  the Up and Right arrows when all eligible spots fail the hover checks.
* ``--no-setup`` requires existing fish bindings and disables automatic
  placement on the action bar. ``--keep`` disables both placement and drops.
* ``--pid ID`` selects a client. ``--duration SECONDS`` includes pauses.
  The trainer starts recovery after 60 foreground seconds without progress.
* With ``PYTHONPATH=python``, ``python -m rs3_reader.fishing`` only inspects.
  Use ``--run`` with the module to enable input.

Training route
--------------

* **Levels 1–4** use Net at Lumbridge Swamp near (3240, 3146). The trainer
  uses the Lumbridge lodestone and approaches the bank at (3239, 3146).
* **Levels 5–24** stay at the swamp and prefer the nearest Bait spot for
  sardines and, from level 10, herring. Net remains available when fishing
  bait runs out or no Bait spot can be targeted.
* **Level 25 onward** uses the nearest supplied Lure or Bait spot at
  Barbarian Village near (3108, 3433). The trainer uses Edgeville and
  approaches (3107, 3435). Bring feathers or fishing bait before the switch.
  The trainer skips each method whose supply is missing and stops before
  river travel if both are missing. It rechecks supplies after hovering.

The route changes during a run. At 25 the trainer finishes eligible drops
at the shrimp bank before travelling. An account already at the correct
bank stays there. The trainer walks directly when the lodestone is locked,
its activation is unknown, or the current surface tile is at least as close.
Walking uses the same local terrain planner and verified Walk hovers as
Divination. Blocked routes, closed gates and travel between planes can
require manual movement. After arrival the trainer checks for live fishing
spots before casting or dropping anything.

Choosing a spot
---------------

The reader matches the exact NPC name, world, plane and actor identities.
The installed cache maps each configuration ID to its primary option. Only
Lure, Bait and Net are supported. A secondary menu option never qualifies.
The trainer uses the spot's tile to distinguish river Bait from coastal Bait.
It rejects unknown areas, ambiguous water types and missing Fishing levels.

=================  ===========================  ============================
Water              Primary option and supplies  Fish and minimum base levels
=================  ===========================  ============================
River              Lure with feathers           Trout 20, salmon 30
River              Bait with fishing bait       Pike 25
Coast              Net with a small net         Shrimps 1, anchovies 15
Coast              Bait with fishing bait       Sardine 5, herring 10
=================  ===========================  ============================

The first unlocked fish makes the method eligible. The base level excludes
temporary boosts. Keep the appropriate tool available. The script checks
ordinary bait and feathers in the backpack and assumes access to the tools.

The 50-tile area radius covers the configured anchors at Barbarian Village,
the Lumbridge river, Lumbridge Swamp and Draynor Village. These rough areas
classify the simple spots only. The client must show a supported spot within
**12 eight-way steps** of the player. Equal step counts use straight-line
tile distance. Coastal auto mode, including ``--local``, tries Bait before
Net and switches an active Net catch when Bait becomes usable. If the hover
fails, the trainer leaves the Net catch running and waits five seconds
before trying Bait again. River auto mode keeps both methods in distance
order. The trainer does not bank or restock supplies.

How a click works
-----------------

The `Divination trainer <divination.rst>`_ ranks enriched wisps, enriched
springs, ordinary wisps and ordinary springs, then uses fine-position
distance within a group. It projects several heights on a live actor through
the camera matrix to physical desktop pixels. It hovers, waits for a new
menu cycle and checks the primary NPC action. It checks the instance again
and reprojects before clicking. A shift over 10 pixels cancels that attempt.

Fishing shares those controls and probes near the water surface. It also
checks the fishing level again after hovering. The hover action identifies
an action class, so an overlapping NPC can still interfere. The script
compares the player's subsequent target with the clicked runtime ID and
watches the backpack for gains. It resolves a fresh spot when fishing ends.
All decisions use local data. No AI model, screen template or saved click
coordinates are needed.

After a missed cast, the shared ``gathering.py`` controls can try up to
two camera adjustments. They first check for a stationary view, an idle
player and a remaining eligible spot. A low view gets a short upward tilt.
A steep view or a second attempt gets a short turn to the right. Fishing
then checks the backpack, level and nearest spots again and calculates new
screen positions. It leaves an active catch alone. The new angle stays in
place. See the `shared camera settings <divination.rst#camera-movement-in-a-crowded-colony>`_.

Automatic drop key setup
------------------------

Use plain letters, digits or F1–F11 on displayed bars. F12 stops the trainer.
The trainer uses an existing fish binding first. For automatic placement,
leave an unused plain shortcut on the **unlocked horizontal main bar**.
Keep the gold Revolution frame and the English **Backpack** panel with
four columns and seven rows visible. Other layouts can still use existing
fish bindings. The trainer never changes keyboard settings.

When an eligible fish first appears in the backpack without a binding,
the reader checks the active preset, slot contents, key and modifier data.
It skips occupied slots, unknown keys or modifiers, conflicts and F12.
The script checks the visible cell as well, since never-used slots can
have no stored value. It locates the backpack grid and action bar in a
transient client capture, checks the item hover, then drags the fish.
It verifies the new item ID, preset, slot and shortcut before dropping.
The assigned fish stays on the bar across runs.

The trainer waits if the interface is obscured, locked or unsupported.
After one unconfirmed drag per fish it waits for a verified binding.
You can place the fish yourself while it waits. ``--check`` reports candidate
keys without dragging, and infers icon availability from backpack counts.
The client can omit modifier information for existing bindings. Avoid chords.

When the backpack fills, the game can block action-bar keys with the message
"You can't carry any more fish." The trainer checks the live dialog text
before dropping. It presses Escape once for this warning and waits up to two
seconds for it to close. An unknown message or a failed dismissal stops input.
When all 28 slots are occupied, it frees one slot before casting to avoid
reopening the warning. With space available, casting still comes first.
``--check`` shows the message state without dismissing it. ``--keep``
leaves the warning and fish alone.

After clicking, the trainer can drop fish while the character moves or fishes.
It checks only fish from the local water type. A short press handles a single
fish. A batch hold lasts up to three seconds, with repeated checks of the
spot, bar and remaining quantity.

Recovery
--------

Temporary loss of spots during a run, an interrupted click or failed hovers
trigger a fresh observation. Local mode still refuses to start without a
nearby spot. After a minute without progress the trainer checks the route
and recasts even if the old NPC remains selected. After a second stalled
minute it can use the verified destination lodestone and walk back.
Local mode never teleports. Reaching a landing and moving closer to the
bank restart the timer. A fish gain clears the accumulated stalls.

An unclear dialog or unavailable drop setup pauses input for rechecks
instead of triggering travel. If a drop key has no effect, the trainer
waits for the count to fall or the binding to change before using it again.
Only the exact full-backpack warning gets
Escape, once per opening. Lost focus pauses the progress clock. F12 and
the session limit remain active. Invalid client data, missing supplies or
a binding change during a held key can still stop the run.

Evidence
--------

On the level 5 account a live Bait cast produced a raw sardine. The trainer
matched the backpack Use hover (action 25) and placed item 327 in main
preset 10 slot 4. The reader confirmed the existing plain 4 key and the
original contents of slots 1–3. The test left the catches in the backpack.
The live check used a 150% layout. Offline fixtures exercise the slot
detector at 100%, 150% and 200% and simulate stalled catches and recovery.

The installed cache maps Edgeville object 69834 and Lumbridge object 69836
to group 69 definitions 33 and 35, respectively. They select VarPlayer 3
bits 5 and 7. Both were set on the level 56 account. The
`Lodestone Network shortcut table <https://runescape.fandom.com/wiki/Lodestone_Network>`_
lists E for Edgeville and L for Lumbridge. The trainer checks the network
attachment before pressing either and verifies arrival near (3067, 3505)
or (3233, 3221), respectively.

The level 56 live check selected the existing river bank. Offline tests
covered the level 25 switch, missing supplies and locked lodestones. The
installed map supported simulated walks from both landing tiles and between
the two banks in both directions. Live travel along these routes is unverified.

On 2026-12-14, the December client ``6b17ed95-1a90000`` reported Fishing
54. River configurations 33059 and 33060 produced trout and pike respectively.
Plain keys 3, 4 and 5 reduced the pike, trout and salmon counts. At Lumbridge
Swamp the reader identified Net 33053 and Bait 33054 and resolved anchovies
and shrimps to 1 and 2. Net clicking and drops were exercised offline.
The additional Lumbridge river and Draynor anchors are untested in game.

A 20-second river test started with the warning open and all 28 slots full.
After Escape the reader confirmed closure. The trainer dropped one trout,
cast Bait, cleared the remaining trout and salmon and caught and dropped two
pike. The next check showed the warning closed and two occupied supply slots.

The `Jagex skill list <https://developer.runescape.com/rs/game/player.html>`_
identifies Fishing as skill 10. The
`Fishing table <https://runescape.wiki/w/Fishing>`_ supplies the level rules.
The `Lumbridge <https://runescape.wiki/w/Lumbridge>`_ and
`Draynor <https://runescape.wiki/w/Draynor_Village>`_ guides describe the
river and coastal catches.
