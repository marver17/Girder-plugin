/**
 * Vista affiancata: pannelli, modo del cursore e conversioni mm <-> frazione del volume. Logica pura
 * (nessun import girder/niivue): testabile con `node --test`.
 */
import { MAX_LAYERS, layerParam, mmToVoxel, parseViewState, spaceOf, voxelToMm } from './layers.js';

export const MAX_PANELS = 4;
export const MAX_PANEL_LAYERS = 16;
// spazi di template (nomi TemplateFlow): stesso spazio = stessa posizione in mm anche fra soggetti diversi
const TEMPLATE_SPACE = /^(MNI|fsaverage|fsLR|OASIS|NKI|PNC|UNCInfant|WHS)/;

/** Avviso per un pannello di un altro soggetto: il cursore segue la posizione relativa, senza registrazione. */
export function subjectWarning(sub) {
    return `${sub} is another subject: the cursor follows the relative position in each volume, not mm (no registration applied)`;
}

/** Senza `sub-` (dati non BIDS) non si sa se il soggetto e' lo stesso: lo si dice, senza affermarlo. */
export const PANEL_CURSOR_WARNING = 'Cannot verify that panels show the same subject: the cursor follows the relative position in each volume, not mm (no registration applied)';

/** Stesso soggetto, sessioni diverse: il cursore resta in mm (scanner), giusto solo se le sessioni sono coregistrate. */
export function sessionWarning(sub) {
    return `Panels show different sessions of ${sub}: the cursor uses scanner mm, correct only if the sessions are coregistered (no registration applied)`;
}

const ITEM_ID = /^[0-9a-f]{24}$/i;
const DEFAULT_LAYER = { outline: false, visible: true };

/**
 * `panels=` nell'URL: pannelli separati da `|`; ogni pannello e' `id,id:strati`, con gli strati nella sintassi
 * di `layers=` (separati da `~`, nello stesso ordine degli id). Oltre 4 pannelli o 16 strati in totale si tronca;
 * gli id non validi e i duplicati si scartano, con i loro strati.
 */
export function parsePanels(value) {
    const panels = [];
    let budget = MAX_PANEL_LAYERS;
    for (const text of String(value || '').split('|').slice(0, MAX_PANELS)) {
        const [idsText = '', layersText = ''] = text.split(':');
        const layers = parseViewState({ layers: layersText }).layers;
        const items = [];
        const kept = [];
        idsText.split(',').forEach((id, i) => {
            if (ITEM_ID.test(id) && !items.includes(id)) {
                items.push(id);
                kept.push(layers[i] || DEFAULT_LAYER);
            }
        });
        const n = Math.min(items.length, MAX_LAYERS, budget);
        if (n) {
            budget -= n;
            panels.push({ items: items.slice(0, n), layers: kept.slice(0, n) });
        }
    }
    return panels;
}

/** Inverso di parsePanels: `panels` e' [{items: [id], layers: [strato]}] con gli strati nello stesso ordine. */
export function serializePanels(panels) {
    return panels.map((p) => `${p.items.join(',')}:${p.layers.map(layerParam).join('~')}`).join('|');
}

/**
 * Pannelli dall'URL. Senza `panels=` il link resta un pannello unico, come `items=`/`layers=` di oggi
 * (vuoto se non ci sono item). Con `panels=` presente comanda lui, anche se non valido (allora nessun pannello).
 */
export function panelsFromParams(params) {
    if (params.panels !== undefined) {
        return parsePanels(params.panels);
    }
    // items= e layers= di oggi sono gia' un pannello nella sintassi di parsePanels
    return parsePanels(`${String(params.items ?? '')}:${String(params.layers ?? '')}`);
}

/**
 * Modo del cursore e avviso (o null). `panels` e' [{name, sub, ses}], `sub` e `ses` come `sub-XX` / `ses-XX` o null.
 * Stesso soggetto: 'mm' (con avviso se le sessioni sono diverse). Soggetti diversi: 'mm' solo se tutti i pannelli
 * stanno nello stesso spazio di template, altrimenti 'relative' con l'avviso del primo soggetto diverso.
 */
