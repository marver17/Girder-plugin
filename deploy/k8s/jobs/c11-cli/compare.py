"""C11: confronta gli IQM di MRIQC, CLI-1 contro CLI-2 e piattaforma contro ciascuna corsa.

Uso: compare.py <cartella con i log dei pod c11-cli (*.log)> [--selftest]. Gli IQM sono i nomi in `columns` del
+iqms.json di MRIQC; il resto del record (metadati BIDS, provenienza, versioni) e' escluso e ne viene stampato il
numero. Criterio per IQM: la differenza relativa massima piattaforma-CLI non supera quella CLI-CLI (o 1e-6).
"""
import base64
import io
import json
import statistics
import sys
import tarfile
from pathlib import Path

TOL = 1e-6


def rel(a, b):
    if a == b:
        return 0.0
    if not all(isinstance(x, (int, float)) for x in (a, b)):  # un valore mancante da una sola parte
        return float("inf")
    return abs(a - b) / max(abs(a), abs(b))


def read_log(path):
    text = Path(path).read_text()
    body = text.split("-----BEGIN C11-----", 1)[1].split("-----END C11-----", 1)[0]
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode("".join(body.split()))), mode="r:gz") as tar:
        return {m.name: tar.extractfile(m).read() for m in tar.getmembers()}


def load(folder):
    runs, names = {}, set()
    for log in sorted(Path(folder).glob("*.log")):
        files = read_log(log)
        by_name = {n.split("/", 1)[1]: v for n, v in files.items()}
        t = json.loads(by_name["timing.json"])
        runs[t["subject"], t["run"]] = {"cli": json.loads(by_name["cli.json"]),
                                        "platform": json.loads(by_name["platform.json"]), "timing": t}
        meta = next(v for n, v in by_name.items() if n.endswith("+iqms.json"))
        names |= {c["name"] for c in json.loads(meta)["columns"]}
    return runs, sorted(names)


def compare(runs, names):
    """Per IQM: liste (assolute, relative) per soggetto di ciascuna coppia."""
    subjects = sorted({s for s, _ in runs})
    table = {}
    for name in names:
        pairs = {"cli": [], "p1": [], "p2": []}
        for s in subjects:
            a, b = runs[s, 1]["cli"].get(name), runs[s, 2]["cli"].get(name)
            p = runs[s, 1]["platform"].get(name)
            assert p == runs[s, 2]["platform"].get(name)
            for key, (x, y) in {"cli": (a, b), "p1": (p, a), "p2": (p, b)}.items():
                pairs[key].append((abs(x - y) if x is not None and y is not None else 0.0, rel(x, y)))
        table[name] = pairs
    return table


def summary(values):
    return max(v[0] for v in values), statistics.median(v[0] for v in values), max(v[1] for v in values), \
        statistics.median(v[1] for v in values), sum(1 for v in values if v[1] > 0)


def exchangeability(table, names):
    """Se la piattaforma e' una corsa come le altre, ognuna delle tre coppie e' la piu' distante 1 volta su 3 (i pari
    merito si dividono). Ritorna la quota per coppia sui casi in cui i tre valori non sono uguali, e il loro numero."""
    share, n = dict.fromkeys(("cli", "p1", "p2"), 0.0), 0
    for name in names:
        for triple in zip(*(table[name][k] for k in share)):
            top = max(v[1] for v in triple)
            if top == 0:
                continue
            n += 1
            winners = [k for k, v in zip(share, triple) if v[1] == top]
            for k in winners:
                share[k] += 1 / len(winners)
    return {k: v / n for k, v in share.items()} if n else share, n


def per_subject(table, names, index):
    """Mediana fra gli IQM della differenza relativa di un soggetto, per coppia."""
    return {k: statistics.median(table[n][k][index][1] for n in names) for k in ("cli", "p1", "p2")}


