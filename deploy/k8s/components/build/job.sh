#!/usr/bin/env bash
# Build autonome: un Job per immagine nel namespace neurogirder-build; il PC crea contesto e Job ed esce.
# Uso: KUBECONFIG=... job.sh <overlay> <nome>...
#   nomi: girder (base + girder) web bids-validator-worker dnsmasq mriqc-worker freesurfer-worker lstai-worker
#         mongo redis rabbitmq postgres keycloak
# COMMIT=<commit> (predefinito HEAD): il contesto e' "git archive", le modifiche non committate non entrano.
# BUILD_NODE=<nodo>: costruisce su quel nodo (tollerandone i taint) con emptyDir sul suo disco invece del volume
#     effimero Cinder, per la quota piena. Un Job alla volta, e controllare prima il disco libero del nodo.
# BUILD_CACHE=<pvc>: usa come stato il volume della cache di buildkitd (es. cache-buildkitd-0), per riusare le basi
# gia' scaricate con poco disco; prima `kubectl -n neurogirder-build scale sts buildkitd --replicas=0`, poi =1.
#     Un Job alla volta; la cache e' piu' piccola del disco chiesto da freesurfer: controllare prima lo spazio libero.
# NOPUSH=1: costruisce senza caricare (prova senza segreto).
# BUILD_CPU (predefinito 14, nodi da 16 vCPU) e BUILD_CPU_REQUEST (4): CPU del pod di build, limite e garantita.
set -euo pipefail
: "${KUBECONFIG:?indicare il kubeconfig del cluster}"
[ $# -ge 2 ] || { sed -n '3,13p' "$0" >&2; exit 2; }
[ -z "${BUILD_NODE:-}${BUILD_CACHE:-}" ] || [ $# -eq 2 ] || { echo "con BUILD_NODE o BUILD_CACHE un nome alla volta (disco del nodo, volume RWO)" >&2; exit 2; }
cd "$(dirname "$0")/../../../.."
overlay=$1; shift
NS=neurogirder-build
TAG=$(git rev-parse --short "${COMMIT:-HEAD}")
k() { kubectl -n $NS "$@"; }

[ -n "${NOPUSH:-}" ] || k get secret harbor-push -o name >/dev/null ||
    { echo "manca il segreto di push: components/build/harbor-robot-push.sh $overlay --secret" >&2; exit 1; }
ip=$(kubectl -n harbor get svc harbor-core -o jsonpath='{.spec.clusterIP}')

# contesto del commit in una ConfigMap (limite 1 MiB): contesto <nome> <percorsi per git archive>
contesto() {
    local cm=$1 size; shift
    k get configmap "$cm" -o name >/dev/null 2>&1 && return
    tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT  # tmp non locale: la trap la legge all'uscita
    git archive "$TAG" -- "$@" | gzip -9 > "$tmp/ctx.tgz"
    size=$(wc -c < "$tmp/ctx.tgz")
    [ "$size" -le 1000000 ] || { echo "contesto di $size byte: non sta in una ConfigMap (1 MiB)" >&2; exit 1; }
    k create configmap "$cm" --from-file="$tmp/ctx.tgz"
    rm -rf "$tmp"
}

for n in "$@"; do
    disco=  # volume effimero Cinder per le immagini che non stanno nel disco del nodo
    ctx=build-ctx-$TAG
    paths=(. ':(exclude)guide' ':(exclude)docs' ':(exclude)trame-app' ':(exclude)web')
    # l'app importa moduli dei web client dei plugin: contesto a parte, con solo quelli
    [ "$n" != web ] || { ctx=build-ctx-web-$TAG; paths=(web deploy/k8s/components/web
        {nifti_viewer/girder_nifti_viewer,bids_hive/girder_bids_hive,bids_import/girder_bids_import}/web_client); }
    # i worker dei tool copiano solo le loro cartelle: tutto il repository supera il limite della ConfigMap
    case $n in freesurfer-worker|lstai-worker) ctx=build-ctx-$n-$TAG; paths=(hive-worker freesurfer-worker lst-worker);; esac
    case $n in
        girder) cmd="b girder-base:$TAG . Dockerfile
b girder:$TAG . deploy/k8s/Dockerfile --opt build-arg:BASE=harbor-core:80/neurogirder/girder-base:$TAG"
            # la seconda build parte dalla base caricata dalla prima: senza push si ferma alla base
            [ -z "${NOPUSH:-}" ] || cmd=${cmd%%$'\n'*} ;;
        bids-validator-worker) cmd="b $n:$TAG . bids-validator-worker/Dockerfile" ;;
        web) cmd="b web:$TAG . deploy/k8s/components/web/Dockerfile" ;;
        dnsmasq) cmd="b $n:$TAG deploy/k8s/components/dnsmasq deploy/k8s/components/dnsmasq/Dockerfile" ;;
        mriqc-worker) cmd="b $n:26.1.1 . hive-worker/mriqc.Dockerfile"; disco=60Gi ;;
        freesurfer-worker) cmd="b $n:8.1.0 . freesurfer-worker/Dockerfile.push"; disco=80Gi ;;
        lstai-worker) cmd="b $n:1.2.0 . lst-worker/Dockerfile.push"; disco=60Gi ;;
        *)  # immagini infrastrutturali: sorgente e digest sono quelli di build.sh
            i=$(grep -oE "[a-z./]*$n:[a-z0-9.-]+@sha256:[0-9a-f]{64}" deploy/k8s/build.sh) ||
                { echo "immagine sconosciuta: $n" >&2; exit 2; }
            t=${i%@*}
            cmd="mkdir /tmp/from && echo 'FROM $i' > /tmp/from/Dockerfile
