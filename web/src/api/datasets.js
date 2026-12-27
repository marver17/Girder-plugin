/** Dataset BIDS: indice di bids_import e matrice unita' x tool di bids_hive. */
import { restRequest } from './rest.js';

const get = (url, data) => restRequest({ url, data, error: null });

// shortcut: tutti i dataset leggibili in una richiesta (limit 0); paginare se diventano migliaia
export const fetchDatasets = () => get('bids_import/datasets', { limit: 0 });
export const fetchFolder = (id) => get(`folder/${encodeURIComponent(id)}`);
export const fetchIndex = (id) => get(`bids_import/dataset/${encodeURIComponent(id)}`);
export const fetchMatrix = (id) => get(`bids_hive/dataset/${encodeURIComponent(id)}/matrix`);

export const fetchValidation = (id) => get(`bids_import/dataset/${encodeURIComponent(id)}/validation`);

/** Stato della rotta `validation` ({status, results}) o del riassunto dell'elenco ({status, errors, warnings}). */
export function validationText(state) {
    if (!state?.status) return 'not validated';
    if (state.status === 'completed') {
        const { errors = 0, warnings = 0 } = state.results ?? state;
        return `${errors ?? 0} ${errors === 1 ? 'error' : 'errors'}, ${warnings ?? 0} ${warnings === 1 ? 'warning' : 'warnings'}`;
    }
    if (state.status === 'error') return 'validation failed';
    if (state.status === 'cancelled') return 'cancelled';
    return 'running';
}

const children = (parentId, extra) => get('folder', { parentType: 'folder', parentId, limit: 0, ...extra });

/**
 * Id dei derivati annidati in <dataset>/derivatives/. La cartella madre si legge una volta sola; se non e'
 * leggibile, il derivato resta nell'elenco.
 */
export async function nestedIds(datasets) {
    const ids = new Set(datasets.map((d) => d._id));
    const derived = datasets.filter((d) => d.bids.description?.DatasetType === 'derivative'
        && d.parentCollection === 'folder');
    const parents = new Map();
    await pool([...new Set(derived.map((d) => d.parentId))], async (id) => {
        parents.set(id, await fetchFolder(id).catch(() => null));
    }, 6);
    return new Set(derived.filter((d) => {
        const parent = parents.get(d.parentId);
        return parent?.name === 'derivatives' && ids.has(parent.parentId);
    }).map((d) => d._id));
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