def main(folder):
    runs, names = load(folder)
    subjects = sorted({s for s, _ in runs})
    assert len(runs) == 2 * len(subjects), "a run is missing"
    table = compare(runs, names)
    extra = sorted(set(runs[subjects[0], 1]["cli"]) - set(names))
    print(f"subjects: {len(subjects)}; numeric IQMs: {len(names)}; values per pair: {len(names) * len(subjects)}")
    print(f"excluded record fields ({len(extra)}):", " ".join(extra))
    for key, label in (("cli", "CLI-1 vs CLI-2"), ("p1", "platform vs CLI-1"), ("p2", "platform vs CLI-2")):
        values = [v for t in table.values() for v in t[key]]
        different = [n for n in names if summary(table[n][key])[4]]
        print(f"{label}: {sum(1 for v in values if v[1] > 0)}/{len(values)} values differ, "
              f"{sum(1 for v in values if v[1] > TOL)} above {TOL:g}; IQMs differing: {len(different)}; "
              f"max relative {max(v[1] for v in values):.3g}")
    worse = [n for n in names
             if max(summary(table[n]["p1"])[2], summary(table[n]["p2"])[2]) > max(summary(table[n]["cli"])[2], TOL)]
    print(f"strict rule (per IQM, max P-CLI <= max CLI-CLI or {TOL:g}): {len(worse)}/{len(names)} IQMs above {worse}")
    print("  note: with a non-deterministic tool this rule fails 2 times in 3 even for identical setups (two P-CLI "
          "pairs against one CLI-CLI pair)")
    share, n = exchangeability(table, names)
    print(f"most distant pair over {n} non-identical triples (expected 1/3 each):",
          " ".join(f"{k}={v:.3f}" for k, v in share.items()))
    medians = [per_subject(table, names, i) for i in range(len(subjects))]
    for key in ("cli", "p1", "p2"):
        print(f"median relative difference {key}: {statistics.median(m[key] for m in medians):.3g} "
              f"(per subject {min(m[key] for m in medians):.3g}-{max(m[key] for m in medians):.3g})")
    above = sum((m["p1"] + m["p2"]) / 2 > m["cli"] for m in medians)
    print(f"subjects where the mean P-CLI median exceeds the CLI-CLI median: {above}/{len(subjects)}")
    # scostamento sistematico: segno di (P - media delle CLI) sugli stessi soggetti
    biased = []
    for name in names:
        d = [runs[s, 1]["platform"][name] - (runs[s, 1]["cli"][name] + runs[s, 2]["cli"][name]) / 2 for s in subjects]
        if all(x > 0 for x in d) or all(x < 0 for x in d):
            biased.append(name)
    print(f"IQMs with the platform on the same side of the CLI mean in every subject: {len(biased)} {biased}")
    rows = [n for n in names if any(summary(table[n][k])[4] for k in table[n])]
    if rows:
        print("\n| IQM | pair | max abs | median abs | max rel | median rel | subjects |")
        print("|---|---|---|---|---|---|---|")
        for name in rows:
            for key, label in (("cli", "CLI-CLI"), ("p1", "P-CLI1"), ("p2", "P-CLI2")):
                a, am, r, rm, k = summary(table[name][key])
                print(f"| {name} | {label} | {a:.3g} | {am:.3g} | {r:.3g} | {rm:.3g} | {k}/{len(subjects)} |")
    for s in subjects:
        print(f"s{s:02d}: CLI-1 {runs[s, 1]['timing']['seconds']} s, CLI-2 {runs[s, 2]['timing']['seconds']} s")
    print("CLI median seconds:", statistics.median(r["timing"]["seconds"] for r in runs.values()))


def selftest():
    def run(c, p):
        return {"cli": {"a": c}, "platform": {"a": p}}
    t = compare({(1, 1): run(1.0, 2.0), (1, 2): run(1.0, 2.0)}, ["a"])
    assert summary(t["a"]["cli"])[4] == 0 and summary(t["a"]["p1"]) == (1.0, 1.0, 0.5, 0.5, 1)
    assert exchangeability(t, ["a"]) == ({"cli": 0.0, "p1": 0.5, "p2": 0.5}, 1)
    assert rel(0, 0) == 0 and rel(None, None) == 0 and rel(None, 1.0) == float("inf")
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main(sys.argv[1])
