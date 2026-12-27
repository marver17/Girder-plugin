/** Nome leggibile di un'immagine di una sessione: gruppo, suffisso, datatype ed entita' BIDS. Logica pura. */
import { segmentationKind } from '../../nifti_viewer/girder_nifti_viewer/web_client/utils/layers.js';

const DATATYPES = ['anat', 'func', 'dwi', 'fmap', 'perf', 'pet', 'meg', 'eeg', 'ieeg', 'beh'];
const EXT = /(\.nii\.gz|\.nii|\.mgz)$/i;

/**
 * `{id, name, path}` -> {group, tool, title, datatype, entities, type}. `tool` e' la cartella sotto derivatives/
 * (null per i dati grezzi). Fuori da BIDS (es. FreeSurfer `brain.mgz`) il titolo e' il nome senza estensione.
 */
export function describeImage({ name, path }) {
    const parts = path.split('/');
    const tool = parts[0] === 'derivatives' ? parts[1] ?? null : null;
    const stem = name.replace(EXT, '');
    const pieces = stem.split('_');
    const bids = /^sub-/.test(stem) && pieces.length > 1;
    const entities = bids ? pieces.slice(0, -1).filter((p) => p.includes('-') && !/^(sub|ses)-/.test(p))
        .map((p) => [p.slice(0, p.indexOf('-')), p.slice(p.indexOf('-') + 1)]) : [];
    return {
        group: tool ? 'derivative' : parts[0].startsWith('sub-') ? 'raw' : 'other',
        tool,
        title: bids ? pieces[pieces.length - 1] : stem,
        datatype: [...parts].reverse().find((p) => DATATYPES.includes(p)) ?? null,
        entities,
        type: segmentationKind(name) === 'image' ? 'volume' : 'labels',
    };
}

/** Nome a video di un'immagine o di uno strato: soggetto e sessione davanti, senza ripeterli nel nome file. */
export function layerTitle(name, { sub, ses }) {
    const who = [sub, ses].filter(Boolean).join(' ');
    return who ? `${who} · ${name.replace(/^sub-[A-Za-z0-9]+_(ses-[A-Za-z0-9]+_)?/, '')}` : name;
}

// i volumi di FreeSurfer che si guardano davvero, in quest'ordine; gli altri .mgz sono intermedi
const FS_USEFUL = ['t1', 'brain', 'aseg', 'aparc+aseg', 'aparc.a2009s+aseg', 'wmparc', 'norm'];
const fsRank = ({ name }) => {
    const i = FS_USEFUL.indexOf(name.replace(EXT, '').toLowerCase());
    return i < 0 ? FS_USEFUL.length : i;
};
/** 'surfaces' e 'more' (intermedi di FreeSurfer, chiusi di default) stanno in fondo, a parte. */
const sectionOf = (row) => {
    if (row.type === 'surface') return 'surfaces';
    return /\.mgz$/i.test(row.name) && !row.name.startsWith('sub-') && fsRank(row) === FS_USEFUL.length ? 'more' : null;
};

/** Gruppi in ordine: dati grezzi, derivati per tool, il resto, superfici, intermedi. `rows` come da describeImage. */
export function groupImages(rows) {
    const rank = (r) => ({ surfaces: 3, more: 4 })[sectionOf(r)] ?? { raw: 0, derivative: 1, other: 2 }[r.group];
    const groups = new Map();
    for (const row of [...rows].sort((a, b) => rank(a) - rank(b) || (a.tool ?? '').localeCompare(b.tool ?? '')
        || (a.datatype ?? '').localeCompare(b.datatype ?? '') || fsRank(a) - fsRank(b)
        || a.name.localeCompare(b.name))) {
        const key = sectionOf(row) ?? row.tool ?? row.group;
        if (!groups.has(key)) groups.set(key, { key, group: row.group, tool: row.tool, rows: [] });
        groups.get(key).rows.push(row);
    }
    return [...groups.values()];
}

/** Ricerca su nome, cartella, titolo, datatype ed entita': tutte le parole devono comparire. */
export function matchesImage(row, query) {
    const text = [row.name, row.path, row.title, row.datatype, row.tool,
        ...(row.entities ?? []).map(([k, v]) => `${k}-${v} ${k} ${v}`)].join(' ').toLowerCase();
    return query.trim().toLowerCase().split(/\s+/).every((word) => text.includes(word));
}