b ${t##*/} /tmp/from /tmp/from/Dockerfile" ;;
    esac
    contesto "$ctx" "${paths[@]}"
    job="build-$n-$TAG"
    if k get job "$job" -o name >/dev/null 2>&1; then
        k get job "$job" -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed' ||
            { echo "$job e' in corso: kubectl -n $NS logs -f job/$job" >&2; continue; }
        k delete job "$job"
    fi
    if [ -n "${BUILD_CACHE:-}" ]; then
        stato="persistentVolumeClaim: {claimName: $BUILD_CACHE}"
        disco_req=1Gi
    elif [ -n "$disco" ] && [ -z "${BUILD_NODE:-}" ]; then
        stato="ephemeral: {volumeClaimTemplate: {spec: {accessModes: [ReadWriteOnce], storageClassName: csi-cinder-sc-delete, resources: {requests: {storage: $disco}}}}}"
        disco_req=1Gi
    else
        stato="emptyDir: {}"
        disco_req=15Gi
    fi
    push=',push=true' opzionale=false
    [ -z "${NOPUSH:-}" ] || push= opzionale=true
    kubectl create -f - <<YAML
apiVersion: batch/v1
kind: Job
metadata: {name: $job, namespace: $NS}
spec:
  backoffLimit: 2
  activeDeadlineSeconds: 21600
  template:
    metadata:
      labels: {app: buildkitd}  # richiesta dalle NetworkPolicy (builder ed harbor-build)
    spec:
      restartPolicy: Never
      nodeSelector: {${BUILD_NODE:+kubernetes.io/hostname: $BUILD_NODE}}
      tolerations: [${BUILD_NODE:+{operator: Exists, effect: NoSchedule\}}]
      automountServiceAccountToken: false
      enableServiceLinks: false
      hostAliases:
        - {ip: $ip, hostnames: [harbor-core]}  # con questo nome il token di Harbor resta in http nel cluster
      securityContext: {runAsUser: 1000, runAsGroup: 1000, fsGroup: 1000, fsGroupChangePolicy: OnRootMismatch}
      containers:
        - name: build
          image: $(grep -o 'moby/buildkit:rootless@sha256:[0-9a-f]*' deploy/k8s/components/build/buildkit.yaml)
          command: [sh, -euc]
          args:
            - |
              printf '[registry."harbor-core:80"]\n  http = true\n' > /tmp/buildkitd.toml
              mkdir /tmp/ctx && tar xzf /ctx/ctx.tgz -C /tmp/ctx && cd /tmp/ctx
              b() {
                name=\$1 dir=\$2 file=\$3; shift 3
                buildctl-daemonless.sh build --progress=plain --frontend dockerfile.v0 --opt platform=linux/amd64 \\
                  --local context=\$dir --local dockerfile=\$(dirname \$file) --opt filename=\$(basename \$file) \\
                  ${push:+--output type=image,name=harbor-core:80/neurogirder/\$name$push} "\$@"
              }
$(sed 's/^/              /' <<<"$cmd")
          env:
            - {name: BUILDKITD_FLAGS, value: "--oci-worker-no-process-sandbox --config=/tmp/buildkitd.toml"}
            - {name: DOCKER_CONFIG, value: /secret}
            - {name: BUILDCTL_CONNECT_RETRIES_MAX, value: "60"}  # 10 s non bastano all'avvio di buildkitd
          securityContext:
            seccompProfile: {type: Unconfined}  # richiesti da BuildKit rootless (user namespace)
            appArmorProfile: {type: Unconfined}
          resources:
            requests: {cpu: "${BUILD_CPU_REQUEST:-$(( ${BUILD_CPU:-14} < 4 ? ${BUILD_CPU:-14} : 4 ))}", memory: 1Gi, ephemeral-storage: $disco_req}
            limits: {cpu: "${BUILD_CPU:-14}", memory: 16Gi}
          volumeMounts:
            - {name: stato, mountPath: /home/user/.local/share/buildkit}
            - {name: ctx, mountPath: /ctx, readOnly: true}
            - {name: push, mountPath: /secret, readOnly: true}
      volumes:
        - name: stato
          $stato
        - name: ctx
          configMap: {name: $ctx}
        - name: push
          secret: {secretName: harbor-push, defaultMode: 0440, optional: $opzionale}
YAML
    echo "log: kubectl -n $NS logs -f job/$job"
done
