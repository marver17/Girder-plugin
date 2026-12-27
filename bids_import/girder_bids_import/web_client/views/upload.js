/**
 * upload.js – logica pura dell'upload di un dataset BIDS (nessun import di jquery/girder: `node --test`).
 * L'anteprima conta soltanto (soggetti, sessioni, tipi di dato): il controllo della struttura resta quello del
 * server (check.py), che gira dopo l'upload nello staging.
 */
import { esc } from './card.js';

export const DATASET_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;
// file di sistema che il browser include selezionando una cartella: non fanno parte del dataset
const JUNK = /^(\.DS_Store|Thumbs\.db|desktop\.ini|\._.*)$/i;

/**
 * File scelti con <input webkitdirectory> -> voci con il percorso relativo alla cartella del dataset.
 * @param {Array} files oggetti con webkitRelativePath ("ds001/sub-01/anat/x.nii.gz") e size
 * @returns {{top, entries: [{path, size, file}], skipped}}
 */
export function collectEntries(files) {
    const entries = [];
    let top = '';
    let skipped = 0;
    for (const file of files) {
        const parts = String(file.webkitRelativePath || file.name).split('/');
        top = top || (parts.length > 1 ? parts[0] : '');
        const rel = parts.length > 1 ? parts.slice(1) : parts;
        const name = rel[rel.length - 1];
        // cartelle nascoste (.git, .datalad) e file di sistema; .bidsignore fa parte del dataset
        if (JUNK.test(name) || rel.slice(0, -1).some((p) => p.startsWith('.'))
            || (name.startsWith('.') && name !== '.bidsignore')) {
            skipped += 1;
            continue;
        }
        entries.push({ path: rel.join('/'), size: file.size || 0, file });
    }
    entries.sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
    return { top, entries, skipped };
}

/**
 * Il pulsante di upload: non dentro un dataset gia' indicizzato (un dataset annidato in un altro), salvo
 * sotto la sua cartella derivatives/, dove si carica un derivato.
 * @param {Array} chain [{name, bids}] dalla radice alla cartella corrente
 */
export function uploadAllowed(chain) {
    for (let i = chain.length - 1; i >= 0; i -= 1) {
        if (chain[i].bids) return false;
        if (chain[i].name === 'derivatives') return true;
    }
    return true;
}

export const STAGING_ROOT = 'BIDS staging';

/**
 * Staging non pubblicato dello stesso dataset (nome e destinazione), il piu' recente: l'upload riprende da li'
 * dopo una finestra chiusa, un login o un altro computer.
 * @param {Array} folders cartelle figlie di "BIDS staging" (GET folder, con `bidsImport` esposto)
 */
export function findResumable(folders, name, destinationId) {
    const created = (f) => String((f.bidsImport.created && (f.bidsImport.created.$date || f.bidsImport.created)) || '');
    return (folders || [])
        .filter((f) => f.bidsImport && !f.bidsImport.promoted && f.bidsImport.name === name
            && String(f.bidsImport.destinationId) === String(destinationId))
        .sort((a, b) => (created(a) < created(b) ? 1 : -1))[0] || null;
}

/**
 * Il file e' gia' nello staging: stessa dimensione e item creato dopo l'ultima modifica del file locale
 * (riprendendo uno staging vecchio, un sidecar corretto a pari lunghezza va ricaricato).
 * @param {object|undefined} item item dello staging con lo stesso nome (GET item)
 * @param {File} file
 */
export function alreadyThere(item, file) {
    const created = item && Date.parse(item.created);
    return !!item && item.size === file.size && !Number.isNaN(created) && file.lastModified <= created;
}

export function resumeHtml(staging) {
    if (!staging) return '';
    const when = new Date(staging.bidsImport.created && (staging.bidsImport.created.$date || staging.bidsImport.created));
    const date = Number.isNaN(when.getTime()) ? '' : ` started on ${esc(when.toLocaleString())}`;
    return `<div class="alert alert-info g-bids-up-resume"><label><input type="checkbox" class="g-bids-up-resume-check" checked>`
        // niente dimensione: in Girder quella di una cartella conta solo i suoi item diretti, non le sottocartelle
        + ` Continue the unpublished upload of this dataset${date}.`
        + '</label><div class="g-bids-muted">Files already uploaded are skipped. Untick to start a new upload.</div></div>';
}

/** Nome di cartella valido per il server a partire da quello della cartella scelta. */
export function datasetName(top) {
    const name = String(top || '').replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^[^A-Za-z0-9]+/, '')
        .slice(0, 100).replace(/[._-]+$/, '');
    return name || 'bids-dataset';
}

