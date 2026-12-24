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
        self.additional = json.loads((ROOT / "profiles/profile_952_4.json").read_text())
        self.latest = json.loads((ROOT / "profiles/profile_952_5.json").read_text())

    def generate(self, additional, *others):
        return generator["generate"](
            *(
                json.dumps(row).encode()
                for row in (self.primary, self.compatibility, self.updated, additional, *others)
            )
        )

    def test_additional_update_keeps_independent_guards_and_addresses(self):
        header, source = self.generate(self.additional)
        self.assertIn(self.additional["sha256"], header)
        self.assertIn(self.updated["sha256"], header)
        self.assertIn("const client_profile profile_952_4", source)
        self.assertIn(".code_overrides = update_952_4_code_overrides", source)
        self.assertIn(".code_overrides = updated_code_overrides", source)

    def test_multiple_additional_updates_keep_their_own_guards(self):
        header, source = self.generate(self.additional, self.latest)
        self.assertIn(self.additional["sha256"], header)
        self.assertIn(self.latest["sha256"], header)
        self.assertIn("const client_profile profile_952_4", source)
        self.assertIn("const client_profile profile_952_5", source)
        self.assertIn(".code_overrides = update_952_5_code_overrides", source)
        duplicate = copy.deepcopy(self.latest)
        duplicate["sha256"] = self.additional["sha256"]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.generate(self.additional, duplicate)

    def test_additional_update_rejects_changed_layout_or_duplicate_identity(self):
        for field in ("layout", "variable", "identity", "identifier"):
            with self.subTest(field=field):
                profile = copy.deepcopy(self.additional)
                if field == "layout":
                    profile["npcs"]["health_max_offset"] = "0x1180"
                elif field == "variable":
                    profile["variables"]["health_max"] += 1
                elif field == "identity":
                    profile["sha256"] = self.updated["sha256"]
                else:
                    profile["version"] = "invalid-profile-name"
                with self.assertRaises(ValueError):
                    self.generate(profile)

    def test_revision_requires_a_distinct_exact_hash_and_uses_the_same_guards(self):
        digest = self.latest["revision_sha256"][0]
        _, source = self.generate(self.additional, self.latest)
        self.assertIn(f'{{"{digest}", &profile_952_5}}', source)
        for invalid in (self.primary["sha256"], self.latest["sha256"], digest, digest[:8], None):
            profile = copy.deepcopy(self.latest)
            profile["revision_sha256"].append(invalid)
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.generate(self.additional, profile)

    def test_scene_layout_requires_complete_nonzero_profile_addresses(self):
        for change in ("missing", "zero", "overflow", "unknown"):
            with self.subTest(change=change):
                profile = copy.deepcopy(self.additional)
                scene = profile["scene_locations"]
                key = "scene_location_vtable_rva"
                if change == "missing":
                    del scene[key]
                elif change == "zero":
                    scene[key] = 0
                elif change == "overflow":
                    scene[key] = "0x100000000"
                else:
                    scene["unreviewed_rva"] = "0x1000"
                with self.assertRaises(ValueError):
                    self.generate(profile)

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
