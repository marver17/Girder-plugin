#!/usr/bin/env bash
# Controlla un albero da pubblicare. Esce 1 se trova qualcosa da guardare.
# Uso: scan.sh <cartella> | scan.sh --selftest
# Parole riservate (nomi dell'istituto, del cluster, domini interni, IP): patterns.local, una regex (ERE, senza
# distinzione di maiuscole) per riga, ignorato da git e mai pubblicato.
# Eccezioni: allow.txt, regex che devono coprire la riga intera (grep -x).
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
self=$here/$(basename "$0")

selftest() {
  local t fail=0 a e
  t=$(mktemp -d); trap "rm -rf '$t'" EXIT
  e=.env
  printf '# commento\r\nZetaLab\r\n-interno\r\nultima-riga' > "$t/pat"   # CRLF, trattino, senza newline finale
  printf '^maintainer: me@dominio\\.it$\n' > "$t/allow"
  run() { SCAN_PATTERNS=$t/pat SCAN_ALLOW=$t/allow "$self" "$t/d" > "$t/out" 2>&1; }
  new() { rm -rf "$t/d"; mkdir -p "$(dirname "$t/d/$1")"; printf '%s\n' "$2" > "$t/d/$1"; }
  pos() { new "$1" "$2"; if run; then echo "FALLITO (non segnalato): $1 -> $2"; fail=1; fi; }
  neg() { new "$1" "$2"; if ! run; then echo "FALLITO (falso positivo): $2"; cat "$t/out"; fail=1; fi; }
  # Le esclusioni non devono dipendere dal percorso o dal resto della riga.
  a=deploy/testing/plugin_tests/version-sha@example.txt
  pos "$a" 'host 93.184.216.34 version sha test @'
  pos "$a" 'ADMIN_PASSWORD=Zq8kLm2pRt5vWx9y # example'
  pos a.json '{"password": "Zq8kLm2pRt5vWx9y"}'
  pos a.sh "export Api_Key='Zq8kLm2pRt5vWx9y'"
  pos a "t ghp_$(printf 'a%.0s' {1..36})"
  pos a "github_pat_$(printf 'b%.0s' {1..40})"
  pos a 'AKIAABCDEFGHIJKLMNOP'
  pos a '-----BEGIN PGP PRIVATE KEY BLOCK-----'
  pos a 'amqp://girder:S3gretissima@host:5672//'
  pos a 'scrivere a persona@dominio.it'
  pos a 'maintainer: me@dominio.it, altro@dominio.it'
  pos a 'server zetalab'
  pos a 'x.-interno.y'
  pos a 'ULTIMA-RIGA'
  pos a 'vedi CLAUDE.md'
  pos a '[note](docs/Mancante_X.md)'
  for a in x.pem x.key x.p12 x.pfx x.crt x.der x.jks "$e" "$e.prod" kubeconfig license.txt; do pos "$a" 'x'; done
  # SIGPIPE: molti riscontri non devono sparire.
  rm -rf "$t/d"; mkdir "$t/d"; yes 'ip 93.184.216.34' | head -n 200000 > "$t/d/a"
  run && { echo "FALLITO: molti riscontri persi"; fail=1; }
  neg a 'ip 192.0.2.10 e 203.0.113.7, 10.0.0.1. Versione 1.2.3.4.5'
  neg a 'PASSWORD=<la-tua-password-segreta> token: ${API_TOKEN_DAL_FILE}'
  neg a 'secretKeyRef: {name: girder-secrets, key: password}'
  neg a 'mongodb://girder:$mongo@mongodb:27017 amqp://${U}:${P}@rabbit'
  neg a 'maintainer: me@dominio.it'
  neg "$e.example" 'PASSWORD=changeme'
  neg docs/a.md '[qui](a.md) e [li](../docs/a.md)'
  new a x; printf 'ok\n(rotta\n' > "$t/pat"; run && { echo "FALLITO: regex non valida accettata"; fail=1; }
  [ "$fail" = 0 ] && echo "selftest: ok"
  return "$fail"
}
[ "${1:-}" != --selftest ] || { selftest; exit; }

dir=${1:?cartella da controllare}
patterns=${SCAN_PATTERNS:-$here/patterns.local}
allow=${SCAN_ALLOW:-$here/allow.txt}
cd "$dir" || exit 1
found=0

# search <opzioni grep...>: tutti i riscontri come percorso:riga:valore (-o), senza troncare.
search() {
  local rc=0
  grep -rHnIo --exclude-dir=.git "$@" . || rc=$?
  [ "$rc" -le 1 ] || { echo "ERRORE: grep fallito ($*)" >&2; return 2; }
}
# Righe coperte da allow.txt (percorso:riga), calcolate una volta sola.
ok=""
if [ -s "$allow" ]; then ok=$(search -x -E -f <(grep -vE '^(#|$)' "$allow")) || exit 1; ok=$(cut -d: -f1,2 <<<"$ok"); fi
not_allowed() { awk -F: 'NR==FNR { a[$1 FS $2]; next } !(($1 FS $2) in a)' <(printf '%s\n' "$ok") -; }
show() { # $1 titolo, $2 riscontri (si tronca solo la stampa)
  local n
  echo "== $1"; head -n 20 <<<"$2" | cut -c1-200
  n=$(wc -l <<<"$2"); [ "$n" -le 20 ] || echo "   ... altri $((n - 20))"
  found=1
}
# report <titolo> <esclusione sul solo valore trovato> <opzioni grep...>
report() {
  local title=$1 ex=$2 hits; shift 2
  hits=$(search "$@") || exit 1
  [ -z "$ex" ] || hits=$(grep -vE "^[^:]*:[0-9]+:($ex)" <<<"$hits")
  [ -n "$hits" ] || return 0
  hits=$(not_allowed <<<"$hits" | sed 's|^\./||')
  [ -z "$hits" ] || show "$title" "$hits"
}

