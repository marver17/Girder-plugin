#!/usr/bin/env python3
"""Uso delle risorse per pod in una finestra, da Prometheus: per capire la configurazione migliore dei worker.

Uso: pod_metrics.py <namespace> <regex dei pod> --start ISO --end ISO [--container worker] [--context CTX]

Per ogni pod: nodo, secondi di vita nella finestra, CPU media e massima (core), richiesta e limite di CPU,
frazione dei periodi CFS strozzati, memoria di lavoro massima e limite. Stampa JSON (una riga per pod) e un
riassunto. Interroga Prometheus attraverso il proxy dell'API server, come job_metrics.py.
"""
import argparse
import json
import sys
import urllib.parse

from job_metrics import PROM, kubectl, ts


def query(ctx, prom, q, end):
    ns, svc = prom.split("/", 1)
    path = (f"/api/v1/namespaces/{ns}/services/{svc}/proxy/api/v1/query?"
            + urllib.parse.urlencode({"query": q, "time": f"{end:.0f}"}))
    return {r["metric"].get("pod"): (r["metric"], float(r["value"][1]))
            for r in json.loads(kubectl(ctx, "get", "--raw", path))["data"]["result"]}


def queries(ns, pods, container, seconds):
    sel = f'namespace="{ns}",pod=~"{pods}",container="{container}"'
    r = f"{max(int(seconds), 60)}s"
    return {
        # media dei soli punti in cui il pod esiste: rate su tutta la finestra sottostima i pod brevi
        "cpu_avg": f"avg_over_time(sum by (pod)(rate(container_cpu_usage_seconds_total{{{sel}}}[1m]))[{r}:30s])",
        "cpu_max": f"max_over_time(sum by (pod)(rate(container_cpu_usage_seconds_total{{{sel}}}[1m]))[{r}:30s])",
        "throttled": (f"sum by (pod)(increase(container_cpu_cfs_throttled_periods_total{{{sel}}}[{r}]))"
                      f" / sum by (pod)(increase(container_cpu_cfs_periods_total{{{sel}}}[{r}]))"),
        "mem_max": f"max_over_time(sum by (pod)(container_memory_working_set_bytes{{{sel}}})[{r}:30s])",
        "alive_s": (f"max_over_time(timestamp(sum by (pod)(container_memory_working_set_bytes{{{sel}}}))[{r}:30s])"
                    f" - min_over_time(timestamp(sum by (pod)(container_memory_working_set_bytes{{{sel}}}))[{r}:30s])"),
        "cpu_req": f'sum by (pod)(last_over_time(kube_pod_container_resource_requests{{{sel},resource="cpu"}}[{r}]))',
        "cpu_lim": f'sum by (pod)(last_over_time(kube_pod_container_resource_limits{{{sel},resource="cpu"}}[{r}]))',
        "mem_lim": f'sum by (pod)(last_over_time(kube_pod_container_resource_limits{{{sel},resource="memory"}}[{r}]))',
        "node": f'max by (pod, node)(last_over_time(kube_pod_info{{namespace="{ns}",pod=~"{pods}"}}[{r}]))',
    }


def summarize(rows):
    ok = [r for r in rows if r.get("cpu_avg") is not None]
    if not ok:
        return {"pods": 0}
    nodes = {}
    for r in ok:
        nodes[r.get("node")] = nodes.get(r.get("node"), 0) + 1
    return {"pods": len(ok), "pods_per_node": nodes,
            "cpu_avg_mean": round(sum(r["cpu_avg"] for r in ok) / len(ok), 3),
            "cpu_max_max": round(max(r.get("cpu_max") or 0 for r in ok), 3),
            "mem_max_gib": round(max(r.get("mem_max") or 0 for r in ok) / 2**30, 2),
            "throttled_max": round(max(r.get("throttled") or 0 for r in ok), 3)}


def main(argv):
    p = argparse.ArgumentParser()
    p.add_argument("namespace")
    p.add_argument("pods", help="regex dei nomi dei pod, es. 'mriqc-pull-.*'")
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--container", default="worker")
    p.add_argument("--context")
    p.add_argument("--prometheus", default=PROM)
    a = p.parse_args(argv)
    start, end = ts(a.start), ts(a.end)
    if end <= start:
        raise SystemExit("--end must be after --start")
    rows = {}
    for name, q in queries(a.namespace, a.pods, a.container, end - start).items():
        for pod, (metric, v) in query(a.context, a.prometheus, q, end).items():
            row = rows.setdefault(pod, {"pod": pod})
            row[name] = metric.get("node") if name == "node" else v
    for r in sorted(rows.values(), key=lambda r: r["pod"]):
        print(json.dumps(r))
    print(json.dumps({"summary": summarize(list(rows.values())), "start": a.start, "end": a.end}))


def selftest():
    q = queries("ng", "mriqc-pull-.*", "worker", 10)
    assert all("[60s" in v for v in q.values()), q
    s = summarize([{"pod": "a", "node": "n1", "cpu_avg": 1.0, "cpu_max": 3.5, "mem_max": 2**31, "throttled": 0.1},
                   {"pod": "b", "node": "n1", "cpu_avg": 3.0, "cpu_max": 4.0, "mem_max": 2**30},
                   {"pod": "c", "node": "n2"}])
    assert s == {"pods": 2, "pods_per_node": {"n1": 2}, "cpu_avg_mean": 2.0, "cpu_max_max": 4.0,
                 "mem_max_gib": 2.0, "throttled_max": 0.1}, s
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main(sys.argv[1:])
