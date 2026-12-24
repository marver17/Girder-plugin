/** Logica pura del viewer a strati (nessun import girder/niivue): testabile con `node --test`. */

export const VOLUME_RE = /\.(nii|nii\.gz|mgz)$/i;
export const MAX_LAYERS = 8;
// shortcut: la LUT delle etichette e' una texture larga quanto il valore massimo; oltre 16383 certe GPU
// non la reggono. Rimappare i valori se servono atlanti con indici piu' alti.
const MAX_LABEL = 16383;

const FS_RE = /(^|[._+-])(aseg|aparc|wmparc|synthseg|entowm|mca-dura|vsinus)([._+-]|$)/i;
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

/** dseg.tsv BIDS -> Map(indice -> {name, rgb|null}). */
export function parseDsegTsv(text) {
    const [header = [], ...rows] = String(text).split(/\r?\n/).map((l) => l.split('\t'));
    const [iIndex, iName, iColor] = ['index', 'name', 'color'].map((k) => header.indexOf(k));
    const table = new Map();
    if (iIndex < 0 || iName < 0) {
        return table;
    }
    for (const row of rows) {
        const index = Number(row[iIndex]);
        if (!row[iName] || row[iIndex] === '' || !Number.isInteger(index)) {
            continue;
        }
        const hex = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(row[iColor] || '');
        table.set(index, { name: row[iName], rgb: hex ? hex.slice(1).map((h) => parseInt(h, 16)) : null });
    }
    return table;
}

/** Colore stabile e ben separato per un'etichetta senza colore proprio (angolo aureo). */
function genericColor(label) {
    const hue = ((label * 137.508) % 360) / 60;
    const x = Math.round(255 * (1 - Math.abs((hue % 2) - 1)));
    return [[255, x, 40], [x, 255, 40], [40, 255, x], [40, x, 255], [x, 40, 255], [255, 40, x]][Math.floor(hue)];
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
        const [r, g, b] = entry?.rgb || genericColor(label);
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

/** Route del confronto; `state` (solo parametri di visualizzazione) e' {view, at, layers[]} nell'ordine di itemIds. */
export function compareRoute(itemIds, state) {
    let route = `nifti/compare?items=${itemIds.join(',')}`;
    if (state) {
        const layers = state.layers.map((l) => [l.colormap, l.window, l.level, l.opacity, l.kind,
            Number(l.outline), Number(l.visible)].join(','));
        route += `&view=${state.view}${state.at ? `&at=${state.at.join(',')}` : ''}&layers=${layers.join('~')}`;
    }
    return route;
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
        const [colormap, window, level, opacity, kind, outline, visible] = text.split(',');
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
        return layer;
    });
    return {
        view: /^[0-4]$/.test(params.view) ? Number(params.view) : null,
        at: parseTriple(params.at),
        layers,
    };
}

/** mm (RAS) del voxel `ijk` del file; affine 4x4 per righe. */
export function voxelToMm(affine, ijk) {
    return [0, 1, 2].map((r) => affine[r][0] * ijk[0] + affine[r][1] * ijk[1] + affine[r][2] * ijk[2] + affine[r][3]);
}

/** Voxel del file (ordine dell'header, non la griglia RAS di NiiVue) che contiene il punto `mm`. */
export function fileVoxel(affine, mm) {
    const [[a, b, c], [d, e, f], [g, h, i]] = affine;
    const inv = [
        [e * i - f * h, c * h - b * i, b * f - c * e],
        [f * g - d * i, a * i - c * g, c * d - a * f],
        [d * h - e * g, b * g - a * h, a * e - b * d],
    ];
    const det = a * inv[0][0] + b * inv[1][0] + c * inv[2][0];
    const delta = [0, 1, 2].map((r) => mm[r] - affine[r][3]);
    return inv.map((row) => Math.round((row[0] * delta[0] + row[1] * delta[1] + row[2] * delta[2]) / det));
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
