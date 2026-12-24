import { NVImage } from '@niivue/niivue';
import events from '@girder/core/events';
import { getApiRoot } from '@girder/core/rest';

import { VOLUME_RE, decodedBytes, trimLru } from '../utils/layers';

// Cache dei volumi gia' scaricati e decodificati, per tutta la sessione della pagina (LRU), con un tetto
// sulla memoria decodificata (molte volte la dimensione del .nii.gz): un BOLD 4D vale molti T1.
// Ci stanno anche i byte delle superfici (non i mesh, che sono legati al contesto WebGL della vista).
const MAX_BYTES = 1.5 * 1024 * 1024 * 1024;
const cache = new Map(); // chiave -> {promise, size}

// login e logout emettono `g:login`: i volumi di un utente non restano per il successivo
events.on('g:login', () => cache.clear());

/** Promessa in cache sotto `key`, o `make()` alla prima richiesta; `sizeOf` pesa il valore quando arriva. */
function remember(key, make, sizeOf) {
    if (cache.has(key)) {
        const hit = cache.get(key);
        cache.delete(key);
        cache.set(key, hit);
        return hit.promise;
    }
    const promise = make();
    const entry = { promise, size: 0 }; // il peso si conosce solo a caricamento finito
    cache.set(key, entry);
    promise.then((value) => {
        entry.size = sizeOf(value);
        // i volumi gia' mostrati restano vivi negli strati: si perde solo la copia in cache
        trimLru(cache, MAX_BYTES, key);
    }, () => cache.delete(key));
    return promise;
}

/** Byte del file, scaricati con il cookie di sessione dell'utente (mai il token nell'URL). */
async function download(fileId) {
    const response = await fetch(`${getApiRoot()}/file/${fileId}/download`, { credentials: 'same-origin' });
    if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
    }
    return response.arrayBuffer();
}

/** NVImage del file. `tag` (vuoto di default) separa i caricamenti della revisione: vedi loadLayer. */
export function loadVolume({ _id: fileId, name: fileName, size = 0 }, tag = '') {
    // la dimensione nella chiave: un PUT /file/:id/contents cambia il contenuto ma non l'id
    return remember(`${fileId}:${size}${tag ? `:${tag}` : ''}`, async () => {
        const start = performance.now();
        const buffer = await download(fileId);
        const downloaded = performance.now();
        // a niivue serve solo l'estensione: il nome vero non entra nei suoi messaggi
        const image = await NVImage.new(buffer, `${fileId}.${VOLUME_RE.exec(fileName)[1].toLowerCase()}`);
        console.debug(`[nifti_viewer] file ${fileId}: download ${Math.round(downloaded - start)} ms, ` +
            `decode ${Math.round(performance.now() - downloaded)} ms`);
        return image;
    }, (image) => decodedBytes(image.img));
}

/** ArrayBuffer di una superficie FreeSurfer: il mesh lo costruisce il viewer su ogni vista. */
export function loadSurfaceBytes({ _id: fileId, size = 0 }) {
    return remember(`surface:${fileId}:${size}`, () => download(fileId), (buffer) => buffer.byteLength);
}
