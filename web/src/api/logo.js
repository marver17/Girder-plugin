/** Logo dell'istanza: file pubblico nella cartella "Logo" di girder-homepage, indicato da `homepage.logo`. */
import { restRequest } from './rest.js';

export const MAX_LOGO_BYTES = 200 * 1024;
const TYPES = { 'image/png': { ext: 'png', magic: [0x89, 0x50, 0x4e, 0x47] }, 'image/jpeg': { ext: 'jpg', magic: [0xff, 0xd8, 0xff] } };

/** Solo PNG e JPEG (niente SVG), controllati anche sui primi byte. Ritorna il motivo del rifiuto, o ''. */
export async function checkLogo(file) {
    const head = new Uint8Array(await file.slice(0, 4).arrayBuffer());
    if (!TYPES[file.type]?.magic.every((byte, i) => head[i] === byte)) return 'Choose a PNG or JPEG image.';
    if (file.size > MAX_LOGO_BYTES) return 'The image is larger than 200 KB. Choose a smaller one.';
    return '';
}

const call = (url, method, data, contentType) => restRequest({ url, method, data, contentType, error: null });

// il server fa json.loads delle stringhe (vedi settings.js); null riporta al predefinito
const setLogo = (id) => call('system/setting', 'PUT', {
    list: JSON.stringify([{ key: 'homepage.logo', value: id && JSON.stringify(id) }]),
});

/** L'item del file, se sta nella cartella Logo (si cancella solo cio' che il plugin tiene li'), altrimenti null. */
async function logoItem(fileId, folderId) {
    const { itemId } = await call(`file/${fileId}`);
    return (await call(`item/${itemId}`)).folderId === folderId ? itemId : null;
}

// si cancella l'item, non solo il file: in Girder un item senza file resterebbe nella cartella
const dropLogo = async (fileId, folderId) => {
    const itemId = await logoItem(fileId, folderId);
    if (itemId) await call(`item/${itemId}`, 'DELETE');
};

const assets = async () => (await call('homepage/assets'))['homepage.logo'];

/** Toglie il logo e cancella il file se sta nella cartella Logo. Ritorna un avviso se non si e' potuto cancellare. */
export async function removeLogo() {
    const old = (await call('homepage'))['homepage.logo'];
    await setLogo(null);
    if (!old) return '';
    return dropLogo(old, await assets()).then(() => '', () => 'The logo file could not be deleted.');
}

/** Carica e imposta il logo. Ritorna un avviso se il file sostituito non si e' potuto cancellare. */
export async function uploadLogo(file) {
    const folderId = await assets();
    const old = (await call('homepage'))['homepage.logo'];
    const upload = await call('file', 'POST', {
        parentType: 'folder', parentId: folderId, size: file.size, mimeType: file.type,
        name: `logo.${TYPES[file.type].ext}`, // non il nome scelto sul computer
    });
    const created = await call(`file/chunk?offset=0&uploadId=${upload._id}`, 'POST', file, 'application/octet-stream');
    try {
        await setLogo(created._id);
    } catch (e) {
        // solo un rifiuto certo: con un errore di rete l'impostazione puo' essere gia' passata
        if (e.status >= 400 && e.status < 500) await call(`item/${created.itemId}`, 'DELETE').catch(() => {});
        throw e;
    }
    if (!old) return '';
    return dropLogo(old, folderId).then(() => '', () => 'The previous logo file could not be deleted.');
}
