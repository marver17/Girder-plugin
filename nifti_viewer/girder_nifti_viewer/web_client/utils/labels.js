/** Logica pura delle etichette (nessun import girder/niivue): testabile con `node --test`. */

export const MAX_LABEL = 65535;
// Oltre questo indice la LUT non e' disegnabile dal viewer (texture di 16384 colonne).
const DRAWABLE_MAX = 16383;
const MAX_OUT_SAMPLE = 50;
export const MAX_LUT_BYTES = 1024 * 1024;
export const MAX_LUT_LINES = 20000;
// Oltre questo numero di valori distinti la legenda non si costruisce (es. un'immagine di intensita' con Type=Labels).
export const MAX_LEGEND_LABELS = 2000;
const MAX_NAME = 128;
const CONTROL_RE = /[\x00-\x1f\x7f]/g;
const LEGEND_FALLBACK = 'labelvolumes.tsv';

// Scala del valore grezzo: slope 0/NaN vale 1, inter non finito vale 0.
function scaling(slope, inter) {
    return [Number.isFinite(slope) && slope !== 0 ? slope : 1, Number.isFinite(inter) ? inter : 0];
}

// Offset del frame nel buffer; errore se il buffer non contiene il frame richiesto.
function frameOffset(img, dims, frame) {
    const n = dims[0] * dims[1] * dims[2];
    const off = frame * n;
    if (!(off >= 0) || img.length < off + n) {
        throw new RangeError('volume troppo corto per il frame richiesto');
    }
    return off;
}

/**
 * Una passata sul frame: per ogni etichetta voxel e somme degli indici (per il centroide).
 * Valori negativi, > 65535 o non finiti escono dalla Map e vanno in outOfRange.
 */
export function labelStats(img, dims, frame, slope, inter) {
    const [nx, ny, nz] = dims;
    const off = frameOffset(img, dims, frame);
    const [s, b] = scaling(slope, inter);
    // Istogramma denso indicizzato per valore: nessun Set o Map dentro il ciclo.
    const cnt = new Float64Array(MAX_LABEL + 1);
    const si = new Float64Array(MAX_LABEL + 1);
    const sj = new Float64Array(MAX_LABEL + 1);
    const sk = new Float64Array(MAX_LABEL + 1);
    let outVoxels = 0;
    const outValues = [];
    let p = off;
    for (let k = 0; k < nz; k++) {
        for (let j = 0; j < ny; j++) {
            for (let i = 0; i < nx; i++, p++) {
                const v = Math.round(img[p] * s + b);
                if (v >= 0 && v <= MAX_LABEL) {
                    cnt[v]++;
                    si[v] += i;
                    sj[v] += j;
                    sk[v] += k;
                } else {
                    outVoxels++;
                    if (outValues.length < MAX_OUT_SAMPLE && Number.isFinite(v) && !outValues.includes(v)) {
                        outValues.push(v);
                    }
                }
            }
        }
    }
    const stats = new Map();
    for (let v = 0; v <= MAX_LABEL; v++) {
        if (cnt[v] > 0) {
            stats.set(v, { voxels: cnt[v], si: si[v], sj: sj[v], sk: sk[v] });
        }
    }
    outValues.sort((x, y) => x - y);
    return { stats, outOfRange: { voxels: outVoxels, values: outValues } };
}

/** Volume in mm³: voxel moltiplicati per il |det| della 3x3 dell'affine (per righe). */
export function labelVolumeMm3(voxels, affine) {
    const [[a, b, c], [d, e, f], [g, h, i]] = affine;
    const det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
    return voxels * Math.abs(det);
}

/** Centroide in coordinate voxel (non intere) a partire dalle somme di labelStats. */
export function labelCentroidVoxel(stat) {
    return { i: stat.si / stat.voxels, j: stat.sj / stat.voxels, k: stat.sk / stat.voxels };
}

/**
 * Voxel dell'etichetta piu' vicino a `from` ({i, j, k}), o null se l'etichetta non c'e'.
 * Stessa scala di labelStats (slope/inter).
 */
export function nearestLabelVoxel(img, dims, frame, label, from, slope, inter) {
    const [nx, ny, nz] = dims;
    const off = frameOffset(img, dims, frame);
    const [s, b] = scaling(slope, inter);
    let best = null;
    let bestD = Infinity;
    let p = off;
    for (let k = 0; k < nz; k++) {
        for (let j = 0; j < ny; j++) {
            for (let i = 0; i < nx; i++, p++) {
                if (Math.round(img[p] * s + b) !== label) {
                    continue;
                }
                const d = (i - from.i) ** 2 + (j - from.j) ** 2 + (k - from.k) ** 2;
                if (d < bestD) {
                    bestD = d;
                    best = { i, j, k };
                }
            }
        }
    }
    return best;
}

function cleanName(raw) {
    return Array.from(String(raw ?? '').replace(CONTROL_RE, '')).slice(0, MAX_NAME).join('').trim();
}

