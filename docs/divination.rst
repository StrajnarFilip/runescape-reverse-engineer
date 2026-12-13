Divination trainer
==================

The level 95 Incandescent colony is the first route tested end to end.
Use the December Compatibility Mode client, the local game cache, the English
interface and the rebuilt x64 DLL. Keep Burthorpe and Yanille unlocked, the
minimap H visible, and the bank's numbered preset grid available. Preset 4
should leave an empty backpack. Set the rift's preferred conversion mode in
game. The trainer uses the existing Convert memories action.

Run from the checkout in PowerShell. The first command inspects one frame.
The second enables foreground input and ends after converting one full pack.

.. code-block:: powershell

    $env:PYTHONPATH = "python"
    python -m rs3_reader.divination
    python -m rs3_reader.divination --run --cycles 1

Omit ``--cycles 1`` to keep training. Focus the game within 60 seconds and
leave the mouse free. **Hold F12 or switch away from the game to stop input.**
An action the game has already accepted can continue. A time limit is available
with ``--duration SECONDS``. Select a specific client with ``--pid ID``.

Starting and resuming
---------------------

* A fresh run opens the Lodestone Network using the visible H, confirms its
  attachment, then presses B. The script walks to Burthorpe's chest if it
  starts closer than the bank lodestone. An already open bank can be used
  directly. Once the bank is open, it finds the numbered buttons, clicks
  preset 4 and waits for closure and an empty backpack. An empty backpack
  alone cannot prove every piece of equipment was available.
* A nearby player with the selected tier's memories or energy is treated as
  resuming an existing trip. Use ``--resume`` to skip banking explicitly when
  already prepared, including partway through the walk with an empty pack.
  A player at least as close to the rift as the destination lodestone on
  plane 0 walks directly. Distance uses eight-direction tile steps.
* At level 95 and above the destination is Yanille (Y). The script chooses the
  highest unlocked standard wisp tier and rechecks after each conversion.
  ``--site incandescent`` pins a specific eligible tier. Pale has a Draynor
  landing and a manual walk observation. Gleaming has gathering and rift
  observations. Further travel calibration is pending. A missing shortcut
  stops a fresh run before banking. A local ``--resume --site gleaming`` run
  can start at the Gleaming rift.
* ``--run --test-trip`` is a bounded integration check. Start at the selected
  rift. It fills any remaining slots, converts, banks, returns and stops
  sending input after the first observed harvest gain.

How it chooses actions
----------------------

The native snapshot supplies the player, camera, current NPC poses, inventory,
interface attachments and pointer action. The script uses standard-library
Python and the existing DLL. No inference model or remote service is involved.

``divination_path.py`` reads map squares from the installed JS5 archives 5 and 16
in read-only mode. A* searches the surface, allowing bridges and penalising
likely obstructions. It selects a visible point ahead on the path, checks the
game's Walk destination under the pointer, then plans again from the actual
arrival tile. Routes and click coordinates are never recorded for replay.
The static map has incomplete collision information. Closed doors, other
planes, boats and quest transitions need separate handling. If progress
stalls the script tries another route and eventually stops.

``divination_home.py`` checks the H strokes, violet background and blue rim,
and detects the two rows of bank preset buttons. It uses a transient client
image in physical pixels only for those controls. Scene clicks use native
camera projection, including the viewport scale and screen origin. Hover
action numbers identify action classes. They cannot identify every occluder.
Keep unrelated dialogs closed and zoom out if no walkable ground is visible.

``divination_live.py`` tries same-world wisps in order of distance, then
springs. It rechecks the instance and screen point after hovering. Backpack
changes confirm harvesting. A stack counts as one slot and urns count too.
When all 28 slots are occupied, the trainer projects the static rift and
waits until ordinary and enriched memories are both gone. It retries stalled
interactions and stops on unconfirmed progress, stale state or lost focus.

Evidence and references
-----------------------

See the `compact live report <validation/divination-2026-12-13.json>`_.
The field checks cover this build and this account. The live test used one
display configuration. Synthetic tests exercise the controls at several sizes.
The new profile retains SHA-256 and loaded-code signature checks.

* `Jagex skill identifiers <https://developer.runescape.com/rs/game/player.html>`_
  list Divination as skill 25.
* The `Divination training table <https://www.thecodexrs.com/guides/rs3-divination-guide>`_
  informed the standard tier order. The optional quest-gated Elder colony is excluded.
* The local terrain decoder uses the format descriptions in
  `rsmv map opcodes <https://github.com/skillbert/rsmv/tree/a92b8920b9b9842adde78822646ecad1a6f4fc15/src/opcodes>`_.
  The user supplied the minimap example, Burthorpe choice and Yanille shortcut.
