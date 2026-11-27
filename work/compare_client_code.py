"""Find static porting candidates while preserving structure/member displacements.

Only RIP-relative addresses and relative branch targets are masked. Matching
does not prove the meaning of those targets or validate live game state. Output
stays local and no runtime profile is changed.
"""

import argparse
import bisect
import hashlib
import json
import re
from pathlib import Path

from workspace import INSTALLED_CLIENT_PATH, PROFILES_DIRECTORY, REPOSITORY_ROOT, add_import_paths

add_import_paths(vendor=True)

import capstone  # noqa: E402
import pefile  # noqa: E402
from capstone.x86 import X86_OP_MEM, X86_REG_RIP  # noqa: E402

EXCEPTION_DIRECTORY = 3
MAX_CODE_WINDOW_BYTES = 256
MAX_REPORTED_MATCHES = 16
MIN_CODE_WINDOW_BYTES = 8
EXECUTABLE_SECTION = 0x20000000
SOURCES = ("spatial", "interface", "hazards", "encounter")


def instruction_pattern(code, address):
    """Return a regex preserving all non-address instruction bytes."""
    decoder = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    decoder.detail = True
    pieces, covered = [], 0
    for instruction in decoder.disasm(code, address):
        masked = set()
        if instruction.group(capstone.CS_GRP_BRANCH_RELATIVE):
            masked.update(
                range(instruction.imm_offset, instruction.imm_offset + instruction.imm_size)
            )
        if any(op.type == X86_OP_MEM and op.mem.base == X86_REG_RIP for op in instruction.operands):
            masked.update(
                range(instruction.disp_offset, instruction.disp_offset + instruction.disp_size)
            )
        pieces.extend(
            b"." if index in masked else re.escape(bytes([value]))
            for index, value in enumerate(instruction.bytes)
        )
        covered += instruction.size
    return re.compile(b"".join(pieces), re.DOTALL), covered


def compare(reference_path, current_path):
    """Map guarded instructions, not semantic fields, between local PE files."""
    profile = json.loads((PROFILES_DIRECTORY / "profile_951_3.json").read_text())
    reference_bytes = reference_path.read_bytes()
    if hashlib.sha256(reference_bytes).hexdigest() != profile["sha256"]:
        raise ValueError("Reference executable does not match the pinned 951-3 hash")
    current_bytes = current_path.read_bytes()
    reference = pefile.PE(data=reference_bytes, fast_load=True)
    current = pefile.PE(data=current_bytes, fast_load=True)
    try:
        reference.parse_data_directories(directories=[EXCEPTION_DIRECTORY])
        functions = [entry.struct for entry in reference.DIRECTORY_ENTRY_EXCEPTION]
        starts = [entry.BeginAddress for entry in functions]
        requested = {int(row["rva"], 0): "core_signature" for row in profile["signatures"]}
        for module in SOURCES:
            source = (REPOSITORY_ROOT / "src" / (module + ".c")).read_text()
            for name, rva in re.findall(r"#define\s+(\w*RVA)\s+(0x[\da-fA-F]+)u", source):
                if "COMPAT" not in name:
                    requested[int(rva, 0)] = module + ":" + name
            for rva in re.findall(r"\{(0x[\da-fA-F]{6,}),\s*\d+,\s*\{", source):
                requested[int(rva, 0)] = module + ":inline_guard"
        requested.update(
            {
                int(profile["domains"]["player"]["handler_rva"], 0): "player_domain_handler",
                int(profile["domains"]["client"]["handler_rva"], 0): "client_domain_handler",
            }
        )
        results = []
        for rva, purpose in sorted(requested.items()):
            section = reference.get_section_by_rva(rva)
            if not section or not section.Characteristics & EXECUTABLE_SECTION:
                continue
            index = bisect.bisect_right(starts, rva) - 1
            length = MAX_CODE_WINDOW_BYTES
            if index >= 0 and rva < functions[index].EndAddress:
                length = min(length, functions[index].EndAddress - rva)
            code = reference.get_data(rva, length)
            pattern, covered = instruction_pattern(code, reference.OPTIONAL_HEADER.ImageBase + rva)
            matches = []
            if covered >= MIN_CODE_WINDOW_BYTES:
                for current_section in current.sections:
                    if current_section.Characteristics & EXECUTABLE_SECTION:
                        matches.extend(
                            current_section.VirtualAddress + match.start()
                            for match in pattern.finditer(current_section.get_data())
                        )
            results.append(
                dict(
                    original_rva=hex(rva),
                    purpose=purpose,
                    compared_instruction_bytes=covered,
                    original_code_sha256=hashlib.sha256(code[:covered]).hexdigest(),
                    candidate_count=len(matches),
                    candidates=[hex(match) for match in matches[:MAX_REPORTED_MATCHES]],
                    unambiguous=len(matches) == 1,
                    live_validated=False,
                )
            )
        return dict(
            schema_version=1,
            status="static_candidates_only",
            reference_sha256=profile["sha256"],
            current_sha256=hashlib.sha256(current_bytes).hexdigest(),
            address_masking="RIP-relative displacements and relative branch targets only",
            runtime_profile_changed=False,
            candidates=results,
        )
    finally:
        reference.close()
        current.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--current", type=Path, default=INSTALLED_CLIENT_PATH)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.reference, args.current)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for row in result["candidates"]:
        print(
            row["original_rva"],
            row["purpose"],
            row["compared_instruction_bytes"],
            row["candidate_count"],
            row["candidates"][:3],
        )


if __name__ == "__main__":
    main()