/** Conteggi per l'anteprima: per soggetto le sessioni e i tipi di dato. */
export function preview(entries) {
    const subjects = new Map();
    const other = new Set();
    let size = 0;
    let hasDescription = false;
    for (const { path, size: s } of entries) {
        size += s;
        const parts = path.split('/');
        if (parts.length === 1) {
            hasDescription = hasDescription || parts[0] === 'dataset_description.json';
            continue;
        }
        if (!/^sub-[A-Za-z0-9]+$/.test(parts[0])) {
            other.add(parts[0]);
            continue;
        }
        const sub = subjects.get(parts[0]) || { sessions: new Set(), datatypes: new Set(), files: 0 };
        sub.files += 1;
        const ses = /^ses-[A-Za-z0-9]+$/.test(parts[1]) ? parts[1] : null;
        if (ses) sub.sessions.add(ses);
        const datatype = ses ? parts[2] : parts[1];
        if (datatype && parts.length > (ses ? 3 : 2)) sub.datatypes.add(datatype);
        subjects.set(parts[0], sub);
    }
    const datatypes = new Set();
    let sessions = 0;
    for (const sub of subjects.values()) {
        sessions += sub.sessions.size;
        sub.datatypes.forEach((d) => datatypes.add(d));
    }
    return {
        files: entries.length, size, hasDescription, sessions,
        subjects: [...subjects.entries()].sort(([a], [b]) => (a < b ? -1 : 1)).map(([name, s]) => ({
            name, sessions: [...s.sessions].sort(), datatypes: [...s.datatypes].sort(), files: s.files,
        })),
        datatypes: [...datatypes].sort(),
        other: [...other].sort(),
    };
}

export function formatSize(bytes) {
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let v = bytes;
    let i = 0;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i += 1; }
    return `${i ? v.toFixed(1) : v} ${units[i]}`;
}

const MAX_ROWS = 50;

export function previewHtml(p, skipped = 0) {
    const stat = (n, label) => `<div class="g-bids-up-stat"><strong>${esc(n)}</strong><span>${esc(label)}</span></div>`;
    const rows = p.subjects.slice(0, MAX_ROWS).map((s) => `<tr><td>${esc(s.name)}</td>`
        + `<td>${s.sessions.map(esc).join(', ') || '<span class="g-bids-muted">—</span>'}</td>`
        + `<td>${s.datatypes.map((d) => `<span class="label label-default">${esc(d)}</span>`).join(' ')}</td>`
        + `<td class="text-right">${esc(s.files)}</td></tr>`).join('');
    const more = p.subjects.length > MAX_ROWS
        ? `<tr><td colspan="4" class="g-bids-muted">… and ${esc(p.subjects.length - MAX_ROWS)} more subjects</td></tr>` : '';
    const notes = [
        p.hasDescription ? '' : '<div class="alert alert-warning">No <code>dataset_description.json</code> at the top of the folder: is this the dataset root?</div>',
        p.subjects.length ? '' : '<div class="alert alert-warning">No <code>sub-*</code> folders found.</div>',
        p.other.length ? `<div class="g-bids-muted">Other folders: ${p.other.map(esc).join(', ')}</div>` : '',
        skipped ? `<div class="g-bids-muted">${esc(skipped)} system or hidden files left out.</div>` : '',
    ].join('');
    return `<div class="g-bids-up-stats">${stat(p.subjects.length, 'subjects')}${stat(p.sessions, 'sessions')}`
        + `${stat(p.files, 'files')}${stat(formatSize(p.size), 'total')}</div>${notes}`
        + (rows ? `<table class="table table-condensed g-bids-up-table"><thead><tr><th>Subject</th><th>Sessions</th>`
            + `<th>Data types</th><th class="text-right">Files</th></tr></thead><tbody>${rows}${more}</tbody></table>` : '');
}

export const WARNING_TEXT = {
    MISSING_DATASET_DESCRIPTION: 'dataset_description.json is missing',
    INVALID_DATASET_DESCRIPTION: 'dataset_description.json needs at least Name and BIDSVersion',
    UNEXPECTED_TOP_LEVEL_FILE: 'Unexpected file at the top level',
    UNEXPECTED_TOP_LEVEL_FOLDER: 'Unexpected folder at the top level',
    INVALID_SESSION_FOLDER: 'Not a valid session or data type folder',
    UNEXPECTED_FILE: 'File outside a data type folder',
    INVALID_DATATYPE_FOLDER: 'Unknown data type folder',
    INVALID_FILENAME: 'File name does not follow BIDS',
    NAME_DOES_NOT_MATCH_FOLDERS: 'File name does not match its subject or session folder',
    CORRUPT_GZIP: 'Truncated or corrupt .nii.gz file',
    UNREADABLE_FILE: 'The file could not be read from storage',
};

/** Avvisi del controllo del server, raggruppati per codice; non bloccano la promozione. */
export function warningsHtml(report) {
    const warnings = (report && report.warnings) || [];
    if (!warnings.length) return '<div class="alert alert-success">No structure problems found.</div>';
    const groups = new Map();
    warnings.forEach((w) => groups.set(w.code, [...(groups.get(w.code) || []), w.path]));
    const items = [...groups.entries()].map(([code, paths]) => `<li><strong>${esc(WARNING_TEXT[code] || code)}</strong>`
        + ` <span class="badge">${paths.length}</span><ul class="g-bids-muted">${paths.slice(0, 5).map((p) => `<li><code>${esc(p)}</code></li>`).join('')}`
        + `${paths.length > 5 ? `<li>… ${esc(paths.length - 5)} more</li>` : ''}</ul></li>`).join('');
    return `<div class="alert alert-warning">${warnings.length} structure warning${warnings.length > 1 ? 's' : ''}: `
        + 'you can still publish the dataset, or fix the files and upload again.</div>'
        + `<ul class="g-bids-up-warnings">${items}</ul>`;
}
