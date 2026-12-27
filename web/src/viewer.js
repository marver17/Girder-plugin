/** Logica pura del viewer dell'app: link, lettura della query ed errori. Il resto viene dal web client di nifti_viewer. */
import {
    VOLUME_RE, compareRoute, parseViewState,
} from '../../nifti_viewer/girder_nifti_viewer/web_client/utils/layers.js';
import { panelsFromParams, panelsRoute } from '../../nifti_viewer/girder_nifti_viewer/web_client/utils/panels.js';

/**
 * Cosa fa un evento `wheel` sul canvas: la rotella scorre le fette (scelta dell'utente: lo zoom e' sul trascinamento
 * col tasto destro); il pinch del trackpad, che il browser manda con ctrlKey, ingrandisce.
 * Ritorna {zoom: fattore}, {slice: 1 | -1} o null.
 */
export function wheelAction({ deltaX = 0, deltaY = 0, deltaMode = 0, ctrlKey = false, shiftKey = false }) {
    // Shift in certi sistemi sposta il passo sull'asse orizzontale
    const delta = (deltaY || (shiftKey ? deltaX : 0)) * (deltaMode === 1 ? 33 : 1);
    if (!delta) return null;
    if (!ctrlKey) return { slice: delta < 0 ? 1 : -1 };
    // un passo limitato: un pinch rapido non salta da un estremo all'altro
    return { zoom: Math.exp(-Math.max(-120, Math.min(120, delta)) * 0.01) };
}

export const ZOOM_RANGE = [0.25, 40];

/** Fattore di zoom per un trascinamento col destro di `dy` pixel: in su ingrandisce, come freeview. */
export const dragZoom = (dy) => Math.exp(-dy / 150);

/** L'avviso "altro soggetto" del modulo condiviso ne nomina uno solo: qui li elenca tutti. `panels`: identity(). */
export function allSubjects(warning, panels) {
    const others = [...new Set(panels.map((p) => p.sub).filter((sub) => sub && sub !== panels[0].sub))];
    if (!warning || others.length < 2) return warning;
    return warning.replace(/sub-[A-Za-z0-9]+ is another subject/,
        `${others.slice(0, -1).join(', ')} and ${others.at(-1)} are other subjects`);
}

export const viewerLink = (itemId) => `/nifti/compare?items=${itemId}`;
export const isVolume = (name) => VOLUME_RE.test(name);

/**
 * Gli stessi link della UI di oggi (`items`/`layers` o `panels`): solo id e parametri di visualizzazione.
 * `panels`: [{items, layers}] dal basso in alto, vuoto se il link non ha immagini.
 */
export function readLink(query) {
    return {
        panels: panelsFromParams(query),
        state: parseViewState(query),
        // il piano di default con 3 o 4 pannelli dipende dall'assenza di view= nel link
        hasView: query.view !== undefined,
    };
}

/** Route per lo stato a video; `panes`: [{layers}] con gli strati dal basso in alto, i pannelli vuoti non si scrivono. */
export function linkFor(panes, { view, at, surfaces }) {
    const shown = panes.filter((p) => p.layers.length)
        .map((p) => ({ items: p.layers.map((l) => l.id), layers: p.layers }));
    const state = { view, at: at?.map((v) => Number(v.toFixed(2))), surfaces };
    // come oggi: con un pannello solo il link resta `items=`
    return `/${panes.length === 1 ? compareRoute(shown[0].items, { ...state, layers: shown[0].layers })
        : panelsRoute(shown, state)}`;
}

/** Perche' un volume non si apre: il messaggio del server, se c'e'. */
export function loadError(error) {
    // il download dei volumi (volumeCache) riporta solo lo stato HTTP
    const status = error?.status || Number(/^HTTP (\d+)$/.exec(error?.message)?.[1]);
    let reason = error?.responseJSON?.message;
    if (!reason) {
        if (status === 401 || status === 403) reason = 'You don’t have access to this file. Sign in again or ask the dataset owner';
        else if (status) reason = `Girder could not send it (HTTP ${status}). Try again`;
        else reason = error?.message || 'Girder could not be reached. Check the connection';
    }
    return `Could not open an image: ${String(reason).trim().replace(/[.\s]+$/, '')}.`;
}
