Native scene locations
======================

The C DLL can acquire scene-location candidates independently of NPCs. The
952-4 and 952-5 profiles pin the location class and its coordinate/config
accessors independently. Compatibility Mode retains its own addresses. The
original and 951-4 profiles remain unmapped for this channel.

Known P1-P3 beam IDs still enter the ordinary hazard snapshot when active Telos
and a corresponding raw stage are present. Their mechanic validation and timing
remain separate from acquisition. No P5 beam identity is inferred from P1 IDs.

Explicit research query
-----------------------

``rs3_read_scene_locations`` in ``rs3/hazards.h`` reads around the latest
player tile, with a radius from 1 to 24 tiles. It reuses the public 80-byte
``rs3_hazard_info`` and 88-byte ``rs3_hazard`` layouts. C, Java FFM and Python
callers own their buffers. No remote address, game text or input is returned.

Call it after a synchronous sample. The expected sequence must match the
context's current frame and process lifetime, and the frame must be at most
150ms old. The lifecycle lock serializes the read with sampling. An advancing
worker, unavailable frame or changed scene produces ``RS3_E_STATE``. Buffer
size queries use capacity zero; ``RS3_E_BUFFER`` reports the required stored
count without copying a partial prefix. Capacity 128 holds the bounded result;
check ``dropped_count`` for acquisition overflow.

These are interval observations. ``info.observed_ns`` is the query start,
``sample_sequence`` identifies the baseline frame, and the telemetry wrapper
also records query start/finish times. They must not be presented as one atomic
sample or as server attack timestamps.

Python::

    from rs3_reader.native import Reader

    with Reader(pid=current_pid, worker_hz=0) as reader:
        reader.sample()
        info, locations = reader.read_scene_locations(radius=24)
        for location in locations:
            print(location.config_id, location.tile.x, location.tile.y)

Every raw result has unknown kind, role, danger, active state and timing.
``IDENTITY`` and ``MECHANICS_VALIDATED`` are unset. Coverage is incomplete even
when no candidates or dropped entries are reported: only the pinned location
class is inspected. Other location classes, projectiles and positional effects
need their own acquisition and validation.

Telemetry and attempt logs
--------------------------

``NativeTelemetry(pid=..., worker_hz=0, scene_location_radius=24).sample()``
adds a separate ``scene_locations`` object. The default radius of zero disables
the additional query. Enabling it with a worker is rejected. A failed query
logs unavailable entries and a reason; it never becomes a safe empty arena.
``record_current`` remains serialization-only and performs no additional reads.

The existing schema-2 ``TelemetryAttemptLog.record`` retains the whole decoded
channel and its changes, including disappearance, unknowns, source timestamps
and overflow. ``read_attempt_records`` reconstructs it. This opt-in source
does not enable the unsupported-build combat runner or alter prayer policy.

Evidence and limits
-------------------

The 952-4 read-only world check queried ten times at War's Retreat on the
intended process lifetime. Each query returned the same two config/tile pairs
without overflow. The global map exposed 99 row vectors; the old limit of 64
incorrectly rejected it. Bounds now derive from the supported coordinate range
and 64-tile map-square width. Fixtures cover that case, repeated references,
torn coordinates, changed guards, scene loss, stale frames and caller ownership.

See ``docs/validation/scene-locations-952-4.json``. No Telos encounter, P5 beam,
hazard damage area, cleanse or successful movement was validated by this check.
The later 952-5 world check also read two stable config/tile pairs; its separate
static mappings and limits are in ``docs/validation/client-profile-952-5-porting.json``.
