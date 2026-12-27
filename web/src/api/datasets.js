/** Dataset BIDS: indice di bids_import e matrice unita' x tool di bids_hive. */
import {
    MAX_TEXT_BYTES, TEXT_FILE,
} from '../../../bids_import/girder_bids_import/web_client/views/card.js';
import { getApiRoot, restRequest } from './rest.js';

const get = (url, data) => restRequest({ url, data, error: null });

// shortcut: tutti i dataset leggibili in una richiesta (limit 0); paginare se diventano migliaia
export const fetchDatasets = () => get('bids_import/datasets', { limit: 0 });
export const fetchFolder = (id) => get(`folder/${encodeURIComponent(id)}`);
export const fetchIndex = (id) => get(`bids_import/dataset/${encodeURIComponent(id)}`);
export const fetchMatrix = (id) => get(`bids_hive/dataset/${encodeURIComponent(id)}/matrix`);

export const fetchValidation = (id) => get(`bids_import/dataset/${encodeURIComponent(id)}/validation`);

export const reindex = (id) => restRequest({ url: `bids_import/dataset/${encodeURIComponent(id)}/index`,
    method: 'POST', error: null });
export const runValidation = (id, cancel = false) => restRequest({
    url: `bids_import/dataset/${encodeURIComponent(id)}/validate${cancel ? '/cancel' : ''}`, method: 'POST',
    error: null });

/** README e CHANGES della radice, README prima: testo, oppure `missing` e solo il link (regole di bids_import). */
export async function fetchTextFiles(folderId) {
    const items = await get('item', { folderId, limit: 200, sort: 'name' });
    const found = items.filter((i) => TEXT_FILE.test(i.name))
        .sort((a, b) => /^README/i.test(b.name) - /^README/i.test(a.name));
    return Promise.all(found.map(async (item) => {
        const base = { name: item.name, url: `${getApiRoot()}/item/${item._id}/download` };
        if (item.size > MAX_TEXT_BYTES) return { ...base, missing: 'Too large to show here' };
        try {
            const files = await get(`item/${item._id}/files`, { limit: 2 });
            // con piu' file il download dell'item e' uno zip
            if (files.length !== 1) return { ...base, missing: 'This item does not hold exactly one file' };
            const text = await restRequest({ url: `file/${files[0]._id}/download`, dataType: 'text', error: null });
            return { ...base, text };
        } catch {
            return { ...base, missing: 'Could not be read' };
        }
    }));
}

/** Stato della rotta `validation` ({status, results}) o del riassunto dell'elenco ({status, errors, warnings}). */
export function validationText(state) {
    if (!state?.status) return 'not run';
    if (state.status === 'completed') {
        const { errors = 0, warnings = 0 } = state.results ?? state;
        return `${errors ?? 0} ${errors === 1 ? 'error' : 'errors'}, ${warnings ?? 0} ${warnings === 1 ? 'warning' : 'warnings'}`;
    }
    if (state.status === 'error') return 'crashed';
    if (state.status === 'cancelled') return 'cancelled';
    return 'running';
}

const children = (parentId, extra) => get('folder', { parentType: 'folder', parentId, limit: 0, ...extra });

const titleOf = (d) => d.bids?.description?.Name || d.name;

/**
 * Dove sta ogni dataset, per distinguere righe con lo stesso nome: `where` (id -> "collezione / cartella", o
 * "collezione / derivative of <dataset>") e `nested` (derivati dentro <dataset>/derivatives/). Ogni cartella
 * madre, collezione e utente si legge una volta sola, poche alla volta; cio' che non e' leggibile si omette.
 */
export async function places(datasets) {
    const byId = new Map(datasets.map((d) => [d._id, d]));
    const parents = new Map();
    const inFolder = datasets.filter((d) => d.parentCollection === 'folder');
    await pool([...new Set(inFolder.map((d) => d.parentId))], async (id) => {
        parents.set(id, await fetchFolder(id).catch(() => null));
    }, 6);
    const bases = new Map();
    if (datasets.some((d) => d.baseParentType === 'collection')) {
        for (const c of await get('collection', { limit: 0 }).catch(() => [])) bases.set(c._id, c.name);
    }
    const users = datasets.filter((d) => d.baseParentType === 'user').map((d) => d.baseParentId);
    await pool([...new Set(users)], async (id) => {
        const user = await get(`user/${encodeURIComponent(id)}`).catch(() => null);
        if (user) bases.set(id, user.login);
    }, 6);
    const nested = new Set();
    const where = new Map();
    for (const d of datasets) {
        const parent = d.parentCollection === 'folder' ? parents.get(d.parentId) : null;
        const derived = d.bids?.description?.DatasetType === 'derivative';
        const source = derived && parent?.name === 'derivatives' ? byId.get(parent.parentId) : null;
        if (source) nested.add(d._id);
        const inside = source ? `derivative of ${titleOf(source)}` : parent?.name;
        where.set(d._id, [bases.get(d.baseParentId), inside].filter(Boolean).join(' / '));
    }
    return { nested, where };
}

/** Le cartelle di <dataset>/derivatives/ con pipeline, versione e numero di cartelle sub-*. */
export async function fetchDerivatives(rootId) {
    const [top] = await children(rootId, { name: 'derivatives' });
    if (!top) return [];
    const out = [];
    await pool(await children(top._id), async (folder) => {
        const generated = folder.bids?.description?.GeneratedBy?.[0];
        const subjects = await children(folder._id)
            .then((list) => list.filter((f) => /^sub-/i.test(f.name)).length, () => null);
        out.push({ id: folder._id, name: folder.name, subjects,
            generatedBy: [generated?.Name, generated?.Version].filter(Boolean).join(' ') });
    }, 4);
    return out.sort((a, b) => a.name.localeCompare(b.name));
}

/** Esegue `worker` su tutti, al massimo `limit` alla volta: l'elenco non lancia centinaia di richieste insieme. */
export async function pool(items, worker, limit = 3) {
    const queue = [...items];
    await Promise.all(Array.from({ length: limit }, async () => {
        while (queue.length) await worker(queue.shift());
    }));
}
