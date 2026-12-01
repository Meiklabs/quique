"""Tests for the single-instance lock.

Two recorders compete for the same loopback endpoint, so the second instance has
to be rejected before it opens any device.
"""

from __future__ import annotations

import os
import unittest
from uuid import uuid4

from core.single_instance import acquire_single_instance


class SingleInstanceTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "named kernel mutex")
    def test_second_acquisition_is_rejected(self):
        name = f"MeikLabs.Test.{uuid4().hex}"

        self.assertTrue(acquire_single_instance(name))
        self.assertFalse(acquire_single_instance(name))

    @unittest.skipUnless(os.name == "nt", "named kernel mutex")
    def test_different_names_do_not_collide(self):
        self.assertTrue(acquire_single_instance(f"MeikLabs.Test.{uuid4().hex}"))
        self.assertTrue(acquire_single_instance(f"MeikLabs.Test.{uuid4().hex}"))


if __name__ == "__main__":
    unittest.main()
