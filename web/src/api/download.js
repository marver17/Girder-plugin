/** Download con le route di Girder: li fa il browser col cookie di sessione, mai il token nell'URL. */
import { getApiRoot } from './rest.js';

export const BIG_BYTES = 1e9; // oltre, prima si avvisa
// shortcut: `resource/download` in GET mette gli id nell'URL (limite tipico dei proxy, 8 kB); oltre serve un POST
const MAX_URL = 7000;

export const folderZip = (id) => `${getApiRoot()}/folder/${id}/download`;

/** Zip di piu' cose: `resources` = {folder: [id], item: [id], collection: [id]}. null se l'elenco e' troppo lungo. */
export function resourceZip(resources) {
    const kept = Object.fromEntries(Object.entries(resources).filter(([, ids]) => ids.length));
    const url = `${getApiRoot()}/resource/download?resources=${encodeURIComponent(JSON.stringify(kept))}`;
    return url.length > MAX_URL ? null : url;
}
