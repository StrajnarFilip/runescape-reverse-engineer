"""Reject profile changes that cannot be represented by the shared native layouts."""

import copy
import json
import runpy
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
generator = runpy.run_path(str(ROOT / "tools/generate_profile.py"))


class ProfileGenerationTests(unittest.TestCase):
    def setUp(self):
        self.primary = json.loads((ROOT / "profiles/profile_951_3.json").read_text())
        self.compatibility = json.loads((ROOT / "profiles/profile_6ada3f59.json").read_text())
        self.updated = json.loads((ROOT / "profiles/profile_951_4.json").read_text())

    def test_update_cannot_silently_change_shared_offsets_or_variable_ids(self):
        for changed in ("layout", "variable"):
            with self.subTest(changed=changed):
                updated = copy.deepcopy(self.updated)
                if changed == "layout":
                    updated["npcs"]["health_current_offset"] = "0x1160"
                else:
                    updated["variables"]["health_current"] += 1
                with self.assertRaises(ValueError):
                    generator["validate_profiles"](self.primary, self.compatibility, updated)

    def test_update_cannot_ambiguously_map_an_original_address(self):
        for field in ("code_guard_overrides", "rva_relocations"):
            with self.subTest(field=field):
                updated = copy.deepcopy(self.updated)
                updated[field].append(copy.deepcopy(updated[field][0]))
                with self.assertRaisesRegex(ValueError, "Duplicate"):
                    generator["validate_profiles"](self.primary, self.compatibility, updated)


if __name__ == "__main__":
    unittest.main()
