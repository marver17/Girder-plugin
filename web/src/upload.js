/**
 * Upload di un dataset BIDS nello staging privato di bids_import: un file alla volta, a blocchi, con pausa,
 * ripresa e esito per file. Nessun nome di file nei log o negli URL: solo id.
 */
import {
    DATASET_NAME, STAGING_ROOT, alreadyThere, findResumable,
} from '../../bids_import/girder_bids_import/web_client/views/upload.js';
import { pool } from './api/datasets.js';
import { errorText } from './api/errors.js';
import { restRequest } from './api/rest.js';

export { DATASET_NAME };
// shortcut: blocco fisso, sopra il minimo predefinito di Girder (5 MB); se un admin lo alza oltre, leggerlo
export const CHUNK_BYTES = 10 * 1024 * 1024;
const STOP = Symbol('stop');
const FINISHED = 'This upload was already finished in another tab or window. Nothing was changed here.';
// la rotta di controllo risponde 409 se lo staging e' gia' stato pubblicato: i suoi id puntano al dataset vero
const stagingCheck = (job) => `bids_import/staging/${job.staging._id}/check`;
const SIDECAR_RE = /\.(json|tsv|bval|bvec)$/i;

export const createJob = ({ entries, name, destinationType, destinationId, derivativesOf, staging, userId }) => ({
    name, destinationType, destinationId, derivativesOf, userId,
    staging: staging ?? null,
    checkExisting: !!staging, // nello staging possono esserci file gia' arrivati
    entries: entries.map((e) => ({ path: e.path, size: e.size, file: e.file, status: 'pending', sent: 0,
        uploadId: null, error: '' })),
    status: 'idle', // uploading, paused, incomplete, checking, ready, publishing
    reason: '',
    pauseRequested: false,
    report: null,
    stale: null, // { files, folders }: nello staging ma non nella selezione di adesso
});

export const totals = (job) => job.entries.reduce((t, e) => {
    const done = e.status === 'done' || e.status === 'skipped';
    t.bytes += e.size;
    t.sent += done ? e.size : e.sent;
    t[e.status] += 1;
    return t;
}, { bytes: 0, sent: 0, pending: 0, done: 0, skipped: 0, failed: 0 });

/** Destinazioni dello staging non pubblicato con lo stesso nome, da proporre in ripresa. */
export async function findStaging(userId, name, destinationId) {
    const get = (data) => restRequest({ url: 'folder', data, error: null });
    const [root] = await get({ parentType: 'user', parentId: userId, name: STAGING_ROOT });
    if (!root) return null;
    return findResumable(await get({ parentType: 'folder', parentId: root._id, limit: 0 }), name, destinationId);
}

/**
 * Carica cio' che manca. `signedIn()` = id dell'utente di adesso: se non e' quello che ha avviato l'upload
 * non parte piu' nessuna richiesta.
 */
export async function run(job, signedIn, chunk = CHUNK_BYTES) {
    if (job.status === 'uploading') return;
    Object.assign(job, { status: 'uploading', reason: '', pauseRequested: false });
    const call = (opts) => {
        if (job.pauseRequested || signedIn() !== job.userId) throw STOP;
        return restRequest({ error: null, ...opts });
    };
    const newFolder = async (parentId, name) => (await call({ url: 'folder', method: 'POST',
        data: { parentType: 'folder', parentId, name, reuseExisting: true } }))._id;
    const folders = new Map();
    const listed = new Map();

    async function folderFor(path) {
        const parts = path.split('/').slice(0, -1);
        let id = job.staging._id;
        for (let i = 0; i < parts.length; i++) {
            const key = parts.slice(0, i + 1).join('/');
            if (!folders.has(key)) folders.set(key, await newFolder(id, parts[i]));
            id = folders.get(key);
        }
        return id;
    }

    async function send(entry) {
        const folderId = await folderFor(entry.path);
        const name = entry.path.split('/').pop();
        if (job.checkExisting) {
            if (!listed.has(folderId)) {
                const items = await call({ url: 'item', data: { folderId, limit: 0 } });
                listed.set(folderId, new Map(items.map((i) => [i.name, i])));
            }
            const old = listed.get(folderId).get(name);
            // i sidecar pesano poco e una correzione puo' avere stessa dimensione e data vecchia (cp -p): sempre di nuovo
            if (!SIDECAR_RE.test(name) && alreadyThere(old, entry.file)) {
                entry.status = 'skipped';
                return;
            }
            // il file e' cambiato: si toglie il vecchio dallo staging privato, o Girder crea "nome (1)"
            if (old && !entry.uploadId) {
                await call({ url: `item/${old._id}`, method: 'DELETE' });
                listed.get(folderId).delete(name);
            }
        }
        await sendBlocks(call, entry, folderId, name, chunk);
    }

    try {
        if (job.staging) await call({ url: stagingCheck(job) });
        if (!job.staging) {
            if (job.derivativesOf) job.destinationId = await newFolder(job.derivativesOf, 'derivatives');
            job.staging = await call({ url: 'bids_import/staging', method: 'POST', data: { name: job.name,
                destinationType: job.destinationType, destinationId: job.destinationId } });
        }
        for (const entry of job.entries) {
            if (entry.status !== 'pending') continue;
            try {
                await send(entry);
            } catch (e) {
                // rete, sessione, permessi o server: si ferma la coda; un rifiuto di quel solo file no
                if (e === STOP || !e?.status || e.status === 401 || e.status === 403 || e.status >= 500) throw e;
                Object.assign(entry, { status: 'failed', error: errorText(e), uploadId: null, sent: 0 });
            }
        }
        if (job.entries.some((e) => e.status === 'failed')) {
            job.checkExisting = true;
            job.status = 'incomplete';
            return;
        }
        await check(job);
    } catch (e) {
        if (e?.status === 409 && e.responseJSON?.message?.includes('promoted')) {
            Object.assign(job, { status: 'finished', reason: FINISHED });
            return;
        }
        job.checkExisting = true;
        job.status = 'paused';
        if (e === STOP) job.reason = signedIn() === job.userId ? '' : 'Your session expired. Resume to go on.';
        else if (e?.status === 401) job.reason = 'Your session expired. Resume to go on.';
        else job.reason = errorText(e);
    }
}

