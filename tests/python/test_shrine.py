"""Inventory replays for the fixed-pointer Summoning loop."""

import unittest

from rs3_reader.shrine import CLICK, SPACE, Bag, Loop


class ShrineTests(unittest.TestCase):
    def test_repeat_and_finish_whole_batch(self):
        loop = Loop(24)
        commands = []
        for batch in range(2):
            start = batch * 60
            for second in range(60):
                made = min(23, second // 2)
                if second >= 50:
                    made = 0
                bag = Bag(made, 230 * (batch + (second >= 50)), 23 - made, 500)
                command = loop.step(bag, start + second)
                if command:
                    commands.append(command)
        self.assertEqual(commands, [CLICK, CLICK, SPACE] * 2)
        self.assertEqual(loop.converted, 46)
        self.assertEqual(loop.phase, "done")

    def test_full_start_no_space_on_changed_inventory(self):
        loop = Loop(100)
        full = Bag(23, 100, 0, 40)
        loop.step(full, 0)
        loop.step(full, 1)
        self.assertEqual(loop.step(full, 2), CLICK)
        with self.assertRaises(RuntimeError):
            loop.step(Bag(0, 330, 23, 40), 4)

    def test_no_blind_retry(self):
        loop = Loop(100)
        empty = Bag(0, 0, 24, 40)
        loop.step(empty, 0)
        self.assertEqual(loop.step(empty, 1), CLICK)
        with self.assertRaises(RuntimeError):
            loop.step(empty, 12)

    def test_last_partial_batch(self):
        loop = Loop(100)
        last = Bag(4, 0, 20, 0)
        loop.step(last, 0)
        loop.step(last, 1)
        self.assertEqual(loop.step(last, 2), CLICK)
        self.assertEqual(loop.step(last, 4), SPACE)
        for second in (5, 6, 7):
            self.assertIsNone(loop.step(Bag(0, 40, 23, 0), second))
        self.assertEqual(loop.phase, "done")
