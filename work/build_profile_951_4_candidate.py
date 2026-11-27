"""Reproduce reviewed static 951-4 addresses; output is not enabled automatically.

Requires the original 951-3 PE and the installed 951-4 PE, both hash checked.
Structure displacements are retained when comparing code. The callback prefix
comparison ends before relocated absolute jump-table references. UI lookup
951-4 adds a negative-index check; its inspected member loads are unchanged.
Live calibration/semantic permissions are intentionally not inherited here.
"""

import argparse
import json
import re
import struct
from pathlib import Path

from compare_client_code import EXECUTABLE_SECTION, compare, instruction_pattern
from workspace import INSTALLED_CLIENT_PATH, PROFILES_DIRECTORY, REPOSITORY_ROOT, add_import_paths

add_import_paths(vendor=True)

import pefile  # noqa: E402

UPDATED_SHA256 = "b0094eed5448b5bb805d9a9a6a13d4e685c341231071c2f5da07ee83118c80f9"
CALLBACK_PREFIX_BYTES = 96
CALLBACKS = {0x4819D0: 0x481A80, 0x481AC0: 0x481B70}
# (original guard RVA, original guard length, replacement RVA, replacement length).
# Other replacements must have exactly one full static-window match.
UI_LOOKUP = (0xC71060, 32, 0xC71A40, 48)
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
    (0xC219DA, 7),
    (0xCCF1E0, 8),
    (0xCDC40F, 7),
)
RIP_LEA = re.compile(b"[\x48\x4c]\x8d[\x05\x0d\x15\x1d\x25\x2d\x35\x3d]....", re.DOTALL)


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


def build(reference_path, current_path):
    """Return a candidate profile and compact static evidence, never a live claim."""
    comparisons = compare(reference_path, current_path)
    if comparisons["current_sha256"] != UPDATED_SHA256:
        raise ValueError("The reviewed update is not this executable")
    reference = pefile.PE(str(reference_path), fast_load=True)
    current = pefile.PE(str(current_path), fast_load=True)
    try:
        profile = json.loads((PROFILES_DIRECTORY / "profile_951_3.json").read_text())
        mappings = {
            int(row["original_rva"], 0): int(row["candidates"][0], 0)
            for row in comparisons["candidates"]
            if row["unambiguous"]
        }
        for before, after in CALLBACKS.items():
            pattern, length = instruction_pattern(
                reference.get_data(before, CALLBACK_PREFIX_BYTES),
                reference.OPTIONAL_HEADER.ImageBase + before,
            )
            if length < 64 or not pattern.fullmatch(current.get_data(after, length)):
                raise ValueError("Changed callback prefix")
            mappings[before] = after
        mappings[UI_LOOKUP[0]] = UI_LOOKUP[2]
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
            current_length = UI_LOOKUP[3] if before == UI_LOOKUP[0] else length
            overrides.append(
                dict(
                    previous=dict(rva=hex(before), bytes=reference.get_data(before, length).hex()),
                    current=dict(
                        rva=hex(after), bytes=current.get_data(after, current_length).hex()
                    ),
                )
            )
        profile["version"], profile["sha256"] = "951-4", UPDATED_SHA256
        for row in profile["signatures"]:
            old_rva = int(row["rva"], 0)
            new_rva = mappings[old_rva]
            row["rva"] = hex(new_rva)
            row["bytes"] = current.get_data(new_rva, len(bytes.fromhex(row["bytes"]))).hex()
        for domain in ("player", "client"):
            profile["domains"][domain]["handler_rva"] = hex(
                CALLBACKS[int(profile["domains"][domain]["handler_rva"], 0)]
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
            dict(rva=hex(rva), bytes=current.get_data(rva, 64).hex()) for rva in CALLBACKS.values()
        )
        profile["signatures"].extend(row["current"] for row in overrides)
        profile["validation"] = dict(
            acquisition="Static member-offset comparison; live checks pending",
            combat_semantics_inherited=False,
            automatic_input_validated=False,
        )
        evidence = dict(
            schema_version=1,
            reference_sha256=comparisons["reference_sha256"],
            updated_sha256=UPDATED_SHA256,
            data_identity_checks=data_checks,
            module_guards=len(overrides),
            callback_prefix_bytes=CALLBACK_PREFIX_BYTES,
            ui_lookup_change="Rejects negative IDs before the unchanged vector member loads",
            mappings=[
                dict(previous=hex(before), current=hex(after)) for before, after in mappings.items()
            ],
            live_validated=False,
        )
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
    args = parser.parse_args()
    profile, evidence = build(args.reference, args.current)
    args.output.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
    args.evidence.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(dict(profile=str(args.output), guards=evidence["module_guards"])))


if __name__ == "__main__":
    main()
