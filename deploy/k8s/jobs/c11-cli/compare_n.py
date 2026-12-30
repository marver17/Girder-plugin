"""C11 con almeno 3 corse CLI (criterio alternativo a tre corse, non usato per il paper:
il criterio approvato, a due corse, e' nel README). Ogni corsa, CLI o
piattaforma, si giudica contro le altre tre: e' "fuori" se dista dalla loro mediana piu' di quanto distano fra loro,
con un minimo di FLOOR relativo. La piattaforma passa se e' fuori non piu' spesso della peggiore corsa CLI piu'
MARGIN. Uso: compare_n.py <cartella con i log dei pod c11-cli> [soggetti attesi,
default 10] [--selftest]. Esce 1 con FAIL o se mancano soggetti o corse."""
import statistics
import sys

FLOOR = 0.01    # differenza relativa sempre tollerata
MARGIN = 0.05   # quanto la piattaforma puo' superare la peggiore corsa CLI (quota di valori fuori)
REPEAT = 5      # un IQM fuori in REPEAT soggetti su 10 per la piattaforma e per nessuna CLI va spiegato


def outside(value, others):
    if value is None or any(o is None for o in others):
        return value is not None or any(o is not None for o in others)
    centre = statistics.median(others)
    allowed = max(max(abs(o - centre) for o in others), FLOOR * abs(centre))
    return abs(value - centre) > allowed


def judge(values):
    """values: {corsa: valore} di un IQM per un soggetto. Ogni CLI e la piattaforma ("P") contro tre CLI: la
    piattaforma contro le prime tre, la CLI i contro le altre CLI (servono 3 corse CLI: la terza e' la piattaforma)."""
    cli = sorted(k for k in values if k != "P")
    out = {"P": outside(values["P"], [values[k] for k in cli[:3]])}
    for run in cli:
        rest = [values[k] for k in cli if k != run] + ([values["P"]] if len(cli) == 3 else [])
        out[run] = outside(values[run], rest[:3])
    return out


def complete(keys, expected):
    """keys: coppie (soggetto, corsa). Soggetti 1..expected, ognuno con le stesse corse (almeno 3)."""
    numbers = {r for _, r in keys}
    return len(numbers) >= 3 and set(keys) == {(s, r) for s in range(1, expected + 1) for r in numbers}


def passes(platform, worst, odd):
    return platform <= worst + MARGIN and not odd


def main(folder, expected=10):
    from compare import load

    runs, names = load(folder)
    subjects = sorted({s for s, _ in runs})
    numbers = sorted({r for _, r in runs})
    if not complete(runs, expected):
        raise SystemExit(f"need subjects 1..{expected} with the same >= 3 CLI runs; got subjects {subjects}, "
                         f"runs {numbers}, {len(runs)} logs")
    total, per_iqm = dict.fromkeys(["P", *numbers], 0), {}
    for name in names:
        for s in subjects:
            values = {r: runs[s, r]["cli"].get(name) for r in numbers}
            values["P"] = runs[s, numbers[0]]["platform"].get(name)
            for run, flag in judge(values).items():
                total[run] += flag
                per_iqm.setdefault(name, dict.fromkeys(total, 0))[run] += flag
    n = len(names) * len(subjects)
    rate = {r: v / n for r, v in total.items()}
    worst = max(v for r, v in rate.items() if r != "P")
    odd = [k for k, v in per_iqm.items() if v["P"] >= REPEAT and not any(v[r] for r in numbers)]
    print(f"values: {n}; outside rate:", " ".join(f"{r}={v:.3f}" for r, v in rate.items()))
    print(f"platform {rate['P']:.3f} vs worst CLI {worst:.3f} + {MARGIN}: "
          f"{'PASS' if passes(rate['P'], worst, odd) else 'FAIL'}; IQMs to explain: {odd}")
    sys.exit(0 if passes(rate["P"], worst, odd) else 1)


def selftest():
    assert not outside(1.005, [1.0, 1.0, 1.0]) and outside(1.02, [1.0, 1.0, 1.0])
    assert not outside(1.04, [1.0, 1.05, 0.95]) and outside(None, [1.0, 1.0, 1.0])
    assert judge({1: 1.0, 2: 1.0, 3: 1.0, "P": 2.0}) == {"P": True, 1: False, 2: False, 3: False}
    keys = [(s, r) for s in (1, 2) for r in (1, 2, 3)]
    assert complete(keys, 2) and not complete(keys, 10) and not complete(keys[:-1], 2)
    assert passes(0.10, 0.06, []) and not passes(0.20, 0.06, []) and not passes(0.0, 0.0, ["x"])
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main(sys.argv[1], *map(int, sys.argv[2:3]))
