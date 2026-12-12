# diagnostics: write what the network code does to a log file, to help find problems.
# the log never contains messages or usernames

import logging
import platform
import sys
from logging.handlers import RotatingFileHandler


LOG_FILE = "pychat.log"    # in the folder the program is run from, like the chat history


def start_logging():
    logging.raiseExceptions = False    # a full disk or locked file shouldn't disturb the chat
    handler = RotatingFileHandler(LOG_FILE, maxBytes=500_000, backupCount=1, encoding="utf-8",
                                  delay=True)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger = logging.getLogger("pychat")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(handler)
    logger.info("PROGRAM_START system=%s python=%s", platform.platform(),
                sys.version.split()[0])
    return handler
