/** Lettura di una sessione con le route di Girder: cartelle, item, file, sidecar, derivati e job. */
import { errorLine, groupFiles, intendedPaths, isImage, isOwn, kindOf, numbers, DATATYPES } from '../session.js';
import { pool } from './datasets.js';
import { restRequest } from './rest.js';

const get = (url, data, dataType) => restRequest({ url, data, dataType, error: null });
const items = (folderId) => get('item', { folderId, limit: 0 });
const folders = (parentId, extra = {}) => get('folder', { parentType: 'folder', parentId, limit: 0, ...extra });
/** Liste memorizzate per id durante un solo caricamento: i percorsi IntendedFor ripassano dalle stesse cartelle. */
const cached = (fn) => {
    const seen = new Map();
    return (id) => {
        if (!seen.has(id)) seen.set(id, fn(id));
        return seen.get(id);
    };
};
const MAX_TEXT_BYTES = 1024 * 1024; // sidecar, bval, bvec

async function filesOf(list, datatype) {
    const out = [];
    await pool(list, async (item) => {
        for (const f of await get(`item/${item._id}/files`, { limit: 0 })) {
            out.push({ id: f._id, name: f.name, size: f.size, itemId: item._id, datatype,
                nifti: isImage(f.name) ? item.nifti : undefined,
                results: isImage(f.name) ? item.diadema : undefined });
        }
    }, 6);
    return out;
}

/** File di sidecar tenuti in `folderId`, che le immagini piu' in basso ereditano. */
async function inheritedFiles(folderId) {
    const found = (await items(folderId)).filter((i) => /\.(json|bval|bvec|tsv)$/i.test(i.name)
        && !['dataset_description.json', 'participants.json', 'participants.tsv'].includes(i.name));
    return filesOf(found, 'inherited');
}

/** Il percorso relativo alla radice esiste? Si scende per nome, una cartella alla volta. */
async function exists(rootId, path, listFolders = folders, listItems = items) {
    const parts = path.split('/');
    const name = parts.pop();
    let id = rootId;
    for (const part of parts) {
        const child = (await listFolders(id)).find((f) => f.name === part);
        if (!child) return false;
        id = child._id;
    }
    return (await listItems(id)).some((i) => i.name === name);
}

/** Lettore dei sidecar di un caricamento: un file si scarica una volta, con un tetto alla dimensione. */
function reader() {
    const read = new Map();
    return (file) => {
        if (!read.has(file.id)) {
            read.set(file.id, file.size > MAX_TEXT_BYTES ? Promise.reject(new Error('too large'))
                : get(`file/${file.id}/download`, undefined, 'text'));
        }
        return read.get(file.id);
    };
}

/**
 * Un'immagine con i sidecar suoi ed ereditati, come nella scheda di sessione. `chain`: le cartelle dalla sua alla
 * radice del dataset compresa. null se l'item non ha un NIfTI.
 */
export async function loadImage(item, chain) {
    // l'item gia' letto, che ha l'header NIfTI, piu' i suoi sidecar
    const here = [item, ...(await items(item.folderId)).filter((i) => i._id !== item._id && isOwn(i.name, item.name))];
    const datatype = DATATYPES.includes(chain[0]?.name) ? chain[0].name : 'other';
    const files = await filesOf(here, datatype);
    const above = await Promise.all(chain.slice(1).reverse().map((f) => inheritedFiles(f._id).catch(() => [])));
    const image = groupFiles(files, above.flat()).flatMap((g) => g.images).find((i) => i.file.itemId === item._id);
    if (image) image.content = await contents(image, reader());
    return image ?? null;
}

export async function loadSession(unit, rootId) {
    const [folder, subfolders] = await Promise.all([get(`folder/${unit.id}`), folders(unit.id)]);
    const places = [{ _id: unit.id, datatype: 'other' },
        ...subfolders.map((f) => ({ _id: f._id, datatype: DATATYPES.includes(f.name) ? f.name : 'other' }))];
    // shortcut: un solo livello di cartelle sotto la sessione; le sottocartelle piu' profonde non si elencano
    const files = (await Promise.all(places.map(async (p) => filesOf(await items(p._id), p.datatype)))).flat();
    // radice, poi soggetto: il piu' vicino vince. Una cartella non leggibile non eredita nulla
    const above = [rootId, unit.session ? folder.parentId : null].filter(Boolean);
    const inherited = (await Promise.all(above.map((id) => inheritedFiles(id).catch(() => [])))).flat();
    const groups = groupFiles(files, inherited);
    const text = reader();
    const found = new Map();
    const [listFolders, listItems] = [cached(folders), cached(items)];
    await pool(groups.flatMap((g) => g.images), async (image) => {
        image.content = await contents(image, text);
        const intended = intendedPaths(image.content.sidecar.IntendedFor, unit.subject);
        image.content.broken = [];
        for (const path of intended) {
            if (!found.has(path)) found.set(path, exists(rootId, path, listFolders, listItems));
            // un errore di lettura non e' un file mancante
            if (!await found.get(path).catch(() => true)) image.content.broken.push(path);
        }
    }, 4);
    return groups;
}

