/** Logica pura del viewer a strati (nessun import girder/niivue): testabile con `node --test`. */
import { displayRgb } from './labels.js';

export const VOLUME_RE = /\.(nii|nii\.gz|mgz)$/i;
export const MAX_LAYERS = 8;
// shortcut: la LUT delle etichette e' una texture larga quanto il valore massimo; oltre 16383 certe GPU
// non la reggono. Rimappare i valori se servono atlanti con indici piu' alti.
const MAX_LABEL = 16383;

const FS_RE = /(^|[._+-])(aseg|aparc|wmparc|synthseg|entowm|mca-dura|vsinus|ribbon)([._+-]|$)/i;
const LABEL_RE = /(_(dseg|mask)\.(nii|nii\.gz|mgz)$)|((^|[._-])(seg|label|labels|lesion)([._-]|$))/i;

/** 'freesurfer' | 'labels' | 'image', dedotto dal nome (l'utente puo' cambiarlo). */
export function segmentationKind(name) {
    if (FS_RE.test(name)) {
        return 'freesurfer';
    }
    return LABEL_RE.test(name) ? 'labels' : 'image';
}

export function moveLayer(layers, index, delta) {
    const out = layers.slice();
    const to = index + delta;
    if (to >= 0 && to < out.length) {
        out.splice(to, 0, ...out.splice(index, 1));
    }
    return out;
}

export function sidecarTsvName(name) {
    return name.replace(VOLUME_RE, '.tsv');
}

/**
 * LUT per le sole etichette presenti nel volume, nel formato di niivue ({R,G,B,A,I}) piu' `names`.
 * `table` e' una Map(indice -> {name, rgb}) (FreeSurfer o dseg.tsv), anche assente.
 */
export function buildLabelLut(values, table) {
    const I = [...new Set([0, ...values])].filter((v) => v >= 0 && v <= MAX_LABEL).sort((a, b) => a - b);
    const lut = { R: [], G: [], B: [], A: [], I, names: new Map() };
    for (const label of I) {
        const entry = table?.get(label);
        const [r, g, b] = displayRgb(entry, label);
        lut.R.push(r);
        lut.G.push(g);
        lut.B.push(b);
        lut.A.push(label === 0 ? 0 : 255);
        lut.names.set(label, entry?.name || (label === 0 ? 'Background' : `Label ${label}`));
    }
    return lut;
}

export const COLORMAPS = ['gray', 'red', 'green', 'blue', 'hot', 'cool', 'warm', 'winter', 'viridis', 'plasma', 'inferno', 'jet'];
export const KINDS = { image: 'Image', freesurfer: 'Labels (FreeSurfer LUT)', labels: 'Labels (generic)' };

export function round4(value) {
    return Number(value.toPrecision(4));
}

/** Uno strato nel formato di `layers=` dell'URL (campi in ordine fisso, vedi parseViewState). */
export function layerParam(l) {
    // con una LUT scelta il campo frame c'e' sempre (0 = primo frame), poi l'id della LUT
    const tail = l.lutItemId ? [l.frame || 0, l.lutItemId] : l.frame ? [l.frame] : [];
    return [l.colormap, l.window, l.level, l.opacity, l.kind, Number(l.outline), Number(l.visible), ...tail].join(',');
}

/**
 * Route del confronto; `state` (solo parametri di visualizzazione) e' {view, at, layers[], surfaces?} nell'ordine
 * di itemIds. `surfaces` sono gli id delle superfici accese: anche `[]` (tutte spente) va scritto.
 */
export function compareRoute(itemIds, state) {
    let route = `nifti/compare?items=${itemIds.join(',')}`;
    if (state) {
        route += `&view=${state.view}${state.at ? `&at=${state.at.join(',')}` : ''}&layers=${state.layers.map(layerParam).join('~')}`;
        if (state.surfaces) {
            route += `&surfaces=${state.surfaces.join(',')}`;
        }
    }
    return route;
}

