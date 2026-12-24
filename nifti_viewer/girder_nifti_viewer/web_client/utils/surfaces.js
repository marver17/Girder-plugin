/** Superfici FreeSurfer (`lh/rh.white|pial`) per il viewer a strati: riconoscimento, file e allineamento. Pura. */
import { bidsEntities } from './layers.js';

export const SURFACE_RE = /^(lh|rh)\.(white|pial)$/;
// come freeview: white gialla, pial rossa
export const SURFACE_COLORS = { white: [255, 255, 0], pial: [255, 0, 0] };
// volumi FreeSurfer su cui le superfici stanno (spazio conformato o allineato al suo T1)
export const SURFACE_BASE_RE = /^(T1|orig|orig_nu|nu|norm|brain|brainmask|brain\.finalsurfs|wm)\.mgz$/;
// tetto per file: oltre si rifiuta prima del download
export const MAX_SURFACE_BYTES = 200 * 1024 * 1024;

/** Superficie = file `lh/rh.white|pial` in una cartella `surf` dentro `derivatives/`. */
export function isSurface(name, path) {
    return SURFACE_RE.test(name) && /^derivatives\/.+\/surf$/.test(path);
}

/** Cartella `<recon>/surf` delle superfici di una base in `<recon>/mri/`, o null. Altre pipeline non contano. */
export function surfaceFolderOf(baseFolderPath) {
    const match = /^(.+)\/mri$/.exec(baseFolderPath || '');
    return match ? `${match[1]}/surf` : null;
}

/** Le superfici che stanno nella cartella `<recon>/surf` della base (stessa pipeline e variante). */
export function surfacesOfBase(surfaces, baseFolderPath) {
    const folder = surfaceFolderOf(baseFolderPath);
    return folder ? surfaces.filter((s) => s.path === folder) : [];
}

/** Rifiuta i file oltre il tetto prima di scaricarli. */
export function assertSurfaceSize(size) {
    if (size > MAX_SURFACE_BYTES) {
        throw new Error('surface file over 200 MB');
    }
}

/** Vero se il percorso (relativo al dataset) e' nella stessa sessione BIDS del riferimento {sub, ses}. */
export function inSession(path, { sub, ses }) {
    const found = bidsEntities(path.split('/').reverse());
    return !!sub && found.sub === sub && (found.ses || null) === (ses || null);
}

/**
 * Intestazione di un file superficie FreeSurfer (triangoli, big endian): magic FF FF FE, commento, nv e nf
 * coerenti con la lunghezza, indici dei triangoli nel range. Lancia un Error se il file non e' valido.
 * `hasCras`: il footer dichiara `cras=` con `valid` diverso da 0; altrimenti il footer si considera assente.
 */
export function readSurfaceHeader(buffer) {
    const bytes = new Uint8Array(buffer);
    const view = new DataView(buffer);
    if (bytes.length < 3 || bytes[0] !== 0xff || bytes[1] !== 0xff || bytes[2] !== 0xfe) {
        throw new Error('not a FreeSurfer surface (bad magic)');
    }
    const newline = bytes.indexOf(10, 3);
    // dopo il commento e la riga vuota
    const start = newline < 0 ? -1 : newline + 2;
    if (start < 0 || bytes.length < start + 8) {
        throw new Error('truncated header');
    }
    const nv = view.getUint32(start);
    const nf = view.getUint32(start + 4);
    const faces = start + 8 + 12 * nv;
    const end = faces + 12 * nf;
    if (nv === 0 || nf === 0 || bytes.length < end) {
        throw new Error('vertex and face counts do not match the file size');
    }
    for (let i = 0; i < 3 * nf; i++) {
        if (view.getUint32(faces + 4 * i) >= nv) {
            throw new Error('face index out of range');
        }
    }
    const tail = new TextDecoder().decode(bytes.subarray(end));
    // dopo il marker binario il primo rigo del footer non ha `\n` prima: basta un carattere non alfabetico
    const hasCras = /(^|[^A-Za-z_])cras\s*=/.test(tail) && !/(^|[^A-Za-z_])valid\s*=\s*0(?![0-9.])/.test(tail);
    return { nv, nf, end, hasCras };
}

/**
 * Copia del file con `cras` del footer scritto `xras`: NiiVue applica il cras che trova, e qui se ne vuole
 * uno solo, quello della base. Stessa lunghezza, un solo carattere cambiato.
 */
export function hideFooterCras(buffer) {
    const copy = buffer.slice(0);
    const bytes = new Uint8Array(copy);
    const { end } = readSurfaceHeader(buffer);
    for (let i = end; i + 4 <= bytes.length; i++) {
        if (bytes[i] === 0x63 && bytes[i + 1] === 0x72 && bytes[i + 2] === 0x61 && bytes[i + 3] === 0x73) {
            bytes[i] = 0x78; // 'c' -> 'x'
        }
    }
    return copy;
}

/**
 * Vero se la 3x3 dell'affine (per righe) ha un solo valore non nullo per riga e per colonna: assi allineati,
 * con eventuale segno e scala. Tolleranza stretta: un valore sotto `eps` e' zero.
 */
export function isAxisAligned(affine, eps = 1e-3) {
    const set = (r, c) => Math.abs(affine[r][c]) > eps;
    for (let i = 0; i < 3; i++) {
        const row = [0, 1, 2].filter((c) => set(i, c));
        const col = [0, 1, 2].filter((r) => set(r, i));
        if (row.length !== 1 || col.length !== 1) {
            return false;
        }
    }
    return true;
}

/** c_ras di FreeSurfer: RAS del voxel centrale (dims/2) della base, l'offset che il footer dichiarerebbe. */
export function centerRas(affine, dims) {
    return [0, 1, 2].map((r) => affine[r][0] * dims[1] / 2 + affine[r][1] * dims[2] / 2
        + affine[r][2] * dims[3] / 2 + affine[r][3]);
}

/**
 * Come freeview: una superficie col `cras` valido nel footer sta in coordinate scanner e si mostra su qualunque base;
 * senza, sta nello spazio conformato e serve come base un volume FreeSurfer della sua ricostruzione (`own`).
 * `hasCras` e' undefined finche' il file non e' letto: si carica. Niente su una base obliqua (`aligned` false).
 * Ritorna {show, load, visible}.
 */
export function surfacePlan(s, own, baseId, aligned = true) {
    const show = aligned && !!s.visible && (s.hasCras !== false || own);
    const stale = !s.mesh || (!s.hasCras && s.baseId !== baseId);
    return { show, load: show && !s.loading && stale, visible: show && !!s.mesh && (!!s.hasCras || s.baseId === baseId) };
}

/** Le superfici stanno nello spazio conformato di FreeSurfer: solo sopra un suo volume, allineato agli assi. */
export function canShowSurfaces(baseName, affine) {
    return SURFACE_BASE_RE.test(baseName) && isAxisAligned(affine);
}
