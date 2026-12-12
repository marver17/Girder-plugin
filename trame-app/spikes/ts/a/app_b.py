"""Spike TS, opzione B: shell con Vuetify 3 scritta da noi + GirderRepo lato server.
Stato per client: variabili client_only + risposte dei trigger (consegnate solo a chi chiama).
Lato server: solo sessions[sid] -> GirderRepo (il token non esce mai dal processo)."""
import os, sys, secrets, asyncio
sys.path.insert(0, "/spike/b")
import girder_repo as g
from trame.app import get_server
from trame.ui.vuetify3 import SinglePageLayout
from trame.widgets import vuetify3 as v3, html

API = os.environ.get("GIRDER_API", "http://girder-dev:8080/api/v1")
server = get_server(client_type="vue3"); state, ctrl = server.state, server.controller
state.update({"sid": "", "who": "", "err": "", "rows": [], "total": 0, "crumbs": [], "q": ""})
state.client_only("sid", "who", "err", "rows", "total", "crumbs", "q")  # niente broadcast: la risposta arriva via trigger
SESS: dict[str, g.GirderRepo] = {}

def _repo(sid):
    r = SESS.get(sid)
    if r is None: raise g.SessioneScaduta("sid")
    return r

def _wrap(fn):
    async def inner(*a):
        try: return {"ok": await asyncio.to_thread(fn, *a)}
        except g.SessioneScaduta: return {"err": "sessione scaduta", "relogin": True}
        except g.GirderError as e: return {"err": type(e).__name__}
    return inner

@ctrl.trigger("login")
async def login(sid, user, pw):
    def f():
        tok, _ = g.login(API, user, pw)
        old = SESS.pop(sid, None)
        if old: old.close()
        new = secrets.token_urlsafe(24)  # sid nuovo a ogni login (niente session fixation)
        SESS[new] = g.GirderRepo(API, tok); return {"user": SESS[new].me()["login"], "sid": new}
    return await _wrap(f)()
@ctrl.trigger("logout")
async def logout(sid):
    r = SESS.pop(sid, None)
    if r: await asyncio.to_thread(r.logout)
@ctrl.trigger("ls")
async def ls(sid, ptype, pid, page, size):
    def f():
        r = _repo(sid); r.me()  # token revocato = Girder risponde 200 anonimo: controllo esplicito
        if ptype == "root": p = r.collections(size, (page - 1) * size)
        elif ptype == "item": return {"rows": [{"id": f["_id"], "name": f["name"], "type": "file", "size": f["size"]} for f in r.item_files(pid)], "total": 1}
        else: p = r.folders(pid, ptype, size, (page - 1) * size) if ptype != "folder" or True else None
        rows = [{"id": x["_id"], "name": x["name"], "type": ptype if ptype == "root" else "folder", "size": x.get("size")} for x in p.items]
        if ptype in ("folder",):  # in una cartella anche gli item (semplificazione: prima cartelle poi item solo se nessuna sottocartella)
            if not rows:
                it = r.items(pid, size, (page - 1) * size); p = it
                rows = [{"id": x["_id"], "name": x["name"], "type": "item", "size": x["size"]} for x in it.items]
        return {"rows": rows, "total": p.totale or 0}
    return await _wrap(f)()
@ctrl.trigger("dbg_revoke")  # SOLO spike: revoca il token lato Girder senza toccare SESS
async def dbg_revoke(sid): SESS[sid]._gc.delete("token/session")
@ctrl.trigger("find")
async def find(sid, q): return await _wrap(lambda: _repo(sid).search(q, ("item", "folder"), "prefix", 10))()

with SinglePageLayout(server) as layout:
    layout.title.set_text("shell B")
    with layout.content:
        with v3.VContainer():
            html.Div("{{ who ? 'utente: ' + who : 'anonimo' }}", id="who")
            html.Div("err={{ err }}", id="err")
            with html.Div(v_if="!who"):
                v3.VTextField(v_model=("u", ""), label="login", id="u")
                v3.VTextField(v_model=("p", ""), label="password", type="password", id="p")
                v3.VBtn("login", id="go", click="""trigger('login', [sid, u, p]).then(r => { p=''; if (r.ok) { who = r.ok.user; sid = r.ok.sid; err=''; trigger('ls', [sid,'root','',1,10]).then(x => {rows=x.ok.rows; total=x.ok.total; crumbs=[{t:'root',id:'',n:'/'}]}) } else err = r.err })""")
            with html.Div(v_else=True):
                v3.VBtn("logout", id="lo", click="trigger('logout',[sid]).then(()=>{who='';sid='';rows=[]})")
                html.Div("{{ crumbs.map(c => c.n).join('/') }}", id="crumbs")

                v3.VTextField(v_model=("q", ""), label="cerca", id="q")
                v3.VBtn("cerca", id="find", click="trigger('find',[sid,q]).then(r => err = r.err || ('trovati ' + r.ok.item.length + ' item, ' + r.ok.folder.length + ' cartelle'))")
                v3.VBtn("revoca", id="rv", click="trigger('dbg_revoke',[sid])")
                with v3.VDataTableServer(
                    items=("rows", []), items_length=("total", 0), items_per_page=10, id="tbl",
                    headers=("[{title:'nome',key:'name'},{title:'tipo',key:'type'},{title:'size',key:'size'}]",),
                    update_page=("trigger('ls',[sid, crumbs[crumbs.length-1].t, crumbs[crumbs.length-1].id, $event, 10]).then(x => { if (x.relogin) {who=''; sid=''} else {rows=x.ok.rows; total=x.ok.total} })"),
                ):
                    with v3.Template(raw_attrs=['v-slot:item.name="{ item }"']):
                        html.A("{{ (item.raw || item).name }}", classes="rowlink", style="cursor:pointer", click="""{ const c = (item.raw || item); const t = c.type; if (t !== 'file') { crumbs = [...crumbs, {t: t==='root'?'collection':t, id: c.id, n: c.name}]; trigger('ls',[sid, t==='root'?'collection':t, c.id, 1, 10]).then(x => { if (x.relogin) {who=''; sid=''} else {rows=x.ok.rows; total=x.ok.total} }) } }""")
server.start(port=int(os.environ.get("PORT", 8082)), host="0.0.0.0", open_browser=False, exec_mode="main")
