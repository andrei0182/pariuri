"""Identitatea jucatorilor dupa inchiderea TennisExplorer.

Istoricul vechi (data/results.csv.gz, pana pe 14.12.2026) identifica jucatorii
prin slug-ul TennisExplorer ("/player/brooksby/"). Sursele noi nu au acel slug:
- BetExplorer scrie numele in acelasi format ca TennisExplorer ("Nume I."),
  uneori cu toate initialele ("Ambrogi L. E." fata de "Ambrogi L.") sau alta
  majuscula ("Andrade da Silva L." fata de "Andrade Da Silva L.");
- Superbet scrie numele complet, prenumele intai ("Lucas Andrade da Silva").

De aceea comparam o CHEIE: numele de familie (fara diacritice, litere mici) +
prima litera a prenumelui. Verificat pe 12-14.12.2026 (zile prezente in ambele
surse): ~85-90% din meciurile BetExplorer se regasesc in istoricul TE dupa
cheie; restul sunt meciuri pe care TE le punea pe alta zi.

Un jucator nou (fara rand in istoric) primeste un slug sintetic
"/player/x-<nume>-<initiala>/", stabil de la o zi la alta, deci istoricul lui
se aduna normal de aici incolo.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from typing import Iterable, Optional

SLUG_PREFIX = "/player/x-"


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii").lower()


def key(name: str) -> str:
    """"Andrade da Silva L. E." -> "andrade da silva|l". Format "Nume I."."""
    tokens = re.sub(r"[-']", " ", _ascii(name)).split()
    surname = [t for t in tokens if not t.endswith(".")]
    initials = [t for t in tokens if t.endswith(".")]
    return " ".join(surname) + "|" + (initials[0][0] if initials else "")


def short_name(surname: str, first: str) -> str:
    """("Andrade da Silva", "Lucas") -> "Andrade da Silva L."."""
    return f"{surname} {first[:1].upper()}." if first else surname


def synthetic_slug(name: str) -> str:
    surname, _, initial = key(name).partition("|")
    base = re.sub(r"[^a-z0-9]+", "-", surname).strip("-") or "necunoscut"
    return f"{SLUG_PREFIX}{base}-{initial}/" if initial else f"{SLUG_PREFIX}{base}/"


def surname_tokens(name: str) -> set[str]:
    """Tokenii numelui de familie dintr-un nume in format "Nume I."."""
    return set(key(name).partition("|")[0].split())


class PlayerIndex:
    """Cheie de nume (+ tur) -> slug, din istoric. La chei ambigue (doi
    jucatori cu acelasi nume si aceeasi initiala) castiga cel aparut mai
    recent - e cel mai probabil sa mai joace."""

    def __init__(self) -> None:
        self._by_tour: dict[tuple[str, str], tuple[str, str]] = {}  # (cheie, tur) -> (data, slug)
        self._any: dict[str, tuple[str, str]] = {}
        self.surnames: dict[str, set[str]] = defaultdict(set)  # nume de familie -> initiale vazute

    def add(self, name: str, slug: str, tour_type: str = "", date: str = "") -> None:
        k = key(name)
        for store, idx in ((self._by_tour, (k, tour_type)), (self._any, k)):
            if idx not in store or store[idx][0] <= date:
                store[idx] = (date, slug)
        surname, _, initial = k.partition("|")
        self.surnames[surname].add(initial)

    @classmethod
    def from_results(cls, results) -> "PlayerIndex":
        idx = cls()
        for side in ("winner", "loser"):
            for name, slug, tour, date in zip(results[f"{side}_name"], results[f"{side}_slug"],
                                              results["tour_type"], results["date"].astype(str)):
                if isinstance(name, str) and isinstance(slug, str):
                    idx.add(name, slug, str(tour), date)
        return idx

    def find(self, name: str, tour_type: str = "") -> Optional[str]:
        k = key(name)
        hit = self._by_tour.get((k, tour_type)) or self._any.get(k)
        return hit[1] if hit else None

    def slug(self, name: str, tour_type: str = "") -> str:
        return self.find(name, tour_type) or synthetic_slug(name)

    def short_from_full(self, full_name: str) -> str:
        """Nume Superbet ("Lucas Andrade da Silva") -> "Andrade da Silva L.".
        Incercam pe rand ca nume de familie tot ce urmeaza dupa primul cuvant,
        apoi dupa primele doua etc., si pastram varianta cunoscuta in istoric;
        altfel ultimul cuvant (cazul cel mai des)."""
        tokens = str(full_name).split()
        if len(tokens) < 2:
            return str(full_name).strip()
        for i in range(1, len(tokens)):
            candidate = short_name(" ".join(tokens[i:]), tokens[0])
            surname, _, initial = key(candidate).partition("|")
            if initial in self.surnames.get(surname, ()):
                return candidate
        return short_name(tokens[-1], tokens[0])


def same_player(a: str, b: str) -> bool:
    """Doua nume in format "Nume I." (sau unul complet de la Superbet) au
    numele de familie in comun - aceeasi euristica pe care o folosea
    find_scheduled_match la TennisExplorer."""
    return bool(surname_tokens(a) & surname_tokens(b))


def pair_keys(home: str, away: str) -> frozenset[str]:
    return frozenset((key(home), key(away)))


def any_overlap(names: Iterable[str], other: str) -> bool:
    return any(same_player(n, other) for n in names)
