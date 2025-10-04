from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

_LOGGERS = {}


def configure_logging(name: str, log_dir: Path, level: str = "INFO") -> logging.Logger:
    if name in _LOGGERS:
        return _LOGGERS[name]

    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    formatter = logging.Formatter(fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")

    file_handler = logging.FileHandler(log_dir / f"{name}.log")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    logger.propagate = False
    _LOGGERS[name] = logger
    return logger
