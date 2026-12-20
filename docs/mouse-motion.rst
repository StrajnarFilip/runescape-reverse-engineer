Personal cursor motion
======================

Record real clicks
------------------

Double-click ``Start Click Recorder.cmd`` on Windows. The recorder opens idle.
Choose an activity, click **Start recording**, then focus RuneScape and play
normally. The default locks to the first foreground ``rs2client.exe`` window.
For a different window, click **Pick window**, switch to it within four
seconds, then return to the recorder to verify the executable and process ID
before starting. Select only a window you want to record.

* **Ctrl+Shift+F8** pauses or resumes. **Ctrl+Shift+F9** stops and saves.
  The buttons work even if another program has registered a shortcut.
* Switching away or leaving the client area interrupts the current movement.
  Recording resumes when the same window is focused and the cursor is back
  inside. Closing the recorder or selected window finishes the session.
* **Open folder** shows the result. Each run has its own directory under
  ``outputs/mouse_motion/live/``. The recorder commits batches to
  ``partial.sqlite3`` during capture and renames the database on clean exit.
  A session with a recorded approach becomes ``recording.sqlite3``. A session
  without one becomes ``events.sqlite3``. Errors leave the partial file out
  of training. No recording changes the active model.

The recorder uses a Windows `mouse hook <https://learn.microsoft.com/en-us/windows/win32/winmsg/lowlevelmouseproc>`_
while the selected window is in front. It checks foreground ownership, client
bounds and the window under the pointer before queuing coordinates. Events
flagged as injected are excluded and break the movement. This filter cannot
certify device origin. Only the two shortcut combinations are registered.
The recorder saves no keyboard input, screenshots, window titles, or game
memory. It sends no input. Times describe cursor events delivered by Windows.

Share the standalone recorder
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Run ``python tools/export_click_recorder.py`` from the repository root. Send
only ``outputs/share/Click Recorder.pyw``. The person running it needs Windows
10 or 11 and Python 3.9 or newer with Tk. Double-click the file or run
``py "Click Recorder.pyw"`` from its folder. The app starts idle and saves
SQLite sessions under ``%USERPROFILE%\Click Recordings``. The script contains
no recordings, trained model or playback controls. Sharing results is manual.

Inspect the version 3 SQLite dataset
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

* ``session_metadata`` contains the executable basename, activity, clock,
  start and end times, segmentation thresholds, status and counts.
* ``events`` stores the sequence, elapsed nanoseconds, Windows timestamp,
  screen coordinates in physical pixels, button, movement and wheel events.
  ``segments`` stores the client origin and dimensions for each uninterrupted
  span, including screen positions on secondary displays.
* ``presses`` links a press to its release and the preceding movement. The
  ``clicks`` view includes screen and client click positions, release position,
  hold time and time since the last movement. It distinguishes ordinary
  clicks, drags, combined button or wheel actions and interrupted presses.

For example, query the latest completed clicks with

.. code-block:: sql

    SELECT button, client_x, client_y, hold_ns / 1e6 AS hold_ms,
           dwell_ns / 1e6 AS dwell_ms, start_sequence, last_move_sequence
    FROM clicks WHERE kind = 'click' ORDER BY down_sequence DESC LIMIT 20;

An **approach** is the inferred path to the button-down pixel. A movement
gap over 250 ms starts a new path. A click more than one second after the
last change stays in the dataset without a linked approach. While a button
is down, travelling at least five pixels from the press counts as a drag
even if the pointer returns. The trainer imports ordinary click approaches
and applies its normal movement filters. It makes no assumption about the
intended target, target size or game outcome.

To train exclusively on the fresh dataset, run the following from the
repository root after saving sessions. This replaces the local model.

.. code-block:: powershell

    $env:PYTHONPATH = "python"
    python -m rs3_reader.mouse_motion.train outputs\mouse_motion\live

Record a pointing study
------------------------

Double-click ``Start Mouse Study.cmd`` on Windows. The app uses Python and Tk.
Select 24, 72 (default) or 120 targets. Move the window to the desired display
before choosing **Start practice**. It maximizes for the exercise.

