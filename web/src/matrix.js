/** Logica pura della matrice unita' x tool: stato, filtri (che stanno nell'URL), ordine, selezione, TSV. */
import { ACTIVE_STATUSES, STATUS_LABELS } from '../../bids_hive/girder_bids_hive/web_client/views/status.js';

export const natural = (a, b) => (a ?? '').localeCompare(b ?? '', 'en', { numeric: true, sensitivity: 'base' });
export const bySubject = (a, b) => natural(a.subject, b.subject) || natural(a.session, b.session);

/** I gruppi dei totali del server: queued (anche con un motivo), running, completed, failed, il resto none. */
export function group(state) {
    const status = state?.status;
    if (status === 'completed' || status === 'queued') return status;
    if (status === 'error') return 'failed';
    return ACTIVE_STATUSES.includes(status) ? 'running' : 'none';
}
const TOOL_NAMES = { mriqc: 'MRIQC', freesurfer: 'FreeSurfer (recon-all)', lstai: 'LST-AI',
    'bids-validator': 'BIDS Validator' };
/** Nome di una pipeline a video: quello vero, senza il prefisso d'istanza del titolo ("DIADEMA ..."). */
export const toolName = (tool) => TOOL_NAMES[tool.id] ?? tool.title.replace(/^DIADEMA\s+/i, '');
/** Il nome senza la parentesi, davanti a versioni ed errori. */
export const shortName = (tool) => toolName(tool).replace(/ \(.*\)$/, '');

// messaggio del server che non dice niente (update_folder_from_job)
export const GENERIC_ERROR = 'Error while running the job.';
/** Cosa dire di un run fallito: la causa nota del server, altrimenti la riga d'errore del log. */
export function failureText(tool, message, line) {
    if (message && message !== GENERIC_ERROR) return line ? `${message} Log: ${line}` : message;
    return line ? `${shortName(tool)} failed: ${line}` : `${shortName(tool)} failed (see log)`;
}

export const GROUPS = { failed: 'Failed', queued: 'Queued', running: 'Running', none: 'Not run', completed: 'Completed' };
// ordine per stato: prima cio' che chiede un intervento
const RANK = Object.keys(GROUPS);

/** Cosa si vede in una cella: tipo (colore e forma), parola e motivo. */
export function badge(state) {
    const status = state?.status;
    if (!status) return { kind: 'none', text: 'Not run', reason: null };
    if (status === 'queued' && state.message) return { kind: 'waiting', text: 'Waiting', reason: state.message };
    const kind = status === 'cancelled' ? 'cancelled' : group(state);
    // un solo vocabolario di stati: elaborazione e caricamento dei risultati sono "Running"
    const text = status === 'error' ? 'Failed' : ['processing', 'uploading'].includes(status) ? 'Running'
        : STATUS_LABELS[status]?.text ?? status;
    return { kind, text, reason: state.message || null };
}

export const needsAttention = (unit) =>
    Object.values(unit.status).some((s) => s.status === 'error' || (s.status === 'queued' && s.message));

/** Etichette incollate: separate da spazi, virgole, punto e virgola o righe. */
export const parseLabels = (text) => (text ?? '').split(/[\s,;]+/).filter(Boolean).map((t) => t.toLowerCase());

/**
 * Unita' che corrispondono al testo. Piu' etichette: confronto esatto (sub-1 non prende sub-10) e si dice quali
 * non esistono. Una sola: esatta se esiste, altrimenti parte del nome, per cercare scrivendo.
 */
export function matchLabels(units, text) {
    const tokens = parseLabels(text);
    if (!tokens.length) return { units, missing: [] };
    const keys = units.map((u) => {
        const full = u.subject.toLowerCase();
        const ses = u.session?.toLowerCase();
        // il soggetto si accetta anche senza "sub-"
        const subs = [full, full.replace(/^sub-/, '')];
        return ses ? [ses, ...subs.flatMap((sub) => [sub, `${sub}_${ses}`, `${sub}/${ses}`])] : subs;
    });
    const known = new Set(keys.flat());
    const wanted = new Set(tokens);
    if (tokens.length === 1 && !known.has(tokens[0])) {
        return { units: units.filter((_, i) => keys[i].some((k) => k.includes(tokens[0]))), missing: [] };
    }
    return { units: units.filter((_, i) => keys[i].some((k) => wanted.has(k))),
        missing: tokens.filter((t) => !known.has(t)) };
}

/** Filtri dalla query dell'URL: q, mod (dt = presente, -dt = mancante), s.<tool> = gruppo, attention=1. */
export function readFilters(query) {
    const one = (v) => (Array.isArray(v) ? v[0] : v) ?? '';
    return {
        q: one(query.q),
        mod: one(query.mod),
        attention: one(query.attention) === '1',
        status: Object.fromEntries(Object.keys(query).filter((k) => k.startsWith('s.') && GROUPS[one(query[k])])
            .map((k) => [k.slice(2), one(query[k])])),
        sort: one(query.sort) || 'subject',
    };
}

export function filterUnits(units, filters) {
    const found = matchLabels(units, filters.q);
    const missingMod = filters.mod.startsWith('-');
    const datatype = filters.mod.replace(/^-/, '');
    return {
        missing: found.missing,
        units: found.units.filter((u) => (!datatype || (datatype in u.datatypes) !== missingMod)
            && (!filters.attention || needsAttention(u))
            && Object.entries(filters.status).every(([tool, g]) => group(u.status[tool]) === g)),
    };
}

/** sort = "subject" o id di un tool (per stato); "-" davanti = al contrario. */
export function sortUnits(units, sort) {
    const down = sort.startsWith('-');
    const key = sort.replace(/^-/, '');
    const compare = key === 'subject' ? bySubject
        : (a, b) => RANK.indexOf(group(a.status[key])) - RANK.indexOf(group(b.status[key])) || bySubject(a, b);
    const sorted = [...units].sort(compare);
    return down ? sorted.reverse() : sorted;
}

/** Nuova selezione dopo il clic su `id`; con Shift tutto l'intervallo fra `anchor` e `id` prende lo stesso stato. */
export function toggle(selected, ids, id, anchor, shift) {
    const next = new Set(selected);
    const on = !selected.has(id);
    const from = shift ? ids.indexOf(anchor) : -1;
    const to = ids.indexOf(id);
    const range = from < 0 ? [id] : ids.slice(Math.min(from, to), Math.max(from, to) + 1);
    for (const each of range) {
        if (on) next.add(each);
        else next.delete(each);
    }
    return next;
}

/** "T1w, FLAIR" oppure "bold×3". */
export const suffixText = (counts) => Object.entries(counts ?? {}).sort(([a], [b]) => natural(a, b))
    .map(([suffix, n]) => (n > 1 ? `${suffix}×${n}` : suffix)).join(', ');

// nomi di cartelle e titoli vengono da chi carica: niente tabulazioni o formule in un foglio di calcolo
const cell = (value) => String(value ?? '').replace(/[\t\r\n]+/g, ' ').replace(/^[=+\-@]/, "'$&") || 'n/a';

export function toTsv(units, tools) {
    const rows = [['subject', 'session', 'datatypes', ...tools.map((t) => t.id)]];
    for (const u of units) {
        rows.push([u.subject, u.session, Object.keys(u.datatypes).sort().join(','),
            ...tools.map((t) => u.status[t.id]?.status ?? 'not_run')]);
    }
    return rows.map((r) => r.map(cell).join('\t')).join('\n') + '\n';
}
