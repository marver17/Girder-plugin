// Lettere di orientamento (A, R, ...) del viewer: la scelta dell'utente sopravvive al ricaricamento.
// Chiave del plugin in localStorage, valore 'true' o 'false'. Senza scelta salvata le lettere sono visibili.
export const ORIENTATION_KEY = 'girder.nifti_viewer.orientationLabels';

/** Stato salvato delle lettere. `storage` si puo' passare (test); nel browser e' localStorage. */
export function orientationLabelsSaved(storage = globalThis.localStorage) {
    try {
        return storage.getItem(ORIENTATION_KEY) !== 'false';
    } catch {
        // storage disabilitato (privacy, cookie bloccati): si mostrano le lettere
        return true;
    }
}

/** Salva la scelta; se lo storage non c'e' la scelta vale solo per questa pagina. */
export function saveOrientationLabels(visible, storage = globalThis.localStorage) {
    try {
        storage.setItem(ORIENTATION_KEY, String(Boolean(visible)));
    } catch {
        // storage pieno o disabilitato: nessun errore per l'utente
    }
}
