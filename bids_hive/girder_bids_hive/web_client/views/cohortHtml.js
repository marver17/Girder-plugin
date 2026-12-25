/**
 * cohortHtml.js – Parte pura del pannello coorte (parametri, URL, markup): testabile con `node --test`.
 */

import { esc } from './html.js';

export const RESEARCH = 'Research results, not a diagnosis';

// colonne numeriche accettate da `range` (come _NUMERIC in cohort.py)
export const NUMERIC = [
    'age',
    ...['snr_total', 'cnr', 'cjv', 'efc', 'fber', 'tsnr', 'fd_mean'].map((k) => `mriqc_${k}`),
    'lstai_research_lesion_count', 'lstai_research_lesion_volume_ml',
];
export const TEXT_FILTERS = ['rootId', 'sub', 'ses', 'datatype', 'suffix', 'sex', 'group', 'handedness'];
const HIDDEN = ['rootId', 'itemId', 'sessionFolderId'];
// le altre colonne (metriche, entita', percorso) si mostrano a richiesta: a 1280 px niente scroll
const PRIMARY = ['dataset', 'sub', 'ses', 'suffix', 'age', 'sex', 'group'];
const ENTITIES = ['run', 'acq', 'task', 'echo'];  // utili solo se qualche riga le ha

/** Stato del form -> parametri di GET cohort; i filtri vuoti non partono. */
export function buildParams(state) {
    const params = {};
    [...TEXT_FILTERS, 'cohortId'].forEach((name) => {
        const value = String(state[name] || '').trim();
        if (value) params[name] = value;
    });
    const status = Object.entries(state.status || {}).filter(([, s]) => s).map(([t, s]) => `${t}:${s}`);
    if (status.length) params.status = status.join(',');
    const range = Object.entries(state.ranges || {}).filter(([, [lo, hi]]) => lo !== '' || hi !== '')
        .map(([column, [lo, hi]]) => `${column}:${lo}:${hi}`);
    if (range.length) params.range = range.join(',');
    return params;
}

export function exportUrl(apiRoot, params, format) {
    return `${apiRoot}/bids_hive/cohort/export?${new URLSearchParams({ ...params, format })}`;
}

/** Indirizzo della pagina con i soli filtri: ricarica, segnalibro e "indietro" li ripristinano. */
export function pageUrl({ rootId, ...params }) {
    const query = Object.entries(params).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');
    return `bids_hive/cohort${rootId ? `/${encodeURIComponent(rootId)}` : ''}${query ? `?${query}` : ''}`;
}

export const parseStatus = (value) => Object.fromEntries(
    String(value || '').split(',').filter(Boolean).map((part) => part.split(':')));

export const parseRanges = (value) => Object.fromEntries(String(value || '').split(',').filter(Boolean)
    .map((part) => part.split(':')).map(([column, lo = '', hi = '']) => [column, [lo, hi]]));

/** Cosa si puo' lanciare di una coorte: sessioni, dataset coinvolti, immagini e dataset che restano fuori. */
export function launchPlan(rows, filterRoot) {
    const sessions = new Set();
    const roots = new Map();  // rootId -> { name, sessions }
    let outside = 0;
    rows.forEach((row) => {
        const id = row.rootId || filterRoot || '';
        if (!roots.has(id)) roots.set(id, { name: row.dataset || 'no dataset', sessions: new Set() });
        if (!row.sessionFolderId) {
            outside += 1;
            return;
        }
        sessions.add(row.sessionFolderId);
        roots.get(id).sessions.add(row.sessionFolderId);
    });
    const all = [...roots].map(([id, r]) => ({ id, name: r.name, count: r.sessions.size }));
    const usable = all.filter((r) => r.count && r.id);
    const notes = outside ? [`${outside} images outside a session or a subject without sessions cannot be launched.`] : [];
    const excluded = all.filter((r) => !usable.includes(r));
    if (all.length > 1 && excluded.length) {
        notes.push(`Excluded datasets (no session to launch): ${excluded.map((r) => r.name).join(', ')}.`);
    }
    let error = '';
    if (!rows.length) error = 'No session in this cohort: no image matches these filters.';
    else if (!sessions.size) error = 'No session in this cohort: no image is inside a session or a subject without sessions.';
    else if (!usable.length) error = 'The dataset of these sessions cannot be determined: select a dataset.';
    else if (usable.length > 1) {
        error = `Sessions come from ${usable.length} datasets (${usable.map((r) => `${r.name}: ${r.count}`)
            .join(', ')}) and a batch runs on one: select a dataset.`;
    }
    return { sessions, rootId: error ? null : usable[0].id, error, notes: notes.join(' ') };
}