export function cursorMode(panels) {
    if (panels.length < 2) {
        return { mode: 'mm', warning: null };
    }
    const [first] = panels;
    if (first.sub && panels.every((p) => p.sub === first.sub)) {
        const otherSession = panels.some((p) => p.ses !== first.ses);
        return { mode: 'mm', warning: otherSession ? sessionWarning(first.sub) : null };
    }
    const space = spaceOf(first.name);
    const template = !!space && TEMPLATE_SPACE.test(space) && panels.every((p) => spaceOf(p.name) === space);
    if (template) {
        return { mode: 'mm', warning: null };
    }
    const other = panels.find((p) => p.sub !== first.sub);
    return { mode: 'relative', warning: other?.sub ? subjectWarning(other.sub) : PANEL_CURSOR_WARNING };
}

/**
 * Scatola del volume in mm (RAS): minimo e massimo per asse anatomico sugli 8 angoli della griglia dei voxel.
 * `affine` 4x4 per righe come hdr.affine di NiiVue, `dims` in formato NIfTI [n, x, y, z].
 */
function rasBox(affine, dims) {
    const span = [1, 2, 3].map((a) => Math.max((dims[a] || 1) - 1, 0));
    const lo = [Infinity, Infinity, Infinity];
    const hi = [-Infinity, -Infinity, -Infinity];
    for (let c = 0; c < 8; c++) {
        const mm = voxelToMm(affine, span.map((n, a) => ((c >> a) & 1 ? n : 0)));
        mm.forEach((v, a) => {
            lo[a] = Math.min(lo[a], v);
            hi[a] = Math.max(hi[a], v);
        });
    }
    return { lo, hi };
}

/**
 * Frazione (0 lato minimo, 1 lato massimo) del punto `mm` lungo ogni asse RAS della scatola del volume: "stessa
 * frazione" vuol dire stessa posizione relativa al campo di vista di ciascun volume, lungo gli stessi assi anatomici,
 * anche fra orientamenti diversi (LIA di FreeSurfer contro RAS); non e' la linea mediana del paziente.
 * Con un volume obliquo la scatola contiene la griglia ruotata: vicino ai bordi il punto puo' cadere fuori dai voxel.
 */
export function mmToFraction(affine, dims, mm) {
    // affine non invertibile: nessuna frazione sensata, il pannello di destinazione resta fermo
    if (!mmToVoxel(affine, mm).every(Number.isFinite)) return [NaN, NaN, NaN];
    const { lo, hi } = rasBox(affine, dims);
    return mm.map((v, a) => (hi[a] > lo[a] ? (v - lo[a]) / (hi[a] - lo[a]) : 0));
}

/** Inversa di mmToFraction: punto in mm (RAS) per la frazione `fraction` della scatola del volume. */
export function fractionToMm(affine, dims, fraction) {
    const { lo, hi } = rasBox(affine, dims);
    const mm = fraction.map((f, a) => lo[a] + f * (hi[a] - lo[a]));
    // affine degenere sul volume sorgente: la frazione e' NaN, e il pannello di destinazione resta fermo
    return mm.every(Number.isFinite) ? mm : null;
}

/**
 * Route della vista affiancata: `panels=` (pannelli con i loro strati) e le impostazioni globali `view=` e `at=`.
 * Un pannello vuoto non si scrive: non ha id da riaprire.
 */
export function panelsRoute(panels, state) {
    let route = `nifti/compare?panels=${serializePanels(panels)}`;
    if (state.view !== null && state.view !== undefined) {
        route += `&view=${state.view}`;
    }
    if (state.at) {
        route += `&at=${state.at.join(',')}`;
    }
    if (state.surfaces) {
        route += `&surfaces=${state.surfaces.join(',')}`;
    }
    return route;
}