/**
 * Un file in una cartella, a blocchi; riprende da `entry.uploadId`. `entry` = {file, size, sent, uploadId, status};
 * `call` = restRequest (con i controlli di chi chiama, per pausa e sessione).
 */
export async function sendBlocks(call, entry, folderId, name, chunk = CHUNK_BYTES) {
    let offset = 0;
    if (entry.uploadId) {
        try {
            ({ offset } = await call({ url: 'file/offset', data: { uploadId: entry.uploadId } }));
        } catch (e) {
            if (e?.status !== 400 && e?.status !== 404) throw e;
            entry.uploadId = null; // l'upload non esiste piu': si ricomincia il file
        }
    }
    if (!entry.uploadId) {
        const upload = await call({ url: 'file', method: 'POST', data: { parentType: 'folder',
            parentId: folderId, name, size: entry.size, mimeType: entry.file.type || 'application/octet-stream' } });
        if (entry.size) entry.uploadId = upload._id; // un file vuoto e' gia' completo
    }
    for (entry.sent = offset; entry.sent < entry.size;) {
        const end = Math.min(entry.sent + chunk, entry.size);
        await call({ url: `file/chunk?offset=${entry.sent}&uploadId=${entry.uploadId}`, method: 'POST',
            data: entry.file.slice(entry.sent, end), contentType: 'application/octet-stream' });
        entry.sent = end;
    }
    entry.status = 'done';
    entry.uploadId = null;
}

export function retryFailed(job) {
    job.entries.filter((e) => e.status === 'failed').forEach((e) => Object.assign(e, { status: 'pending', error: '' }));
}

/**
 * File e cartelle dello staging che non stanno nella selezione locale (tolti o rinominati prima di riprendere).
 * `folders` e' dal piu' profondo: cancellati i file, quelle cartelle sono vuote.
 */
export async function findStale(job) {
    // Girder toglie gli spazi ai bordi dei nomi
    const local = job.entries.map((e) => e.path.split('/').map((part) => part.trim()));
    const files = new Set(local.map((parts) => parts.join('/')));
    const dirs = new Set(local.flatMap((parts) => parts.slice(0, -1).map((_, i) => parts.slice(0, i + 1).join('/'))));
    const get = (url, data) => restRequest({ url, data: { ...data, limit: 0 }, error: null });
    const stale = { files: [], folders: [] };
    let level = [{ id: job.staging._id, prefix: '' }];
    while (level.length) {
        const next = [];
        await pool(level, async ({ id, prefix }) => {
            const [items, folders] = await Promise.all([
                get('item', { folderId: id }), get('folder', { parentType: 'folder', parentId: id })]);
            for (const item of items) {
                if (!files.has(prefix + item.name)) stale.files.push({ id: item._id, path: prefix + item.name });
            }
            for (const f of folders) {
                const path = prefix + f.name;
                if (!dirs.has(path)) stale.folders.push({ id: f._id, path });
                next.push({ id: f._id, prefix: `${path}/` });
            }
        }, 6);
        level = next;
    }
    stale.files.sort((a, b) => a.path.localeCompare(b.path));
    stale.folders.sort((a, b) => b.path.split('/').length - a.path.split('/').length);
    return stale;
}

/** Toglie dallo staging privato cio' che `findStale` ha elencato, poi rifa' il controllo. */
export async function removeStale(job) {
    const { files, folders } = job.stale;
    job.status = 'checking';
    let reason = '';
    try {
        await restRequest({ url: stagingCheck(job), error: null });
        const remove = (url) => restRequest({ url, method: 'DELETE', error: null });
        await pool(files, (f) => remove(`item/${f.id}`), 4);
        for (const f of folders) await remove(`folder/${f.id}`);
    } catch (e) {
        if (e?.status === 409) {
            Object.assign(job, { status: 'finished', reason: FINISHED, stale: null });
            return;
        }
        reason = `Some files were not removed. ${errorText(e)}`;
    }
    await check(job);
    if (reason) job.reason = reason;
}

/** Controllo della struttura sul server: gli avvisi non bloccano la pubblicazione. */
export async function check(job) {
    job.status = 'checking';
    try {
        job.report = await restRequest({ url: `bids_import/staging/${job.staging._id}/check`, error: null });
        // uno staging nuovo e mai interrotto contiene solo cio' che si e' appena mandato
        job.stale = job.checkExisting ? await findStale(job) : { files: [], folders: [] };
        job.reason = '';
        job.status = 'ready';
    } catch (e) {
        job.status = 'incomplete';
        job.reason = errorText(e);
    }
}
