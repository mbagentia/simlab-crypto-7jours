"""Types partagés et nombres décimaux. Aucune connexion externe."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

D = Decimal
ZERO = D("0")
NOTICE = "SIMULATION — AUCUN ARGENT RÉEL"


@dataclass(frozen=True)
class Bar:
    timestamp: datetime  # début UTC inclus
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal  # unités de l'actif de base
    available_at: datetime | None = None  # inconnu si None


def ceil_step(value, step):
    return (value / step).to_integral_value(rounding=ROUND_CEILING) * step


def floor_step(value, step):
    return (value / step).to_integral_value(rounding=ROUND_FLOOR) * step


def json_default(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(type(value).__name__)
