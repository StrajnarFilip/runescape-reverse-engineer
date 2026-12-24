"""Reproduce reviewed static update addresses; output is not enabled automatically.

Requires the original 951-3 PE and a selected reviewed update PE, both hash checked.
Structure displacements are retained when comparing code. The callback prefix
comparison ends before relocated absolute jump-table references. UI lookup
951-4 adds a negative-index check; its inspected member loads are unchanged.
Live calibration/semantic permissions are intentionally not inherited here.
"""

import argparse
import hashlib
import json
import re
import struct
from pathlib import Path

from compare_client_code import EXECUTABLE_SECTION, compare, instruction_pattern
from workspace import INSTALLED_CLIENT_PATH, PROFILES_DIRECTORY, REPOSITORY_ROOT, add_import_paths

add_import_paths(vendor=True)

import pefile  # noqa: E402

CALLBACK_PREFIX_BYTES = 96
REVIEWED_BUILDS = {
    "951-4": {
        "sha256": "b0094eed5448b5bb805d9a9a6a13d4e685c341231071c2f5da07ee83118c80f9",
        "callbacks": {0x4819D0: 0x481A80, 0x481AC0: 0x481B70},
        "ui_lookup": (0xC71060, 32, 0xC71A40, 48),
        "short_windows": {},
    },
    "952-4": {
        "sha256": "3a85003c16ef5cdec79f8d5c22c1f39217c39a36b3ec817f9bbf671356892a52",
        "callbacks": {0x4819D0: 0x482870, 0x481AC0: 0x482960},
        "ui_lookup": (0xC71060, 32, 0xC78280, 48),
        # Full function windows changed after these unchanged, uniquely matched guards.
        "short_windows": {
            0x36960D: (0x3692AD, 64),
            0x320D9E: (0x3216A8, 32),
            0x392689: (0x392DA9, 32),
        },
    },
    "952-5": {
        "sha256": "8e09772dd20f3526b7c58775a8b32363064a28200c319ba82dae4222b33e3b2d",
        "revision_sha256": [
            "fafe5ae097beb659fb7167f762a406270a958e9592b5a6a7f35ed3c473c57ca8"
        ],
        "callbacks": {0x4819D0: 0x482960, 0x481AC0: 0x482A50},
        "ui_lookup": (0xC71060, 32, 0xC783F0, 48),
        "short_windows": {
            0x36960D: (0x36938D, 64),
            0x320D9E: (0x321698, 32),
            0x392689: (0x392E99, 32),
        },
    },
}
# (original guard RVA, original guard length, replacement RVA, replacement length).
# Other replacements must have exactly one full static-window match.
GUARDS = (
    (0x6EE1F0, 8),
    (0x44B690, 9),
    (0x5A34E, 7),
    (0x3FFF66, 7),
    (0x3FFF90, 14),
    (0x39032B, 6),
    (0x3C7F90, 9),
    (0xC71060, 32),
    (0x3CA949, 14),
    (0x3CA9A7, 3),
    (0x320C00, 32),
    (0x320C04, 7),
    (0x320C17, 7),
    (0x320C1E, 7),
    (0x320C50, 6),
    (0x320C9D, 7),
    (0x320CB2, 7),
    (0x320D9E, 5),
    (0x320F75, 8),
    (0x320C2F, 7),
    (0x391305, 7),
    (0x391D3F, 7),
    (0x391D52, 7),
    (0x392689, 7),
    (0x36960D, 18),
)
RIP_LEA = re.compile(b"[\x48\x4c]\x8d[\x05\x0d\x15\x1d\x25\x2d\x35\x3d]....", re.DOTALL)
ACTION_STAMP_REVIEW_952_4 = {
    "actor_component": (0xC432E4, "488d8f10030000"),
    "constructor_action_slot": (0xC19836, "488d8b88070000"),
    "application_action_slot": (0xC1A05B, "488d9388070000"),
    "application_stamp_store": (0xC1AD38, "4489657c"),
}
ACTION_STAMP_OFFSET = 0x310 + 0x788 + 0x7C
SCENE_LOCATION_REVIEW_952_4 = {
    "constructor_vtable": (0xCD8264, "488d05bdf59000488901"),
    "config_pointer": (0xCD94B3, "488b81d0000000"),
    "coordinate_plane": (0xCD8340, "44899770010000"),
    "coordinate_x": (0xCD82EA, "898774010000"),
    "coordinate_y": (0xCD82F7, "898778010000"),
    "grid_getter": (0xCD6350, "488d8170010000c3"),
    "map_iterator": (0xC28A5A, "488bb160470100"),
    "terrain_guard": (0xCE356F, "80b96901000000"),
}
SCENE_LOCATION_ADDRESSES_952_4 = {
    "scene_location_vtable_rva": "0x15e7828",
    "scene_location_grid_getter_rva": "0xcd6350",
    "scene_location_map_iterator_rva": "0xc28a5a",
    "terrain_getter_guard_rva": "0xce356f",
}
ACTION_STAMP_REVIEW_952_5 = {
    "actor_component": (0xC43454, "488d8f10030000"),
    "constructor_action_slot": (0xC199A6, "488d8b88070000"),
    "application_action_slot": (0xC1A1CB, "488d9388070000"),
    "application_stamp_store": (0xC1AEA8, "4489657c"),
}
SCENE_LOCATION_REVIEW_952_5 = {
    "constructor_vtable": (0xCD83D4, "488d0535f49000488901"),
    "config_pointer": (0xCD9623, "488b81d0000000"),
    "coordinate_plane": (0xCD84B0, "44899770010000"),
    "coordinate_x": (0xCD845A, "898774010000"),
    "coordinate_y": (0xCD8467, "898778010000"),
    "grid_getter": (0xCD64C0, "488d8170010000c3"),
    "map_iterator": (0xC28BCA, "488bb160470100"),
    "terrain_guard": (0xCE36DF, "80b96901000000"),
}
SCENE_LOCATION_ADDRESSES_952_5 = {
    "scene_location_vtable_rva": "0x15e7810",
    "scene_location_grid_getter_rva": "0xcd64c0",
    "scene_location_map_iterator_rva": "0xc28bca",
    "terrain_getter_guard_rva": "0xce36df",
}
REVIEWED_FEATURES = {
    "952-4": {
        "hitmark": (0x3F9A78, 0x3F9A8D),
        "action_guards": ACTION_STAMP_REVIEW_952_4,
        "scene_guards": SCENE_LOCATION_REVIEW_952_4,
        "scene_addresses": SCENE_LOCATION_ADDRESSES_952_4,
        "component_update_rva": "0xc19cc0",
        "application_rva": "0xc1a690",
        "constructor_rva": "0xcd81d0",
        "terrain_getter_rva": "0xce3560",
    },
    "952-5": {
        "hitmark": (0x3F9B68, 0x3F9B7D),
        "action_guards": ACTION_STAMP_REVIEW_952_5,
        "scene_guards": SCENE_LOCATION_REVIEW_952_5,
        "scene_addresses": SCENE_LOCATION_ADDRESSES_952_5,
        "component_update_rva": "0xc19e30",
        "application_rva": "0xc1a800",
        "constructor_rva": "0xcd8340",
        "terrain_getter_rva": "0xce36d0",
    },
}
ADJACENT_WINDOW_BYTES = 64


