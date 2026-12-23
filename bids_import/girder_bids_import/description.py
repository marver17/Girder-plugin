"""
dataset_description.json -> descrizione con campi e tipi chiusi (D1), senza Girder. E' cio' che finisce su
Mongo (campo `bids` della cartella del dataset) e nelle risposte: niente chiavi impreviste, testi e liste
limitati, solo stringhe e numeri dove BIDS li prevede.
"""
MAX_TEXT = 2000
MAX_LIST = 50

_TEXT = ("Name", "BIDSVersion", "DatasetType", "License", "Acknowledgements", "HowToAcknowledge", "DatasetDOI")
_TEXT_LISTS = ("Authors", "Funding", "EthicsApprovals", "ReferencesAndLinks")
_GENERATED_BY = ("Name", "Version", "Description", "CodeURL")
_CONTAINER = ("Type", "Tag", "URI")
_SOURCE = ("DOI", "URL", "Version")


def _text(v):
    return v[:MAX_TEXT] if isinstance(v, str) and v.strip() else None


def _texts(v):
    if isinstance(v, str):  # HEDVersion e simili possono essere stringa o lista
        v = [v]
    if not isinstance(v, list):
        return None
    out = [t for t in (_text(x) for x in v[:MAX_LIST]) if t]
    return out or None


def _list(v):
    return v[:MAX_LIST] if isinstance(v, list) else []


def _obj(v, keys):
    if not isinstance(v, dict):
        return None
    out = {k: t for k in keys if (t := _text(v.get(k)))}
    return out or None


def sanitize(raw):
    """
    :param raw: contenuto di dataset_description.json (qualsiasi JSON).
    :returns: {"description": {...}, "valid": bool, "isDerivative": bool, "droppedKeys": int}.
      valid = Name e BIDSVersion presenti (stessa regola di check_paths).
    """
    raw = raw if isinstance(raw, dict) else {}
    d = {k: t for k in _TEXT if (t := _text(raw.get(k)))}
    for k in _TEXT_LISTS:
        if (t := _texts(raw.get(k))):
            d[k] = t
    if (t := _texts(raw.get("HEDVersion"))):
        d["HEDVersion"] = t
    gen = []
    for g in _list(raw.get("GeneratedBy")):
        o = _obj(g, _GENERATED_BY)
        if o and (c := _obj(g.get("Container"), _CONTAINER)):
            o["Container"] = c
        if o:
            gen.append(o)
    if gen:
        d["GeneratedBy"] = gen
    src = [o for s in _list(raw.get("SourceDatasets")) if (o := _obj(s, _SOURCE))]
    if src:
        d["SourceDatasets"] = src
    d.setdefault("DatasetType", "raw")  # BIDS: assente vale raw
    known = set(_TEXT) | set(_TEXT_LISTS) | {"HEDVersion", "GeneratedBy", "SourceDatasets"}
    return {
        "description": d,
        "valid": bool(d.get("Name") and d.get("BIDSVersion")),
        "isDerivative": d["DatasetType"] == "derivative",
        "droppedKeys": len([k for k in raw if k not in known]),
    }
