/** Istogramma delle intensita' e conversioni per window/level. Logica pura, in unita' del volume (con la scala). */

/**
 * Campione ordinato dei valori (al massimo `samples`, a passo frazionario) di `img[start, start + length)`.
 * shortcut: percentili su un campione; con un volume di pochi voxel accesi serve alzare `samples`.
 */
export function sampleValues(img, { slope = 1, inter = 0, start = 0, length = img.length - start, samples = 400000 } = {}) {
    const count = Math.min(length, samples);
    const step = length / count;
    const out = new Float32Array(count);
    let n = 0;
    for (let i = 0; i < count; i++) {
        const value = img[start + Math.floor(i * step)] * (slope || 1) + (inter || 0);
        if (Number.isFinite(value)) out[n++] = value;
    }
    return out.subarray(0, n).sort();
}

/** Valore al percentile `p` (0-100) di un array ordinato. */
export const percentile = (sorted, p) => (sorted.length
    ? sorted[Math.round((sorted.length - 1) * p / 100)] : 0);

/**
 * Riassunto di un campione ordinato: minimo, massimo, percentili 2 e 98 dei voxel non nulli (lo sfondo a 0 li
 * schiaccerebbe) e 99,9 per tagliare l'asse dai pochi valori estremi.
 */
export function summary(sorted) {
    const nonZero = sorted.filter((v) => v !== 0);
    const data = nonZero.length ? nonZero : sorted;
    return {
        sorted,
        min: sorted[0] ?? 0,
        max: sorted[sorted.length - 1] ?? 1,
        p2: percentile(data, 2),
        p98: percentile(data, 98),
        p999: percentile(data, 99.9),
    };
}

export const windowOf = (lo, hi) => ({ window: hi - lo || 1, level: (lo + hi) / 2 });

/** Estremi dell'asse: tutto il volume, ma senza la coda oltre il 99,9 percentile (a meno che la finestra ci arrivi). */
export function axisOf({ min, max, p999 }, window, level) {
    const lo = Math.min(min, level - window / 2);
    const top = max > p999 * 1.5 ? p999 * 1.1 : max;
    const hi = Math.max(top, level + window / 2);
    return [lo, hi > lo ? hi : lo + 1];
}

/** Conteggi in `bins` intervalli fra lo e hi (i valori fuori asse non si contano). */
export function binCounts(sorted, lo, hi, bins = 96) {
    const counts = new Array(bins).fill(0);
    const scale = bins / (hi - lo);
    for (const value of sorted) {
        if (value >= lo && value <= hi) counts[Math.min(bins - 1, Math.floor((value - lo) * scale))]++;
    }
    return counts;
}

/** Area SVG (viewBox `bins` x 100) dei conteggi, lineare o logaritmica. */
export function areaPath(counts, log) {
    const height = (c) => (log ? Math.log1p(c) : c);
    const top = Math.max(...counts.map(height)) || 1;
    return `M0 100${counts.map((c, i) => {
        const y = +(100 - 100 * height(c) / top).toFixed(2);
        return `V${y}H${i + 1}`;
    }).join('')}V100Z`;
}

/** Window/level spostando una sola maniglia ('min' o 'max'): non si scavalcano. */
export function dragEnd(end, value, window, level) {
    const lo = level - window / 2;
    const hi = level + window / 2;
    const gap = Math.max(Math.abs(window) * 1e-3, 1e-6);
    return end === 'min' ? windowOf(Math.min(value, hi - gap), hi) : windowOf(lo, Math.max(value, lo + gap));
}

export function presets({ min, max, p2, p98 }, freesurfer) {
    return [
        { label: 'Robust (2–98%)', ...windowOf(p2, p98) },
        { label: 'Min–max', ...windowOf(min, max) },
        ...(freesurfer ? [{ label: 'FreeSurfer', window: freesurfer.window, level: freesurfer.level }] : []),
    ];
}