1. Click and release inside the amber ring. The filled mint target appears
   relative to the actual release point.
2. Move at your normal pace and click the filled target. The first left press
   in the field counts, even if you miss. Each new ring starts a separate trial.
3. After four unsaved practice targets, choose **Start recording**. Rest between
   rounds of 24. Use **Esc** to pause or stop. Resuming restarts only the
   unfinished trial. Losing focus, resizing, leaving the field during a reach
   or taking 30 seconds also interrupts the attempt.

Each round shuffles targets of 24, 48 and 80 pixels in diameter. At each size
there are four randomized reaches and four fixed displacements. The latter
repeat (500, 500) and (1500, 500) in both directions. Small windows scale down
distances to keep the ring and target visible. The file preserves both the
requested displacement and actual screen positions.

Use **Open folder** on the results screen. Each session has a private folder
under ``outputs/mouse_motion/studies/``. The app commits every completed
trial to ``partial.sqlite3``. Only a fully finished session is renamed to
``recording.sqlite3``. Closing early preserves earlier trials and excludes the
partial file from automatic discovery. Recording never retrains the model.

The version 2 SQLite database contains three tables.

* ``session_metadata`` holds the schedule seed, start time, clock and completion
  counts.
* ``trials`` stores the start, target, diameter, cue time, first movement time,
  first click time and position, hit flag and center error in pixels.
* ``samples`` stores changed cursor positions in trial order, with elapsed
  nanoseconds and the Tk message time in milliseconds.

Only events delivered to the exercise canvas during a reach are sampled.
There is no global hook or screen capture. Timestamps measure application
event delivery. The cue timestamp follows the drawing request and does not
measure the physical display. Tk may combine events and cannot certify a
physical input source. Use manual input during a study.

Use the trained model
---------------------

From the repository root in PowerShell, set ``$env:PYTHONPATH = "python"``.
The module uses the Python standard library. In Python, call

.. code-block:: python

    from rs3_reader.mouse_motion import move_to

    move_to(1200, 650)

The call moves the Windows cursor from its current position to the physical
screen pixel and returns after checking arrival. Coordinates may be negative
on monitors to the left of the primary display. The model loads on first use
and reloads if the file changes.

The function sends only movement events. Holding Escape or a mouse button,
moving the pointer independently, or starting a concurrent move can raise
``MovementCancelledError``. An off-screen destination raises ``ValueError``.
An input failure can leave the pointer partway along the path.

Playback uses ordinary Windows `SendInput <https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput>`_
with `absolute virtual desktop coordinates <https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-mouseinput>`_.
It remains identifiable as software input. The utility has no game or bot integration.

To inspect a reproducible path without sending any input, use

.. code-block:: python

    import random
    from rs3_reader.mouse_motion import MotionModel

    model = MotionModel.load()
    path = model.plan((100, 300), (700, 300), rng=random.Random(42))
    for point in path:
        print(point.ms, point.x, point.y)

Retraining
----------

Close the recorder first. From the repository root, run

.. code-block:: powershell

    $env:PYTHONPATH = "python"
    python -m rs3_reader.mouse_motion.train "$HOME\Downloads\recordings" outputs\mouse_motion\studies

Pass only the folders you want to include. To keep fresh studies for independent
evaluation, leave their folder out until evaluation is complete. The importer
uses the recorded trial boundaries for pointing studies, so corrections after
brief pauses stay in the same movement. It uses successful paths to actual
clicks, excludes reaction time and stationary click dwell, and applies the
movement quality filters. Target size and misses remain in SQLite for analysis.
The current model conditions on displacement alone.

For original mouse recorder sessions, the trainer reads each
``recording.sqlite3`` once, ignoring CSV duplicates. It uses the cursor table
because the output is in screen pixels.
Raw device counts are a different coordinate system. Recorded button activity,
scrolls, software input, off-screen points and pauses of at least 48 ms split
the data. The first step gets the session's median active event interval
because the start of physical motion is unknown. The filters exclude drags,
large jumps and long or indirect movements. A pause can still split a single
intended move, and an endpoint need not be a deliberate target.

