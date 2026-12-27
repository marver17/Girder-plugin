#!/usr/bin/env python3
"""Statistiche di base di un Job Kubernetes da Prometheus (kube-prometheus-stack), per il registro dei test.

Uso: job_metrics.py <namespace> <job> [--context CTX] [--prometheus NS/SERVICE:PORT] [--start ISO] [--end ISO]
--start/--end restringono la finestra (per esempio alla sola fase di upload, dai timestamp dei log).

Legge inizio e fine dal Job, poi interroga Prometheus attraverso il proxy dell'API server (nessuna porta locale,
nessuna credenziale oltre al kubeconfig): CPU (core, media e massimo), memoria di lavoro massima, byte ricevuti
e trasmessi dal pod. Stampa una riga JSON. La retention di Prometheus è limitata: lanciarlo a fine prova.
"""
import argparse
import datetime
import json
import subprocess
import sys
import urllib.parse

PROM = "observability/kube-prom-stack-kube-prome-prometheus:9090"


def kubectl(ctx, *args):
    cmd = ["kubectl"] + (["--context", ctx] if ctx else []) + list(args)
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def ts(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def queries(ns, job, seconds):
    # i pod del Job si riconoscono dal prefisso del nome; [Ns] copre tutta la durata della prova
    pod = f'namespace="{ns}",pod=~"{job}-[a-z0-9]{{5}}"'
    r = f"{max(int(seconds), 60)}s"
    return {
        "cpu_cores_avg": f'sum(rate(container_cpu_usage_seconds_total{{{pod},container!=""}}[{r}]))',
        "cpu_cores_max": f'max_over_time(sum(rate(container_cpu_usage_seconds_total{{{pod},container!=""}}[1m]))[{r}:30s])',
        "mem_working_set_max_bytes": f'max_over_time(sum(container_memory_working_set_bytes{{{pod},container!=""}})[{r}:30s])',
        "net_rx_bytes": f'sum(increase(container_network_receive_bytes_total{{{pod}}}[{r}]))',
        "net_tx_bytes": f'sum(increase(container_network_transmit_bytes_total{{{pod}}}[{r}]))',
    }


def value(resp):
    res = resp["data"]["result"]
    return float(res[0]["value"][1]) if res else None


def main(argv):
    p = argparse.ArgumentParser()
    p.add_argument("namespace")
    p.add_argument("job")
    p.add_argument("--context")
    p.add_argument("--prometheus", default=PROM)
    p.add_argument("--start", help="inizio della finestra (ISO 8601, UTC)")
    p.add_argument("--end", help="fine della finestra (ISO 8601, UTC)")
    a = p.parse_args(argv)
    st = json.loads(kubectl(a.context, "-n", a.namespace, "get", "job", a.job, "-o", "json"))["status"]
    start = ts(a.start or st["startTime"])
    if a.end or st.get("completionTime"):
        end = ts(a.end or st["completionTime"])
    else:
        end = datetime.datetime.now().timestamp()
    if end <= start:
        raise SystemExit("--end must be after --start")
    ns, svc = a.prometheus.split("/", 1)
    out = {"job": a.job, "start": a.start or st["startTime"], "end": a.end or st.get("completionTime"),
           "seconds": round(end - start),
           "succeeded": st.get("succeeded", 0), "failed": st.get("failed", 0)}
    for name, q in queries(a.namespace, a.job, end - start).items():
        path = (f"/api/v1/namespaces/{ns}/services/{svc}/proxy/api/v1/query?"
                + urllib.parse.urlencode({"query": q, "time": f"{end:.0f}"}))
        out[name] = value(json.loads(kubectl(a.context, "get", "--raw", path)))
    print(json.dumps(out))


def selftest():
    q = queries("neurogirder", "openneuro-import", 30)
    assert all('pod=~"openneuro-import-[a-z0-9]{5}"' in v for v in q.values())
    assert "[60s]" in q["net_rx_bytes"]
    assert value({"data": {"result": []}}) is None
    assert ts("2026-12-26T14:00:00Z") + 60 == ts("2026-12-26T14:01:00+00:00")
    assert value({"data": {"result": [{"value": [0, "2.5"]}]}}) == 2.5
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main(sys.argv[1:])
