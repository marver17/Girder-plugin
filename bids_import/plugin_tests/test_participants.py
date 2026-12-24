import json

import pytest

from girder_bids_import import participants
from girder_bids_import.participants import MIN_QUANTILES, summarize

pytestmark = pytest.mark.plugin("bids_import")
K = 5


@pytest.fixture
def threshold(monkeypatch):
    """La soglia e' disattivata (K=1) per decisione dell'utente: il meccanismo si verifica con K=5."""
    monkeypatch.setattr(participants, "K", K)

TSV = "participant_id\tage\tsex\tgroup\tnotes\n" + "".join(
    f"sub-{i:02d}\t{20 + i}\t{'F' if i % 2 else 'M'}\t{'patient' if i < 9 else 'control'}\tvisit note {i}\n"
    for i in range(1, 25)
) + "sub-99\tn/a\tn/a\tpatient\t\n"


def _col(out, name):
    return next(c for c in out["columns"] if c["name"] == name)


def _rows(header, rows):
    return "\t".join(header) + "\n" + "".join("\t".join(r) + "\n" for r in rows)


def test_only_aggregates_never_rows():
    out = summarize(TSV)
    assert out["count"] == 25
    text = json.dumps(out)
    assert "sub-" not in text and "visit note" not in text  # nessun ID, nessun testo libero
    assert _col(out, "participant_id") == {"name": "participant_id", "kind": "text", "n": 25}
    assert _col(out, "notes") == {"name": "notes", "kind": "text", "n": 24}


def test_numeric_quartiles_rounded_never_extremes():
    age = _col(summarize(TSV), "age")
    assert age["kind"] == "numeric" and age["n"] == 24
    assert (age["q1"], age["median"], age["q3"]) == (27, 32, 38)
    assert not {"min", "max", "values"} & set(age)
    few = summarize(_rows(["participant_id", "age"], [[f"sub-{i}", str(30 + i)] for i in range(MIN_QUANTILES - 1)]))
    assert _col(few, "age") == {"name": "age", "kind": "numeric", "n": MIN_QUANTILES - 1}  # niente quantili


def test_default_counts_are_exact():
    rows = [[f"s{i}", "rare" if i == 0 else "ctl", "n/a" if i == 1 else "F"] for i in range(15)]
    out = summarize(_rows(["participant_id", "dx", "sex"], rows))
    assert _col(out, "dx")["counts"] == {"rare": 1, "ctl": 14} and "other" not in _col(out, "dx")
    assert _col(out, "sex")["counts"] == {"F": 14} and _col(out, "sex")["missing"] == 1
    assert "s0" not in json.dumps(out)  # ID e righe restano fuori anche senza soglia


def test_identifiers_and_notes_are_only_counted_without_threshold():
    rows = [[f"sub-{i}", f"H-{i:03d}", f"note paziente {i}", f"P{i % 3}"] for i in range(15)]
    out = summarize(_rows(["participant_id", "hospital", "notes", "site_code"], rows))
    assert "H-0" not in json.dumps(out) and "note paziente" not in json.dumps(out)
    assert _col(out, "hospital") == {"name": "hospital", "kind": "text", "n": 15}  # un valore per persona
    assert _col(out, "site_code") == {"name": "site_code", "kind": "text", "n": 15}  # nome da ID


def test_rare_values_are_never_named(threshold):
    # 15 date diverse e una diagnosi rara: nessuno dei valori sotto soglia esce, nemmeno come chiave
    rows = [[f"sub-{i}", f"1970-01-{i + 1:02d}", "rare" if i == 0 else "ctl"] for i in range(15)]
    out = summarize(_rows(["participant_id", "dob", "dx"], rows))
    text = json.dumps(out)
    assert "1970" not in text and "rare" not in text
    assert "counts" not in _col(out, "dob")  # nessun valore con almeno K: nessun conteggio
    # rare e' l'unico nascosto: other=1 direbbe "una persona con l'altra diagnosi", si accorpa ctl
    assert "counts" not in _col(out, "dx")


