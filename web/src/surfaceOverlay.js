/**
 * Overlay per vertice delle superfici FreeSurfer: parcellazioni (`label/?h.*.annot`, colori della LUT del file) e
 * mappe (`surf/?h.thickness`, `?h.curv`). Logica pura: si controlla il formato e che i vertici siano quelli della
 * superficie, poi si prepara lo strato per NiiVue (valori per vertice + LUT).
 */
const MAP_RE = /^(lh|rh)\.(thickness|curv)$/;
const ANNOT_RE = /^(lh|rh)\.([A-Za-z0-9_.-]+\.annot)$/;

/** Nome senza emisfero ('thickness', 'aparc.annot'): la scelta vale per i due lati. */
export const overlayName = (file) => (MAP_RE.exec(file) || ANNOT_RE.exec(file))?.[2] ?? null;

export const isAnnot = (name) => name.endsWith('.annot');

/** Scale di partenza delle mappe: fuori da [min, max] si satura; sotto `min` una mappa sequenziale e' trasparente. */
export const MAP_DEFAULTS = {
    thickness: { colormap: 'heat', min: 1, max: 4 },
    curv: { colormap: 'blue-red', min: -0.5, max: 0.5 },
};

export const COLORMAP_STOPS = {
    heat: ['#800000', '#ff0000', '#ffff00'],
    viridis: ['#440154', '#3b528b', '#21918c', '#5ec962', '#fde725'],
    'blue-red': ['#2166ac', '#f7f7f7', '#b2182b'],
};
const DIVERGING = new Set(['blue-red']);

/** `get(url, data)` e' una richiesta a Girder. `surfaces`: [{id, path}] della sessione, `path` = <recon>/surf. */
export async function findOverlays(surfaces, get) {
    const found = [];
    const recons = new Map(surfaces.map((s) => [s.path, s.id]));
    for (const [path, id] of recons) {
        const { folderId } = await get(`item/${id}`);
        const { parentId } = await get(`folder/${folderId}`);
        const [label] = await get('folder', { parentType: 'folder', parentId, name: 'label' });
        for (const folder of [folderId, label?._id]) {
            if (!folder) continue;
            for (const item of await get('item', { folderId: folder, limit: 0 })) {
                const name = overlayName(item.name);
                if (name && (folder === folderId) !== isAnnot(name)) {
                    found.push({ id: item._id, file: item.name, name, hemi: item.name.slice(0, 2), path });
                }
            }
        }
    }
    return found.sort((a, b) => a.name.localeCompare(b.name));
}

/** Formato "curv" nuovo: magic FF FF FF, vertici, facce, valori per vertice, float big-endian. */
export function readCurv(buffer, vertices) {
    const view = new DataView(buffer);
    if (buffer.byteLength < 15 || view.getUint8(0) !== 255 || view.getUint8(1) !== 255 || view.getUint8(2) !== 255) {
        throw new Error('not a FreeSurfer curvature file');
    }
    if (view.getInt32(3) !== vertices) throw new Error('vertex count differs from the surface');
    if (view.getInt32(11) !== 1 || buffer.byteLength < 15 + 4 * vertices) throw new Error('truncated or unknown file');
    return Float32Array.from({ length: vertices }, (_, i) => view.getFloat32(15 + 4 * i));
}

/**
 * Annot con LUT incorporata (versione 2). Ritorna {index, table}: per vertice l'indice nella tabella
 * ([{name, rgb}]) o -1 (senza parcella).
 */
export function readAnnot(buffer, vertices) {
    const view = new DataView(buffer);
    let at = 0;
    const int = () => {
        if (at + 4 > buffer.byteLength) throw new Error('truncated annotation file');
        const value = view.getInt32(at);
        at += 4;
        return value;
    };
    if (buffer.byteLength < 4 || int() !== vertices) throw new Error('vertex count differs from the surface');
    const values = new Int32Array(vertices);
    for (let i = 0; i < vertices; i++) {
        const vertex = int();
        const value = int();
        if (vertex < 0 || vertex >= vertices) throw new Error('not a FreeSurfer annotation file');
        values[vertex] = value;
    }
    // tag 1 = segue una tabella colori; versione 2 = numero negativo
    if (int() !== 1 || int() !== -2) throw new Error('annotation without a supported color table');
    int(); // numero massimo di strutture
    const skip = int();
    if (skip < 0) throw new Error('not a FreeSurfer annotation file');
    at += skip; // nome del file della tabella
    const count = int();
    if (count < 1 || count > 100000) throw new Error('not a FreeSurfer annotation file');
    const table = [];
    const byValue = new Map();
    for (let i = 0; i < count; i++) {
        int(); // indice della struttura
        const length = int();
        if (length < 0 || at + length > buffer.byteLength) throw new Error('truncated annotation file');
        const name = new TextDecoder().decode(new Uint8Array(buffer, at, length)).split('\0')[0];
        at += length;
        const rgb = [int(), int(), int()].map((v) => v & 255);
        int(); // trasparenza, non usata (come FreeSurfer, 0 = opaco)
        byValue.set(rgb[0] + (rgb[1] << 8) + (rgb[2] << 16), table.length);
        table.push({ name, rgb });
    }
    return { index: values.map((v) => (v === 0 ? -1 : byValue.get(v & 0xffffff) ?? -1)), table };
}

const hex = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
function colorAt(stops, t) {
    const x = Math.min(1, Math.max(0, t)) * (stops.length - 1);
    const i = Math.min(stops.length - 2, Math.floor(x));
    const [a, b] = [hex(stops[i]), hex(stops[i + 1])];
    return a.map((v, k) => Math.round(v + (b[k] - v) * (x - i)));
}

/** Strato NiiVue: `values` indicizza `lut`; la voce 0 e' trasparente (si vede il colore di fondo della superficie). */
function layer(values, colors) {
    const lut = new Uint8ClampedArray(4 * (colors.length + 1));
    colors.forEach((rgb, i) => lut.set([...rgb, 255], 4 * (i + 1)));
    return { values, colormapLabel: { lut, min: 0, max: colors.length }, opacity: 1, showLegend: false,
        cal_min: 0, cal_max: 1, outlineBorder: 0, colormap: 'gray', nFrame4D: 1, frame4D: 0,
        useNegativeCmap: false, colormapType: 0 };
}

export const annotLayer = ({ index, table }) => layer(Float32Array.from(index, (i) => i + 1), table.map((e) => e.rgb));

export function mapLayer(data, { colormap, min, max }) {
    const stops = COLORMAP_STOPS[colormap];
    const span = max - min || 1;
    const colors = Array.from({ length: 255 }, (_, i) => colorAt(stops, i / 254));
    const values = Float32Array.from(data, (v) => {
        if (!Number.isFinite(v) || (v < min && !DIVERGING.has(colormap))) return 0;
        return 1 + Math.round(Math.min(1, Math.max(0, (v - min) / span)) * 254);
    });
    return layer(values, colors);
}
