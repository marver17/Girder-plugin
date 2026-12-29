"""Q2: AUC degli IQM di MRIQC contro i punteggi dei neuroradiologi di MR-ART (ds004173, dati pubblici).
Uso in locale: q2_auc.py cohort.csv scores.tsv (export della coorte del dataset e derivatives/scores.tsv); colonne di
scores.tsv: bids_name, score (1 buono, 3 cattivo). `--selftest`."""
import csv
import sys


def auc(bad, good):
    """Probabilita' che un caso cattivo abbia il valore piu' alto di uno buono (pari = 0,5)."""
    return sum((b > g) + 0.5 * (b == g) for b in bad for g in good) / (len(bad) * len(good))


def key(sub, acq):
    return f"{sub}_acq-{acq}"


def main(cohort_csv, scores_tsv):
    with open(scores_tsv, encoding="utf-8-sig") as f:
        scores = {}
        for r in csv.DictReader(f, delimiter="\t"):
            parts = dict(p.split("-", 1) for p in r["bids_name"].split("_") if "-" in p)
            scores[key(f"sub-{parts['sub']}", parts.get("acq", ""))] = int(float(r["score"]))
    with open(cohort_csv) as f:
        rows = [r for r in csv.DictReader(f) if key(r["sub"], r.get("acq") or "") in scores]
    print(f"{len(rows)} images with both IQMs and score")
    print("iqm,n_bad,n_good,auc_score3_vs_1")
    for column in (c for c in (rows[0] if rows else {}) if c.startswith("mriqc_")):
        groups = {s: [float(r[column]) for r in rows if r[column] and scores[key(r["sub"], r.get("acq") or "")] == s]
                  for s in (1, 3)}
        if groups[1] and groups[3]:
            print(f"{column},{len(groups[3])},{len(groups[1])},{auc(groups[3], groups[1]):.3f}")


def selftest():
    assert auc([2, 3], [0, 1]) == 1 and auc([1], [1]) == 0.5
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main(*sys.argv[1:3])