def test_other_absorbs_cells_until_threshold(threshold):
    counts = {"a": 10, "b": 3, "c": 7}
    rows = [[f"s{i}", v] for i, v in enumerate(v for v, n in counts.items() for _ in range(n))]
    g = _col(summarize(_rows(["participant_id", "g"], rows)), "g")
    # b e' l'unico nascosto: other=3 direbbe "b=3", quindi ci entra la piu' piccola visibile (c=7)
    assert g["counts"] == {"a": 10} and g["other"] == 10
    two = summarize(_rows(["participant_id", "g"], [[f"s{i}", "a" if i < 10 else "b" if i < 12 else "c"]
                                                     for i in range(13)]))
    assert _col(two, "g")["counts"] == {"a": 10} and _col(two, "g")["other"] == 3  # 2 nascosti: somma anonima
    single = summarize(_rows(["participant_id", "sex"], [[f"s{i}", "F"] for i in range(3)]))
    assert single["columns"] == [{"name": "participant_id"}, {"name": "sex"}]  # count < K: nessun aggregato


def test_quotes_do_not_merge_rows():
    tsv = _rows(["participant_id", "note", "sex"], [["sub-01", '"abc', "M"], ["sub-02", "x", "F"],
                                                     ["sub-03", "y", "F"], ["sub-04", "z", "F"], ["sub-05", "w", "F"]])
    out = summarize(tsv)
    assert out["count"] == 5 and "sub-0" not in json.dumps(out)


def test_numeric_codes_are_text():
    rows = [[f"sub-{i}", str(19700101 + i), str(i)] for i in range(12)]
    out = summarize(_rows(["participant_id", "birth", "subject_number"], rows))
    assert _col(out, "birth") == {"name": "birth", "kind": "text", "n": 12}
    assert _col(out, "subject_number") == {"name": "subject_number", "kind": "text", "n": 12}


def test_bom_and_strict_numbers():
    out = summarize("\ufeff" + _rows(["participant_id", "x"], [[f"s{i}", "1_0"] for i in range(6)]))
    assert out is not None and _col(out, "x")["kind"] == "categorical"  # 1_0 non e' un numero


def test_sidecar_gives_labels_only_for_shown_values():
    sidecar = {"sex": {"LongName": "Sex", "Levels": {"F": "female", "M": "male", "X": "unused"}},
               "age": {"Units": "year", "Description": "<b>age at scan</b>"}}
    out = summarize(TSV, sidecar)
    sex = _col(out, "sex")  # il mancante e' contato a parte e non toglie dettaglio
    assert sex["counts"] == {"F": 12, "M": 12} and sex["missing"] == 1 and "other" not in sex
    assert sex["labels"] == {"F": "female", "M": "male"}
    assert _col(out, "age")["Description"] == "<b>age at scan</b>"  # testo: escape nel client


def test_not_a_participants_file():
    assert summarize("name\tage\nx\t1\n") is None and summarize("") is None


def test_missing_hidden_when_nothing_is_shown(threshold):
    # 2 "yes" e 23 n/a: con missing=23 pubblicato, 25 - 23 = "yes: 2"
    out = summarize(_rows(["participant_id", "pathology"],
                          [[f"s{i}", "yes" if i < 2 else "n/a"] for i in range(25)]))
    assert _col(out, "pathology") == {"name": "pathology", "kind": "categorical"}


def test_non_finite_values_are_discarded():
    rows = [[f"s{i}", "1e999" if i == 0 else str(20 + i), "1e308"] for i in range(15)]
    out = summarize(_rows(["participant_id", "age", "big"], rows))
    assert out is not None
    age = _col(out, "age")
    assert age["kind"] == "numeric" and age["n"] == 14
    json.dumps(out, allow_nan=False)  # quello che fa Girder nelle risposte


def test_oversized_field_gives_no_summary():
    assert summarize(_rows(["participant_id", "note"], [["s1", "x" * 200_000]])) is None
