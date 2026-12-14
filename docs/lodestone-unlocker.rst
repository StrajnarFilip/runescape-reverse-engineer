Lodestone unlocker
==================

Build the Release DLL as described in the README. Log in using the December
Compatibility Mode client, close the bank and leave the minimap Home button
visible. Run ``python lodestone_unlocker.py`` to open the picker. Opening it
reads the character and world without moving the mouse.

The icons are Jagex artwork from the RuneScape Wiki's
`Lodestone Network table <https://runescape.wiki/w/Lodestone_Network>`_.
The picker retrieves 32-pixel thumbnails over HTTPS in the background,
caches them in ``build/lodestone-icons`` and uses local symbols if an image
is missing. CLI modes never load the picker or download artwork.

* Toggle destinations by clicking their icons or by using Tab and Space.
  A dot means selected, a check means activated and a diamond marks a quest.
  Hover for requirements and the result of the last attempt.
* The four buttons restore the quest-free selection, select all, clear the
  selection and refresh the world, in that order. The play button shows the
  number of outstanding selections.
* Play minimizes the picker and requests foreground focus once. Leave the
  client visible. **F12 stops the run.** Focus loss, pointer interference
  during targeting or invalid player state stops further actions.
* **Wilderness Crater is selected by default and attempted last.** Deselect
  the skull to avoid that trip. The script can cross the Wilderness wall
  and leave the player there. It does not accept a PvP warning or fight
  aggressive NPCs.

Starting a fresh character
--------------------------

Build the updated Release DLL, log in on the English Compatibility Mode client
and leave the starting room visible with the Tutorial Island panel at bottom
right. The tutorial entry point runs without the picker.

.. code-block:: powershell

   python tutorial.py --check
   python tutorial.py
   python tutorial.py --pid 1234 --duration 1500

The first command reads the current state without input. A normal run selects
Settings, Skip Tutorial and Yes. **This skips the tutorial on this character.**
The reader checks the hovered control and the exact English confirmation before
clicking Yes. It then waits for the Lumbridge landing, activation flag and
Learning the Ropes reward. After closing the reward, the script checks for
Reginald's greeting, which can hide the primary action bar. It verifies the
speaker and the Lumbridge location before pressing Escape and waits for the
player to stand still with the dialogue closed.

The script selects **Combat Mode: Revolution** on the primary action bar.
It checks the exact option, menu borders and resulting player settings to
distinguish Auto Revolution from standard Revolution. Leave the bar at its
default bottom-left position.
It also adjusts the close-up camera for a wider overhead view.
Keep the game visible and the mouse free.
Hold F12 to stop, including during loading and cutscenes.

The script uses the same quest-free defaults, world filter and activation checks
as the CLI below. On a mainland character it resumes missing destinations. It
checks for the first minimap and world map tips before activating a stone
and on either side of a teleport. A different layout or language can
prevent it from finding those controls.
The time limit covers both stages. The default has no overall limit.

Wilderness Crater comes last. Once all eligible defaults are confirmed, the
script travels to the Varrock Grand Exchange, including on an account that
already has those unlocks. It checks the live clerk and stops at the public
side of the counter without opening a trade. A repeat run at the clerk with
Revolution active and no outstanding unlocks requires no clicks.

The script uses Varrock to leave the Wilderness after a successful run. If
unlocks remain incomplete it attempts to return to Lumbridge instead.
Combat, warnings or interrupted input can prevent the return. The script
does not confirm PvP prompts.

Command line
------------

These modes do not load Tk or prompt. The first two only print information.

.. code-block:: powershell

   python lodestone_unlocker.py --list
   python lodestone_unlocker.py --check
   python lodestone_unlocker.py --cli
   python lodestone_unlocker.py --cli --only draynor varrock al-kharid
   python lodestone_unlocker.py --cli --only "Seers' Village" "Eagles' Peak" --duration 600
   python lodestone_unlocker.py --cli --all --pid 1234

``--list`` is offline and marks the selected names with an asterisk.
``--check`` reads the current world and unlocks without input. Both accept
``--only`` and ``--all``. A selection by itself also starts a headless run.
Use ``--pid`` to select a specific client. A run requires a visible game window
and stops if Windows denies foreground focus. No other trainer should be
sending input at the same time.

Exit status 0 means no eligible attempts remain incomplete. A blocked or
unconfirmed destination returns 1, invalid arguments return 2 and F12 or
Ctrl+C returns 130. Rerunning skips confirmed activations.

World and access rules
----------------------

The picker covers the 29 permanent destinations in the
`free <https://runescape.wiki/w/Free_to_Play_Lodestones_achievements>`_ and
`members <https://runescape.wiki/w/Members%27_Lodestones_achievements>`_
achievement lists. It defaults to 20 without mandatory quest progression,
10 on free worlds, before removing already active stones. Selection does
not establish that every destination is accessible.

