"""Contratto di `diadema_trame.data.errors` e `diadema_trame.data.models` (T1, solo stdlib).

errors: GirderError e' la radice; SessioneScaduta, PermessoNegato, NonTrovato, ReteNonRaggiungibile
        ne derivano (la UI cattura GirderError e sceglie per sottoclasse).
models:
  - Pagina(items, offset, limit, ha_altri, totale) dataclass frozen; totale None se manca Girder-Total-Count.
  - BidsInfo(subject, session, modality) frozen; `riconosci_bids(nome) -> BidsInfo`: "sub-01" -> subject "01"
    (senza prefisso), "ses-02" -> "02", modalita' dal suffisso prima dell'estensione. Campo assente = None.
  - METADATI_AMMESSI: frozenset di chiavi top-level ammesse; `filtra_metadati(meta) -> dict` tiene solo quelle
    (whitelist) e in piu' toglie ovunque, anche annidati e dentro liste, i campi identificativi/di acquisizione
    (confronto senza maiuscole). Non modifica l'input.
"""
import dataclasses

import pytest

from diadema_trame.data import errors
from diadema_trame.data.models import METADATI_AMMESSI, BidsInfo, Pagina, filtra_metadati, riconosci_bids

PROIBITI = ["PatientName", "PatientID", "PatientBirthDate", "InstitutionName", "InstitutionAddress",
            "DeviceSerialNumber", "StationName", "AccessionNumber", "ReferringPhysicianName"]


def test_gerarchia_errori():
    for c in (errors.SessioneScaduta, errors.PermessoNegato, errors.NonTrovato, errors.ReteNonRaggiungibile):
        assert issubclass(c, errors.GirderError)
    assert issubclass(errors.GirderError, Exception)


def test_pagina_immutabile_e_totale_opzionale():
    p = Pagina(items=[1], offset=0, limit=10, ha_altri=False)
    assert p.totale is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.offset = 5


@pytest.mark.parametrize("nome, atteso", [
    ("sub-01_ses-02_T1w.nii.gz", ("01", "02", "T1w")),
    ("sub-01_ses-02_acq-hires_run-1_FLAIR.nii", ("01", "02", "FLAIR")),
    ("sub-A7_T2w.nii.gz", ("A7", None, "T2w")),
    ("sub-01", ("01", None, None)),
    ("ses-03", (None, "03", None)),
    ("scan_finale.nii.gz", (None, None, None)),
    ("sub-_T1w.nii.gz", (None, None, "T1w")),   # soggetto vuoto non valido
    ("", (None, None, None)),
])
def test_riconosci_bids(nome, atteso):
    b = riconosci_bids(nome)
    assert isinstance(b, BidsInfo)
    assert (b.subject, b.session, b.modality) == atteso


def test_whitelist_contiene_bids_e_nessun_campo_proibito():
    assert "bids" in METADATI_AMMESSI
    assert not {k.lower() for k in METADATI_AMMESSI} & {k.lower() for k in PROIBITI}


def test_filtra_scarta_chiavi_non_in_whitelist():
    out = filtra_metadati({"bids": {"modality": "T1w"}, "chiave_sconosciuta": 1})
    assert out == {"bids": {"modality": "T1w"}}


def test_filtra_scarta_identificativi_di_primo_livello():
    meta = {"bids": {"modality": "T1w"}, **{k: "x" for k in PROIBITI}}
    assert filtra_metadati(meta) == {"bids": {"modality": "T1w"}}


def test_filtra_chiavi_annidate_e_liste_e_maiuscole():
    meta = {"bids": {"modality": "T1w", "PatientName": "ZZ^T",
                     "sorgente": {"patientid": "9", "institutionaddress": "via X", "serie": 3},
                     "serie": [{"StationName": "S1", "n": 1}, {"n": 2}]}}
    out = filtra_metadati(meta)
    assert out == {"bids": {"modality": "T1w", "sorgente": {"serie": 3}, "serie": [{"n": 1}, {"n": 2}]}}


def test_filtra_non_modifica_input_e_gestisce_vuoto():
    meta = {"bids": {"PatientID": "1", "modality": "T1w"}}
    copia = {"bids": dict(meta["bids"])}
    filtra_metadati(meta)
    assert meta == copia
    assert filtra_metadati({}) == {} and filtra_metadati(None) == {}