The generator fits a regression of log event count on log distance and learns
interval distributions by step size. For each request, it samples two of the
32 nearest movements by log distance and heading. It blends their shapes at
equal fractions of distance travelled. The primary movement supplies the
acceleration pattern. The model samples new event times and ends at the
requested pixel. Movements under two pixels use one step. The longest
retained example spans about 4,567 pixels, so longer moves extrapolate.

Training replaces ``outputs/mouse_motion/model.json.gz`` after evaluation.
Keep this file private. It retains relative movement shapes and timing
statistics. The recordings and personal model stay local.

Validation on the two December 19 recordings
--------------------------------------------

The initial model used 3,539 eligible movements from 218,667 cursor move events.
Each evaluation fitted a separate model without the test movements and generated
one path per test movement with the same start and endpoint. The first run held
out the entire smaller session. The second held out the last fifth of each
session. All generated paths reached their endpoints by construction.

.. list-table:: Median values, recorded and generated
   :header-rows: 1

   * - Test set
     - Count
     - Duration (ms)
     - Peak speed (px/ms)
     - Maximum sideways deviation (% of distance)
   * - Smaller session
     - 268
     - 113.0 / 113.0
     - 0.904 / 0.709
     - 6.05 / 6.84
   * - Last fifth
     - 709
     - 86.0 / 92.0
     - 0.758 / 0.667
     - 6.32 / 7.09

Both comparisons found differences. The largest empirical distribution gaps
were 0.134 for sideways deviation and 0.083 for the ratio of path length to
straight-line distance, respectively. The trainer also measures event count,
overshoot and relative time of peak speed. It compares the largest of seven
Kolmogorov-Smirnov distances against 999 random swaps of the recorded and
generated labels within each pair (seed 42). The exploratory p-values were
0.029 and 0.017. Movements within a session can be correlated, both sessions
were inspected during development, and the two evaluations overlap.

These are offline trajectory comparisons. Windows scheduling and screen
edges can change the delivered motion. A short Windows playback check
confirmed arrival and return. The results do not establish statistical
indistinguishability.

December 20 pointing study
--------------------------

The completed study added 54 movements to the two original recordings,
bringing the local model to 3,593 movements. All 72 clicks hit their targets.
The existing filters excluded 12 indirect paths, five long durations and one
large step. The earlier stopped study supplied a separate test set of 19
eligible movements from 24 completed trials. It contributed no training data.

The comparison matched the recorded start and actual click for each reach.
For each random draw, it computed the seven distribution gaps described above
and averaged them. The table reports the mean across draws, with smaller
values indicating closer distributions. This descriptive average differs
from the maximum used in the trainer's permutation test.

.. list-table:: Offline comparison before and after adding pointing data
   :header-rows: 1

   * - Test set
     - Reaches
     - Draws per reach
     - Mean gap before
     - Mean gap after
   * - Separate pointing study
     - 19
     - 256
     - 0.3455
     - 0.3252
   * - Completed study, one round withheld at a time
     - 54
     - 256
     - 0.2901
     - 0.2730
   * - Smaller original recording
     - 268
     - 32
     - 0.0750
     - 0.0753
   * - Last fifth of each original recording
     - 709
     - 32
     - 0.0612
     - 0.0611

The separate study compared the saved models directly. For the three-round
check, each updated fit used the original recordings plus the other two
rounds. For the original recording checks, both fits excluded the same test
movements and the updated fit included all 54 new reaches. Each pair used the
same random seed, 42 plus one million times the one-based test reach index
plus the zero-based draw index.

The mean gap decreased about 5.9% in both pointing tests. On the separate
study, mean absolute duration error fell from 402 to 379 ms. Median generated
duration rose from 612 to 682 ms, still short of the observed 1,006 ms.
Sideways deviation and overshoot distribution gaps increased slightly.
The original recordings showed little overall change. Repeated draws sample
the generator, and the number of independent human observations remains small.
