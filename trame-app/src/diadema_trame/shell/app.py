"""Shell DIADEMA (T1): repository di dati medici su Girder. Processo leggero, senza VTK/Slicer.

Lo stato di trame e' condiviso tra tutti i client del processo: ogni dato utente sta solo nelle chiavi
client_only (mai inviate al server) o nel ritorno dei trigger; il registro e' l'unico posto lato server.
"""
import asyncio
import logging
import os
from pathlib import Path

from trame.app import get_server

from ..data.sessions import SessionRegistry
from .handlers import ShellHandlers
from .ui import build_ui

# operazioni esposte al client (login e download hanno trigger propri)
INATTIVITA_S = 30 * 60  # sessioni senza richieste da 30 minuti: logout e cache cancellata
OPS = ("ls", "detail", "search", "logout", "groups", "access", "set_access")
MESSAGGI = {
    "PermessoNegato": "Non hai i permessi",
    "ValoreNonValido": "Valore non valido",
    "NonTrovato": "Elemento non trovato",
    "LivelloProprioRidotto": "Non puoi ridurre il tuo livello",
    "SessioneScaduta": "Sessione scaduta: accedi di nuovo",
    "RicercaTroppoAmpia": "Ricerca troppo ampia: restringi la cartella",
    "ReteNonRaggiungibile": "Server non raggiungibile",
}


class ShellApp:
    # dati per-utente: dichiarati client_only, quindi assenti dallo stato condiviso del server
    CLIENT_ONLY = ("sid", "who", "err", "rows", "total", "crumbs", "detail", "hits", "q",
                   "login_user", "login_pw", "page", "busy", "tab", "dialog", "groups", "acl")
    PAGE_SIZE = 25
    INTERVALLO_S = 60

    def __init__(self, server, *, api_url, cache_root, max_cache_bytes):
        self.server = server
        self.registry = SessionRegistry(api_url, Path(cache_root), max_cache_bytes=max_cache_bytes)
        self.handlers = ShellHandlers(self.registry)
        state = server.state
        state.client_only(*self.CLIENT_ONLY)
        state.update({
            "sid": "", "who": "", "err": "", "rows": [], "total": 0, "crumbs": [], "detail": None,
            "hits": [], "q": {"subject": "", "session": "", "modality": ""}, "login_user": "",
            "login_pw": "", "page": 1, "busy": False, "tab": "browse", "dialog": False, "groups": [], "acl": None,
        })
        # condiviso e non sensibile: solo costanti di interfaccia
        state.page_size = self.PAGE_SIZE
        trigger = server.controller.trigger
        trigger("shell_rpc")(self.rpc)
        trigger("shell_login")(self.login)
        trigger("shell_download")(self.download)
        build_ui(server)
        # il task parte con il server (il ciclo asyncio esiste gia'); all'uscita si annulla e si chiudono le sessioni
        self._pulizia = None
        server.controller.on_server_ready.add(self._avvia_pulizia)
        server.controller.on_server_exited.add(self._ferma)

    @staticmethod
    def _msg(res):
        """Aggiunge il testo italiano all'errore; i dati non vengono mai conservati."""
        if "err" in res:
            res = {**res, "msg": MESSAGGI.get(res["err"], "Operazione non riuscita")}
        return res

    async def login(self, user, password):
        return self._msg(await asyncio.to_thread(self.handlers.login, user, password))

    async def rpc(self, op, sid, *args):
        if op not in OPS:
            return {"err": "OperazioneNonValida", "msg": "Operazione non riuscita"}
        return self._msg(await asyncio.to_thread(getattr(self.handlers, op), sid, *args))

    async def download(self, sid, item_id):
        """Ritorna i byte del file al solo chiamante (non restano in memoria lato server)."""
        def _leggi():
            r = self.handlers.download(sid, item_id)
            return r if "err" in r else {"ok": Path(r["ok"]).read_bytes()}
        return self._msg(await asyncio.to_thread(_leggi))

    def _avvia_pulizia(self, **_):
        self._pulizia = asyncio.ensure_future(self._pulisci_inattive())

    def _ferma(self, **_):
        if self._pulizia:
            self._pulizia.cancel()
        self.registry.close_idle(-1)  # -1: tutte le sessioni, anche appena usate

    async def _pulisci_inattive(self):
        while True:
            await asyncio.sleep(self.INTERVALLO_S)
            try:
                await asyncio.to_thread(self.registry.close_idle, INATTIVITA_S)
            except Exception as e:  # noqa: BLE001 - il task non deve morire; si logga solo il tipo
                logging.getLogger(__name__).warning("pulizia sessioni fallita: %s", type(e).__name__)


def create_app(server=None, *, api_url, cache_root=None, max_cache_bytes=2 * 1024**3):
    server = server or get_server(client_type="vue3")
    cache_root = cache_root or Path(os.environ.get("DIADEMA_CACHE", "/tmp/diadema-shell-cache"))
    return ShellApp(server, api_url=api_url, cache_root=cache_root, max_cache_bytes=max_cache_bytes)


def main():
    server = get_server(client_type="vue3")
    server.cli.add_argument("--api-url", default=os.environ.get("GIRDER_API_URL", "http://localhost:8080/api/v1"))
    server.cli.add_argument("--cache-root", default=None, help="cartella cache per-utente (default /tmp/diadema-shell-cache)")
    server.cli.add_argument("--max-cache-mb", type=int, default=2048)
    args, _ = server.cli.parse_known_args()
    create_app(server, api_url=args.api_url, cache_root=args.cache_root, max_cache_bytes=args.max_cache_mb * 1024**2)
    server.start()


if __name__ == "__main__":
    main()
