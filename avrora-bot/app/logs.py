"""Логирование без личных данных: из исключений берутся только тип и стек вызовов."""

import logging
import re
import traceback

TOKEN_RE = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")


class SafeFormatter(logging.Formatter):
    def formatException(self, ei) -> str:
        exc_type, _, tb = ei
        frames = "".join(
            f'  File "{f.filename}", line {f.lineno}, in {f.name}\n'
            for f in traceback.extract_tb(tb)
        )
        return f"{frames}{exc_type.__name__}"

    def format(self, record: logging.LogRecord) -> str:
        record.exc_text = None
        return TOKEN_RE.sub("<token>", super().format(record))


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(SafeFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