/**
 * Punto mm per ciascun pannello quando il pannello `source` sposta il cursore in `mm`; null per la sorgente e per i
 * pannelli senza base. `bases` e' [{affine, dims} | null] nell'ordine dei pannelli. 'mm': stessa posizione in mm;
 * 'relative': stessa frazione del volume base della sorgente, riportata su ciascuna base.
 */
export function cursorTargets(mode, source, mm, bases) {
    const src = bases[source];
    if (!src) {
        return bases.map(() => null); // sorgente vuota: nulla da riportare
    }
    const fraction = mode === 'relative' ? mmToFraction(src.affine, src.dims, mm) : null;
    return bases.map((b, i) => {
        if (i === source || !b) {
            return null;
        }
        return fraction ? fractionToMm(b.affine, b.dims, fraction) : mm;
    });
}

/**
 * Scala e zoom collegati. `geoms` e' [{ppm, center} | null] per pannello: pixel per mm a zoom 1 e centro del campo di
 * vista della base (mm del pan di NiiVue). `shared` e' {zoom, offset}: zoom dell'utente e spostamento del centro della
 * vista. Ritorna il pan2Dxyzmm di ogni pannello (null se vuoto): tutti alla scala del volume che ci sta per intero con
 * meno pixel per mm; in 'mm' lo stesso punto al centro (quello del primo pannello piu' lo spostamento), in 'relative'
 * ognuno il proprio centro piu' lo spostamento. NiiVue mostra [(min - pan) / zoom, (max - pan) / zoom].
 */
export function linkedPans(geoms, shared, mode) {
    const filled = geoms.filter(Boolean);
    const target = Math.min(...filled.map((g) => g.ppm));
    return geoms.map((g) => {
        if (!g) {
            return null;
        }
        const zoom = shared.zoom * (target / g.ppm);
        const centre = mode === 'relative' ? g.center : filled[0].center;
        return [...[0, 1, 2].map((i) => g.center[i] - zoom * (centre[i] + shared.offset[i])), zoom];
    });
}

/** Inversa di linkedPans: lo stato condiviso dal pan che l'utente ha dato al pannello `source`. */
export function sharedFromPan(geoms, source, pan, mode) {
    const filled = geoms.filter(Boolean);
    const g = geoms[source];
    const centre = mode === 'relative' ? g.center : filled[0].center;
    return {
        zoom: pan[3] * (g.ppm / Math.min(...filled.map((f) => f.ppm))),
        offset: [0, 1, 2].map((i) => (g.center[i] - pan[i]) / pan[3] - centre[i]),
    };
}

/** Nuovo pan per uno zoom di `factor`: come la rotella di NiiVue, il punto `mm` (mirino) resta fermo. */
export function zoomPan(pan, factor, mm) {
    const zoom = pan[3] * factor;
    return [...[0, 1, 2].map((i) => pan[i] + (pan[3] - zoom) * mm[i]), zoom];
}

/**
 * Il pannello su cui (ri)creare il selettore di soggetto, o null se quello `current` ({sub, ses, root}) serve ancora
 * a un pannello o nessun pannello ha soggetto e dataset. `panes` e' [{sub, ses, root}].
 */
export function pickerPane(panes, current) {
    const same = (p) => p.sub === current.sub && p.ses === current.ses && p.root === current.root;
    if (current && panes.some(same)) {
        return null;
    }
    const index = panes.findIndex((p) => p.sub && p.root);
    return index < 0 ? null : index;
}

/**
 * `run` al prossimo fotogramma, o dopo `delay` ms se il fotogramma non arriva (finestra nascosta: li'
 * requestAnimationFrame non scatta). Ritorna la funzione che annulla.
 */
export function nextFrame(run, { raf = requestAnimationFrame, caf = cancelAnimationFrame, delay = 100 } = {}) {
    let frame = null;
    let timer = null;
    let done = false;
    const cancel = () => {
        done = true;
        caf(frame);
        clearTimeout(timer);
    };
    const go = () => {
        if (!done) {
            cancel();
            run();
        }
    };
    frame = raf(go);
    timer = setTimeout(go, delay);
    return cancel;
}