/**
 * Valore di `surfaces=` per l'URL. `found`: la ricerca ha trovato superfici (allora conta `visible`); altrimenti
 * restano quelle del link. Con il rendering software una lista vuota non si scrive, per chi apre con la GPU.
 */
export function surfacesForUrl({ found, visible, fromLink, software }) {
    const ids = found ? visible : fromLink;
    return ids && !(software && !ids.length) ? ids : undefined;
}

/** Renderer WebGL senza accelerazione hardware (SwiftShader, llvmpipe): il viewer e' lento. */
export function isSoftwareRenderer(renderer) {
    return /swiftshader|llvmpipe/i.test(String(renderer || ''));
}

/** Tre numeri separati da spazi o virgole, altrimenti null. */
export function parseTriple(text) {
    const parts = String(text ?? '').split(/[\s,;]+/).filter(Boolean).map(Number);
    return parts.length === 3 && parts.every(Number.isFinite) ? parts : null;
}

/** Stato letto dall'URL: cio' che non e' valido viene ignorato. */
export function parseViewState(params) {
    const number = (v) => (v === undefined || v === '' ? NaN : Number(v));
    const layers = (params.layers ? String(params.layers).split('~') : []).slice(0, MAX_LAYERS).map((text) => {
        const [colormap, window, level, opacity, kind, outline, visible, frame, lutItemId] = text.split(',');
        const layer = { outline: outline === '1', visible: visible !== '0' };
        if (COLORMAPS.includes(colormap)) {
            layer.colormap = colormap;
        }
        if (number(window) > 0 && Number.isFinite(number(window))) {
            layer.window = number(window);
        }
        if (Number.isFinite(number(level))) {
            layer.level = number(level);
        }
        if (number(opacity) >= 0 && number(opacity) <= 1) {
            layer.opacity = number(opacity);
        }
        if (Object.hasOwn(KINDS, kind)) {
            layer.kind = kind;
        }
        if (Number.isInteger(number(frame)) && number(frame) > 0) {
            layer.frame = number(frame); // il limite superiore dipende dal volume
        }
        if (/^[0-9a-f]{24}$/i.test(lutItemId ?? '')) {
            layer.lutItemId = lutItemId; // LUT scelta da un item Girder: caricata dal viewer
        }
        return layer;
    });
    return {
        view: /^[0-4]$/.test(params.view) ? Number(params.view) : null,
        at: parseTriple(params.at),
        layers,
        // assente = scelta di default (accese se la GPU c'e'); presente anche vuoto = tutte spente
        ...(params.surfaces !== undefined && { surfaces: parseCompareItems(params.surfaces) }),
    };
}

/** mm (RAS) del voxel `ijk` del file; affine 4x4 per righe. */
export function voxelToMm(affine, ijk) {
    return [0, 1, 2].map((r) => affine[r][0] * ijk[0] + affine[r][1] * ijk[1] + affine[r][2] * ijk[2] + affine[r][3]);
}

/** Voxel continuo (non arrotondato, ordine dell'header) del punto `mm`: inversa dell'affine 4x4. */
export function mmToVoxel(affine, mm) {
    const [[a, b, c], [d, e, f], [g, h, i]] = affine;
    const inv = [
        [e * i - f * h, c * h - b * i, b * f - c * e],
        [f * g - d * i, a * i - c * g, c * d - a * f],
        [d * h - e * g, b * g - a * h, a * e - b * d],
    ];
    const det = a * inv[0][0] + b * inv[1][0] + c * inv[2][0];
    const delta = [0, 1, 2].map((r) => mm[r] - affine[r][3]);
    return inv.map((row) => (row[0] * delta[0] + row[1] * delta[1] + row[2] * delta[2]) / det);
}

/** Voxel del file (ordine dell'header, non la griglia RAS di NiiVue) che contiene il punto `mm`. */
export function fileVoxel(affine, mm) {
    return mmToVoxel(affine, mm).map((v) => Math.round(v));
}

