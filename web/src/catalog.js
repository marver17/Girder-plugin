/**
 * Catalogo dei comandi, logica pura: tutto viene dal manifest (GET bids_hive/tools), cosi' un tool o una suite in
 * piu' compaiono senza toccare l'app. Comprende applicabilita', ricerca, recenti e colonne della matrice.
 */
import { rolesOf } from './launch.js';
import { shortName } from './matrix.js';

const titleOf = (tool) => tool.manifest?.title ?? tool.label;
/** Il nome del comando come lo conosce il ricercatore (`cli`), altrimenti il nome del tool. */
export const commandName = (tool) => tool.manifest?.cli ?? shortName({ id: tool.id, title: tool.label });
export const groupLabel = (group) => `${group[0].toUpperCase()}${group.slice(1).replaceAll('-', ' ')}`;

/** Le immagini richieste: [{ text, modalities, need }]; need 0 = facoltativo. */
export function inputsOf(tool) {
    const roles = rolesOf(tool);
    if (roles.length) {
        return roles.map((r) => ({ modalities: r.modalities, need: r.min,
            text: `${r.label}${r.max > 1 ? ` (${r.min || 0} to ${r.max})` : ''}${r.min ? '' : ', optional'}` }));
    }
    const modalities = tool.manifest?.inputs?.modalities
        ?? tool.params.find((p) => p.name === 'modality')?.options?.map((o) => o.value).filter(Boolean) ?? [];
    return modalities.length ? [{ modalities, need: 1, any: true, text: `Any of ${modalities.join(', ')}` }] : [];
}

/** La cartella dei risultati e i file che il server dichiara (`outputs`; "*" = l'intera cartella del soggetto). */
export const outputLines = (tool) => [`derivatives/${tool.id}/`, ...(tool.manifest?.outputs ?? []).map((o) =>
    `${o.name === '*' ? 'the whole output folder' : o.name}${o.optional ? ' (optional)' : ''}`)];

/** {suffisso in minuscolo: quante immagini} di una sessione, dai `datatypes` della matrice. */
export function suffixCounts(datatypes) {
    const out = {};
    for (const counts of Object.values(datatypes ?? {})) {
        for (const [suffix, n] of Object.entries(counts)) {
            out[suffix.toLowerCase()] = (out[suffix.toLowerCase()] ?? 0) + n;
        }
    }
    return out;
}

/** Come `suffixCounts`, dai nomi dei file; in `ce` le immagini con mezzo di contrasto. */
export function nameCounts(names) {
    const out = { ce: {} };
    for (const name of names) {
        const suffix = name.split('.')[0].split('_').pop().toLowerCase();
        out[suffix] = (out[suffix] ?? 0) + 1;
        if (/(^|_)ce-/i.test(name)) out.ce[suffix] = (out.ce[suffix] ?? 0) + 1;
    }
    return out;
}

// per un ruolo le `ce-` non contano (il server non le sceglie); chi elabora tutte le immagini le prende
// shortcut: la tabella delle sessioni non ha i nomi dei file, quindi nel batch le `ce-` contano ancora
const missingIn = (inputs, counts) => inputs.filter((i) => i.need && i.modalities.reduce((n, m) => {
    const key = m.toLowerCase();
    return n + (counts[key] ?? 0) - (i.any ? 0 : counts.ce?.[key] ?? 0);
}, 0) < i.need);

/**
 * Perche' il comando non si applica; '' = si applica. `units` = conteggi per sessione (null: non si sa, come
 * nella coorte): basta una sessione che abbia tutto.
 */
export function whyNot(tool, units, scope = 'this session') {
    if (tool.unavailable) return 'No approved manifest yet: an administrator approves it in Workers.';
    if (!units) return '';
    const inputs = inputsOf(tool);
    const lacking = units.map((counts) => missingIn(inputs, counts));
    if (lacking.some((l) => !l.length)) return '';
    const names = [...new Set((lacking.sort((a, b) => a.length - b.length)[0] ?? inputs)
        .map((i) => `${i.need > 1 ? `${i.need} ` : ''}${i.modalities.join(' or ')}`))];
    return `Needs ${names.join(' and ')}: ${scope} does not have ${names.length > 1 ? 'them' : 'it'}.`;
}

export const catalogRows = (tools, units, scope) => tools.map((tool) => {
    const suite = tool.manifest?.suite;
    return { id: tool.id, name: commandName(tool), title: titleOf(tool),
        description: tool.manifest?.description ?? tool.description ?? '', group: suite?.group ?? 'other',
        suite: suite?.title ?? '', inputs: inputsOf(tool).map((i) => i.text), outputs: outputLines(tool),
        version: tool.manifest?.version ?? null, minVersion: tool.manifest?.min_version ?? '', reason: whyNot(tool, units, scope) };
}).sort((a, b) => a.name.localeCompare(b.name, 'en', { sensitivity: 'base' }));

// ricerca: nome del comando (anche parziale) prima, poi titolo e suite, poi descrizione; tutte le parole
const rank = (row, word) => [`${row.name} ${row.id}`, `${row.title} ${row.suite}`, row.description]
    .findIndex((text) => text.toLowerCase().includes(word));

/** Righe filtrate e ordinate: con un testo per pertinenza, senza i recenti in cima. */
export function searchRows(rows, { q = '', group = '', suite = '', applicable = false }, recent = []) {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const score = (row) => {
        const ranks = words.map((w) => rank(row, w));
        return ranks.includes(-1) ? -1 : Math.max(0, ...ranks);
    };
    const place = (row) => (recent.includes(row.id) ? recent.indexOf(row.id) : recent.length);
    return rows.filter((r) => (!group || r.group === group) && (!suite || r.suite === suite)
        && (!applicable || !r.reason) && score(r) >= 0)
        .sort((a, b) => (words.length ? score(a) - score(b) : place(a) - place(b)));
}

// --- preferenze nel browser: solo id di tool, mai dati del dataset ---
const read = (key, empty) => {
    try {
        return JSON.parse(globalThis.localStorage?.getItem(key)) ?? empty;
    } catch {
        return empty;
    }
};
const write = (key, value) => {
    try {
        globalThis.localStorage?.setItem(key, JSON.stringify(value));
    } catch {
        // spazio pieno o storage vietato: si perde solo la preferenza
    }
};
const RECENT = 'neurogirder.recentTools';
const COLUMNS = 'neurogirder.matrixColumns';
export const recentTools = () => [read(RECENT, [])].flat();
export const rememberTool = (id) => write(RECENT, [id, ...recentTools().filter((x) => x !== id)].slice(0, 5));
export const columnChoice = () => read(COLUMNS, {});
export const saveColumnChoice = (choice) => write(COLUMNS, choice);

/**
 * Le colonne della matrice: i tool con almeno uno stato nel dataset, corrette dalla scelta {id: vero|falso}.
 * `forced` (tool filtrato o ordinato) si vede comunque: un filtro invisibile sarebbe incomprensibile.
 */
export const usedColumns = (tools, units, choice = {}, forced = []) => tools.filter((t) => forced.includes(t.id)
    || (choice[t.id] ?? units.some((u) => u.status[t.id])));
