import { NVImage } from '@niivue/niivue';
import events from '@girder/core/events';
import { getApiRoot } from '@girder/core/rest';

import { VOLUME_RE } from '../utils/layers';

// Cache dei volumi gia' scaricati e decodificati, per tutta la sessione della pagina (LRU), con un tetto
// sulla dimensione dei file (i volumi decodificati occupano di piu'): un BOLD 4D vale molti T1.
const MAX_BYTES = 512 * 1024 * 1024;
const cache = new Map(); // chiave -> {promise, size}

// login e logout emettono `g:login`: i volumi di un utente non restano per il successivo
events.on('g:login', () => cache.clear());

/** NVImage del file, scaricato con il cookie di sessione dell'utente (mai il token nell'URL). */
export function loadVolume({ _id: fileId, name: fileName, size = 0 }) {
    // la dimensione nella chiave: un PUT /file/:id/contents cambia il contenuto ma non l'id
    const key = `${fileId}:${size}`;
    if (cache.has(key)) {
        const hit = cache.get(key);
        cache.delete(key);
        cache.set(key, hit);
        return hit.promise;
    }
    const promise = (async () => {
        const start = performance.now();
        const response = await fetch(`${getApiRoot()}/file/${fileId}/download`, { credentials: 'same-origin' });
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        const buffer = await response.arrayBuffer();
        const downloaded = performance.now();
        // a niivue serve solo l'estensione: il nome vero non entra nei suoi messaggi
        const image = await NVImage.new(buffer, `${fileId}.${VOLUME_RE.exec(fileName)[1].toLowerCase()}`);
        console.debug(`[nifti_viewer] file ${fileId}: download ${Math.round(downloaded - start)} ms, ` +
            `decode ${Math.round(performance.now() - downloaded)} ms`);
        return image;
    })();
    cache.set(key, { promise, size });
    promise.catch(() => cache.delete(key));
    let total = [...cache.values()].reduce((sum, v) => sum + v.size, 0);
    for (const [k, v] of cache) {
        if (total <= MAX_BYTES || k === key) {
            break;
        }
        cache.delete(k); // i volumi gia' mostrati restano vivi negli strati: si perde solo la copia in cache
        total -= v.size;
    }
    return promise;
}
