/**
 * Logica pura della revisione QC (ReviewView): navigazione fra i casi, tasti, validazione dell'esito e stato della
 * bozza. Nessuna chiamata REST e nessun DOM: si prova con node --test (test/review.test.js).
 */

/** Esiti, con la stessa parola che usa il server (POST :id/case/:caseId/outcome). */
export const OUTCOMES = ['pass', 'fail', 'review'];

/** Motivi predefiniti, nello stesso ordine di quelli del server. */
export const DEFAULT_REASONS = [
    { id: 'motion', label: 'Motion' },
    { id: 'artifact', label: 'Artifact' },
    { id: 'misregistration', label: 'Misregistration' },
    { id: 'segmentation_error', label: 'Segmentation error' },
    { id: 'wrong_image', label: 'Wrong image' },
    { id: 'other', label: 'Other' },
];

// Limite della nota: come MAX_NOTE del server (shortcut: costante duplicata, da tenere allineata)
export const NOTE_MAX = 1000;

const KEY_ACTIONS = new Map([
    ['1', 'pass'], ['2', 'fail'], ['3', 'review'],
    ['f', 'flicker'], [' ', 'next'], ['z', 'prev'],
]);

/** Azione di revisione per un tasto (già normalizzato da shortcutKey), o null. */
export function reviewAction(key) {
    return KEY_ACTIONS.get(key) ?? null;
}

/** Route del caso in revisione (`#nifti/review?set=&case=`). */
export function reviewRoute(setId, caseId) {
    return `nifti/review?set=${encodeURIComponent(setId)}&case=${encodeURIComponent(caseId)}`;
}

/** Parametri della route, sempre stringhe (vuote se mancano: la vista lo dice). */
export function parseReviewParams(params) {
    return { setId: String(params.set ?? ''), caseId: String(params.case ?? '') };
}

const byOrder = (queue) => [...queue].sort((a, b) => a.order - b.order);

/** Caso precedente (-1) o successivo (+1) nella coda, o null agli estremi o se il caso non c'e' piu'. */
export function caseNeighbour(queue, caseId, delta) {
    const cases = byOrder(queue);
    const at = cases.findIndex((c) => c.id === caseId);
    return at < 0 ? null : cases[at + delta] ?? null;
}

/** Primo caso senza un mio esito valido (superato = da rifare), altrimenti il primo; null a coda vuota. */
export function firstToReview(queue) {
    const cases = byOrder(queue);
    return cases.find((c) => !c.myOutcome || c.myOutcome.stale) ?? cases[0] ?? null;
}

/** "Case 3 of 12": posizione nella coda visibile (i casi non leggibili non ci sono). */
export function caseLabel(queue, caseId) {
    const cases = byOrder(queue);
    const at = cases.findIndex((c) => c.id === caseId);
    return at < 0 ? 'Case' : `Case ${at + 1} of ${cases.length}`;
}

/** Esito possibile solo con tutti gli strati obbligatori caricati (`statuses`: [{optional, loaded}]). */
export function judgeable(statuses) {
    return statuses.every((s) => s.optional || s.loaded);
}

/**
 * Perche' non si puo' dare l'esito adesso, o null se si puo'. `statuses` sono gli strati dopo il caricamento
 * (vedi layerStatuses); `setStatus` e' 'open' o 'closed' dal caso.
 */
export function judgeBlock({ caseLoaded, setStatus, statuses }) {
    if (!caseLoaded) {
        return 'Loading the case…';
    }
    if (setStatus === 'closed') {
        return 'This review set is closed.';
    }
    if (!statuses.length) {
        return 'Loading layers…';
    }
    if (judgeable(statuses)) {
        return null;
    }
    return `Outcome locked until these layers load: ${missingRequired(statuses).join(', ')}.`;
}

/**
 * Stato di ogni strato (in ordine di pila) dopo l'inserimento nella vista: caricato solo se il suo item e' in
 * `loadedIds`, cioe' e' entrato davvero in NiiVue. `errors` (Map id -> testo) spiega i mancanti.
 */
export function layerStatuses(layers, loadedIds, errors) {
    return layers.map((l) => {
        const loaded = loadedIds.has(l.itemId);
        return {
            name: l.name,
            role: l.role,
            optional: !!l.optional,
            loaded,
            error: loaded ? null : errors.get(l.itemId) ?? 'Could not show this layer.',
        };
    });
}

/** Nomi degli strati obbligatori che mancano, per dire all'utente perche' l'esito e' bloccato. */
export function missingRequired(statuses) {
    return statuses.filter((s) => !s.optional && !s.loaded).map((s) => s.name);
}

const sameSet = (a, b) => a.length === b.length && a.every((x) => b.includes(x));

/**
 * Esito da salvare (con `revision` del caso aperto): `draft` = {outcome?, reasons[], note}. Un pass non porta motivi; un fail ne richiede almeno uno.
 * Ritorna {body} con {outcome, reasons, note}, oppure {error} con il testo per l'utente.
 */
export function validateOutcome({ outcome, reasons, note, revision }, known = DEFAULT_REASONS) {
    if (!OUTCOMES.includes(outcome)) {
        return { error: 'Choose pass, fail or review.' };
    }
    const ids = new Set(known.map((r) => r.id));
    const picked = [...new Set(reasons)];
    if (picked.some((id) => !ids.has(id))) {
        return { error: 'Unknown reason: reload the page.' };
    }
    const text = String(note ?? '').trim();
    if (text.length > NOTE_MAX) {
        return { error: `The note is longer than ${NOTE_MAX} characters.` };
    }
    if (outcome === 'fail' && !picked.length) {
        return { error: 'A fail needs at least one reason.' };
    }
    // ordine della lista dei motivi, non quello dei click
    const ordered = outcome === 'pass' ? [] : known.map((r) => r.id).filter((id) => picked.includes(id));
    // revision: quella del caso aperto; il server risponde 409 se i file sono cambiati da allora
    return { body: { outcome, reasons: ordered, note: text, revision } };
}

/** Il server dice che i file del caso sono cambiati dopo l'apertura (409): si ricarica il caso. */
export function isRevisionConflict(e) {
    return e?.status === 409;
}

/**
 * Bozza diversa dall'ultimo esito salvato (o bozza piena senza esito): la navigazione si ferma per non perdere
 * i motivi o la nota. `saved` e' l'esito del server ({outcome, reasons, note}) o null.
 */
export function isDirty(draft, saved) {
    const note = draft.note.trim();
    if (!saved) {
        return draft.reasons.length > 0 || note !== '';
    }
    return !sameSet(draft.reasons, saved.reasons ?? []) || note !== (saved.note ?? '');
}

/** Il pulsante Save rifa' l'esito salvato con nota e motivi della bozza: serve un esito e una modifica. */
export function canResave(draft, saved, saving) {
    // un esito superato (file cambiati) va ridato con 1/2/3, non riproposto sui file nuovi
    return !!saved && !saved.stale && !saving && isDirty(draft, saved);
}

/** Testo leggibile di un errore: il messaggio del server se c'e', altrimenti generico. */
export function errorMessage(e) {
    return e?.responseJSON?.message || e?.message || 'The request failed.';
}

/**
 * Strati da caricare dal caso, nell'ordine della pila (base in fondo, come `items=` dell'URL): la base va per prima
 * e gli strati di superficie non si mostrano in V1. Ritorna null se il caso non ha una base.
 */
export function bottomUpLayers(layers) {
    const usable = layers.filter((l) => l.role !== 'surface');
    const base = usable.find((l) => l.role === 'base');
    return base ? [base, ...usable.filter((l) => l !== base)] : null;
}