/** Parametri dal sidecar: i metadati gia' salvati sull'item; si scarica solo cio' che li' non c'e'. */
async function contents(image, text) {
    const stored = image.file.nifti?.meta?.json_metadata;
    const out = { sidecar: {}, bvals: null, bvecs: null, unread: [] };
    const json = async (file) => {
        try {
            const value = JSON.parse(await text(file));
            return value && typeof value === 'object' ? value : {};
        } catch {
            out.unread.push(file.name);
            return {};
        }
    };
    for (const f of image.inherited.filter((s) => kindOf(s.name) === 'json')) Object.assign(out.sidecar, await json(f));
    const own = image.sidecars.find((s) => kindOf(s.name) === 'json');
    // IntendedFor non e' fra i campi salvati sull'item: per le fmap il file si legge
    if (own && (!stored || image.datatype === 'fmap')) Object.assign(out.sidecar, await json(own));
    Object.assign(out.sidecar, stored);
    if (image.datatype === 'dwi') {
        for (const [kind, key] of [['bval', 'bvals'], ['bvec', 'bvecs']]) {
            const file = image.sidecars.find((s) => kindOf(s.name) === kind)
                ?? image.inherited.findLast((s) => kindOf(s.name) === kind);
            if (!file) continue;
            try {
                // bvec: tre righe (x, y, z); il numero di direzioni e' la lunghezza di una riga
                const value = await text(file);
                out[key] = numbers(kind === 'bvec' ? value.trim().split('\n')[0] : value);
            } catch {
                out.unread.push(file.name);
            }
        }
    }
    return out;
}

export const fetchResults = (folderId) => get(`bids_hive/session/${folderId}/results`);

const MAX_DERIVATIVES = 50;
/** "derivatives/<pipeline>/.../nome"; solo il nome se derivatives/ non si trova fra gli antenati. */
async function pathInDerivatives({ folderId, name }, folderOf) {
    const parts = [name];
    for (let id = folderId, depth = 0; id && depth < 10; depth++) {
        const folder = await folderOf(id);
        parts.unshift(folder.name);
        if (folder.name === 'derivatives') return parts.join('/');
        id = folder.parentCollection === 'folder' ? folder.parentId : null;
    }
    return name;
}

/** Nomi dei derivati di un tool, con i permessi dell'utente (quelli non leggibili spariscono). */
export async function fetchItems(ids) {
    const out = [];
    await pool(ids.slice(0, MAX_DERIVATIVES), async (id) => {
        const item = await get(`item/${id}`).catch(() => null);
        if (item) out.push({ id: item._id, name: item.name, size: item.size, folderId: item.folderId });
    }, 6);
    // percorso dentro derivatives/: le cartelle sono poche e si leggono una volta sola
    const folderOf = cached((id) => get(`folder/${id}`));
    for (const item of out) item.path = await pathInDerivatives(item, folderOf).catch(() => item.name);
    return out.sort((a, b) => a.name.localeCompare(b.name));
}

/** Testo del primo file di un item (report HTML, log). */
export async function itemText(itemId) {
    const [file] = await get(`item/${itemId}/files`, { limit: 1 });
    if (!file) throw { status: 404, responseJSON: { message: 'The file is empty.' } };
    return get(`file/${file._id}/download`, undefined, 'text');
}

export const fetchJob = (id) => get(`job/${id}`);

/** Testo del log di un run di `collectLogs`: dal file nei derivati o dal job (solo proprietario e admin). */
export async function logText(entry, jobFirst = false) {
    const job = async () => (entry.canOpenJob ? ((await fetchJob(entry.job_id)).log ?? []).join('') : '');
    const file = async () => (entry.files?.length ? itemText(entry.files[0]._id) : '');
    const [first, second] = jobFirst ? [job, file] : [file, job];
    // un file di log che non si legge non deve nascondere quello del job
    let failed;
    const found = await first().catch((e) => {
        failed = e;
        return '';
    });
    const out = found || await second();
    if (!out && failed) throw failed;
    return out;
}

/** La riga di errore dell'ultimo run, se e' fallito. Il log del job ha anche l'eccezione finale del worker. */
export const errorLineOf = async (entry) => (entry?.job_status === 4 ? errorLine(await logText(entry, true)) : '');
