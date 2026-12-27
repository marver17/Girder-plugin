/** Creare, rinominare e cancellare cartelle, item e collezioni con le route del core. I permessi li decide il server. */
import { restRequest } from './rest.js';

const send = (url, data, method = 'GET') => restRequest({ url, data, method, error: null });
const url = (type, id) => `${type}/${encodeURIComponent(id)}`;

export const createFolder = (parentType, parentId, name) => send('folder', { parentType, parentId, name }, 'POST');
export const createCollection = (data) => send('collection', data, 'POST');
export const rename = (type, id, name) => send(url(type, id), { name }, 'PUT');

// shortcut: si contano al massimo 200 cartelle, poi "at least"; il server non da' il totale di un sottoalbero
const MAX_FOLDERS = 200;
/** Cosa sparisce cancellando: {folders, items, atLeast} (per un item: {files}). */
export async function countContent(type, id) {
    if (type === 'item') return { files: (await send(`${url(type, id)}/files`, { limit: 0 })).length };
    let folders = 0;
    let items = 0;
    let read = 0;
    const queue = [[type, id]];
    while (queue.length && read < MAX_FOLDERS) {
        const [parentType, parentId] = queue.shift();
        read++;
        if (parentType === 'folder') items += (await send(`${url('folder', parentId)}/details`)).nItems;
        const children = await send('folder', { parentType, parentId, limit: 0 });
        folders += children.length;
        queue.push(...children.map((f) => ['folder', f._id]));
    }
    return { folders, items, atLeast: queue.length > 0 };
}

/**
 * Cancella. Cartelle e collezioni le toglie un job di Girder (coda `local`): si aspetta che spariscano.
 * true = sparito; false = ancora li' dopo l'attesa.
 */
export async function remove(type, id, { tries = 40, wait = 1500 } = {}) {
    await send(url(type, id), undefined, 'DELETE');
    if (type === 'item') return true;
    for (let i = 0; i < tries; i++) {
        try {
            await send(url(type, id));
        } catch (e) {
            // Girder risponde 400 "Invalid ... id" per un documento che non c'e' piu'
            if (e.status === 400 || e.status === 404) return true;
        }
        await new Promise((resolve) => setTimeout(resolve, wait));
    }
    return false;
}
