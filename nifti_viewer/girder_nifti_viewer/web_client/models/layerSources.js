/** Ricerca dei volumi sovrapponibili a un item. I permessi li applica il core: si vede solo il leggibile. */
import { restRequest } from '@girder/core/rest';

import { VOLUME_RE, bidsEntities, findDataset, relPath, sidecarCandidates, sidecarTsvName } from '../utils/layers';
import { MAX_LUT_BYTES } from '../utils/labels.js';
import { loadVolume } from './volumeCache';
import { inSession, isSurface } from '../utils/surfaces';

const MAX_DEPTH = 4;
const MAX_FOLDERS = 100;

const get = (url, data) => Promise.resolve(restRequest({ url, data, error: null }));

/** Cartelle dalla piu' vicina alla radice, con la collezione/utente in coda se leggibile. */
async function ancestors(folderId) {
    const chain = [];
    let type = 'folder';
    let id = folderId;
    while (id && chain.length < 20) {
        let doc;
        try {
            doc = await get(`${type}/${id}`);
        } catch {
            break; // genitore non leggibile: ci si ferma qui
        }
        chain.push({ _id: doc._id, name: doc.name || '', type });
        type = type === 'folder' ? doc.parentCollection : null;
        id = type ? doc.parentId : null;
    }
    return chain;
}

// le cartelle lette dall'elenco non hanno `type`: sono cartelle
const parentParams = (parent) => ({ parentType: parent.type || 'folder', parentId: parent._id });

async function childFolders(parent, name) {
    return get('folder', { ...parentParams(parent), limit: 0, ...(name && { name }) });
}

/** L'item e la catena delle sue cartelle. */
export async function itemContext(itemId) {
    const item = await get(`item/${itemId}`);
    const chain = await ancestors(item.folderId);
    return { item, chain, isDerivative: chain.some((c) => c.name === 'derivatives') };
}

/** Accumulatore di volumi e superfici: `scan(cartella, percorso, profondita')`. */
function collector() {
    const found = new Map();
    const surfaces = new Map();
    const visited = new Set();

    async function scan(folder, path, depth = 0) {
        if (visited.has(folder._id) || visited.size >= MAX_FOLDERS) {
            return;
        }
        visited.add(folder._id);
        const items = await get('item', { folderId: folder._id, limit: 0, sort: 'lowerName' });
        for (const it of items) {
            if (VOLUME_RE.test(it.name)) {
                found.set(it._id, { id: it._id, name: it.name, path });
            } else if (isSurface(it.name, path)) {
                surfaces.set(it._id, { id: it._id, name: it.name, path });
            }
        }
        if (depth < MAX_DEPTH) {
            for (const child of await childFolders(folder)) {
                await scan(child, `${path}/${child.name}`, depth + 1);
            }
        }
    }

    return { found, surfaces, scan };
}

/** Volumi di una sessione: dati di partenza e `derivatives/<tool>/`. */
async function scanSession({ root, derivatives }, sub, ses, scan) {
    let [folder] = await childFolders(root, sub);
    if (folder && ses) {
        [folder] = await childFolders(folder, ses);
    }
    if (folder) {
        await scan(folder, ses ? `${sub}/${ses}` : sub);
    }
    if (!derivatives) {
        return;
    }
    for (const tool of await childFolders(derivatives)) {
        const path = `derivatives/${tool.name}`;
        if (ses) {
            const [flat] = await childFolders(tool, `${sub}_${ses}`); // convenzione SUBJECTS_DIR
            if (flat) {
                await scan(flat, `${path}/${flat.name}`);
            }
        }
        let [own] = await childFolders(tool, sub);
        if (own && ses) {
            [own] = await childFolders(own, ses);
        }
        if (own) {
            await scan(own, `${path}/${sub}${ses ? `/${ses}` : ''}`);
        }
    }
}

/** Volumi e superfici di una sessione ({sub, ses}); le superfici solo della stessa sessione. */
export async function sessionCandidates(dataset, sub, ses) {
    const { found, surfaces, scan } = collector();
    await scanSession(dataset, sub, ses, scan);
    return {
        candidates: [...found.values()],
        surfaces: [...surfaces.values()].filter((s) => inSession(s.path, { sub, ses })),
    };
}

/**
 * Volumi nella cartella dell'item, nella sessione BIDS (o soggetto) e nelle cartelle della stessa
 * sessione dentro `derivatives/<tool>/`. Ritorna {candidates: [{id, name, path}], surfaces, root, derivatives,
 * base}, con `path` relativo alla radice del dataset. Le `surfaces` sono le superfici FreeSurfer della sessione.
 */
export async function findCandidates({ item, chain }) {
    const { sub, ses } = bidsEntities([item.name, ...chain.map((c) => c.name)]);
    const dataset = await findDataset(chain, childFolders);
    const { found, surfaces, scan } = collector();
    if (sub && dataset.root) {
        await scanSession(dataset, sub, ses, scan);
    } else {
        const session = chain.find((c) => c.name === ses) || chain.find((c) => c.name === sub);
        if (session) {
            await scan(session, session.name);
        }
    }
    await scan({ _id: item.folderId }, relPath(chain, dataset), MAX_DEPTH);
    const inside = [...surfaces.values()].filter((s) => inSession(s.path, { sub, ses }));
    return { candidates: [...found.values()], surfaces: inside, ...dataset };
}

/** Sessioni (`ses-*`) di una cartella di soggetto, in ordine. */
export async function sessionNames(subjectFolder) {
    return (await childFolders(subjectFolder)).map((f) => f.name).filter((n) => /^ses-[A-Za-z0-9]+$/.test(n));
}

export async function subjectFolder(root, sub) {
    const [folder] = await childFolders(root, sub);
    return folder || null;
}

