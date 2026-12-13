"""Layout Vuetify 3 della shell: solo presentazione. I dati utente stanno in chiavi client_only
e arrivano come ritorno dei trigger (shell_rpc / shell_login / shell_download)."""
from trame.ui.vuetify3 import SinglePageLayout
from trame.widgets import html
from trame.widgets import vuetify3 as v3

# caricamento di una pagina della posizione corrente (ultima briciola); {p} = espressione della pagina
LS = ("busy = true; trigger('shell_rpc', ['ls', sid, crumbs[crumbs.length - 1].ptype, crumbs[crumbs.length - 1].id, {p}, page_size])"
      ".then(r => { busy = false; if (r.ok) { rows = r.ok.rows; total = r.ok.total; page = {p}; err = '' } else { fail(r) } })")
# errore: relogin = sessione scaduta, si torna al login
RESET = "sid = ''; who = ''; rows = []; crumbs = []; detail = null; hits = []; groups = []; acl = null; dialog = false"
FAIL = "err = r.msg; if (r.relogin) { " + RESET + " }"
APRI = "busy = true; trigger('shell_rpc', ['detail', sid, {i}]).then(r => { busy = false; if (r.ok) { detail = r.ok; dialog = true; err = '' } else { fail(r) } })"
SCARICA = ("trigger('shell_download', [sid, detail.id]).then(r => { if (!r.ok) { fail(r); return } "
           "const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([r.ok])); "
           "a.download = detail.name; a.click(); URL.revokeObjectURL(a.href) })")
# scheda Account: gruppi con membri e permessi della posizione corrente (assenti alla radice)
ACCOUNT = ("busy = true; acl = null; trigger('shell_rpc', ['groups', sid]).then(r => { if (r.ok) { groups = r.ok.groups } else { fail(r) } }); "
           "if (crumbs.length > 1) { trigger('shell_rpc', ['access', sid, crumbs[crumbs.length - 1].ptype, crumbs[crumbs.length - 1].id])"
           ".then(r => { busy = false; if (r.ok) { acl = r.ok } else { fail(r) } }) } else { busy = false }")
IMPOSTA = ("trigger('shell_rpc', ['set_access', sid, crumbs[crumbs.length - 1].ptype, crumbs[crumbs.length - 1].id, u.id, $event])"
           ".then(r => { if (r.ok) { err = ''; " + ACCOUNT + " } else { fail(r) } })")


def _js(s):
    return s.replace("fail(r)", FAIL) if "fail(r)" in s else s


# login (invio del form o clic su Accedi: VBtn di Vuetify 3.3 è reso type="button" e non invia il form)
LOGIN = _js("busy = true; trigger('shell_login', [login_user, login_pw]).then(r => { busy = false; "
            "if (r.ok) { sid = r.ok.sid; who = r.ok.user.name || r.ok.user.login; err = ''; "
            "crumbs = [{ptype: 'root', id: '', name: 'Collection'}]; " + LS.replace("{p}", "1") + " } else { fail(r) } }); login_pw = ''")


