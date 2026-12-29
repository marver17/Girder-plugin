"""I2 (TLS) e I5 (NetworkPolicy), da un pod effimero con la policy di un worker pull. Stampa una riga JSON per prova;
esce 1 se una fallisce. Nessuna credenziale."""
import json
import socket
import ssl
import sys
import urllib.error
import urllib.request

HOST = "girder.neurogirder.internal"
results = []


def report(test, name, ok, detail):
    results.append(ok)
    print(json.dumps({"test": test, "check": name, "ok": ok, "detail": detail}), flush=True)


def get(url, context=None):
    try:
        with urllib.request.urlopen(url, timeout=10, context=context) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except urllib.error.URLError as e:
        return type(e.reason).__name__


def connect(host, port):
    ip = socket.gethostbyname(host)  # se il DNS manca l'errore e' un altro: il rifiuto e' della policy, non del nome
    try:
        with socket.create_connection((ip, port), timeout=5):
            return "open"
    except OSError as e:
        return type(e).__name__


url = f"https://{HOST}/api/v1/system/version"
status = get(url, ssl.create_default_context(cafile="/ca/ca.crt"))
report("I2", "https_with_ca", status == 200, status)
status = get(url, ssl.create_default_context())
report("I2", "https_without_ca", status == "SSLCertVerificationError", status)

report("I5", "control_ingress_443", connect(HOST, 443) == "open", connect(HOST, 443))
for service, port in (("mongodb", 27017), ("rabbitmq", 5672), ("redis", 6379), ("keycloak-db", 5432), ("girder", 8080)):
    state = connect(service, port)
    report("I5", f"{service}:{port}", state != "open", state)
sys.exit(0 if all(results) else 1)