/** Valore (primo frame) al voxel del file, o null se fuori dal volume. */
export function voxelValue(img, dims, ijk, slope = 1, inter = 0) {
    if (!ijk.every((v, a) => v >= 0 && v < dims[a + 1])) {
        return null;
    }
    return img[ijk[0] + dims[1] * (ijk[1] + dims[2] * ijk[2])] * (slope || 1) + (inter || 0);
}

/** Impostazioni iniziali per i volumi FreeSurfer noti (intensita' 0-255). */
export function freesurferPreset(name, isBase) {
    if (/^(T1|orig|nu|norm|brain)\.mgz$/i.test(name)) {
        return { window: 255, level: 127.5 };
    }
    if (/^brainmask(\.auto)?\.mgz$/i.test(name)) {
        // sopra un'anatomica: colore "heat", con lo sfondo (0) sotto la soglia e quindi trasparente
        return isBase ? { window: 255, level: 127.5 } : { window: 254, level: 128, colormap: 'hot', opacity: 0.4 };
    }
    return null;
}

/**
 * Passo [R, A, S] in voxel per un tasto; `plane` e' 0 assiale, 1 coronale, 2 sagittale.
 * Convenzione radiologica: la sinistra dello schermo e' la destra del paziente (nel sagittale il posteriore).
 */
export function keyStep(code, plane) {
    const [horizontal, left, vertical, through] = [[0, 1, 1, 2], [0, 1, 2, 1], [1, -1, 2, 0]][plane];
    const move = {
        ArrowLeft: [horizontal, left],
        ArrowRight: [horizontal, -left],
        ArrowUp: [vertical, 1],
        ArrowDown: [vertical, -1],
        PageUp: [through, 1],
        PageDown: [through, -1],
    }[code];
    if (!move) {
        return null;
    }
    const step = [0, 0, 0];
    step[move[0]] = move[1];
    return step;
}

/** Input dall'URL: solo id Girder validi, senza duplicati, al massimo MAX_LAYERS. */
export function parseCompareItems(value) {
    const ids = String(value || '').split(',').filter((id) => /^[0-9a-f]{24}$/i.test(id));
    return [...new Set(ids)].slice(0, MAX_LAYERS);
}

/** Bounding box in mm (RAS) di un volume: affine 4x4 per righe, dims in formato NIfTI [n, x, y, z]. */
export function boundingBox(affine, dims) {
    const min = [Infinity, Infinity, Infinity];
    const max = [-Infinity, -Infinity, -Infinity];
    for (let corner = 0; corner < 8; corner++) {
        const voxel = [0, 1, 2].map((a) => ((corner >> a) & 1 ? dims[a + 1] - 0.5 : -0.5));
        for (let r = 0; r < 3; r++) {
            const mm = affine[r][0] * voxel[0] + affine[r][1] * voxel[1] + affine[r][2] * voxel[2] + affine[r][3];
            min[r] = Math.min(min[r], mm);
            max[r] = Math.max(max[r], mm);
        }
    }
    return { min, max };
}

export function boxesOverlap(a, b) {
    return [0, 1, 2].every((i) => a.min[i] < b.max[i] && b.min[i] < a.max[i]);
}

/** sub-/ses- dai nomi delle cartelle, dalla piu' vicina alla piu' lontana. */
export function bidsEntities(names) {
    const find = (re) => names.map((n) => re.exec(n)?.[1]).find(Boolean) || null;
    return { sub: find(/(?:^|_)(sub-[A-Za-z0-9]+)/), ses: find(/(?:^|_)(ses-[A-Za-z0-9]+)/) };
}

/** Chiave BIDS di un volume senza le etichette di soggetto e sessione, uguale fra sessioni diverse. */
function bidsKey({ path, name }, { sub, ses }) {
    let key = `${path}/${name}`;
    if (ses) {
        key = key.replace(new RegExp(`[_/]${ses}(?![A-Za-z0-9])`, 'g'), '');
    }
    return key.replace(new RegExp(`${sub}(?![A-Za-z0-9])`, 'g'), 'sub-*');
}

