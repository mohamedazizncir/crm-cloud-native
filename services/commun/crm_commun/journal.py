"""Logs JSON sur la sortie standard, avec l'identifiant de trace de la requête en cours."""

import contextvars
import json
import logging
import os
import re
import secrets
from datetime import datetime, timezone

traceparent: contextvars.ContextVar[str] = contextvars.ContextVar("traceparent", default="")

_FORMAT = re.compile(r"^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$")


def reprendre_trace(recu: str | None) -> str:
    """Reprend la trace W3C reçue, ou en ouvre une nouvelle."""
    valeur = recu if recu and _FORMAT.match(recu) else f"00-{secrets.token_hex(16)}-{secrets.token_hex(8)}-01"
    traceparent.set(valeur)
    return valeur


def trace_id() -> str:
    return traceparent.get().split("-")[1] if traceparent.get() else ""


class _Json(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ligne = {
            "date": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "niveau": record.levelname,
            "service": os.getenv("SERVICE_NOM", "local"),
            "trace": trace_id(),
            "message": record.getMessage(),
        }
        if record.exc_info:
            ligne["exception"] = self.formatException(record.exc_info)
        return json.dumps(ligne, ensure_ascii=False)


def configurer() -> None:
    sortie = logging.StreamHandler()
    sortie.setFormatter(_Json())
    logging.basicConfig(level=logging.INFO, handlers=[sortie], force=True)
    # httpx journalise chaque appel : inutile, les traces Dapr le font déjà.
    logging.getLogger("httpx").setLevel(logging.WARNING)


log = logging.getLogger("crm")
