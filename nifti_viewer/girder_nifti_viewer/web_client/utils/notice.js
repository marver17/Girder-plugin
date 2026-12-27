/**
 * Avviso da mostrare nella vista che si apre dopo una navigazione (es. "Surfaces are not shown in side by side").
 * Vive solo in memoria: mai nell'URL. Si legge una volta sola.
 */
let carried = null;

export function carryNotice(text) {
    carried = text || null;
}

export function takeNotice() {
    const text = carried;
    carried = null;
    return text;
}

/** Avvisi della barra del viewer: un elenco, senza duplicati; un avviso nuovo non cancella quelli presenti. */
export function addNotice(list, text) {
    return list.includes(text) ? list : [...list, text];
}

/** Toglie un avviso dall'elenco (es. l'avviso dell'asse quando il viewer torna a due pannelli). */
export function removeNotice(list, text) {
    return list.filter((t) => t !== text);
}
