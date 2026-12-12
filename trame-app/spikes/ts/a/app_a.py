"""Spike TS, opzione A: shell minima con trame-gwc (GirderProvider + login + file manager + search)."""
import os, sys
from trame.app import get_server
from trame.ui.html import DivLayout
from trame.widgets import html, gwc

server = get_server(client_type="vue3")
state = server.state
state.update({"logged": "", "logged_local": "", "loc": {"type": "root"}, "token_seen_by_server": "", "n_login_events": 0})
state.client_only("logged_local", "loc")
API = os.environ.get("GIRDER_API_BROWSER", "http://girder-dev:8080/api/v1")

@server.controller.trigger("report_token")
def report_token(tok):  # il token arriva al server solo se la pagina lo invia esplicitamente
    state.token_seen_by_server = f"len={len(tok)}" if tok else ""

with DivLayout(server) as layout:
    with gwc.GirderProvider(api_root=API, with_credentials=False, authenticate_with_credentials=False,
                            use_girder_authorization_header=False, ref="gp",
                            user_logged_in="logged = $event.user.login; logged_local = $event.user.login; trigger('report_token', [$event.token])", user_logged_out="logged = ''; logged_local = ''",
                            user_fetched="logged_local = $event.user ? $event.user.login : ''") as p:
        html.Div("{{ logged_local ? 'utente: ' + logged_local : 'anonimo' }}", id="who")
        html.Div("shared={{ logged }}", id="shared")
        html.Div("srvtok={{ token_seen_by_server }}", id="srvtok")
        html.Button("logout", id="lo", click=lambda: p.logout())
        gwc.GirderAuthentication(v_if="!logged_local")
        with html.Div(v_if="logged_local"):
            gwc.GirderSearch(select="loc = $event")
            gwc.GirderFileManager(location=("loc", {"type": "root"}), update_location="loc = $event",
                                  upload_enabled=True, new_folder_enabled=True, upload_multiple=False, upload_accept=".nii,.nii.gz")
server.start(port=int(os.environ.get("PORT", 8081)), host="0.0.0.0", open_browser=False, exec_mode="main")