function parseRgb(parts) {
    const rgb = parts.map((x) => (/^\d+$/.test(x) ? Number(x) : NaN));
    return rgb.every((x) => x <= 255) ? rgb : null;
}

const HEX_RE = /^#([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})$/;
// ITK-SNAP: IDX R G B A VIS MSH "nome"
const ITK_ROW_RE = /^\s*(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+\S+\s+\S+\s+\S+\s+"(.*)"\s*$/;
// FreeSurferColorLUT: idx nome R G B A
const FS_ROW_RE = /^\s*(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*$/;

/**
 * Legge una LUT (dseg.tsv BIDS, ITK-SNAP, FreeSurferColorLUT). Non lancia mai:
 * gli errori di riga finiscono in `errors` con il numero di riga (0 = intero file).
 */
export function parseLut(text) {
    const fail = (line, reason) => ({ format: null, table: new Map(), errors: [{ line, reason }], notDrawable: [] });
    if (typeof text !== 'string' || text.length > MAX_LUT_BYTES
        || new TextEncoder().encode(text).length > MAX_LUT_BYTES) {
        return fail(0, 'file troppo grande (max 1 MB)');
    }
    const lines = text.split(/\r?\n/);
    if (lines[lines.length - 1] === '') {
        lines.pop();
    }
    if (lines.length > MAX_LUT_LINES) {
        return fail(0, 'troppe righe (max 20000)');
    }
    const isData = (l) => l.trim() !== '' && !l.trim().startsWith('#');
    const firstIdx = lines.findIndex(isData);
    const first = firstIdx < 0 ? null : lines[firstIdx];
    const cells = first === null ? [] : first.split('\t').map((c) => c.trim().toLowerCase());

    let format = null;
    if (lines.some((l) => /ITK-SnAP Label Description/i.test(l))) {
        format = 'itk';
    } else if (cells.includes('index') && cells.includes('name')) {
        format = 'bids';
    } else if (first !== null && ITK_ROW_RE.test(first)) {
        format = 'itk';
    } else if (first !== null && FS_ROW_RE.test(first)) {
        format = 'freesurfer';
    }
    if (format === null) {
        return fail(firstIdx < 0 ? 1 : firstIdx + 1, 'formato non riconosciuto');
    }

    const table = new Map();
    const errors = [];
    const notDrawable = [];
    const add = (line, indexStr, nameRaw, rgb) => {
        if (!/^\d+$/.test(indexStr) || Number(indexStr) > MAX_LABEL) {
            errors.push({ line, reason: 'indice non valido' });
            return;
        }
        const index = Number(indexStr);
        const name = cleanName(nameRaw);
        if (name === '') {
            errors.push({ line, reason: 'nome mancante' });
            return;
        }
        if (table.has(index)) {
            errors.push({ line, reason: 'indice duplicato' });
            return;
        }
        table.set(index, { name, rgb });
        if (index > DRAWABLE_MAX) {
            notDrawable.push(index);
        }
    };

    let header = null;
    lines.forEach((raw, n) => {
        const line = n + 1;
        if (!isData(raw)) {
            return;
        }
        if (format === 'bids') {
            if (header === null) {
                header = { idx: cells.indexOf('index'), name: cells.indexOf('name'), color: cells.indexOf('color') };
                return;
            }
            const f = raw.split('\t');
            const need = Math.max(header.idx, header.name);
            if (f.length <= need) {
                errors.push({ line, reason: 'colonne mancanti' });
                return;
            }
            const hex = header.color >= 0 ? HEX_RE.exec((f[header.color] ?? '').trim()) : null;
            const rgb = hex ? hex.slice(1).map((x) => parseInt(x, 16)) : null;
            add(line, f[header.idx].trim(), f[header.name], rgb);
            return;
        }
        const m = format === 'itk' ? ITK_ROW_RE.exec(raw) : FS_ROW_RE.exec(raw);
        if (!m) {
            errors.push({ line, reason: 'riga non riconosciuta' });
            return;
        }
        const [idx, name, r, g, b] = format === 'itk' ? [m[1], m[5], m[2], m[3], m[4]] : [m[1], m[2], m[3], m[4], m[5]];
        const rgb = parseRgb([r, g, b]);
        if (rgb === null) {
            errors.push({ line, reason: 'colore non valido' });
            return;
        }
        add(line, idx, name, rgb);
    });
    return { format, table, errors, notDrawable };
}

// Il foglio valuta anche una formula preceduta da virgolette (es. "=HYPERLINK(...)" in CSV)
const FORMULA_RE = /^[\s"]*[=+\-@]/;

/** TSV della legenda: index, name, voxels, volume_mm3. Nomi protetti da formule dei fogli di calcolo. */
export function legendTsv(rows) {
    const out = ['index\tname\tvoxels\tvolume_mm3'];
    for (const r of rows) {
        let name = String(r.name ?? '').replace(CONTROL_RE, ' ');
        if (FORMULA_RE.test(name)) {
            name = `'${name}`;
        }
        out.push([r.index, name, r.voxels, r.volume_mm3].join('\t'));
    }
    return `${out.join('\n')}\n`;
}

const SUB_RE = /^sub-[A-Za-z0-9]+$/;
const SES_RE = /^ses-[A-Za-z0-9]+$/;
const DESC_RE = /^[A-Za-z0-9]+$/;

/**
 * Nome del TSV: sub-X[_ses-Y][_desc-Z]_labelvolumes.tsv. `entities` con sub/ses prefissati
 * (come bidsEntities), `desc` e' il valore senza prefisso. Un valore non valido -> nome generico.
 */
export function legendFileName(entities, desc) {
    const { sub, ses } = entities ?? {};
    if (!SUB_RE.test(sub ?? '')) {
        return LEGEND_FALLBACK;
    }
    const parts = [sub];
    if (ses !== undefined && ses !== null && ses !== '') {
        if (!SES_RE.test(ses)) {
            return LEGEND_FALLBACK;
        }
        parts.push(ses);
    }
    if (desc !== undefined && desc !== null && desc !== '') {
        if (!DESC_RE.test(desc)) {
            return LEGEND_FALLBACK;
        }
        parts.push(`desc-${desc}`);
    }
    return `${parts.join('_')}_labelvolumes.tsv`;
}

// Colore generico per un'etichetta senza colore proprio (angolo aureo): stabile e ben separato.
function genericColor(label) {
    const hue = ((label * 137.508) % 360) / 60;
    const x = Math.round(255 * (1 - Math.abs((hue % 2) - 1)));
    return [[255, x, 40], [x, 255, 40], [40, 255, x], [40, x, 255], [x, 40, 255], [255, 40, x]][Math.floor(hue)];
}

const DARK_MAX = 24;

/** Colore visibile su sfondo nero: un colore quasi nero (o assente) diventa quello generico. */
export function displayRgb(entry, label) {
    const rgb = entry?.rgb;
    return rgb && Math.max(...rgb) >= DARK_MAX ? rgb : genericColor(label);
}

/** Alpha 0 per le etichette nascoste della LUT (niente contorno: vedi maskLabels per il contorno). */
export function hideInLut(lut, hidden) {
    lut.I.forEach((label, k) => {
        if (hidden.has(label)) {
            lut.A[k] = 0;
        }
    });
    return lut;
}

/**
 * Copia del volume con le etichette nascoste a 0. Serve col contorno, che NiiVue disegna anche con alpha 0.
 * `hidden` sono i valori scalati arrotondati (come labelStats). Senza scala la copia tiene il tipo del volume;
 * con scala (slope/inter diversi da 1/0) il grezzo di 0 non sempre sta nel tipo, quindi la copia e' Float64 con i
 * valori scalati: chi la usa deve avere scala 1/0 nell'header (vedi shownVolume).
 * Le etichette fuori 0..65535 non sono in `hidden`, quindi restano.
 */
export function maskLabels(img, hidden, slope = 1, inter = 0) {
    const [s, b] = scaling(slope, inter);
    const flag = new Uint8Array(MAX_LABEL + 1);
    for (const label of hidden) {
        if (label >= 0 && label <= MAX_LABEL) {
            flag[label] = 1;
        }
    }
    const identity = s === 1 && b === 0;
    let out;
    if (identity) {
        out = img.slice();
    } else {
        out = new Float64Array(img.length); // ciclo esplicito: TypedArray.from con funzione e' lento su 16 M di voxel
        for (let i = 0; i < img.length; i++) {
            out[i] = Math.round(img[i] * s + b);
        }
    }
    for (let i = 0; i < out.length; i++) {
        if (flag[Math.round(out[i])]) {
            out[i] = 0;
        }
    }
    return out;
}

/**
 * Righe della legenda: le etichette presenti (lo sfondo no), con nome (null se la LUT non la conosce), voxel
 * e mm³. `unknown` vale solo se la LUT ha delle voci: senza LUT ogni etichetta e' nascondibile.
 */
export function legendEntries(stats, table, affine) {
    const rows = [];
    for (const [index, s] of stats) {
        if (index === 0) {
            continue;
        }
        const entry = table?.get(index);
        rows.push({
            index,
            name: entry?.name ?? null,
            rgb: entry?.rgb ?? null,
            voxels: s.voxels,
            mm3: labelVolumeMm3(s.voxels, affine),
            unknown: !!table?.size && !entry,
        });
    }
    return rows.sort((a, b) => a.index - b.index);
}

/** Ricerca della legenda: sottostringa del nome senza distinguere maiuscole, o indice esatto. */
export function matchesQuery(row, query) {
    const q = String(query ?? '').trim().toLowerCase();
    if (!q) {
        return true;
    }
    return String(row.index) === q || (row.name ?? '').toLowerCase().includes(q);
}

/** Da nascondere per isolare `keep`: le conosciute che non stanno in `keep`. Le sconosciute restano visibili. */
export function hiddenExcept(rows, keep) {
    return new Set(rows.filter((r) => !r.unknown && !keep.has(r.index)).map((r) => r.index));
}
