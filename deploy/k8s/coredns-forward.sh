#!/bin/bash
# CoreDNS inoltra la sola zona neurogirder.internal al dnsmasq del cluster. Modifica kube-system: la lancia
# chi amministra il cluster, dopo `kubectl apply -k`. Idempotente. Uso: coredns-forward.sh <contesto kubectl>
set -euo pipefail
k() { kubectl --context "${1:?}" "${@:2}"; }
ip=$(k "${1:?contesto kubectl}" -n neurogirder get svc dnsmasq -o jsonpath='{.spec.clusterIP}')
corefile=$(k "$1" -n kube-system get cm coredns -o jsonpath='{.data.Corefile}')
# il blocco e' in coda: si toglie e si riscrive, cosi' l'IP segue un dnsmasq ricreato
new="$(sed '/^neurogirder.internal:53 {/,/^}/d' <<<"$corefile")
neurogirder.internal:53 {
    errors
    cache 30
    forward . $ip
}"
k "$1" -n kube-system create cm coredns --from-literal=Corefile="$new" --dry-run=client -o yaml | k "$1" apply -f -
k "$1" -n kube-system rollout restart deploy/coredns
