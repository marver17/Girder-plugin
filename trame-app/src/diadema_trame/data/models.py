"""Modelli del layer dati: pagine, informazioni BIDS e filtro dei metadati clinici (solo stdlib)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Pagina:
    items: list
    offset: int
    limit: int
    ha_altri: bool
    totale: int | None = None  # da Girder-Total-Count, assente su alcune route


@dataclass(frozen=True)
class BidsInfo:
    subject: str | None = None
    session: str | None = None
    modality: str | None = None


def riconosci_bids(nome: str) -> BidsInfo:
    """Ricava soggetto, sessione e modalita' dal nome BIDS (prefissi sub-/ses- tolti)."""
    toks = (nome or "").split(".")[0].split("_")
    sub = next((t[4:] for t in toks if t.startswith("sub-") and len(t) > 4), None)
    ses = next((t[4:] for t in toks if t.startswith("ses-") and len(t) > 4), None)
    bids_like = any(t.startswith(("sub-", "ses-")) for t in toks)
    last = toks[-1]
    mod = last if bids_like and len(toks) > 1 and last and "-" not in last else None
    return BidsInfo(sub, ses, mod)


# shortcut: whitelist minima (solo "bids"), da estendere quando la UI mostrera' altri metadati.
METADATI_AMMESSI = frozenset({"bids"})

_PROIBITI = frozenset(k.lower() for k in (
    "PatientName", "PatientID", "PatientBirthDate", "PatientSex", "PatientAge", "PatientAddress",
    "InstitutionName", "InstitutionAddress", "DeviceSerialNumber", "StationName", "AccessionNumber",
    "ReferringPhysicianName", "PerformingPhysicianName", "OperatorsName", "StudyDate", "AcquisitionDate"))


def _pulisci(v):
    if isinstance(v, dict):
        return {k: _pulisci(x) for k, x in v.items() if str(k).lower() not in _PROIBITI}
    if isinstance(v, list):
        return [_pulisci(x) for x in v]
    return v


def filtra_metadati(meta: dict | None) -> dict:
    """Tiene solo le chiavi ammesse e toglie ovunque i campi identificativi. Non modifica l'input."""
    return _pulisci({k: v for k, v in (meta or {}).items() if k in METADATI_AMMESSI})