report "chiavi private" '' -E -e '-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----'
report "IPv4 non privati" '(127|10|255|169\.254|192\.168|192\.0\.2|198\.51\.100|203\.0\.113)\..*|172\.(1[6-9]|2[0-9]|3[01])\..*|(0\.0\.0\.0|8\.8\.8\.8|1\.1\.1\.1)$' \
  -P -e '(?<![\d.])(\d{1,3}\.){3}\d{1,3}(?!\.?\d)'
report "assegnazioni di segreti" '[^:=]*[:=].*([Ee]xample|EXAMPLE|[Cc]hange-?[Mm]e|CHANGE-?ME|[Tt]est|[Ff]ake|[Dd]ummy|xxxx|REPLACE|secretKeyRef).*' \
  -i -E -e "(password|passwd|secret|token|api[_-]?key)[\"']?[[:space:]]*[:=][[:space:]]*[\"']?[A-Za-z0-9+/_-]{16,}"
report "token GitHub o AWS" '' -E -e 'gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}'
# Escluse le credenziali fatte di variabili o segnaposto.
report "credenziali in URL" '://([$<{].*|[^:]*:[$<{].*)' -E -e "://[^/@[:space:]\"']+:[^/@[:space:]\"']+@"
report "email" 'noreply@.*|.*\.(us|gov|test|invalid|example)$|.*[@.]example\.(org|com)$|.*@(girder|kitware)\..*|.*users\.noreply.*' \
  -E -e '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}'

# Nomi di file che non si pubblicano.
out=$(find . -name .git -prune -o \( -iname '*.pem' -o -iname '*.key' -o -iname '*.p12' -o -iname '*.pfx' \
  -o -iname '*.crt' -o -iname '*.der' -o -iname '*.jks' -o -name '.env*' ! -name '.env.example' \
  -o -iname '*kubeconfig*' -o -name license.txt -o -name freesurfer_license.txt \) -print | sort)
[ -z "$out" ] || show "file sensibili" "$out"

if [ -f "$patterns" ]; then
  i=0
  while IFS= read -r p || [ -n "$p" ]; do
    i=$((i + 1)); p=${p%$'\r'}
    [[ -z $p || $p == \#* ]] && continue
    grep -qE -e "$p" </dev/null; [ $? -le 1 ] || { echo "ERRORE: regex non valida in patterns.local, riga $i"; exit 1; }
    # Si stampa solo dove, non la parola: l'uscita può finire in un log.
    hits=$(search -i -E -e "$p") || exit 1
    names=$(find . -name .git -prune -o -print | grep -iE -e "$p")
    out=$(printf '%s\n%s\n' "$(cut -d: -f1,2 <<<"$hits")" "$names" | sed '/^$/d; s|^\./||' | sort -u)
    [ -z "$out" ] || show "parola riservata (patterns.local riga $i)" "$out"
  done < "$patterns"
else
  echo "AVVISO: manca tools/publish/patterns.local (nomi dell'istituto, del cluster, IP): non controllati"; found=1
fi

# Rimandi a file .md che nell'albero non ci sono. Con un percorso: dalla radice o dalla cartella del file;
# nome nudo: basta che un file con quel nome esista.
refs=$(search -P -e '[A-Za-z0-9_./-]*[A-Za-z0-9_-]\.md(?![A-Za-z0-9_])') || exit 1
names=$(find . -name .git -prune -o -type f -name '*.md' -printf '%f\n' | sort -u)
out=""
while IFS=: read -r f n ref; do
  [[ -n $f && $ref != //* ]] || continue
  if [[ $ref == */* ]]; then
    [ -e "./${ref#/}" ] || [ -e "$(dirname "$f")/$ref" ] && continue
    # La nav di MkDocs è relativa a docs_dir.
    [[ $f == */mkdocs.yml && -e "$(dirname "$f")/content/$ref" ]] && continue
  else
    grep -qxF -e "$ref" <<<"$names" && continue
  fi
  out+="${f#./}:$n -> $ref"$'\n'
done < <(not_allowed <<<"$refs")
[ -z "$out" ] || show "rimandi a documenti non pubblicati" "${out%$'\n'}"

# Solo avviso: binari e immagini vanno guardati a mano.
bin=$(find . -name .git -prune -o -type f -size +0 -print0 | xargs -0 -r grep -LI -e '' | sed 's|^\./||' | sort)
[ -z "$bin" ] || { echo "AVVISO: binari e immagini da guardare a mano ($(wc -l <<<"$bin")):"; echo "$bin"; }

[ "$found" = 0 ] && echo "scan: nulla da segnalare"
exit "$found"