def build_ui(server):
    with SinglePageLayout(server) as ui:
        ui.title.set_text("DIADEMA - dati")
        with ui.toolbar:
            v3.VSpacer()
            html.Span("{{ who }}", v_if="sid", classes="mr-2")
            v3.VBtn(
                "Esci", v_if="sid", prepend_icon="mdi-logout", aria_label="Esci dalla sessione",
                click="trigger('shell_rpc', ['logout', sid]); " + RESET + "; err = ''",
            )
        with ui.content:
            with v3.VContainer():
                v3.VProgressLinear(v_if="busy", indeterminate=True)
                v3.VAlert(v_if="err", text=("err",), type="error", closable=True, click_close="err = ''")
                # --- login (la password resta solo nel campo e viene svuotata subito) ---
                with v3.VForm(
                    v_if="!sid", submit_prevent=True, classes="mx-auto", style="max-width: 400px", submit=LOGIN,
                ):
                    v3.VTextField(v_model=("login_user",), label="Utente Girder", autocomplete="username")
                    v3.VTextField(v_model=("login_pw",), label="Password", type="password", autocomplete="current-password")
                    v3.VBtn("Accedi", color="primary", block=True, click=LOGIN)
                # --- repository ---
                with html.Div(v_if="sid"):
                    with v3.VTabs(v_model=("tab",)):
                        v3.VTab("Sfoglia", value="browse")
                        v3.VTab("Ricerca BIDS", value="search")
                        v3.VTab("Account", value="account", click=_js(ACCOUNT))
                    with html.Div(v_if="tab === 'browse'"):
                        with v3.VBreadcrumbs(items=("crumbs",), classes="px-0"):
                            with v3.Template(v_slot_item="{ item, index }"):
                                v3.VBreadcrumbsItem(
                                    "{{ item.name }}", href="#", aria_label=("`Vai a ${item.name}`",),
                                    click=_js("crumbs = crumbs.slice(0, index + 1); " + LS.replace("{p}", "1")),
                                )
                        with v3.VList(density="compact"):
                            with v3.VListItem(
                                v_for="row in rows", key="row.id", title=("row.name",),
                                prepend_icon=("row.kind === 'item' ? 'mdi-file' : 'mdi-folder'",),
                                click=_js("if (row.kind === 'item') { " + APRI.replace("{i}", "row.id") + " } else { crumbs = [...crumbs, {ptype: row.kind, id: row.id, name: row.name}]; " + LS.replace("{p}", "1") + " }"),
                            ):
                                with v3.Template(v_slot_append=True):
                                    v3.VChip("sub", v_if="row.name.startsWith('sub-')", size="small", color="primary")
                                    v3.VChip("ses", v_if="row.name.startsWith('ses-')", size="small", color="secondary")
                        v3.VPagination(
                            v_if="total > page_size", model_value=("page",), length=("Math.ceil(total / page_size)",),
                            update_modelValue=_js(LS.replace("{p}", "$event")),
                        )
                        html.Div("Nessun elemento", v_if="!rows.length && !busy", classes="text-medium-emphasis")
                    with html.Div(v_if="tab === 'search'"):
                        v3.VTextField(v_model=("q.subject",), label="Soggetto (es. 01)")
                        v3.VTextField(v_model=("q.session",), label="Sessione (es. 01)")
                        v3.VTextField(v_model=("q.modality",), label="Modalità (es. T1w)")
                        v3.VBtn(
                            "Cerca", color="primary", disabled=("crumbs.length < 2",),
                            click=_js("busy = true; trigger('shell_rpc', ['search', sid, crumbs[crumbs.length - 1].id, crumbs[crumbs.length - 1].ptype, "
                                      "q.subject || null, q.session || null, q.modality || null]).then(r => { busy = false; "
                                      "if (r.ok) { hits = r.ok.hits; err = '' } else { fail(r) } })"),
                        )
                        html.Div("Apri prima una collection o una cartella dalla scheda Sfoglia.", v_if="crumbs.length < 2", classes="text-caption")
                        with v3.VList(density="compact"):
                            v3.VListItem(
                                v_for="h in hits", key="h.item_id", title=("h.name",), prepend_icon="mdi-file",
                                click=_js(APRI.replace("{i}", "h.item_id")),
                            )
                    with html.Div(v_if="tab === 'account'"):
                        html.Div("Gruppi", classes="text-subtitle-1")
                        with v3.VList(density="compact"):
                            v3.VListItem(
                                v_for="g in groups", key="g.id", title=("g.name",),
                                subtitle=("g.members.join(', ') || 'nessun membro'",), prepend_icon="mdi-account-group",
                            )
                        html.Div("Permessi della posizione corrente", classes="text-subtitle-1 mt-4")
                        html.Div("Apri una collection o una cartella dalla scheda Sfoglia.", v_if="!acl", classes="text-caption")
                        with v3.VList(v_if="acl", density="compact"):
                            with v3.VListItem(v_for="u in acl.users", key="u.id", title=("u.login",), prepend_icon="mdi-account"):
                                with v3.Template(v_slot_append=True):
                                    # modifica: decide Girder (403 = "Non hai i permessi")
                                    v3.VSelect(
                                        model_value=("u.level",), items=("[{title: 'Lettura', value: 0}, {title: 'Scrittura', value: 1}, {title: 'Admin', value: 2}]",),
                                        label="Livello", density="compact", hide_details=True, style="width: 150px",
                                        update_modelValue=_js(IMPOSTA),
                                    )
                            v3.VListItem(v_for="x in acl.groups", key="x.id", title=("x.name",), subtitle=("`livello ${x.level}`",), prepend_icon="mdi-account-group")
        # --- fine repository ---
        # --- scheda item ---
        with v3.VDialog(v_model=("dialog",), max_width=600):
            with v3.VCard(v_if="detail", title=("detail.name",)):
                with v3.VCardText():
                    html.Div("Soggetto: {{ detail.bids.subject }} · Sessione: {{ detail.bids.session }} · Modalità: {{ detail.bids.modality }}")
                    html.Pre("{{ JSON.stringify(detail.meta, null, 2) }}", classes="text-caption")
                with v3.VCardActions():
                    v3.VBtn("Scarica", prepend_icon="mdi-download", click=_js(SCARICA))
                    v3.VBtn("Chiudi", click="dialog = false")
    return ui
