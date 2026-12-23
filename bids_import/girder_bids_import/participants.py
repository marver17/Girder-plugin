"""
participants.tsv -> soli aggregati (D5), senza Girder. Le righe e i valori dei singoli non escono mai di qui:
eta', sesso, gruppo e sito sono quasi-identificativi e, interrogabili su tutti i dataset, permetterebbero di
re-identificare le persone. Regole:
- dataset con meno di K partecipanti: solo i nomi delle colonne;
- categoriche: solo i valori con almeno K partecipanti; gli altri (mancanti compresi) sommati in `other`,
  mai nominati; se `other` resta sotto K ci finisce anche la cella visibile piu' piccola, finche' serve; se
  non resta nulla da mostrare, nessun conteggio (cosi' nessuna cella si ricava per differenza);
- numeriche: mediana e quartili arrotondati solo con almeno 2K valori; mai minimo e massimo; colonne che
  sembrano codici (interi tutti diversi, nome da ID o valori >= 1000, es. date 19750312) trattate come testo;
- testo libero e ID: solo il numero di valori presenti;
- etichette (Levels, solo per i valori mostrati), LongName, Description e Units da participants.json.
"""
import csv
import io
import re
import statistics

K = 5
MAX_LEVELS = 20  # oltre: colonna di testo, si conta soltanto
MAX_COLUMNS = 100
MAX_TEXT = 500
MISSING = {"", "n/a"}  # BIDS: n/a
_NUMBER = re.compile(r"-?\d+(\.\d+)?([eE][-+]?\d+)?")
_ID_NAME = re.compile(r"(^|_)(id|code|number|num|mrn|nr)($|_)", re.IGNORECASE)


def _text(v):
    return v[:MAX_TEXT] if isinstance(v, str) and v.strip() else None


def _meta(sidecar, name):
    col = sidecar.get(name) if isinstance(sidecar, dict) else None
    if not isinstance(col, dict):
        return {}, {}
    meta = {k: t for k in ("LongName", "Description", "Units") if (t := _text(col.get(k)))}
    levels = col.get("Levels")
    labels = {str(k): t for k, v in levels.items() if (t := _text(v))} if isinstance(levels, dict) else {}
    return meta, labels


def _suppress(counts):
    """{valore: n} -> (visibili {valore: n >= K}, other >= K o 0) oppure None se non resta nulla da mostrare."""
    visible = {v: n for v, n in counts.items() if n >= K}
    other = sum(n for n in counts.values() if n < K)
    while 0 < other < K and visible:
        smallest = min(visible, key=visible.get)
        other += visible.pop(smallest)
    return (visible, other) if visible else None


def _looks_like_code(name, numbers):
    integers = all(x == int(x) for x in numbers)
    return integers and len(set(numbers)) == len(numbers) and (bool(_ID_NAME.search(name)) or max(numbers) >= 1000)


def summarize(tsv_text, sidecar=None):
    """
    :param tsv_text: contenuto di participants.tsv.
    :param sidecar: contenuto di participants.json (dict) o None.
    :returns: {"count", "columns": [...], "droppedColumns"} oppure None se il file non ha l'intestazione BIDS.
    """
    # BIDS non usa il quoting: con le virgolette attive una cella aperta assorbirebbe le righe seguenti
    rows = list(csv.reader(io.StringIO(tsv_text.lstrip("\ufeff")), delimiter="\t", quoting=csv.QUOTE_NONE))
    if not rows or not rows[0] or rows[0][0].strip() != "participant_id":
        return None
    header = [h.strip() for h in rows[0]]
    body = [r for r in rows[1:] if any(c.strip() for c in r)]
    count = len(body)
    columns = []
    for i, name in enumerate(header[:MAX_COLUMNS]):
        meta, labels = _meta(sidecar, name)
        col = {"name": name[:100], **meta}
        columns.append(col)
        if count < K:
            continue  # troppo pochi partecipanti: nessun aggregato per colonna
        cells = [(r[i].strip() if i < len(r) else "") for r in body]
        values = [c for c in cells if c not in MISSING]
        missing = count - len(values)
        numbers = [float(v) for v in values if _NUMBER.fullmatch(v)]
        if name == "participant_id" or (len(set(values)) > MAX_LEVELS and len(numbers) < len(values)):
            col.update(kind="text", n=len(values))
        elif values and len(numbers) == len(values) and not labels and _looks_like_code(name, numbers):
            col.update(kind="text", n=len(values))
        elif values and len(numbers) == len(values) and not labels:
            col["kind"] = "numeric"
            if not 0 < missing < K:  # altrimenti n rivelerebbe quanti (pochi) mancano
                col["n"] = len(values)
            if len(numbers) >= 2 * K:
                digits = 0 if all(x == int(x) for x in numbers) else 1
                q1, med, q3 = statistics.quantiles(numbers, n=4, method="inclusive")
                col.update(median=round(med, digits), q1=round(q1, digits), q3=round(q3, digits))
        else:
            col["kind"] = "categorical"
            counts = {}
            for c in cells:
                key = "n/a" if c in MISSING else c
                counts[key] = counts.get(key, 0) + 1
            shown = _suppress(counts)
            if shown:
                col["counts"], other = shown
                if other:
                    col["other"] = other
                if labels:
                    col["labels"] = {v: labels[v] for v in col["counts"] if v in labels}
    return {"count": count, "columns": columns, "droppedColumns": max(0, len(header) - MAX_COLUMNS)}
