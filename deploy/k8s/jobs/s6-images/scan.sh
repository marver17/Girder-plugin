# S6, parte nel contenitore (eseguita dentro ogni immagine in uso): file che somigliano a segreti.
# Stampa solo percorsi e conteggi, mai il contenuto. Esce 2 se la scansione non e' riuscita (il Job risulta fallito):
# i soli errori tollerati sono i "Permission denied" (non root: i file leggibili solo da root non si esaminano).
# Uso in locale: sh scan.sh --selftest. SCAN_ROOT e KEY_DIRS cambiano le cartelle esaminate.
if [ "${1:-}" = --selftest ]; then
  d=$(mktemp -d) || exit 1
  trap 'rm -rf "$d"' EXIT
  : > "$d/id_rsa"
  printf -- '-----BEGIN RSA PRIVATE KEY-----\n' > "$d/k.pem"
  out=$(SCAN_ROOT="$d" KEY_DIRS="$d /nonexistent" sh "$0") || { echo "selftest FAIL: exit $?" >&2; exit 1; }
  case $out in
    *"secret-like file names: 1"*"files with a private key: 1"*) ;;
    *) echo "selftest FAIL" >&2; exit 1 ;;
  esac
  if SCAN_ROOT="$d/missing" KEY_DIRS="$d" sh "$0" >/dev/null 2>&1; then
    echo "selftest FAIL: a failed scan must exit non-zero" >&2; exit 1
  fi
  echo "selftest ok"
  exit 0
fi

# righe che non sono percorsi trovati ne' "Permission denied": la scansione non e' riuscita
errors() { printf '%s\n' "$1" | grep -v -e '^/' -e 'Permission denied' -e '^$'; }

found=$(find "${SCAN_ROOT:-/}" -xdev \( -path /proc -o -path /sys -o -path /dev \) -prune -o -type f \( -name .env \
  -o -name '.env.*' -o -name id_rsa -o -name id_ed25519 -o -name '*.key' -o -name .netrc -o -name .git-credentials \
  -o -name '*.kubeconfig' -o -name registry.json -o -name license.txt -o -name .license -o -name credentials \) \
  -print 2>&1)

dirs=
for x in ${KEY_DIRS:-/app /opt /home /srv /etc /root /workspace /usr/local}; do
  [ -d "$x" ] && dirs="$dirs $x"
done
[ -n "$dirs" ] || { echo "scan failed: no directory to search for keys" >&2; exit 2; }
# grep: 0 trovato, 1 niente, 2 file illeggibile (la riga di errore resta); oltre, e' stato interrotto
# shellcheck disable=SC2086
keyed=$(find $dirs -xdev -type f -size -64k -exec sh -c \
  'grep -l -e "-----BEGIN [A-Z ]*PRIVATE KEY-----" "$@"; s=$?; [ $s -le 2 ] || echo "grep exit $s"' sh {} + 2>&1)

bad=$(errors "$found"; errors "$keyed")
if [ -n "$bad" ]; then
  echo "scan failed:" >&2
  printf '%s\n' "$bad" | head -20 >&2
  exit 2
fi
names=$(printf '%s\n' "$found" | grep '^/' | grep -v -e 'Permission denied' -e '/site-packages/.*/tests\?/')
keys=$(printf '%s\n' "$keyed" | grep '^/' | grep -v -e 'Permission denied' -e '/site-packages/')
echo "secret-like file names: $(printf '%s' "$names" | grep -c .)"
printf '%s\n' "$names" | head -40
echo "files with a private key: $(printf '%s' "$keys" | grep -c .)"
printf '%s\n' "$keys" | head -40
