"""Toglie dai log i valori dei parametri che portano credenziali (bug #89).

I log di accesso di cherrypy e uvicorn scrivono l'URL intero: `/?girderToken=…` (ritorno dall'OAuth, anche come
Referer), `/notifications/me?token=…` (websocket del core), `code`/`state` del callback OAuth. Il filtro agisce
sulla creazione del record, così vale per ogni logger e handler del processo, anche quelli figli.
"""
import logging
import re

_NAMES = r"girderToken|token|access_token|id_token|refresh_token|apiKey|code|state|session_state|password"
# `key` solo se il valore non ha la forma di un nome di impostazione (`?key=core.brand_name` resta leggibile)
_PARAM = re.compile(rf"([?&](?:{_NAMES})=|[?&]key=(?![\w-]+\.[\w.-]+(?:[&\s\"']|$)))[^&\s\"']+", re.IGNORECASE)
_HINT = re.compile(r"(?:token|key|code|state|password)=", re.IGNORECASE)
_installed = False


def redact(text):
    return _PARAM.sub(r"\1[redacted]", text)


def install():
    global _installed
    if _installed:
        return
    previous = logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        record = previous(*args, **kwargs)
        # args uno per uno, senza formattare: il formatter di accesso di uvicorn spacchetta args
        if isinstance(record.msg, str) and _HINT.search(record.msg):
            if record.args:  # template con segnaposto: prima si formatta, poi si redige
                try:
                    record.msg, record.args = redact(record.getMessage()), ()
                except Exception:  # argomenti non formattabili: lo segnalerà logging stesso
                    pass
            else:
                record.msg = redact(record.msg)
        elif isinstance(record.args, tuple) and any(isinstance(a, str) and _HINT.search(a) for a in record.args):
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.args, dict) and any(isinstance(a, str) and _HINT.search(a)
                                                  for a in record.args.values()):
            record.args = {k: redact(a) if isinstance(a, str) else a for k, a in record.args.items()}
        return record

    logging.setLogRecordFactory(factory)
    _installed = True
