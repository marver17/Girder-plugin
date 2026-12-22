/**
 * panelMode.js – Comparsa dei pannelli DIADEMA per livello BIDS (impostazione admin
 * `diadema.panel_modes`) e abilitazione al lancio (`can_launch` per l'utente corrente).
 *
 * Il permesso vero lo controlla il server: qui si nascondono solo i comandi inutili.
 */

import $ from 'jquery';
import events from '@girder/core/events';
import { restRequest } from '@girder/core/rest';

let _config = null;
events.on('g:login', () => { _config = null; });  // utente diverso, can_launch diverso

// Stessi default del server (settings.py): usati solo se widget_settings non risponde.
const DEFAULT_MODES = { dataset: 'open', subject: 'collapsed', session: 'collapsed', item: 'hidden' };

/** Da chiamare dopo che l'admin salva: la pagina usa subito i modi nuovi. */
export function resetUiConfig() {
    _config = null;
}

/** {modes: {dataset|subject|session|item: 'open'|'collapsed'|'hidden'}, canLaunch} letto una volta. */
export function uiConfig() {
    if (!_config) {
        _config = restRequest({ url: 'diadema_pipeline/widget_settings', error: null }).then(
            (r) => ({ modes: r['diadema.panel_modes'] || DEFAULT_MODES, canLaunch: r.can_launch !== false }),
            // errore (anonimo, rete, 500): non resta in cache; il permesso lo decide comunque il server
            () => {
                _config = null;
                return $.Deferred().resolve({ modes: DEFAULT_MODES, canLaunch: true });
            }
        );
    }
    return _config;
}

export function modeFor(cfg, level) {
    return cfg.modes[level] || DEFAULT_MODES[level] || 'open';
}

let _styled = false;
function _ensureStyle() {
    if (_styled) return;
    _styled = true;
    $('<style>').text(`
        .g-diadema-collapsed > :not(.g-diadema-header):not(.panel-heading) { display: none !important; }
        .g-diadema-collapsible > .g-diadema-header, .g-diadema-collapsible > .panel-heading { cursor: pointer; }
        .g-diadema-summary { margin-left: 8px; }
        .g-diadema-panel:not(.g-diadema-collapsed) .g-diadema-summary { display: none; }
    `).appendTo('head');
}

/** Chiude il pannello sull'intestazione; un clic sull'intestazione lo apre o lo richiude. */
export function makeCollapsible($panel) {
    _ensureStyle();
    const $head = $panel.children('.g-diadema-header, .panel-heading').first();
    const $title = $head.find('h4').first();
    ($title.length ? $title : $head)
        .prepend('<span class="g-diadema-chevron-toggle" style="margin-right:4px;">▸</span>')
        .append('<span class="g-diadema-summary"></span>');
    $panel.addClass('g-diadema-collapsible g-diadema-collapsed');
    $head.on('click', (e) => {
        if ($(e.target).closest('button, a, input, select').length) return;
        const collapsed = !$panel.hasClass('g-diadema-collapsed');
        $panel.toggleClass('g-diadema-collapsed', collapsed);
        $head.find('.g-diadema-chevron-toggle').text(collapsed ? '▸' : '▾');
    });
    refreshSummary($panel);
}

/** Copia i badge dei tool nell'intestazione: lo stato resta leggibile a pannello chiuso. */
export function refreshSummary($panel) {
    const $summary = $panel.find('.g-diadema-summary');
    if (!$summary.length) return;
    $summary.html($panel.find('.g-diadema-tool-badge').map(function () {
        if (!$(this).html()) return '';
        const label = $(this).closest('.g-diadema-tool-item').find('.g-diadema-tool-label').text();
        return `<span style="margin-right:6px; font-weight:normal;">${$('<i>').text(label).html()} ${$(this).html()}</span>`;
    }).get().join(''));
}
