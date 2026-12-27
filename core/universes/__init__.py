"""Shared investment universe scope for paper, backtest and research blocks.

Universe JSON files live in ``core/universes/`` and are the single source of
truth for what symbols an operation may cover. They are data/scope definitions,
not execution logic; all three blocks read the same files through these helpers.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

DEFAULT_UNIVERSE = "ETF_universe"
UNIVERSE_DIR = Path(__file__).resolve().parent


class UniverseError(ValueError):
    """Raised when a universe cannot be loaded or validated."""


@dataclass(frozen=True)
class Universe:
    name: str
    description: str
    symbols: tuple[str, ...]
    constituents: tuple[dict[str, str], ...] = ()


def _validate_universe_name(name: str) -> str:
    clean = (name or "").strip()
    if not clean or Path(clean).name != clean or clean.startswith(".") or ".." in clean:
        raise UniverseError(f"Invalid universe name {name!r}.")
    return clean


def available_universes() -> tuple[str, ...]:
    """Return sorted universe names available in the shared universe folder."""
    if not UNIVERSE_DIR.is_dir():
        return ()
    return tuple(sorted(p.stem for p in UNIVERSE_DIR.glob("*.json") if p.is_file()))


def load_universe(name: str = DEFAULT_UNIVERSE) -> Universe:
    """Load and validate a shared universe definition by name."""
    clean_name = _validate_universe_name(name)
    path = UNIVERSE_DIR / f"{clean_name}.json"
    if not path.is_file():
        names = ", ".join(available_universes()) or "(none)"
        raise UniverseError(
            f"Unknown universe {clean_name!r}. Available shared universes: {names}."
        )
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UniverseError(f"Could not read universe {clean_name!r}: {exc}") from exc
    if not isinstance(raw, dict):
        raise UniverseError(f"Universe {clean_name!r} must be a JSON object.")

    raw_symbols = raw.get("symbols")
    if not isinstance(raw_symbols, list) or not raw_symbols:
        raise UniverseError(f"Universe {clean_name!r} must define a non-empty symbols list.")
    symbols: list[str] = []
    seen: set[str] = set()
    for value in raw_symbols:
        if not isinstance(value, str) or not value.strip():
            raise UniverseError(f"Universe {clean_name!r} contains an invalid symbol: {value!r}.")
        symbol = value.strip().upper()
        if symbol in seen:
            continue
        seen.add(symbol)
        symbols.append(symbol)

    declared_count = raw.get("count")
    if declared_count is not None and declared_count != len(symbols):
        raise UniverseError(
            f"Universe {clean_name!r} declares count={declared_count} but has "
            f"{len(symbols)} unique symbols."
        )

    raw_constituents = raw.get("constituents", [])
    if not isinstance(raw_constituents, list):
        raise UniverseError(f"Universe {clean_name!r} constituents must be a list.")
    constituents: list[dict[str, str]] = []
    for item in raw_constituents:
        if not isinstance(item, dict):
            raise UniverseError(f"Universe {clean_name!r} has a non-object constituent.")
        clean_item = {
            str(key): str(value).strip()
            for key, value in item.items()
            if value is not None and str(value).strip()
        }
        if clean_item.get("ticker"):
            clean_item["ticker"] = clean_item["ticker"].upper()
        constituents.append(clean_item)

    return Universe(
        name=str(raw.get("name", clean_name)),
        description=str(raw.get("description", "")).strip(),
        symbols=tuple(symbols),
        constituents=tuple(constituents),
    )


def load_universe_symbols(name: str = DEFAULT_UNIVERSE) -> tuple[str, ...]:
    """Return the ordered symbols for a shared universe."""
    return load_universe(name).symbols


def resolve_symbols(
    *,
    universe: str | None = None,
    symbols: Iterable[str] | None = None,
    default: Iterable[str] | None = None,
) -> tuple[str, ...]:
    """Resolve a CLI/process symbol scope from a shared universe or explicit list.

    Supplying both ``universe`` and ``symbols`` is rejected so the operation's
    scope is unambiguous. Matching is uppercased and de-duplicated in order.
    When no universe, explicit symbols or caller-provided ``default`` is given,
    the shared ``DEFAULT_UNIVERSE`` (currently ``ETF_universe``) is used.
    """
    explicit = [s.strip().upper() for s in (symbols or []) if s and s.strip()]
    if universe and explicit:
        raise UniverseError("Use either --universe or --symbols, not both.")
    if universe:
        return load_universe_symbols(universe)
    if explicit:
        return tuple(dict.fromkeys(explicit))
    if default is not None:
        fallback = [s.strip().upper() for s in default if s and s.strip()]
        return tuple(dict.fromkeys(fallback))
    return load_universe_symbols(DEFAULT_UNIVERSE)


def ensure_symbol_in_universe(symbol: str, name: str = DEFAULT_UNIVERSE) -> str:
    """Return an uppercase symbol if it belongs to the shared universe."""
    clean = (symbol or "").strip().upper()
    if not clean:
        raise UniverseError("symbol must not be empty.")
    allowed = load_universe_symbols(name)
    if clean not in allowed:
        raise UniverseError(f"{clean} is not in shared universe {name!r}.")
    return clean
