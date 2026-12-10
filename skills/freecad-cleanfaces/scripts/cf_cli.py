# -*- coding: utf-8 -*-
"""Console output of the command line tools: plain lines on stdout through logging."""
import logging
import sys


def console_logger(name: str) -> logging.Logger:
    """A logger that writes bare messages to stdout (created once per name)."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger
