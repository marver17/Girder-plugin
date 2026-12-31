"""B1: bids-validator (v2) su ogni /data/<tool>-<variante> e riepilogo per gravita' e codice, etichette mascherate."""
import collections
import json
import pathlib
import re
import shutil
import subprocess
import sys
import time


def mask(text):
    return re.sub(r"(sub|ses)-[A-Za-z0-9]+", r"\1-XXX", str(text))


def summary(report):
    """{(gravita', codice, sottocodice): (conteggio, fino a 3 percorsi di esempio mascherati)}"""
    found = collections.defaultdict(lambda: [0, set()])
    for issue in report["issues"]["issues"]:
        entry = found[(str(issue.get("severity")), str(issue.get("code")), issue.get("subCode") or "")]
        entry[0] += 1
        if len(entry[1]) < 3:
            entry[1].add(mask(issue.get("location") or ""))
    return {k: (n, sorted(paths)) for k, (n, paths) in found.items()}


def check(path, label):
    out = f"/tmp/{label.replace(' ', '_')}.json"
    t0 = time.time()
    run = subprocess.run(["bids-validator-deno", str(path), "--format", "json", "--outfile", out],
                         capture_output=True, text=True)
    if not pathlib.Path(out).exists():
        raise SystemExit(f"{label}: no report, exit {run.returncode}: {mask(run.stderr[-2000:])}")
    report = json.loads(pathlib.Path(out).read_text())
    found = summary(report)
    errors = sum(n for (severity, *_), (n, _) in found.items() if severity == "error")
    info = report.get("summary", {})
    print(f"== {label}: {errors} errors, exit {run.returncode}, {time.time() - t0:.0f} s; "
          f"validator counts {info.get('totalFiles')} files, {info.get('size')} bytes, "
          f"{len(info.get('subjects', []))} subjects, schema {info.get('schemaVersion')}")
    for key, (n, paths) in sorted(found.items()):
        print(*key, n, paths)


def main():
    print(subprocess.run(["bids-validator-deno", "--version"], capture_output=True, text=True).stdout.strip())
    dirs = sorted(p for p in pathlib.Path("/data").iterdir() if p.is_dir() and any(p.iterdir()))
    if not dirs:
        raise SystemExit("nothing to validate")
    for path in dirs:
        ignore = path / ".bidsignore"
        check(path, path.name)
        if ignore.exists():
            # controllo dei nomi: con .bidsignore il validatore guarda solo pochi file
            print(f"{path.name} .bidsignore:", ignore.read_text().split())
            shutil.move(ignore, f"/tmp/{path.name}.bidsignore")
            check(path, f"{path.name} without .bidsignore")


def selftest():
    r = {"issues": {"issues": [{"severity": "warning", "code": "A", "location": "/sub-01/x"}] * 2}}
    assert summary(r) == {("warning", "A", ""): (2, ["/sub-XXX/x"])}
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
