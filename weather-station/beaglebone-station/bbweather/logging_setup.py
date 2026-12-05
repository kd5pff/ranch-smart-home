"""Load rotating-file logging and pick the SD card or a fallback log directory.

Python 3.4 compatible. The packaged INI lives at config/logging.ini.
On the board, deploy.ps1 seeds /home/debian/bbweather/shared/logging.ini
and symlinks it into each release as logging.ini.
"""

from __future__ import print_function

import logging
import logging.config
import logging.handlers
import os
import sys
import tempfile
import time

SD_MOUNT = "/mnt/wxsd"
SD_LOG_DIR = "/mnt/wxsd/logs"
FALLBACK_LOG_DIR = "/home/debian/bbweather/logs"
LOG_FILENAME = "bbweather.log"
ROTATE_BYTES = 5 * 1024 * 1024  # 5 MB
ROTATE_BACKUPS = 10

_LOGGER_NAME = "bbweather"


def csv_path_for_day(log_dir, when=None):
    """Return log_dir/weather-YYYY-MM-DD.csv for the given local time."""
    if when is None:
        when = time.localtime()
    elif not isinstance(when, time.struct_time):
        when = time.localtime(when)
    return os.path.join(
        log_dir,
        "weather-%04d-%02d-%02d.csv" % (when.tm_year, when.tm_mon, when.tm_mday),
    )


def is_mount_point(path):
    if not path:
        return False
    try:
        return os.path.ismount(path)
    except (OSError, TypeError):
        return False


def _ensure_writable_dir(path):
    if not path:
        return False
    if not os.path.isdir(path):
        try:
            os.makedirs(path)
        except OSError:
            return False
    return os.access(path, os.W_OK)


def resolve_log_dir(preferred=None, fallback=None, mount_point=None):
    """Return (log_dir, used_fallback).

    If mount_point is set, preferred is used only when that path is a
    mountpoint and the preferred directory can be created and written.
    Otherwise fall back, creating the fallback directory if needed.
    """
    if preferred is None:
        preferred = SD_LOG_DIR
    if fallback is None:
        fallback = FALLBACK_LOG_DIR
    if mount_point is None:
        mount_point = SD_MOUNT

    preferred_ok = True
    if mount_point:
        preferred_ok = is_mount_point(mount_point)
    if preferred_ok and _ensure_writable_dir(preferred):
        return os.path.abspath(preferred), False

    if _ensure_writable_dir(fallback):
        return os.path.abspath(fallback), True

    # Last resort so --simulate on a desktop still has somewhere to write.
    last = os.path.join(os.getcwd(), "logs")
    if _ensure_writable_dir(last):
        return os.path.abspath(last), True
    raise IOError(
        "Could not create a writable log directory at %s, %s, or %s"
        % (preferred, fallback, last)
    )


def find_logging_config(explicit=None, start_dir=None):
    """Locate logging.ini: explicit path, release symlink, packaged config, or shared."""
    candidates = []
    if explicit:
        candidates.append(explicit)
    if start_dir is None:
        start_dir = os.getcwd()
    parent = os.path.dirname(os.path.abspath(start_dir))
    candidates.extend(
        [
            os.path.join(start_dir, "logging.ini"),
            os.path.join(start_dir, "config", "logging.ini"),
            os.path.join(parent, "shared", "logging.ini"),
            os.path.join(start_dir, "..", "shared", "logging.ini"),
        ]
    )
    seen = set()
    for path in candidates:
        if not path:
            continue
        path = os.path.abspath(path)
        if path in seen:
            continue
        seen.add(path)
        if os.path.isfile(path):
            return path
    return None


