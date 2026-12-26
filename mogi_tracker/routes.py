"""The game's routes: races that go from one track to another."""
from __future__ import annotations

import re

# Mario Kart World routes (track-to-track connectors), keyed by destination like the
# table on mariowiki.com/Route (202 routes as of update 1.8.0). SNES courses have none.
ROUTES_BY_DESTINATION: dict[str, tuple[str, ...]] = {
    "AH": ("rMC", "BCi", "DD", "DBB", "rTF"),
    "rAF": ("rWS", "BC", "rTF", "DBB", "rSGB"),
    "BCi": ("DD", "SP", "DBB", "AH", "rMC"),
    "BC": ("rTF", "rWS", "DBB", "rCM", "rMC", "rAF"),
    "CCF": ("rSHS", "PS", "SSS", "FO", "rDKP", "rCM", "SP", "rMMM", "rWSh", "DD"),
    "rCM": ("rMMM", "CC", "WS", "rSGB", "CCF", "rTF", "BC", "PS", "MBC", "rWS"),
    "CC": ("MBC", "FO", "WS", "DKS", "rDH", "rWS", "rKTB", "rMMM", "PS", "rCM"),
    "DD": ("CCF", "rMMM", "SP", "rSHS", "rDKP", "rMC", "rTF", "BCi", "AH"),
    "rDH": ("rSGB", "DKS", "WS", "MBC", "CC"),
    "rDKP": ("SP", "CCF", "rSHS", "rWSh", "SSS", "DD", "rMMM"),
    "DKS": ("WS", "CC", "rKTB"),
    "rDDJ": ("SSS", "rKTB", "FO", "GBR", "rPB"),
    "DBB": ("BCi", "AH", "rTF", "BC", "rWS", "rMMM", "rMC", "rAF"),
    "FO": ("rKTB", "rPB", "SSS", "rDDJ", "GBR", "PS", "CCF", "CC"),
    "GBR": ("rDDJ", "rPB", "SSS", "FO"),
    "rKTB": ("GBR", "rDDJ", "FO", "PS", "rDH", "WS", "CC", "DKS"),
    "MBC": ("rSGB", "DKS", "rDH", "CC", "WS", "rCM", "rWS", "rTF"),
    "rMC": ("AH", "SP", "DD", "BCi", "rTF", "BC", "rMMM", "DBB"),
    "rMMM": ("rCM", "rTF", "CC", "rMC", "DD", "DBB", "PS", "CCF", "rDKP"),
    "rPB": ("rWSh", "FO", "rDDJ", "GBR", "SSS"),
    "PS": ("rMC", "rMMM", "rTF", "DKS", "rKTB", "FO", "CCF", "rCM", "CC"),
    "RR": ("PS",),
    "SSS": ("rPB", "rSHS", "rWSh", "FO", "rDDJ", "GBR", "CCF", "rDKP"),
    "rSGB": ("rDH", "MBC", "rWS", "rCM", "rAF"),
    "rSHS": ("SP", "rDKP", "rWSh", "DD"),
    "SP": ("rDKP", "rWSh", "CCF", "DD", "rMC", "rSHS", "BCi"),
    "rTF": ("rCM", "MBC", "rWS", "rAF", "DD", "DBB", "rMMM", "AH", "rMC", "PS", "BC"),
    "rWSh": ("rSHS", "rDKP", "SP", "SSS", "CCF", "rPB"),
    "rWS": ("rSGB", "MBC", "CC", "rAF", "DBB", "rCM", "BC", "rTF"),
    "WS": ("CC", "MBC", "rDH", "rCM", "DKS"),
}

ROUTES: list[tuple[str, str]] = sorted(
    (origin, destination)
    for destination, origins in ROUTES_BY_DESTINATION.items()
    for origin in origins
)

ROUTE_SEPARATOR = re.compile(r"\s*(?:->|=>|→|>)\s*|\s+to\s+", flags=re.IGNORECASE)


ROUTE_ARROW = "→"


def route_abbr(origin: str, destination: str) -> str:
    """How a route is saved and shown, like "WS→rKTB"."""
    return f"{origin}{ROUTE_ARROW}{destination}"


def is_valid_route(origin: str, destination: str) -> bool:
    return origin in ROUTES_BY_DESTINATION.get(destination, ())


def destinations_from(origin: str) -> list[str]:
    return [destination for start, destination in ROUTES if start == origin]


def split_route(raw: str) -> tuple[str, str] | None:
    """The two sides of a typed route, like "WS -> rKTB" or "WS to rKTB". None if it isn't written as a route."""
    parts = ROUTE_SEPARATOR.split(raw.strip(), maxsplit=1)
    if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
        return None
    return parts[0].strip(), parts[1].strip()
