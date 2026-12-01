"""Tests for the rotating application log.

Running the desktop app under ``pythonw.exe`` discards stderr, which is how the
stall and silence warnings went missing in the first place.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.logging_setup import PROJECT_ROOT, configure_logging, log_directory


class LoggingSetupTests(unittest.TestCase):
    def setUp(self):
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_dir.cleanup)
        patcher = mock.patch.dict("os.environ", {"MEIK_LOG_DIR": self.temporary_dir.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        # configure_logging replaces the root handlers; restore them or later
        # tests would log into a temp file that no longer exists.
        root = logging.getLogger()
        previous_handlers = root.handlers[:]
        previous_level = root.level
        self.addCleanup(logging.shutdown)
        self.addCleanup(setattr, root, "level", previous_level)
        self.addCleanup(root.handlers.__setitem__, slice(None), previous_handlers)

    def test_writes_messages_to_a_rotating_file(self):
        log_path = configure_logging()

        self.assertEqual(log_path, Path(self.temporary_dir.name) / "transcriptor.log")
        logging.getLogger("transcriptor.test").warning("meeting audio stopped arriving")
        for handler in logging.getLogger().handlers:
            handler.flush()

        self.assertIn(
            "meeting audio stopped arriving", log_path.read_text(encoding="utf-8")
        )

    def test_configuring_twice_does_not_duplicate_handlers(self):
        configure_logging()
        first = len(logging.getLogger().handlers)

        configure_logging()

        self.assertEqual(len(logging.getLogger().handlers), first)

    def test_unwritable_directory_falls_back_to_logging_without_a_file(self):
        with mock.patch("core.logging_setup.log_directory", return_value=Path("\0invalid")):
            log_path = configure_logging()

        self.assertIsNone(log_path)

    def test_log_directory_honours_the_environment_override(self):
        self.assertEqual(log_directory(), Path(self.temporary_dir.name))

    def test_default_log_directory_is_the_project_logs_folder(self):
        with mock.patch.dict(os.environ, {"MEIK_LOG_DIR": ""}):
            self.assertEqual(log_directory(), PROJECT_ROOT / "logs")

    def test_a_missing_log_folder_is_recreated_on_the_next_record(self):
        log_path = configure_logging()
        logging.getLogger("transcriptor.test").warning("first")
        for handler in logging.getLogger().handlers:
            handler.flush()

        for handler in logging.getLogger().handlers:
            handler.close()
        shutil.rmtree(Path(self.temporary_dir.name), ignore_errors=True)

        logging.getLogger("transcriptor.test").warning("after the folder vanished")
        for handler in logging.getLogger().handlers:
            handler.flush()

        self.assertIn("after the folder vanished", log_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