/**
 * Id degli strati corrispondenti nella sessione `to`, o null. `layers` e `candidates` sono {id, path, name}
 * con `path` relativo alla radice del dataset; `from`/`to` sono {sub, ses}. Uno strato senza `sub-` resta.
 */
export function remapLayers(layers, from, to, candidates) {
    const byKey = new Map();
    for (const c of candidates) {
        const key = bidsKey(c, to);
        if (!byKey.has(key)) {
            byKey.set(key, c.id);
        }
    }
    return layers.map((l) => (/(^|[/_])sub-/.test(`${l.path}/${l.name}`) ? byKey.get(bidsKey(l, from)) || null : l.id));
}

/** Vero solo se i due nomi dichiarano lo stesso `space-`: allora i mm sono confrontabili. */
export function spaceOf(name) {
    return /(?:^|_)space-([A-Za-z0-9]+)/.exec(name)?.[1] ?? null;
}

export function sharedSpace(a, b) {
    return !!spaceOf(a) && spaceOf(a) === spaceOf(b);
}

const SUBJECT_DIR = /^sub-[A-Za-z0-9]+$/;

/**
 * Dataset BIDS della catena di cartelle (dalla piu' vicina): {root: dove stanno i `sub-*`, derivatives, base:
 * genitore di `derivatives`}. `childNamed(cartella, nome)` -> [cartella] o []. Non si risale oltre.
 */
export async function findDataset(chain, childNamed) {
    const inDerivatives = chain.findIndex((c) => c.name === 'derivatives');
    const none = { root: null, derivatives: null, base: null };
    if (inDerivatives >= 0) {
        const base = chain[inDerivatives + 1];
        if (!base) {
            return none;
        }
        const [raw] = await childNamed(base, 'rawdata');
        const [derivatives] = await childNamed(base, 'derivatives');
        return { root: raw || base, derivatives: derivatives || null, base };
    }
    const subject = chain.findIndex((c) => SUBJECT_DIR.test(c.name));
    const root = subject >= 0 ? chain[subject + 1] : null;
    if (!root) {
        return none;
    }
    let base = root;
    let [derivatives] = await childNamed(root, 'derivatives');
    const parent = chain[subject + 2];
    if (!derivatives && root.name === 'rawdata' && parent) {
        [derivatives] = await childNamed(parent, 'derivatives');
        base = derivatives ? parent : root;
    }
    return { root, derivatives: derivatives || null, base };
}

/** Percorso della cartella dell'item dentro il dataset; fuori dal dataset, la catena intera. */
export function relPath(chain, { root, base }) {
    const end = chain.findIndex((c) => c._id === root?._id || c._id === base?._id);
    return chain.slice(0, end < 0 ? chain.length : end).map((c) => c.name).reverse().join('/');
}

/**
 * Valori di un volume di etichette come Int16/Uint16 (il contorno di NiiVue non funziona con int32 e float),
 * o null se non sono interi che stanno in 16 bit. Senza perdita: si applica sul posto al volume in cache, condiviso
 * con le altre viste (gli arrotondati per la legenda li fa la copia di shownVolume).
 */
export function toLabel16(img, slope = 1, inter = 0) {
    let min = 0;
    let max = 0;
    for (const raw of img) {
        const value = raw * (slope || 1) + (inter || 0);
        if (!Number.isInteger(value)) {
            return null;
        }
        min = Math.min(min, value);
        max = Math.max(max, value);
    }
    let Type = null;
    if (min >= -32768 && max <= 32767) {
        Type = Int16Array;
    } else if (min >= 0 && max <= 65535) {
        Type = Uint16Array;
    }
    if (!Type) {
        return null;
    }
    // ciclo esplicito: `TypedArray.from` con funzione costa secondi su volumi da 16 M di voxel
    const out = new Type(img.length);
    for (let i = 0; i < img.length; i++) {
        out[i] = img[i] * (slope || 1) + (inter || 0);
    }
    return out;
}

