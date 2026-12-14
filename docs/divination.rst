Divination trainer
==================

The level 95 Incandescent colony is the first route tested end to end.
Use the December Compatibility Mode client, the local game cache, the English
interface and the rebuilt x64 DLL. Keep the minimap H visible and the bank's
numbered preset grid available. Burthorpe is used for bank trips.
Set the rift's preferred conversion mode in
game. The trainer uses the existing Convert memories action.

From the project folder, start training and focus RuneScape.
The launcher loads the reader and enables foreground input automatically.

.. code-block:: powershell

    python divination.py

Use ``python divination.py --cycles 1`` for one conversion.
**F12 stops the trainer, even while paused.**
Switching away pauses input and the recovery timer. Return to the game and
leave the mouse free to resume. The trainer waits for stable focus and samples
the current state again before acting. An action the game has already accepted
can continue. An explicit ``--duration SECONDS`` limits total wall time including
pauses. Select a specific client with ``--pid ID``.

Camera movement in a crowded colony
-----------------------------------

The trainer keeps the current view when it can target a wisp, spring or
rift. If every hover fails, it can tilt up or turn right and probe again.
It can also change the view if the clicked source is still present after
12 seconds without an energy or memory gain. An enriched-only retry still
requires an enriched target. Travel and banking do not move the camera.

The shared ``gathering.py`` controls read the pitch from the live projection
matrix. Below 60 degrees the first attempt briefly holds Up. A steeper
view or a second attempt uses Right. Keep the usual arrow controls enabled.
The trainer checks for a stable new view, then projects and hovers again.
Two adjustments are allowed. The allowance resets on progress or recovery
at least 15 seconds after the last adjustment. Camera movement never resets
the progress timer. The new angle stays in place. Use ``--no-camera`` to keep
manual control.

Recovering from interruptions
-----------------------------

After 60 seconds of foreground time without progress the trainer checks the
current tile. It retries in place at the colony or walks back if the character
is at least as close as the lodestone on the surface. It uses the destination
lodestone when farther away, on another plane, when the walk fails, or after
another stalled minute following local recovery. It keeps the cycle count and
finishes partially converted packs. Bank recovery returns to Burthorpe.

Increasing the target energy or memory count during harvesting, reducing the
memory count during conversion, and moving closer to the walking destination
are progress. Repeated clicks do not reset the minute. Moving the pointer
cancels a pending click. Backpack checks continue so an ongoing harvest or
conversion can finish normally. If the player leaves
the colony, the log records the tile, plane and interface flags. Returning and
making progress before the deadline avoids the teleport. Failed recovery
attempts are spaced at least a minute apart. A stale reader, process change
or unconfigured destination still stops input.

Starting and resuming
---------------------

* Before banking, the trainer reads the account's lodestone activations and
  chooses the highest configured tier within the base level whose destination
  is unlocked. If Yanille is locked at 95, it tries Brilliant via Al Kharid,
  then Lustrous via Canifis, continuing down the table as needed. If the
  activation data is unavailable or no eligible destination is unlocked,
  automatic training stops before banking. A failed teleport does not change
  which destinations count as unlocked.
* A fresh run away from the colony clicks the visible H, confirms that the
  network is open and presses B. The script walks to Burthorpe's chest if it
  starts closer than the bank lodestone. An already open bank can be used
  directly. Once the bank is confirmed open, it presses F4. If the bank
  stays open for three seconds, it locates and checks the preset 4 button
  before clicking. Both paths wait for the bank to close. Preset 4 may include items.
* If the reader sees a matching wisp or spring at the selected colony and the
  player is nearby, the trainer skips banking even with an empty backpack.
  Nearby players with that tier's memories or energy also skip banking while
  waiting for a spawn. Use ``--resume`` to skip banking explicitly when
  already prepared, including partway through the walk with an empty pack.
  A player at least as close to the rift as the destination lodestone on
  plane 0 walks directly. Distance uses eight-direction tile steps.