def relocate_data(reference, current, target):
    """Resolve a static object through matching constructor/reference instructions."""
    references = []
    destinations = set()
    for section in reference.sections:
        if not section.Characteristics & EXECUTABLE_SECTION:
            continue
        for match in RIP_LEA.finditer(section.get_data()):
            before = section.VirtualAddress + match.start()
            displacement = struct.unpack_from("<i", match.group(), 3)[0]
            if before + 7 + displacement != target:
                continue
            pattern, length = instruction_pattern(
                reference.get_data(before, 64), reference.OPTIONAL_HEADER.ImageBase + before
            )
            candidates = []
            for current_section in current.sections:
                if current_section.Characteristics & EXECUTABLE_SECTION:
                    candidates.extend(
                        current_section.VirtualAddress + candidate.start()
                        for candidate in pattern.finditer(current_section.get_data())
                    )
            if length < 32 or len(candidates) != 1:
                continue
            after = candidates[0]
            new_displacement = struct.unpack_from("<i", current.get_data(after + 3, 4))[0]
            destinations.add(after + 7 + new_displacement)
            references.append(
                dict(
                    previous_instruction=hex(before),
                    current_instruction=hex(after),
                    compared_bytes=length,
                )
            )
    if len(destinations) != 1:
        raise ValueError("Unresolved or ambiguous static data object: " + hex(target))
    return destinations.pop(), references


