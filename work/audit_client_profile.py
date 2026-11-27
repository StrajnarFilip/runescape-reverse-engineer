"""Compare pinned code signatures with an installed executable, without attaching.

This produces research candidates only. It never changes a runtime profile,
enables memory reads, or treats a signature match as layout validation. The local
pefile dependency is installed by the existing research-tool bootstrap.

Usage: python work/audit_client_profile.py --output work/client-profile-audit.json
"""

import argparse
import bisect
import hashlib
import json
import re
import struct
from pathlib import Path

from workspace import INSTALLED_CLIENT_PATH, PROFILES_DIRECTORY, add_import_paths

add_import_paths(vendor=True)

import pefile  # noqa: E402

EXCEPTION_DIRECTORY = 3
RESOURCE_DIRECTORY = 2
EXECUTABLE_SECTION = 0x20000000
WRITABLE_SECTION = 0x80000000
MAX_MATCHES = 32
REGISTRY_ROOT_OFFSET = 16
# mov [rsp+8],rcx; sub rsp,38h; mov rax,[rip+disp32]; lea r8,[rip+disp32].
# Keep both RIP displacements variable; their targets require independent checks.
REGISTRY_PREFIX = bytes.fromhex("48894c24084883ec38488b05")
REGISTRY_LEA = bytes.fromhex("4c8d05")
REGISTRY_LOAD_DISPLACEMENT_OFFSET = len(REGISTRY_PREFIX)
REGISTRY_LOAD_END = REGISTRY_LOAD_DISPLACEMENT_OFFSET + 4


def executable_matches(executable, pattern):
    """Find every exact match in executable sections; never select an ambiguous match."""
    matches = []
    for section in executable.sections:
        if section.Characteristics & EXECUTABLE_SECTION:
            matches.extend(
                section.VirtualAddress + match.start()
                for match in re.finditer(re.escape(pattern), section.get_data())
            )
    return matches


def audit(executable_path, profile_path):
    """Return compact static porting evidence with explicit uncertainty."""
    executable_bytes = executable_path.read_bytes()
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    executable = pefile.PE(data=executable_bytes, fast_load=True)
    try:
        executable.parse_data_directories(directories=[EXCEPTION_DIRECTORY, RESOURCE_DIRECTORY])
        functions = [entry.struct for entry in getattr(executable, "DIRECTORY_ENTRY_EXCEPTION", [])]
        starts = [entry.BeginAddress for entry in functions]

        def enclosing_function(rva):
            index = bisect.bisect_right(starts, rva) - 1
            if index >= 0 and rva < functions[index].EndAddress:
                return hex(functions[index].BeginAddress)
            return None

        signatures = []
        for signature in profile["signatures"]:
            pattern = bytes.fromhex(signature["bytes"])
            matches = executable_matches(executable, pattern)
            signatures.append(
                dict(
                    previous_rva=signature["rva"],
                    pattern_bytes=len(pattern),
                    exact_match_count=len(matches),
                    candidates=[
                        dict(rva=hex(rva), enclosing_function_rva=enclosing_function(rva))
                        for rva in matches[:MAX_MATCHES]
                    ],
                    candidates_truncated=len(matches) > MAX_MATCHES,
                )
            )
        registries = []
        for rva in executable_matches(executable, REGISTRY_PREFIX):
            code = executable.get_data(rva, REGISTRY_LOAD_END + len(REGISTRY_LEA))
            if code[REGISTRY_LOAD_END:] != REGISTRY_LEA:
                continue
            displacement = struct.unpack_from("<i", code, REGISTRY_LOAD_DISPLACEMENT_OFFSET)[0]
            root_rva = rva + REGISTRY_LOAD_END + displacement
            section = executable.get_section_by_rva(root_rva)
            registries.append(
                dict(
                    instruction_rva=hex(rva),
                    enclosing_function_rva=enclosing_function(rva),
                    root_pointer_rva=hex(root_rva),
                    registry_rva_candidate=hex(root_rva - REGISTRY_ROOT_OFFSET),
                    target_in_writable_section=bool(
                        section and section.Characteristics & WRITABLE_SECTION
                    ),
                    layout_validated=False,
                )
            )
        versions = set()
        for entries in getattr(executable, "FileInfo", []):
            for entry in entries:
                for table in getattr(entry, "StringTable", []):
                    version = table.entries.get(b"FileVersion")
                    if version:
                        versions.add(version.decode("ascii", "replace"))
        return dict(
            schema_version=1,
            status="research_only_not_runtime_profile",
            executable_name=executable_path.name,
            executable_sha256=hashlib.sha256(executable_bytes).hexdigest(),
            file_versions=sorted(versions),
            image_size=hex(executable.OPTIONAL_HEADER.SizeOfImage),
            previous_profile=profile_path.name,
            previous_sha256=profile["sha256"],
            exact_hash_match=hashlib.sha256(executable_bytes).hexdigest() == profile["sha256"],
            signatures=signatures,
            registry_candidates=registries,
            runtime_profile_changed=False,
            limitations=[
                "Exact signature matches do not establish unchanged structures or live semantics.",
                "A function boundary does not disambiguate repeated implementations.",
                "Registry candidates need callback-domain and vtable verification.",
                "UI, spatial, encounter and other module-specific guards need separate porting.",
                "No process memory, player identity, raw capture or game binary is included.",
            ],
        )
    finally:
        executable.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--executable", type=Path, default=INSTALLED_CLIENT_PATH)
    parser.add_argument("--profile", type=Path, default=PROFILES_DIRECTORY / "profile_951_3.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.executable, args.profile)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            dict(output=str(args.output), status=report["status"], version=report["file_versions"])
        )
    )


if __name__ == "__main__":
    main()