* The trainer rechecks the level and activations while harvesting and after
  conversion. When a higher tier becomes reachable, it finishes converting
  any memories at the old rift, reloads preset 4 at Burthorpe and travels
  to the new colony. This also applies after starting
  with ``--resume``. Levels within one tier leave the trip uninterrupted.
  Use ``--site brilliant`` to cap the choice at a specific eligible colony.
  Lower tiers remain available if its lodestone is locked.
* ``--run --test-trip`` is a bounded integration check. Start at the selected
  rift. It fills any remaining slots, converts, banks, returns and stops
  sending input after the first observed harvest gain.
* ``--run --site brilliant --test-route --duration 300`` tests navigation only.
  It goes to Al Kharid even when the player starts closer to the rift, unless
  already at the lodestone. It then walks to the Brilliant colony and stops
  before harvesting. This mode skips banking. Use ``--site`` to select another
  unlocked destination. Explicit route tests require the named lodestone.

Configured destinations
-----------------------

===== ============ =================== ========
Level Colony       Lodestone           Shortcut
===== ============ =================== ========
1–9   Pale         Draynor             D
10–19 Flickering   Falador             F
20–29 Bright       Varrock             V
30–39 Glowing      Seers' Village      S
40–49 Sparkling    Fremennik Province  Alt+F
50–59 Gleaming     Karamja             K
60–69 Vibrant      Oo'glog             O
70–79 Lustrous     Canifis             Alt+C
80–94 Brilliant    Al Kharid           A
95–99 Incandescent Yanille             Y
===== ============ =================== ========

Automatic selection skips Radiant on Dragontooth Island and Luminous behind
the Sophanem gates. With Al Kharid unlocked, the trainer stays at Brilliant
through level 94. At 95, it moves to Incandescent if Yanille is unlocked.

Incandescent completed an automated bank-to-colony test. Brilliant completed
an automated walk from Al Kharid with five targets in range at arrival. A missing
shortcut stops a new trip before banking. Local training with ``--resume``
can start within four tiles of an unconfigured rift, without teleport recovery.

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
stalls the script tries another route before lodestone recovery.

``divination_home.py`` checks the H strokes, violet background and blue rim,
and detects the two rows of bank preset buttons. It uses a transient client
image in physical pixels only for those controls. Scene clicks use native
camera projection, including the viewport scale and screen origin. Hover
action numbers identify action classes. They cannot identify every occluder.
Keep unrelated dialogs closed and zoom out if no walkable ground is visible.

``divination_live.py`` tries enriched wisps, enriched springs, ordinary wisps
and ordinary springs in that order. It tries the nearest first in each group.
When an enriched target appears during ordinary harvesting, it tries to switch
without waiting for a stall. It keeps the current harvest if no enriched
target passes the hover checks. It rechecks the instance and screen point
after hovering. If a target occupies the last walking tile, the trainer can
start harvesting within five tiles of the rift. Backpack
changes confirm harvesting. A stack counts as one slot and urns count too.
When all 28 slots are occupied, the trainer projects the static rift and
waits until ordinary and enriched memories are both gone. It retries stalled
interactions locally while the recovery timer runs.

Evidence and references
-----------------------

See the `compact live report <validation/divination-2026-12-13.json>`_.
The field checks cover this build and this account. The live test used one
display configuration. Synthetic tests exercise the controls at several sizes.
The new profile retains SHA-256 and loaded-code signature checks.

* `Jagex skill identifiers <https://developer.runescape.com/rs/game/player.html>`_
  list Divination as skill 25.
* The `Divination training table <https://runescape.wiki/w/Divination_training>`_
  informed the standard tier order. The optional quest-gated Elder colony is excluded.
* The local terrain decoder uses the format descriptions in
  `rsmv map opcodes <https://github.com/skillbert/rsmv/tree/a92b8920b9b9842adde78822646ecad1a6f4fc15/src/opcodes>`_.
  The user supplied the minimap example, Burthorpe choice and Yanille shortcut.
