Fishing trainer
================

Stand near the water with the spot visible. Use the English Compatibility Mode
client, the local JS5 cache and the rebuilt Release DLL. Close unrelated dialogs
and chat input, then check the current level, spots and fish keys from the
project folder.

.. code-block:: powershell

    python fishing.py --check
    python fishing.py

The second command enables foreground clicks and **drops raw fish, including
matching fish already in the backpack**. Use ``--keep`` to keep catches and
stop when full. Focus RuneScape and leave the pointer free. **F12 stops**,
including while paused. Switching away releases held keys and pauses input.
An action already accepted by the client can continue.

* ``--method auto`` is the default. Use ``--method lure``, ``--method bait``
  or ``--method net`` to restrict the selection.
* ``--no-camera`` keeps the current angle. By default the trainer can use
  the Up and Right arrows when all eligible spots fail the hover checks.
* ``--pid ID`` selects a client. ``--duration SECONDS`` includes pauses.
  The trainer also stops after 60 foreground seconds without a fish gain.
* With ``PYTHONPATH=python``, ``python -m rs3_reader.fishing`` only inspects.
  Use ``--run`` with the module to enable input.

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
tile distance. The trainer tries the nearest eligible spot first and leaves
an active catch alone. The client handles movement after a click. There is
no banking, teleporting or travel between areas.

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

Plain drop keys
---------------

Assign each raw fish to a unique, unmodified letter, digit or F1–F11 key on
a displayed action bar. The script looks up the item ID each time, so moving
a fish or changing its key requires no code edits. The client can omit
modifier information. Do not assign chords. F12 is reserved for stopping.
The check output shows backpack counts as a proxy for icon availability.
It does not read the rendered highlight.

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
spot, bar and remaining quantity. Missing or conflicting keys, a changed
binding during a hold, or no decrease in the chosen fish stop the run.

Evidence
--------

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
