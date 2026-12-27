/** Stato dell'elenco delle label di uno strato: mostra, nascondi, "solo questa". Porting di LayerView, puro. */
import {
    hiddenExcept, matchesQuery,
} from '../../nifti_viewer/girder_nifti_viewer/web_client/utils/labels.js';
import { fileVoxel, voxelValue } from '../../nifti_viewer/girder_nifti_viewer/web_client/utils/layers.js';

export function toggle(hidden, label) {
    const next = new Set(hidden);
    if (!next.delete(label)) next.add(label);
    return next;
}

/** 'show' | 'hide' | 'only' sulle righe che passano la ricerca; le sconosciute alla LUT restano visibili. */
export function bulk(rows, hidden, query, mode) {
    const matched = new Set(rows.filter((r) => matchesQuery(r, query)).map((r) => r.index));
    if (mode === 'only') return hiddenExcept(rows, matched);
    const next = new Set(hidden);
    for (const row of rows) {
        if (!row.unknown && matched.has(row.index)) {
            if (mode === 'show') next.delete(row.index);
            else next.add(row.index);
        }
    }
    return next;
}

/** "Solo questa"; ripetuto sulla stessa label torna com'era prima. Ritorna {hidden, isolated}. */
export function isolate(rows, hidden, isolated, label) {
    if (isolated?.label === label) return { hidden: new Set(isolated.saved), isolated: null };
    const saved = isolated ? isolated.saved : new Set(hidden);
    return { hidden: hiddenExcept(rows, new Set([label])), isolated: { label, saved } };
}

/** Label dello strato sotto il cursore (`mm`), o null fuori dal volume o sullo sfondo. */
export function labelAt({ volume, frame = 0 }, mm) {
    const { img, hdr } = volume;
    const offset = frame * hdr.dims[1] * hdr.dims[2] * hdr.dims[3];
    const value = voxelValue(offset ? img.subarray(offset) : img, hdr.dims, fileVoxel(hdr.affine, mm),
        hdr.scl_slope, hdr.scl_inter);
    return value === null ? null : Math.round(value) || null;
}
