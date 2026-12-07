import logging
import os
import traceback
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_PATH = os.path.join(BASE_DIR, "data", "system.log")

os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)


class UnifiedFormatter(logging.Formatter):
    def format(self, record):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        msg = record.getMessage()
        if record.exc_info:
            msg += "\n" + "".join(traceback.format_exception(*record.exc_info)).strip()
        return f"[{ts}] [PYTHON] [{record.levelname}] {msg}"


def _build_file_handler() -> logging.FileHandler:
    fh = logging.FileHandler(LOG_PATH, encoding="utf-8")
    fh.setLevel(logging.INFO)
    fh.setFormatter(UnifiedFormatter())
    return fh


def get_error_logger() -> logging.Logger:
    logger = logging.getLogger("energy_analyzer_error")
    if not logger.handlers:
        fh = _build_file_handler()
        logger.setLevel(logging.INFO)
        logger.addHandler(fh)
        logger.propagate = False

        # A core_engine modulok (pl. energy_analyzer.mqtt_publisher) is ide írjanak
        ea_logger = logging.getLogger("energy_analyzer")
        ea_logger.setLevel(logging.INFO)
        if not ea_logger.handlers:
            ea_logger.addHandler(fh)
        ea_logger.propagate = False
    return logger


sys_logger = get_error_logger()
