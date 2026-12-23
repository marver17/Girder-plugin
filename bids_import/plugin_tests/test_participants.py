import json

import pytest

from girder_bids_import.participants import K, summarize

pytestmark = pytest.mark.plugin("bids_import")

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
    assert age["kind"] == "numeric" and "n" not in age  # 1 solo mancante: n lo rivelerebbe
    assert (age["q1"], age["median"], age["q3"]) == (27, 32, 38)
    assert not {"min", "max", "values"} & set(age)
    few = summarize(_rows(["participant_id", "age"], [[f"sub-{i}", str(30 + i)] for i in range(2 * K - 1)]))
    assert _col(few, "age") == {"name": "age", "kind": "numeric", "n": 2 * K - 1}  # sotto 2K: niente quantili


def test_rare_values_are_never_named():
    # 15 date diverse e una diagnosi rara: nessuno dei valori sotto soglia esce, nemmeno come chiave
    rows = [[f"sub-{i}", f"1970-01-{i + 1:02d}", "rare" if i == 0 else "ctl"] for i in range(15)]
    out = summarize(_rows(["participant_id", "dob", "dx"], rows))
    text = json.dumps(out)
    assert "1970" not in text and "rare" not in text
    assert "counts" not in _col(out, "dob")
    # ctl=14 visibile, rare=1 andrebbe in other<K: si accorpa anche ctl, non resta nulla da mostrare
    assert "counts" not in _col(out, "dx")


def test_other_absorbs_cells_until_threshold():
    counts = {"a": 10, "b": 3, "c": 7}
    rows = [[f"s{i}", v] for i, v in enumerate(v for v, n in counts.items() for _ in range(n))]
    g = _col(summarize(_rows(["participant_id", "g"], rows)), "g")
    # b=3 < K: other=3, ancora < K, ci entra la piu' piccola visibile (c=7): other=10
    assert g["counts"] == {"a": 10} and g["other"] == 10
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
    # n/a=1 < K: per nasconderlo F (12) finisce in other; restano solo le etichette dei valori mostrati
    sex = _col(out, "sex")
    assert sex["counts"] == {"M": 12} and sex["other"] == 13 and sex["labels"] == {"M": "male"}
    assert _col(out, "age")["Description"] == "<b>age at scan</b>"  # testo: escape nel client


def test_not_a_participants_file():
    assert summarize("name\tage\nx\t1\n") is None and summarize("") is None