/** Etichette int32/float a 16 bit, sul volume dato: conversione senza perdita (se possibile), una volta per volume. */
export function asLabel16(volume) {
    const { hdr } = volume;
    // con scala i valori letti devono essere quelli scalati (la LUT e la legenda li usano): si converte anche uint8/int16
    const scaled = (hdr.scl_slope || 1) !== 1 || !!hdr.scl_inter;
    // 2 uint8, 4 int16, 512 uint16: gia' adatti senza scala
    if ((scaled || ![2, 4, 512].includes(hdr.datatypeCode)) && !volume.label16Done) {
        volume.label16Done = true; // anche quando non si converte: niente nuova scansione a ogni ridisegno
        const img = toLabel16(volume.img, hdr.scl_slope, hdr.scl_inter);
        if (img) {
            volume.img = img;
            hdr.datatypeCode = img instanceof Int16Array ? 4 : 512;
            hdr.numBitsPerVoxel = 16;
            hdr.scl_slope = 1;
            hdr.scl_inter = 0;
        }
    }
}

/**
 * Copia di un volume per un altro viewer: condivide l'array dei voxel (niente memoria in piu'), ma colormap, cal_min
 * e opacita' sono proprie. Le proprieta' non assegnate sulla copia (img, hdr) restano quelle del volume in cache:
 * per convertire un'etichetta si assegna sulla copia (asLabel16 su copia), altrimenti le copie fatte prima
 * leggerebbero un array di tipo diverso dal loro hdr.
 */
export function sharedCopy(volume) {
    const copy = Object.create(volume);
    copy.hdr = { ...volume.hdr };
    return copy;
}

/**
 * Parametri di visualizzazione di uno strato che passano al soggetto successivo (cambio soggetto/sessione), LUT
 * compresa: la LUT scelta da un item resta valida anche nella sessione nuova.
 */
export function layerViewState(l) {
    return {
        colormap: l.colormap, kind: l.kind, opacity: l.opacity, visible: l.visible, outline: l.outline,
        frame: l.frame, lutItemId: l.lutItemId,
    };
}

/**
 * Nomi che un file sidecar (es. dseg.tsv) puo' avere nelle cartelle superiori, dal piu' specifico al piu' generico
 * (ereditarieta' BIDS): prima via sub-/ses-, poi le altre entita' da sinistra, fino al solo suffisso.
 */
export function sidecarCandidates(tsvName) {
    const parts = tsvName.replace(/\.tsv$/, '').split('_');
    const suffix = parts.pop();
    const noSubSes = parts.filter((p) => !/^(sub|ses)-/.test(p));
    const lists = [parts, noSubSes];
    for (let i = 1; i < noSubSes.length; i++) {
        lists.push(noSubSes.slice(i));
    }
    lists.push([]);
    return [...new Set(lists.map((l) => [...l, suffix].join('_') + '.tsv'))];
}

/** Lettera (minuscola) di una scorciatoia, o null se l'evento e' digitazione o una combinazione. */
export function shortcutKey(e) {
    const { tagName, type } = e.target;
    const typing = /^(SELECT|TEXTAREA)$/.test(tagName)
        || (tagName === 'INPUT' && !/^(checkbox|radio|range|button)$/.test(type));
    return typing || e.ctrlKey || e.metaKey || e.altKey || e.repeat ? null : e.key.toLowerCase();
}

/** Memoria di un volume decodificato; almeno 2 byte per voxel, per l'eventuale copia delle etichette. */
export function decodedBytes(img) {
    return img.length * Math.max(img.BYTES_PER_ELEMENT, 2);
}

/** Toglie dalla Map (ordinata dal meno recente) le voci {size} oltre `maxBytes`, mai `keep`. */
export function trimLru(cache, maxBytes, keep) {
    let total = [...cache.values()].reduce((sum, v) => sum + v.size, 0);
    for (const [key, { size }] of cache) {
        if (total <= maxBytes) {
            break;
        }
        if (key !== keep && size) {
            cache.delete(key);
            total -= size;
        }
    }
}

/**
 * Cambio di sessione che ricorda gli strati richiesti: `present` (dal basso in alto, {id, name, path, state})
 * sono quelli a video, `missing` quelli gia' persi per strada ({..., from, index}). Ritorna {kept, missing}.
 */
