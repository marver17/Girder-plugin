#!/usr/bin/env bash
# Esporta un commit verso il repository pubblico: solo i percorsi di include.txt, senza storia.
# Uso: tools/publish/export.sh --init <clone nuovo del repository pubblico>   (una volta sola)
#      tools/publish/export.sh <cartella di destinazione> [commit]           (default: HEAD)
# L'albero va prima in una cartella temporanea: la destinazione cambia solo se scan.sh passa.
# Il contenuto della destinazione (tranne .git) viene SOSTITUITO: se non è vuota serve il marcatore di --init.
set -euo pipefail
die() { echo "ERRORE: $*" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
root=$(realpath "$(git -C "$here" rev-parse --show-toplevel)")
init=0; [ "${1:-}" != --init ] || { init=1; shift; }
dest=$(realpath -m -- "${1:?cartella di destinazione}")
rev=${2:-HEAD}

[ "$dest" != / ] && [ "$dest" != "$(realpath "$HOME")" ] || die "destinazione non ammessa: $dest"
[[ $dest/ != "$root"/* && $root/ != "$dest"/* ]] || die "$dest è, contiene o sta dentro il repository di sviluppo"
if [ "$init" = 1 ]; then
  [ -d "$dest/.git" ] || die "$dest non è un clone git"
  touch "$dest/.git/publish-target"
  echo "$dest segnato come destinazione di pubblicazione"
  exit 0
fi
[ ! -e "$dest" ] || [ -z "$(ls -A "$dest")" ] || [ -f "$dest/.git/publish-target" ] \
  || die "$dest non è vuota e non ha .git/publish-target (su un clone nuovo: $0 --init $dest)"

[ -f "$here/include.txt" ] || die "manca include.txt"
mapfile -t paths < <(sed 's/\r$//' "$here/include.txt" | grep -vE '^\s*(#|$)')
[ "${#paths[@]}" -gt 0 ] || die "include.txt è vuoto"
[ -z "$(git -C "$root" status --porcelain -- "${paths[@]}")" ] \
  || echo "AVVISO: modifiche non committate sui percorsi esportati: si esporta $rev, senza di esse"

tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/tree"
git -C "$root" archive --format=tar "$rev" -- "${paths[@]}" | tar -x -C "$tmp/tree"
# Escluso anche dentro i percorsi pubblicati: overlay dei cluster veri (li ignora già git).
[ ! -d "$tmp/tree/deploy/k8s/overlays" ] || find "$tmp/tree/deploy/k8s/overlays" -mindepth 1 -maxdepth 1 -type d \
  ! -name example ! -name minikube -exec rm -rf {} +
# Le variabili SCAN_* servono solo al selftest: un export usa sempre le liste vere.
env -u SCAN_PATTERNS -u SCAN_ALLOW "$here/scan.sh" "$tmp/tree" || die "scan non superato: $dest non è stata toccata"

mkdir -p "$dest"
# Svuota la destinazione tenendo .git: i file tolti dall'elenco spariscono anche dal pubblico.
find "$dest" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
cp -a "$tmp/tree/." "$dest/"
echo "esportato $(git -C "$root" rev-parse --short "$rev") in $dest ($(find "$dest" -type f ! -path '*/.git/*' | wc -l) file)"
