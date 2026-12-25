/**
 * logs.js – Sezione "Logs" dei pannelli: per l'ultimo job di ogni tool, il file in
 * derivatives/<tool>[-<variante>]/logs/ e il log del job. Tutto via REST con i permessi dell'utente:
 * senza READ sulla sessione o sui derivati non compare nulla.
 */

import $ from 'jquery';
import { restRequest } from '@girder/core/rest';
import { getCurrentUser } from '@girder/core/auth';

import { collectLogs, logsHtml } from './logsHtml';
import { TOOLS } from './tools/index';

// la pagina del job eredita lo scroll della pagina lasciata: dopo la navigazione, in cima
$(document).on('click', '.g-diadema-job-log', () => {
    window.addEventListener('hashchange', () => window.setTimeout(() => {
        window.scrollTo(0, 0);
        $('#g-app-body-container').scrollTop(0);
    }), { once: true });
});

const get = (url, data) => restRequest({ url, data, error: null });

async function collect(type, id) {
    const user = getCurrentUser();
    const entries = await collectLogs(get, type, id, user && { id: user.id, admin: user.get('admin') });
    const label = (e) => (TOOLS.find((t) => t.id === e.tool) || {}).label || e.tool;
    return entries.map((e) => ({ ...e, label: label(e) }));
}

/** Mette in testa a `$host` (sotto l'intestazione, se c'e') il comando "Logs"; l'elenco si legge al clic (e si rilegge a ogni riapertura). */
export function mountLogs($host, type, id) {
    const $box = $(`<div class="g-diadema-logs" style="margin-bottom:8px;">
        <button type="button" class="btn btn-link btn-xs g-diadema-logs-btn" aria-expanded="false"
                style="padding-left:0;"><i class="icon-doc-text"></i> Logs</button>
        <div class="g-diadema-logs-list" style="display:none;" role="status"></div></div>`);
    const $list = $box.find('.g-diadema-logs-list');
    $box.find('button').on('click', function () {
        const open = this.getAttribute('aria-expanded') !== 'true';
        this.setAttribute('aria-expanded', String(open));
        $list.toggle(open);
        if (!open) return;
        $list.html('<i class="icon-spin3 animate-spin"></i> Loading…');
        collect(type, id).then(
            (entries) => $list.html(logsHtml(entries)),
            () => $list.html('<span class="text-danger">Failed to load the logs.</span>'));
    });
    const $head = $host.children('.g-diadema-header');
    if ($head.length) $head.after($box);
    else $host.prepend($box);
}