def verify_adjacent_reference(reference_path, current):
    """Require unique member-preserving matches from the preserved 952-4 PE."""
    profile = json.loads((PROFILES_DIRECTORY / "profile_952_4.json").read_text())
    if reference_path is None:
        raise ValueError("952-5 requires --adjacent-reference with the pinned 952-4 PE")
    if hashlib.sha256(reference_path.read_bytes()).hexdigest() != profile["sha256"]:
        raise ValueError("Adjacent reference does not match the pinned 952-4 hash")
    reference = pefile.PE(str(reference_path), fast_load=True)
    try:
        sources = {int(row["rva"], 0) for row in profile["signatures"]}
        functions = {
            "component_update_rva": 0xC19CC0,
            "application_rva": 0xC1A690,
            "constructor_rva": 0xCD81D0,
            "terrain_getter_rva": 0xCE3560,
        }
        windows = []
        mappings = {}
        for before in sorted(sources | set(functions.values())):
            pattern, covered = instruction_pattern(
                reference.get_data(before, ADJACENT_WINDOW_BYTES),
                reference.OPTIONAL_HEADER.ImageBase + before,
            )
            candidates = [
                section.VirtualAddress + match.start()
                for section in current.sections
                if section.Characteristics & EXECUTABLE_SECTION
                for match in pattern.finditer(section.get_data())
            ]
            if covered < 48 or len(candidates) != 1:
                raise ValueError("Changed or ambiguous adjacent window: " + hex(before))
            mappings[before] = candidates[0]
            windows.append(dict(previous=hex(before), current=hex(candidates[0]), bytes=covered))
        for name, before in functions.items():
            if mappings[before] != int(REVIEWED_FEATURES["952-5"][name], 0):
                raise ValueError("Changed reviewed function: " + name)
        scene_class, references = relocate_data(
            reference, current, int(profile["scene_locations"]["scene_location_vtable_rva"], 0)
        )
        if scene_class != int(SCENE_LOCATION_ADDRESSES_952_5["scene_location_vtable_rva"], 0):
            raise ValueError("Changed scene location class")
        return dict(
            reference_sha256=profile["sha256"],
            guard_count=len(sources),
            function_entry_count=len(functions),
            windows=windows,
            scene_class_references=references,
        )
    finally:
        reference.close()


