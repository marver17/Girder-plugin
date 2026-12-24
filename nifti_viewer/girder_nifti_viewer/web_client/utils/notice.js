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
