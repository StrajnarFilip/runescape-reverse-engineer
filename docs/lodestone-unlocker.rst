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