export function switchLayers(present, missing, from, to, candidates) {
    const wanted = present.map((l) => ({ ...l, from }));
    for (const lost of missing) {
        wanted.splice(lost.index, 0, lost);
    }
    const result = { kept: [], missing: [] };
    wanted.forEach((entry, index) => {
        const [id] = remapLayers([entry], entry.from, to, candidates);
        // oltre MAX_LAYERS lo strato resta fra i mancanti: torna quando c'e' posto, invece di sparire troncato
        if (id && !result.kept.some((k) => k.id === id) && result.kept.length < MAX_LAYERS) {
            result.kept.push({ ...entry, id });
        } else {
            result.missing.push({ ...entry, index });
        }
    });
    return result;
}

/**
 * Aggiunge piu' volumi a NiiVue senza ridisegnare a ogni aggiunta (lo fa poi il chiamante). Uno strato che
 * fa lanciare `addVolume` resta fuori e va a `onError`. Ritorna gli strati aggiunti, nell'ordine dato.
 */
export function addVolumes(nv, entries, build, onError) {
    const added = [];
    nv.updateGLVolume = () => {};
    try {
        for (const entry of entries) {
            let layer = null;
            try {
                layer = build(entry);
                nv.addVolume(layer.volume);
                added.push(layer);
            } catch (e) {
                const at = nv.volumes.indexOf(layer?.volume);
                if (at >= 0) {
                    nv.volumes.splice(at, 1);
                }
                onError(entry, e);
            }
        }
    } finally {
        delete nv.updateGLVolume;
    }
    return added;
}

/**
 * Scansione dei bersagli: `targets` e' un iteratore asincrono (riprendibile). Ritorna il primo che
 * `take(bersaglio, saltati)` accetta (false = non va bene, si passa al successivo). Dopo `limit` saltati si ferma
 * senza consumare altro (`capped`): la chiamata successiva con lo stesso iteratore riprende dal candidato dopo.
 * `progress` ({skipped, cancelled}): `skipped` conta i saltati di questa chiamata; con `cancelled` a true la scansione
 * si ferma (`cancelled`). shortcut: `limit` limita le scansioni per chiamata; oltre serve una route che dica quali
 * soggetti hanno i volumi.
 */
export async function firstAccepted(targets, take, limit, progress = { skipped: 0, cancelled: false }) {
    progress.skipped = 0;
    for (;;) {
        if (progress.cancelled) {
            return { target: null, skipped: progress.skipped, capped: false, cancelled: true };
        }
        if (progress.skipped >= limit) {
            return { target: null, skipped: progress.skipped, capped: true, cancelled: false };
        }
        const { value, done } = await targets.next();
        if (done) {
            return { target: null, skipped: progress.skipped, capped: false, cancelled: false };
        }
        if (progress.cancelled) {
            return { target: null, skipped: progress.skipped, capped: false, cancelled: true };
        }
        if ((await take(value, progress.skipped)) !== false) {
            return { target: value, skipped: progress.skipped, capped: false, cancelled: false };
        }
        progress.skipped += 1;
    }
}

/** Messaggio per uno strato che non si carica: il motivo del server, senza il punto finale che c'e' gia' in fondo. */
export function loadFailedText(e) {
    const reason = [401, 403].includes(e?.status) ? 'access denied'
        : e?.responseJSON?.message || e?.message || 'request failed';
    return `Could not load a layer: ${String(reason).trim().replace(/[.\s]+$/, '')}.`;
}

/** Avviso dopo P/N che ha saltato soggetti o sessioni senza i volumi mostrati. */
export function skippedNotice(count) {
    return `Skipped ${count} ${count === 1 ? 'subject or session' : 'subjects or sessions'} with none of the displayed volumes.`;
}

/** La vista del confronto e' quella attiva? Il core evidenzia la voce di menu con il fragment senza query. */
export function isCompareFragment(fragment) {
    return (fragment || '').split('?')[0] === 'nifti/compare';
}
