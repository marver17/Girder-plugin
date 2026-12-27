"""C11, contenitore MRIQC: la riga di comando della piattaforma (manifest mriqc v6 + parametri di C2) sull'input
preparato dall'initContainer; alla fine stampa IQM, configurazione, log e tempi (tar.gz in base64, etichette
mascherate)."""
import base64
import io
import json
import os
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

from hive_worker.mriqc import read_metrics

from c11_girder import mask

index = int(os.environ["JOB_COMPLETION_INDEX"])
subject, run = index % 10 + 1, index // 10 + 1
pl = Path("/data/label").read_text()
base = Path("/tmp/diadema-c11")
inp, out, work = base / "input", base / "output", base / "work"
shutil.copytree("/data/input", inp)
out.mkdir()
work.mkdir()
cmd = ["mriqc", str(inp), str(out), "participant", "--participant-label", pl, "--no-sub", "--notrack",
       "-w", str(work), "--nprocs", "4", "--omp-nthreads", "4", "--mem-gb", "12", "--verbose-reports"]
print("command:", mask(" ".join(cmd), pl, subject), flush=True)
t0 = time.time()
with open(base / "tool.log", "wb") as f:
    code = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT).returncode
timing = {"subject": subject, "run": run, "exit": code, "seconds": round(time.time() - t0, 1),
          "node_cpus": os.cpu_count()}
print(json.dumps(timing), flush=True)
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tar:
    meta = list(out.glob("**/*+iqms.json"))
    found = [*meta, *out.glob("logs/config-*.toml"), base / "tool.log"]
    # gli IQM di MRIQC 26 stanno nel parquet: stessa funzione del worker per la corsa e per la piattaforma
    shutil.copy("/data/platform.parquet", base / "platform.parquet")
    extra = [("timing.json", timing), ("platform.json", read_metrics(base / "platform.json"))]
    if len(meta) == 1:
        extra.append(("cli.json", read_metrics(meta[0])))
    for path, data in [(p, p.read_bytes()) for p in found] + [(n, json.dumps(v).encode()) for n, v in extra]:
        name = mask(Path(path).name, pl, subject)
        data = mask(data.decode("utf-8", "replace"), pl, subject).encode()
        info = tarfile.TarInfo(f"s{subject:02d}/{name}")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
print("-----BEGIN C11-----")
text = base64.b64encode(buf.getvalue()).decode()
for i in range(0, len(text), 4000):
    print(text[i:i + 4000])
print("-----END C11-----")
raise SystemExit(code)