def build(reference_path, current_path, version="951-4", adjacent_reference_path=None):
    """Return a candidate profile and compact static evidence, never a live claim."""
    comparisons = compare(reference_path, current_path)
    reviewed = REVIEWED_BUILDS[version]
    callbacks, ui_lookup = reviewed["callbacks"], reviewed["ui_lookup"]
    revisions = reviewed.get("revision_sha256", [])
    if comparisons["current_sha256"] not in (reviewed["sha256"], *revisions):
        raise ValueError("The reviewed update is not this executable")
    reference = pefile.PE(str(reference_path), fast_load=True)
    current = pefile.PE(str(current_path), fast_load=True)
    try:
        adjacent_evidence = (
            verify_adjacent_reference(adjacent_reference_path, current)
            if version == "952-5"
            else None
        )
        features = REVIEWED_FEATURES.get(version)
        profile = json.loads((PROFILES_DIRECTORY / "profile_951_3.json").read_text())
        mappings = {
            int(row["original_rva"], 0): int(row["candidates"][0], 0)
            for row in comparisons["candidates"]
            if row["unambiguous"]
        }
        for before, after in callbacks.items():
            pattern, length = instruction_pattern(
                reference.get_data(before, CALLBACK_PREFIX_BYTES),
                reference.OPTIONAL_HEADER.ImageBase + before,
            )
            if length < 64 or not pattern.fullmatch(current.get_data(after, length)):
                raise ValueError("Changed callback prefix")
            mappings[before] = after
        for before, (after, length) in reviewed["short_windows"].items():
            pattern, covered = instruction_pattern(
                reference.get_data(before, length), reference.OPTIONAL_HEADER.ImageBase + before
            )
            candidates = [
                section.VirtualAddress + match.start()
                for section in current.sections
                if section.Characteristics & EXECUTABLE_SECTION
                for match in pattern.finditer(section.get_data())
            ]
            if covered < 24 or candidates != [after]:
                raise ValueError("Changed or ambiguous reviewed short guard: " + hex(before))
            mappings[before] = after
        # The negative-index check and unchanged vector loads are independently pinned.
        reviewed_ui = json.loads((PROFILES_DIRECTORY / "profile_951_4.json").read_text())
        expected_ui = next(
            row["current"]["bytes"]
            for row in reviewed_ui["code_guard_overrides"]
            if int(row["previous"]["rva"], 0) == ui_lookup[0]
        )
        if current.get_data(ui_lookup[2], ui_lookup[3]).hex() != expected_ui:
            raise ValueError("Changed UI lookup member accesses")
        mappings[ui_lookup[0]] = ui_lookup[2]
        signature_lengths = {}
        if features is not None:
            # The old hitmark forwarding wrapper was inlined. Two decoded callers
            # retain actor+0x78 and actor+0xf18, then call the matched hitmark writer.
            replacement, call_rva = features["hitmark"]
            if current.get_data(replacement, 11).hex() != "488b5178488b89180f0000":
                raise ValueError("Changed inlined actor hitmark member accesses")
            call = current.get_data(call_rva, 5)
            if (
                call[0] != 0xE8
                or call_rva + 5 + struct.unpack_from("<i", call, 1)[0] != mappings[0xCD0870]
            ):
                raise ValueError("Inlined actor hitmark call targets another function")
            mappings[0xC42F80] = replacement
            signature_lengths[0xC42F80] = 11
        # Resolve actual constructors/references; neighbouring vtables moved by different amounts.
        data_checks = []
        data_rvas = {}
        for module in ("spatial", "interface"):
            source = (REPOSITORY_ROOT / "src" / (module + ".c")).read_text()
            for name, encoded in re.findall(
                r"#define\s+(\w*VTABLE_RVA)\s+(0x[\da-fA-F]+)u", source
            ):
                if "COMPAT" in name or name == "MENU_VTABLE_RVA":
                    continue
                data_rvas[name] = int(encoded, 0)
        core_data = {
            "client_vtable_rva": profile["client_vtable_rva"],
            "player_actor_vtable_rva": profile["local_actor"]["vtable_rva"],
            "npc_manager_vtable_rva": profile["npcs"]["manager_vtable_rva"],
            "npc_entity_vtable_rva": profile["npcs"]["entity_vtable_rva"],
            "npc_animation_vtable_rva": profile["npcs"]["animation_vtable_rva"],
        }
        data_rvas.update((name, int(value, 0)) for name, value in core_data.items())
        data_rvas["PRIMARY_WALK_ACTION_RVA"] = 0x1721920
        for name, rva in data_rvas.items():
            updated, references = relocate_data(reference, current, rva)
            data_checks.append(
                dict(
                    name=name,
                    previous_rva=hex(rva),
                    current_rva=hex(updated),
                    references=references,
                )
            )
            mappings[rva] = updated
        # Independently decode the loaded globals used by the registry and received-tick path.
        registry_instruction = mappings[0x466D60]
        registry_root = (
            registry_instruction
            + 16
            + struct.unpack_from("<i", current.get_data(registry_instruction + 12, 4))[0]
        )
        profile["registry_rva"] = hex(registry_root - 16)
        tick_instruction = mappings[0x36960D]
        tick_owner = (
            tick_instruction
            + 7
            + struct.unpack_from("<i", current.get_data(tick_instruction + 3, 4))[0]
        )
        mappings[0x17345A8] = tick_owner
        overrides = []
        for before, length in GUARDS:
            after = mappings[before]
            current_length = ui_lookup[3] if before == ui_lookup[0] else length
            overrides.append(
                dict(
                    previous=dict(rva=hex(before), bytes=reference.get_data(before, length).hex()),
                    current=dict(
                        rva=hex(after), bytes=current.get_data(after, current_length).hex()
                    ),
                )
            )
        profile["version"], profile["sha256"] = version, reviewed["sha256"]
        if revisions:
            profile["revision_sha256"] = revisions
        for row in profile["signatures"]:
            old_rva = int(row["rva"], 0)
            new_rva = mappings[old_rva]
            row["rva"] = hex(new_rva)
            length = signature_lengths.get(old_rva, len(bytes.fromhex(row["bytes"])))
            row["bytes"] = current.get_data(new_rva, length).hex()
        for domain in ("player", "client"):
            profile["domains"][domain]["handler_rva"] = hex(
                callbacks[int(profile["domains"][domain]["handler_rva"], 0)]
            )
        profile["code_guard_overrides"] = overrides
        profile["rva_relocations"] = [
            dict(previous=hex(rva), current=hex(mappings[rva]))
            for rva in (*data_rvas.values(), 0x17345A8)
        ]
        profile["client_vtable_rva"] = hex(mappings[int(core_data["client_vtable_rva"], 0)])
        profile["local_actor"]["vtable_rva"] = hex(
            mappings[int(core_data["player_actor_vtable_rva"], 0)]
        )
        for name, field in (
            ("npc_manager_vtable_rva", "manager_vtable_rva"),
            ("npc_entity_vtable_rva", "entity_vtable_rva"),
            ("npc_animation_vtable_rva", "animation_vtable_rva"),
        ):
            profile["npcs"][field] = hex(mappings[int(core_data[name], 0)])
        # Attach-time guards cover callbacks and every module override as well as core signatures.
        profile["signatures"].extend(
            dict(rva=hex(rva), bytes=current.get_data(rva, 64).hex()) for rva in callbacks.values()
        )
        profile["signatures"].extend(row["current"] for row in overrides)
        stamp_evidence = None
        if features is not None:
            for name, (rva, encoded) in features["action_guards"].items():
                if current.get_data(rva, len(bytes.fromhex(encoded))).hex() != encoded:
                    raise ValueError("Changed action application field access: " + name)
                profile["signatures"].append(dict(rva=hex(rva), bytes=encoded))
            # The actor component owns the action slot; its application routine
            # commits the new sequence and then stores the supplied stamp.
            profile["npcs"]["action_stamp_offset"] = hex(ACTION_STAMP_OFFSET)
            stamp_evidence = dict(
                actor_component_offset="0x310",
                component_action_slot_offset="0x788",
                slot_sequence_offset="0x8",
                slot_application_stamp_offset="0x7c",
                actor_application_stamp_offset=hex(ACTION_STAMP_OFFSET),
                component_update_rva=features["component_update_rva"],
                application_rva=features["application_rva"],
                guards={name: hex(row[0]) for name, row in features["action_guards"].items()},
                clock_units_live_validated=False,
                telos_repeated_attack_live_validated=False,
            )
            for name, (rva, encoded) in features["scene_guards"].items():
                if current.get_data(rva, len(bytes.fromhex(encoded))).hex() != encoded:
                    raise ValueError("Changed scene location field access: " + name)
                profile["signatures"].append(dict(rva=hex(rva), bytes=encoded))
            profile["scene_locations"] = dict(features["scene_addresses"])
        profile["validation"] = dict(
            acquisition="Static member-offset comparison; live checks pending",
            combat_semantics_inherited=False,
            automatic_input_validated=False,
        )
        evidence = dict(
            schema_version=1,
            reference_sha256=comparisons["reference_sha256"],
            updated_sha256=comparisons["current_sha256"],
            version=version,
            data_identity_checks=data_checks,
            module_guards=len(overrides),
            callback_prefix_bytes=CALLBACK_PREFIX_BYTES,
            ui_lookup_change="Rejects negative IDs before the unchanged vector member loads",
            mappings=[
                dict(previous=hex(before), current=hex(after)) for before, after in mappings.items()
            ],
            live_validated=False,
        )
        if stamp_evidence is not None:
            evidence["npc_action_application_stamp"] = stamp_evidence
            evidence["scene_locations"] = dict(
                addresses=dict(features["scene_addresses"]),
                guards={
                    name: dict(rva=hex(rva), bytes=encoded)
                    for name, (rva, encoded) in features["scene_guards"].items()
                },
                constructor_rva=features["constructor_rva"],
                terrain_getter_rva=features["terrain_getter_rva"],
                live_validated=False,
                telos_mechanics_validated=False,
            )
        if adjacent_evidence is not None:
            generated_guards = {row["rva"] for row in profile["signatures"]}
            if any(
                row["current"] not in generated_guards
                for row in adjacent_evidence["windows"]
                if row["previous"] not in {"0xc19cc0", "0xc1a690", "0xcd81d0", "0xce3560"}
            ):
                raise ValueError("Adjacent guard is missing from the generated profile")
            evidence["adjacent_reference"] = adjacent_evidence
        if comparisons["current_sha256"] in revisions:
            baseline = PROFILES_DIRECTORY / ("profile_" + version.replace("-", "_") + ".json")
            if profile != json.loads(baseline.read_text()):
                raise ValueError("Revision requires a distinct acquisition layout")
        return profile, evidence
    finally:
        reference.close()
        current.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--current", type=Path, default=INSTALLED_CLIENT_PATH)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--version", choices=tuple(REVIEWED_BUILDS), default="951-4")
    parser.add_argument("--adjacent-reference", type=Path)
    args = parser.parse_args()
    profile, evidence = build(args.reference, args.current, args.version, args.adjacent_reference)
    args.output.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
    args.evidence.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(dict(profile=str(args.output), guards=evidence["module_guards"])))


if __name__ == "__main__":
    main()
