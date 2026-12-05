#!/usr/bin/env python3
"""Tests for SD-card / fallback log directory, rotating logs, and daily CSV."""

from __future__ import print_function

import logging
import os
import shutil
import sys
import tempfile
import time
import unittest
from os.path import abspath, dirname, join

sys.path.insert(0, dirname(dirname(abspath(__file__))))

from bbweather.logging_setup import (
    FALLBACK_LOG_DIR,
    ROTATE_BACKUPS,
    ROTATE_BYTES,
    SD_LOG_DIR,
    DailyCsvWriter,
    csv_path_for_day,
    find_logging_config,
    resolve_log_dir,
    rotating_handler_settings,
    setup_logging,
)


class _TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bbweather-logtest-")

    def tearDown(self):
        # Close handlers so Windows/box can delete the temp tree.
        for name in ("bbweather", ""):
            log = logging.getLogger(name)
            for h in list(log.handlers):
                try:
                    h.close()
                except Exception:
                    pass
                try:
                    log.removeHandler(h)
                except Exception:
                    pass
        shutil.rmtree(self.tmp, ignore_errors=True)


class ResolveLogDirTests(_TmpCase):
    def test_falls_back_when_mount_missing(self):
        preferred = join(self.tmp, "sd", "logs")
        fallback = join(self.tmp, "fallback")
        not_a_mount = join(self.tmp, "not-mounted")
        os.makedirs(not_a_mount)
        path, used = resolve_log_dir(
            preferred=preferred, fallback=fallback, mount_point=not_a_mount
        )
        self.assertTrue(used)
        self.assertEqual(path, abspath(fallback))
        self.assertTrue(os.path.isdir(fallback))

    def test_uses_preferred_when_mount_not_required(self):
        preferred = join(self.tmp, "pref")
        fallback = join(self.tmp, "fallback")
        path, used = resolve_log_dir(
            preferred=preferred, fallback=fallback, mount_point=""
        )
        self.assertFalse(used)
        self.assertEqual(path, abspath(preferred))
        self.assertTrue(os.path.isdir(preferred))

    def test_default_paths(self):
        self.assertEqual(SD_LOG_DIR, "/mnt/wxsd/logs")
        self.assertEqual(FALLBACK_LOG_DIR, "/home/debian/bbweather/logs")


class CsvPathTests(_TmpCase):
    def test_filename_format(self):
        when = time.struct_time((2026, 11, 24, 9, 32, 0, 1, 328, 0))
        path = csv_path_for_day(join(self.tmp, "logs"), when)
        self.assertEqual(os.path.basename(path), "weather-2026-11-24.csv")
        self.assertTrue(path.endswith(os.path.join("logs", "weather-2026-11-24.csv")) or path.endswith("logs/weather-2026-11-24.csv"))

    def test_daily_writer_rolls_on_new_day(self):
        log_dir = join(self.tmp, "logs")
        os.makedirs(log_dir)
        writer = DailyCsvWriter(log_dir)
        try:
            day1 = time.struct_time((2026, 11, 24, 23, 59, 0, 1, 328, 0))
            day2 = time.struct_time((2026, 11, 25, 0, 0, 1, 2, 329, 0))
            p1 = writer.write("a,b,c", when=day1)
            p2 = writer.write("d,e,f", when=day2)
            self.assertEqual(os.path.basename(p1), "weather-2026-11-24.csv")
            self.assertEqual(os.path.basename(p2), "weather-2026-11-25.csv")
            self.assertNotEqual(p1, p2)
            with open(p1) as fh:
                self.assertEqual(fh.read(), "a,b,c\n")
            with open(p2) as fh:
                self.assertEqual(fh.read(), "d,e,f\n")
        finally:
            writer.close()


class LoggingConfigTests(_TmpCase):
    def test_finds_packaged_ini(self):
        project = dirname(dirname(abspath(__file__)))
        found = find_logging_config(start_dir=project)
        self.assertIsNotNone(found)
        self.assertTrue(found.endswith("logging.ini"))
        self.assertTrue(os.path.isfile(found))
        with open(found) as fh:
            text = fh.read()
        self.assertIn("__LOG_FILE__", text)
        self.assertIn("5242880", text)
        self.assertIn("handlers.RotatingFileHandler", text)

    def test_shared_symlink_preferred_over_packaged(self):
        release = join(self.tmp, "release")
        shared = join(self.tmp, "shared")
        os.makedirs(join(release, "config"))
        os.makedirs(shared)
        with open(join(release, "config", "logging.ini"), "w") as fh:
            fh.write("# packaged\n")
        shared_ini = join(shared, "logging.ini")
        with open(shared_ini, "w") as fh:
            fh.write("# shared\n")
        os.symlink(shared_ini, join(release, "logging.ini"))
        found = find_logging_config(start_dir=release)
        self.assertEqual(os.path.realpath(found), os.path.realpath(shared_ini))

    def test_setup_rotating_handler_and_fallback_warning(self):
        project = dirname(dirname(abspath(__file__)))
        preferred = join(self.tmp, "sd", "logs")
        fallback = join(self.tmp, "fallback-logs")
        not_a_mount = join(self.tmp, "not-mounted")
        os.makedirs(not_a_mount)
        logger, log_dir, used = setup_logging(
            start_dir=project,
            preferred=preferred,
            fallback=fallback,
            mount_point=not_a_mount,
        )
        self.assertTrue(used)
        self.assertEqual(log_dir, abspath(fallback))
        settings = rotating_handler_settings(logger)
        self.assertIsNotNone(settings)
        max_bytes, backups, filename = settings
        self.assertEqual(max_bytes, ROTATE_BYTES)
        self.assertEqual(max_bytes, 5 * 1024 * 1024)
        self.assertEqual(backups, ROTATE_BACKUPS)
        self.assertEqual(backups, 10)
        self.assertEqual(os.path.basename(filename), "bbweather.log")
        self.assertEqual(os.path.dirname(filename), abspath(fallback))
        logger.info("hello from test")
        for h in list(logger.handlers) + list(logging.getLogger().handlers):
            try:
                h.flush()
            except Exception:
                pass
        with open(filename) as fh:
            body = fh.read()
        self.assertIn("hello from test", body)
        self.assertIn("falling back", body)

    def test_no_warning_when_preferred_usable(self):
        project = dirname(dirname(abspath(__file__)))
        preferred = join(self.tmp, "pref-logs")
        fallback = join(self.tmp, "fallback-logs")
        logger, log_dir, used = setup_logging(
            start_dir=project,
            preferred=preferred,
            fallback=fallback,
            mount_point="",
        )
        self.assertFalse(used)
        self.assertEqual(log_dir, abspath(preferred))
        logger.info("preferred ok")
        for h in list(logger.handlers) + list(logging.getLogger().handlers):
            try:
                h.flush()
            except Exception:
                pass
        path = join(preferred, "bbweather.log")
        with open(path) as fh:
            body = fh.read()
        self.assertIn("preferred ok", body)
        self.assertNotIn("falling back", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