const SUBJECT_RE = /^sub-[A-Za-z0-9]+$/;

/** Il soggetto precedente (-1) o successivo (+1) nell'ordine delle cartelle, senza elencarle tutte. */
export async function neighbourSubject(root, folder, delta) {
    const parent = { ...parentParams(root), sort: 'lowerName' };
    const offset = Number(await get(`folder/${folder._id}/position`, parent)) + delta;
    if (offset < 0) {
        return null;
    }
    const [next] = await get('folder', { ...parent, offset, limit: 1 });
    return next && SUBJECT_RE.test(next.name) ? next : null;
}

const PAGE = 200;

/**
 * Ricerca per sottostringa fra i soggetti: le route core non filtrano per nome parziale, quindi si sfoglia a
 * pagine (tenute in memoria) solo finche' servono `limit` risultati.
 * shortcut: una ricerca senza risultati sfoglia tutte le pagine; oltre qualche migliaio di soggetti serve una
 * route dedicata.
 */
export function subjectSearch(root) {
    const pages = [];
    const page = (index) => {
        if (!pages[index]) {
            pages[index] = get('folder', {
                ...parentParams(root), sort: 'lowerName', limit: PAGE, offset: index * PAGE,
            });
            pages[index].catch(() => delete pages[index]);
        }
        return pages[index];
    };
    return async (text, limit, stale) => {
        const needle = text.trim().toLowerCase();
        const matches = [];
        for (let index = 0; !stale(); index++) {
            const folders = await page(index);
            matches.push(...folders.map((f) => f.name)
                .filter((n) => SUBJECT_RE.test(n) && n.toLowerCase().includes(needle)));
            if (matches.length >= limit || folders.length < PAGE) {
                break;
            }
        }
        return matches.slice(0, limit);
    };
}

/** File di una superficie: quello che ha il nome dell'item (come scrive FreeSurfer), o il primo. */
export async function surfaceFile(itemId, name) {
    const files = await get(`item/${itemId}/files`, { limit: 0 });
    return files.find((f) => f.name === name) || files[0] || null;
}

/** Primo file volume dell'item. */
export async function volumeFile(itemId) {
    const files = await get(`item/${itemId}/files`, { limit: 0 });
    return files.find((f) => VOLUME_RE.test(f.name)) || null;
}


/** Testo del primo file di un item (una LUT scelta dall'utente); lancia se non si legge o e' troppo grande. */
export async function itemText(itemId) {
    const [file] = await get(`item/${itemId}/files`, { limit: 1 });
    if (!file) {
        throw new Error('no file in the item');
    }
    if (file.size > MAX_LUT_BYTES) {
        throw new Error('file too large for a LUT (max 1 MB)');
    }
    return Promise.resolve(restRequest({ url: `file/${file._id}/download`, dataType: 'text', error: null }));
}

/** Testo del file `name` nella cartella: null se la cartella non ce l'ha; lancia se c'e' ma non si legge. */
async function folderSidecar(folderId, name) {
    const [item] = await get('item', { folderId, name });
    if (!item) {
        return null;
    }
    const [file] = await get(`item/${item._id}/files`, { limit: 1 });
    if (!file) {
        throw new Error('the item has no file');
    }
    return Promise.resolve(restRequest({ url: `file/${file._id}/download`, dataType: 'text', error: null }));
}

const isDatasetRoot = (folder) => get('item', { folderId: folder._id, name: 'dataset_description.json' })
    // null in errore: ci si ferma (meglio perdere l'eredita' che prendere un tsv di fuori dal dataset) e lo si dice
    .then((items) => items.length > 0, () => null);

/**
 * Il file accanto al volume, ereditato risalendo le cartelle (ereditarietà BIDS) fino alla radice del dataset
 * (la cartella con dataset_description.json), mai alla collezione. Il file assente fa risalire; uno presente ma
 * illeggibile si segnala e non si cerca piu' in alto. Ritorna {text, error}.
 */
async function inheritedSidecar(chain, tsvName) {
    const names = sidecarCandidates(tsvName);
    for (const folder of chain.filter((c) => c.type === 'folder')) {
        for (const name of names) {
            let text;
            try {
                text = await folderSidecar(folder._id, name);
            } catch {
                return { text: null, error: 'A label file (dseg.tsv) next to the volume could not be read: its names are not used.' };
            }
            if (text !== null) {
                return { text, error: null };
            }
        }
        const root = await isDatasetRoot(folder);
        if (root === null) {
            return { text: null, error: 'Could not check the dataset folders: inherited label names (dseg.tsv) are not used.' };
        }
        if (root) {
            break;
        }
    }
    return { text: null, error: null };
}

/**
 * Contesto, volume e tabella di un item, per uno strato. Lancia se non si carica (file mancante, permessi, rete).
 * `cacheTag` (la revisione del caso in revisione, vuoto altrove) entra nella chiave della cache dei volumi.
 * Il tsv dei nomi si legge solo per le segmentazioni BIDS (`*_dseg`): una richiesta in meno per gli altri.
 * `tsvError` dice perche' il tsv non si e' letto (file presente ma illeggibile), altrimenti null.
 */
export async function loadLayer(itemId, cacheTag = '') {
    const context = await itemContext(itemId);
    const file = await volumeFile(itemId);
    if (!file) {
        throw new Error('no NIfTI/MGZ file in the item');
    }
    const volume = await loadVolume(file, cacheTag);
    const { text: tsv, error: tsvError } = /_dseg\./.test(file.name)
        ? await inheritedSidecar(context.chain, sidecarTsvName(file.name)) : { text: null, error: null };
    return { id: itemId, context, file, volume, tsv, tsvError };
}