/** Testo dei filtri di una coorte salvata; `names`: id dataset -> nome. */
export function savedFiltersText(cohort, names = {}) {
    if (!cohort.filters) return `saved list of ${cohort.count} images (filters not stored)`;
    const parts = Object.entries(cohort.filters).map(([k, v]) => (k === 'rootId'
        ? `dataset=${names[v] || v}` : `${k}=${v}`));
    return `Filters when saved: ${parts.join('; ') || 'none (all readable datasets)'}`;
}

export function formatValue(column, value) {
    if (value === null || value === undefined || value === '') return '—';
    if (column === 'age' && value >= 90) return '90+';
    return typeof value === 'number' ? String(Number(value.toFixed(3))) : String(value);
}

export function columnLabel(column) {
    if (column === 'age') return 'age (90 = 90+)';
    if (column.startsWith('status_')) return `${column.slice(7)} status`;
    return column.replace('lstai_research_', 'LST-AI ').replace('mriqc_', 'MRIQC ').replace(/_/g, ' ');
}

export function tableHtml(columns, rows, sort, sortdir, all = false) {
    const shown = columns.filter((c) => !HIDDEN.includes(c)
        && (all || c === sort || PRIMARY.includes(c) || c.startsWith('status_') || (ENTITIES.includes(c) && rows.some((r) => r[c]))));
    const research = shown.some((c) => c.startsWith('lstai_research_'));
    const head = shown.map((c) => `<th aria-sort="${c !== sort ? 'none' : sortdir > 0 ? 'ascending' : 'descending'}">
        <button type="button" class="btn btn-link btn-xs g-cohort-sort" data-column="${esc(c)}">
        ${esc(columnLabel(c))}${c !== sort ? '' : sortdir > 0 ? ' ▲' : ' ▼'}</button>
        ${c.startsWith('lstai_research_') ? '<div><small class="text-warning">research</small></div>' : ''}</th>`).join('');
    const cell = (row, c) => {
        const text = esc(formatValue(c, row[c]));
        // senza sessione la cartella dell'unita' e' il soggetto: il link sta li'
        return c === (row.ses ? 'ses' : 'sub') && row.sessionFolderId ? `<a href="#folder/${esc(row.sessionFolderId)}">${text}</a>` : text;
    };
    const body = rows.map((row) => `<tr>
        <td>${row.itemId ? `<a href="#item/${esc(row.itemId)}">Open</a>` : ''}</td>
        ${shown.map((c) => `<td>${cell(row, c)}</td>`).join('')}</tr>`).join('');
    return `${research ? `<p class="text-warning"><strong>${RESEARCH}</strong> (LST-AI columns).</p>` : ''}
        <div class="table-responsive"><table class="table table-condensed table-striped table-hover" style="font-size:12px;">
        <thead><tr><th>Image</th>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

export function savedHtml(cohorts) {
    if (!cohorts.length) return '<p class="text-muted">No saved cohorts.</p>';
    return `<ul class="list-unstyled">${cohorts.map((c) => `<li style="margin-bottom:4px;">
        <button type="button" class="btn btn-link btn-xs g-cohort-open" data-id="${esc(c._id)}">${esc(c.name)}</button>
        <span class="text-muted">${esc(c.count)} images · ${esc(String(c.created || '').slice(0, 10))}</span>
        <button type="button" class="btn btn-default btn-xs g-cohort-delete" data-id="${esc(c._id)}"
                aria-label="Delete cohort ${esc(c.name)}"><i class="icon-trash"></i></button></li>`).join('')}</ul>`;
}
