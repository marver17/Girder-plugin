/** Ricerca dei volumi sovrapponibili a un item. I permessi li applica il core: si vede solo il leggibile. */
import { restRequest } from '@girder/core/rest';

import { VOLUME_RE, bidsEntities } from '../utils/layers';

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
        } catch (e) {
            break; // genitore non leggibile: ci si ferma qui
        }
        chain.push({ _id: doc._id, name: doc.name || '', type });
        type = type === 'folder' ? doc.parentCollection : null;
        id = type ? doc.parentId : null;
    }
    return chain;
}

async function childFolders(parent, name) {
    return get('folder', { parentType: parent.type || 'folder', parentId: parent._id, limit: 0, ...(name && { name }) });
}

/** L'item e la catena delle sue cartelle. */
export async function itemContext(itemId) {
    const item = await get(`item/${itemId}`);
    const chain = await ancestors(item.folderId);
    return { item, chain, isDerivative: chain.some((c) => c.name === 'derivatives') };
}

/**
 * Volumi nella cartella dell'item, nella sessione BIDS (o soggetto) e nelle cartelle della stessa
 * sessione dentro `derivatives/<tool>/`. Ritorna [{id, name, path}].
 */
export async function findCandidates({ item, chain }) {
    const { sub, ses } = bidsEntities([item.name, ...chain.map((c) => c.name)]);
    const found = new Map();
    const visited = new Set();

    async function scan(folder, path, depth) {
        if (visited.has(folder._id) || visited.size >= MAX_FOLDERS) {
            return;
        }
        visited.add(folder._id);
        const items = await get('item', { folderId: folder._id, limit: 0, sort: 'lowerName' });
        for (const it of items) {
            if (VOLUME_RE.test(it.name)) {
                found.set(it._id, { id: it._id, name: it.name, path });
            }
        }
        if (depth < MAX_DEPTH) {
            for (const child of await childFolders(folder)) {
                await scan(child, `${path}/${child.name}`, depth + 1);
            }
        }
    }

    // radice del dataset: il primo antenato sopra `derivatives`, o quello che la contiene
    const inDerivatives = chain.findIndex((c) => c.name === 'derivatives');
    let root = null;
    let derivatives = null;
    for (const candidate of chain.slice(inDerivatives + 1)) {
        const [child] = await childFolders(candidate, 'derivatives');
        if (child) {
            root = candidate;
            derivatives = child;
            break;
        }
    }
    // cartella della sessione (o del soggetto) nei dati di partenza
    const session = chain.find((c) => c.name === ses) || chain.find((c) => c.name === sub);
    if (session && inDerivatives < 0) {
        await scan(session, session.name, 0);
    } else if (sub && root) {
        let [folder] = await childFolders(root, sub);
        if (folder && ses) {
            [folder] = await childFolders(folder, ses);
        }
        if (folder) {
            await scan(folder, ses || sub, 0);
        }
    }
    if (sub && derivatives) {
        for (const tool of await childFolders(derivatives)) {
            const path = `derivatives/${tool.name}`;
            if (ses) {
                const [flat] = await childFolders(tool, `${sub}_${ses}`); // convenzione SUBJECTS_DIR
                if (flat) {
                    await scan(flat, `${path}/${flat.name}`, 0);
                }
            }
            let [folder] = await childFolders(tool, sub);
            if (folder && ses) {
                [folder] = await childFolders(folder, ses);
            }
            if (folder) {
                await scan(folder, `${path}/${sub}${ses ? `/${ses}` : ''}`, 0);
            }
        }
    }
    await scan({ _id: item.folderId }, chain[0]?.name || '', MAX_DEPTH);
    return [...found.values()];
}

/** Primo file volume dell'item. */
export async function volumeFile(itemId) {
    const files = await get(`item/${itemId}/files`, { limit: 0 });
    return files.find((f) => VOLUME_RE.test(f.name)) || null;
}

/** Testo di un file accanto al volume (es. dseg.tsv), o null. */
export async function sidecarText(folderId, name) {
    const [item] = await get('item', { folderId, name });
    if (!item) {
        return null;
    }
    const [file] = await get(`item/${item._id}/files`, { limit: 1 });
    return file
        ? Promise.resolve(restRequest({ url: `file/${file._id}/download`, dataType: 'text', error: null }))
        : null;
}
