"""Export whitelisted native route changes, without raw inputs, UI text or account names.

This is a route evidence reducer, not the combat attempt logger or an input replayer.
Segments remain separate: missing time between captures is never interpolated.
Review the resulting JSONL before publishing it. Raw captures remain local.
"""

import argparse
import gzip
import json
from pathlib import Path


def known(observation):
    """Return only a source observation that has no stated failure reason."""
    if not isinstance(observation, dict) or observation.get("reason") is not None:
        return None
    return observation.get("value")


def tile(value):
    """Copy only a complete integer game tile, excluding arbitrary source fields."""
    if not isinstance(value, dict):
        return None
    result = [value.get(name) for name in ("x", "y", "plane")]
    return result if all(type(number) is int for number in result) else None


def route_state(record):
    """Reduce a decoded C snapshot to explicit route fields and the dormant actor."""
    player = record.get("player") or {}
    equipment = record.get("equipment") or {}
    anchors = []
    for npc in (record.get("npcs") or {}).get("entities", ()):
        if npc.get("config_id") == 22892:
            facing = known(npc.get("facing")) or {}
            anchors.append(
                dict(
                    config_id=22892,
                    instance_id=npc.get("instance_id"),
                    runtime_id=npc.get("runtime_id"),
                    tile=tile(known(npc.get("tile"))),
                    facing_degrees=facing.get("angle") if facing.get("unit") == "degrees" else None,
                )
            )
    return dict(
        player_tile=tile(known(player.get("tile"))),
        health=known((record.get("health") or {}).get("current")),
        prayer_points=known((record.get("prayer") or {}).get("current")),
        adrenaline_percent=known(record.get("adrenaline_percent")),
        main_hand_id=(equipment.get("main_hand") or {}).get("item_id"),
        off_hand_id=(equipment.get("off_hand") or {}).get("item_id"),
        dormant_anchors=anchors,
    )


def export(captures, output):
    """Write versioned route observations, retaining capture gaps and queue diagnostics."""
    sequence = 0
    summaries = []
    with output.open("x", encoding="utf-8", newline="\n") as destination:

        def emit(event, record, **fields):
            nonlocal sequence
            sequence += 1
            row = dict(
                schema_version=1,
                sequence=sequence,
                event=event,
                timestamp_ms=record.get("timestamp_ms"),
                native_ns=record.get("observed_ns"),
                game_tick=known(record.get("game_tick")),
                **fields,
            )
            destination.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")

        for segment, capture in enumerate(captures, 1):
            previous = identity = first_ns = last_ns = None
            frames = input_events = injected_events = maximum_gap_ns = 0
            maximum_loss = {
                name: 0
                for name in ("input", "native", "npc", "npc_hits", "player_hits", "inventory")
            }
            last_record = {}
            with gzip.open(capture, "rt", encoding="utf-8") as source:
                for line in source:
                    record = json.loads(line)
                    events = record.get("operator_inputs", ())
                    input_events += len(events)
                    injected_events += sum(event.get("injected") is True for event in events)
                    maximum_loss["input"] = max(
                        maximum_loss["input"], record.get("manual_actions_lost", 0)
                    )
                    if "observed_ns" not in record:
                        continue
                    observed = tuple(
                        record.get(key)
                        for key in ("pid", "process_creation_time", "executable_sha256")
                    )
                    if identity is None:
                        identity = observed
                        first_ns = record["observed_ns"]
                        emit(
                            "route_segment_started",
                            record,
                            segment=segment,
                            pid=identity[0],
                            process_creation_time=identity[1],
                            executable_sha256=identity[2],
                            source="native_c_capture",
                            continuous_with_previous_segment=False,
                        )
                    elif observed != identity:
                        raise ValueError("Process identity changed inside a capture")
                    now = record["observed_ns"]
                    if last_ns is not None:
                        maximum_gap_ns = max(maximum_gap_ns, now - last_ns)
                    last_ns, last_record = now, record
                    frames += 1
                    for name, section, field in (
                        ("native", "native", "events_lost"),
                        ("npc", None, "npc_action_events_lost"),
                        ("npc_hits", "hit_splats", "events_lost"),
                        ("player_hits", "player_hit_splats", "events_lost"),
                        ("inventory", "inventory_changes", "events_lost"),
                    ):
                        owner = record if section is None else record.get(section) or {}
                        maximum_loss[name] = max(maximum_loss[name], owner.get(field, 0))
                    state = route_state(record)
                    if state != previous:
                        emit("native_route_state_changed", record, segment=segment, **state)
                        previous = state
            summary = dict(
                segment=segment,
                frames=frames,
                span_seconds=(last_ns - first_ns) / 1e9 if frames else 0,
                maximum_sample_gap_ms=maximum_gap_ns / 1e6,
                input_events=input_events,
                injected_input_events=injected_events,
                maximum_reported_queue_loss=maximum_loss,
            )
            emit("route_segment_ended", last_record, **summary)
            summaries.append(summary)
    return dict(rows=sequence, segments=summaries)


def main():
    """Read local gzip captures and refuse to overwrite a previously reviewed export."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(export(arguments.input, arguments.output), indent=2))


if __name__ == "__main__":
    main()