def _file_config_with_log_path(config_path, log_file):
    with open(config_path, "r") as fh:
        text = fh.read()
    text = text.replace("__LOG_FILE__", log_file)
    # If a shared/edited copy baked in a concrete path, retarget the file arg.
    import re
    def _retarget(match):
        return match.group(1) + log_file + match.group(3)
    text = re.sub(r"(args=\(\s*')([^']+)(')", _retarget, text, count=1)
    fd, tmp = tempfile.mkstemp(prefix="bbweather-logging-", suffix=".ini")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        logging.config.fileConfig(tmp, disable_existing_loggers=False)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _configure_builtin(log_file):
    handler = logging.handlers.RotatingFileHandler(
        log_file, mode="a", maxBytes=ROTATE_BYTES, backupCount=ROTATE_BACKUPS
    )
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s",
        "%Y-%m-%d %H:%M:%S",
    )
    handler.setFormatter(fmt)
    handler.setLevel(logging.INFO)
    root = logging.getLogger()
    # Replace our previous rotating handler only; leave others alone.
    for existing in list(root.handlers):
        if isinstance(existing, logging.handlers.RotatingFileHandler):
            root.removeHandler(existing)
            try:
                existing.close()
            except Exception:
                pass
    root.addHandler(handler)
    if root.level == logging.NOTSET or root.level > logging.WARNING:
        root.setLevel(logging.WARNING)
    log = logging.getLogger(_LOGGER_NAME)
    log.setLevel(logging.INFO)
    log.propagate = False
    if not log.handlers:
        log.addHandler(handler)
    else:
        # keep fileConfig-style single rotating handler
        for existing in list(log.handlers):
            if isinstance(existing, logging.handlers.RotatingFileHandler):
                log.removeHandler(existing)
                try:
                    existing.close()
                except Exception:
                    pass
        log.addHandler(handler)


def setup_logging(
    config_path=None,
    start_dir=None,
    preferred=None,
    fallback=None,
    mount_point=None,
):
    """Configure logging and return (logger, log_dir, used_fallback)."""
    log_dir, used_fallback = resolve_log_dir(
        preferred=preferred, fallback=fallback, mount_point=mount_point
    )
    log_file = os.path.join(log_dir, LOG_FILENAME)
    cfg = find_logging_config(explicit=config_path, start_dir=start_dir)
    if cfg is not None:
        _file_config_with_log_path(cfg, log_file)
    else:
        _configure_builtin(log_file)
    logger = logging.getLogger(_LOGGER_NAME)
    if used_fallback:
        logger.warning(
            "SD card is not mounted or not writable at %s; falling back to %s",
            mount_point or (preferred or SD_MOUNT),
            log_dir,
        )
    return logger, log_dir, used_fallback


def rotating_handler_settings(logger=None):
    """Return (maxBytes, backupCount, filename) for the first RotatingFileHandler."""
    if logger is None:
        logger = logging.getLogger(_LOGGER_NAME)
    searched = [logger]
    if logger is not logging.getLogger():
        searched.append(logging.getLogger())
    for log in searched:
        for handler in log.handlers:
            if isinstance(handler, logging.handlers.RotatingFileHandler):
                return handler.maxBytes, handler.backupCount, handler.baseFilename
    return None


class DailyCsvWriter(object):
    """Append CSV lines to log_dir/weather-YYYY-MM-DD.csv, opening a new file at midnight."""

    def __init__(self, log_dir):
        self.log_dir = log_dir
        self._fp = None
        self._path = None

    def path_for(self, when=None):
        return csv_path_for_day(self.log_dir, when)

    def write(self, line, when=None):
        path = self.path_for(when)
        if self._fp is None or path != self._path:
            self._reopen(path)
        if not line.endswith("\n"):
            line = line + "\n"
        self._fp.write(line)
        self._fp.flush()
        return path

    def _reopen(self, path):
        self.close()
        directory = os.path.dirname(path)
        if directory and not os.path.isdir(directory):
            os.makedirs(directory)
        self._fp = open(path, "a")
        self._path = path

    def close(self):
        if self._fp is not None:
            try:
                self._fp.close()
            finally:
                self._fp = None
                self._path = None
