/**
 * Superfici oltre `white` e `pial` (che trova gia' nifti_viewer): inflated, smoothwm e orig della stessa cartella
 * `surf`, spente finche' non le si chiede. Logica pura.
 */
import { SURFACE_COLORS } from '../../nifti_viewer/girder_nifti_viewer/web_client/utils/surfaces.js';

export const EXTRA_SURFACE_RE = /^(lh|rh)\.(inflated|smoothwm|orig)$/;
const COLORS = { ...SURFACE_COLORS, inflated: [180, 190, 200], smoothwm: [0, 200, 255], orig: [0, 255, 128] };

export const surfaceColor = (name) => [...(COLORS[name.split('.')[1]] ?? COLORS.inflated)];
/** shortcut: in 3D lh e rh gonfiate si sovrappongono (centrate sullo stesso punto); per separarle serve un layout. */
export const is3dOnly = (name) => /\.inflated$/.test(name);

export const toHex = (rgb) => `#${rgb.map((v) => v.toString(16).padStart(2, '0')).join('')}`;
export const fromHex = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));

/** lh prima di rh, poi per tipo: white, pial, le altre. */
export function sortSurfaces(list) {
    const order = ['white', 'pial', 'inflated', 'smoothwm', 'orig'];
    const rank = ({ name }) => order.indexOf(name.split('.')[1]) * 2 + (name.startsWith('rh') ? 1 : 0);
    return [...list].sort((a, b) => a.path.localeCompare(b.path) || rank(a) - rank(b));
}

/**
 * Una riga per tipo (e cartella) con i due emisferi, divise in: white e pial ('main'), inflated (solo 3D) e le altre.
 * Ritorna solo le sezioni non vuote.
 */
export function surfaceSections(surfaces) {
    const rows = new Map();
    for (const s of sortSurfaces(surfaces)) {
        const kind = s.name.split('.')[1];
        const key = `${s.path}/${kind}`;
        if (!rows.has(key)) rows.set(key, { key, kind, path: s.path, sides: [] });
        rows.get(key).sides.push(s);
    }
    const sectionOf = ({ kind }) => ({ white: 'main', pial: 'main', inflated: 'inflated' })[kind] ?? 'other';
    return ['main', 'inflated', 'other'].map((key) => ({ key, rows: [...rows.values()].filter((r) => sectionOf(r) === key) }))
        .filter((section) => section.rows.length);
}

/**
 * Aggiunge le superfici extra delle cartelle `surf` gia' trovate. `get(url, data)` e' una richiesta a Girder:
 * la cartella si ricava dall'item di una superficie nota.
 */
export async function withExtraSurfaces(surfaces, get) {
    const folders = new Map(surfaces.map((s) => [s.path, s.id]));
    const out = [...surfaces];
    for (const [path, id] of folders) {
        const { folderId } = await get(`item/${id}`);
        for (const item of await get('item', { folderId, limit: 0 })) {
            if (EXTRA_SURFACE_RE.test(item.name)) out.push({ id: item._id, name: item.name, path });
        }
    }
    return sortSurfaces(out);
}