The Windows TCP table identifies established IPv4 connections owned by the
sampled game process. A world hostname must resolve back to its peer address.
The world lists in ``lodestone_world.py`` reflect bit 0 of the 14 December
2026 client world list. Recheck them when Jagex changes world assignments.
The script limits ambiguous, unknown and free worlds to F2P destinations
and shortcuts, including explicit CLI choices. The script pins confirmed
world connections. Other client connections may open or close during travel.
Losing a pinned world connection stops the run before the next click or key.
Refresh after hopping.

Travel uses the installed map, previously activated
`network shortcuts <https://runescape.wiki/w/Lodestone_Network>`_
and the current player tile. A placement is the corner of the lodestone's
footprint. The expected teleport landing is one tile east of that corner.
The unlocker waits for the player to leave the centre of the stone after
teleporting. If the menu briefly shows only Cancel it samples the same
cursor position once more before trying another point. A projected object
must match the primary action, expected ID, footprint and player plane.
The unlocker prefers paths without wall crossings. Within six tiles of the
lodestone centre it waits for the camera to settle before aiming. It checks
different heights over the same tile before trying an adjacent tile.
Approaching Al Kharid from the north, it moves within three tiles to clear
the nearby shop roof. From Falador, characters missing both Taverley and
Burthorpe use the northern gate to avoid the southern crumbling wall. The
next waypoint is beyond the arch so there is visible ground to click.
After clicking Activate, the unlocker waits 10 seconds for the cutscene
before checking the activation flag, even if the flag changes immediately.
F12 still stops the run during the wait. Only an observed activation counts
as success.

* The western route can use the two
  `White Wolf Mountain caves <https://runescape.wiki/w/White_Wolf_Mountain>`_.
  The script checks the new plane and exit area. Closed doors, obstructed
  terrain and warnings can block travel.
* Start within walking reach for separate areas such as Karamja and
  `Canifis <https://runescape.wiki/w/Canifis>`_. The script does not use ferries,
  defeat the ghoul, complete quests or enter quest portals. Canifis has a
  quest-free access route via the ghoul.
* `Anachronia <https://runescape.wiki/w/Anachronia_base_camp>`_,
  `Fort Forinthry <https://runescape.wiki/w/Fort_Forinthry_lodestone>`_ and
  `Wendlewick <https://runescape.wiki/w/Wendlewick_lodestone>`_ require building.
  They remain selectable for status checks. The script reports unresolved
  construction and does not spend materials. Missing player variables are
  reported as unknown.

Validation
----------

The December cache contained all 29 configured placements and the 26
configured inactive variants with Activate. The picker was checked in both
layouts. On 14 December 2026 the World 19 F2P run confirmed five new unlocks
across three attempts. Al Kharid, Draynor, Varrock, Taverley and Wilderness
Crater all reported action 2 on their mapped placements. The run crossed the
Wilderness wall at Edgeville. A final check after returning to Al Kharid
reported all ten quest-free F2P destinations active.

The direct Falador route stalled at a closed gate. The Burthorpe route
succeeded. A retry from the Edgeville landing succeeded after the player
stepped off the stone. The test character took damage en route. The camera
settling, landing wait and Cancel retry were tested offline after these
observations. The mountain caves and world hopping remain unverified.

On 14 December 2026 a fresh character on World 81 completed the skip and
received Lumbridge automatically. The supervised test used several restarts
while correcting the reward, camera, map tips and travel routes. Reginald
was present in both scenes. The mainland activation flag distinguished them.
Both map tips were dismissed using the Continue action on component 955:17.
The northern gate was already open. The character took damage en route to Wilderness
Crater and returned to Lumbridge by teleport. Both check commands reported
zero remaining defaults. The single uninterrupted sequence is covered by a
simulated test.

A follow-up on World 81 verified the Revolution selection on the English
action bar. The observed VarPlayer pair (13849, 13846) changed from (1, 1)
to (2, 0). Both fields must be readable and stable to confirm the setting.
The script used the Varrock lodestone and reached (3166, 3484) directly
across from the clerk at (3166, 3486). The other three clerk positions were
observed and their counter tiles checked against the map. Only the southern
counter was visited in this test.

A second fresh World 81 character encountered Reginald's greeting at the
Lumbridge landing. Continue moved the character to the guide and opened a
second dialogue. Escape dismissed that dialogue and the reader confirmed
Revolution. This run also exposed a map tip during the Varrock approach and
a closed northern gate. The script opened the gate, but the arch hid the
original waypoint. After restarts to apply the fixes, the reader confirmed
the new crossing, all ten free defaults and the south Exchange counter.
The trip from Wilderness Crater to the counter used the Varrock lodestone.
