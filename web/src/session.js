/** Logica pura della scheda di sessione: file BIDS, sidecar (anche ereditati), parametri e problemi. */
import { natural } from './matrix.js';

export const DATATYPES = ['anat', 'func', 'dwi', 'fmap'];
const IMAGE = /\.nii(\.gz)?$/i;
export const isImage = (name) => IMAGE.test(name);
const stemOf = (name) => name.replace(/(\.nii(\.gz)?|\.[^.]+)$/i, '');
const extensionOf = (name) => (name.match(/(\.nii(\.gz)?|\.[^.]+)$/i)?.[0] ?? '').toLowerCase();

function parse(name) {
    const parts = stemOf(name).split('_');
    const suffix = parts.pop();
    return { suffix, entities: parts.filter((p) => p.includes('-')) };
}

/** Il sidecar `name` accompagna l'immagine: stesso nome, o per events.tsv le stesse entita'. */
export function isOwn(name, image) {
    const ext = extensionOf(name);
    if (['.json', '.bval', '.bvec'].includes(ext)) return stemOf(name) === stemOf(image);
    const prefix = stemOf(image).slice(0, stemOf(image).lastIndexOf('_') + 1);
    return parse(image).suffix === 'bold' && [`${prefix}events.tsv`, `${prefix}events.json`].includes(name);
}

/** Principio di ereditarieta' BIDS: stesso suffisso ed entita' del file tutte presenti nell'immagine. */
export function inherits(name, image) {
    const ext = extensionOf(name);
    const file = parse(name);
    const target = parse(image);
    const suffix = file.suffix === 'events' ? target.suffix === 'bold' && ['.tsv', '.json'].includes(ext)
        : file.suffix === target.suffix && ['.json', '.bval', '.bvec'].includes(ext);
    return suffix && file.entities.every((e) => target.entities.includes(e));
}

export const kindOf = (name) => (parse(name).suffix === 'events' ? `events${extensionOf(name)}` : extensionOf(name).slice(1));

/**
 * Raggruppa per datatype: una voce per immagine con i suoi file agganciati e quelli ereditati (`inherited`,
 * dalla radice verso il soggetto); il resto in `other`. Gruppi vuoti assenti.
 */
export function groupFiles(files, inherited = []) {
    const order = [...DATATYPES, 'other'];
    return order.map((datatype) => {
        const here = files.filter((f) => f.datatype === datatype).sort((a, b) => natural(a.name, b.name));
        const taken = new Set();
        const images = here.filter((f) => isImage(f.name)).map((file) => {
            const own = here.filter((f) => !isImage(f.name) && isOwn(f.name, file.name));
            own.forEach((f) => taken.add(f.id));
            return { file, datatype, sidecars: own, inherited: inherited.filter((f) => inherits(f.name, file.name)) };
        });
        return { datatype, images, others: here.filter((f) => !isImage(f.name) && !taken.has(f.id)) };
    }).filter((g) => g.images.length || g.others.length);
}

export const numbers = (text) => (text ?? '').trim().split(/\s+/).filter(Boolean).map(Number);
export const volumesOf = (meta) => (meta?.dimensions ? meta.dimensions[3] ?? 1 : null);

/** "0 ×1, 1000 ×30": b-value arrotondati alla cinquantina, con quanti volumi; direzioni = volumi con b > 50. */
export function shells(bvals) {
    const counts = new Map();
    for (const b of bvals) {
        const shell = Math.round(b / 50) * 50;
        counts.set(shell, (counts.get(shell) ?? 0) + 1);
    }
    return { directions: bvals.filter((b) => b > 50).length,
        text: [...counts].sort((a, b) => a[0] - b[0]).map(([b, n]) => `${b} ×${n}`).join(', ') };
}

const seconds = (v) => (typeof v === 'number' ? `${+v.toFixed(4)} s` : null);
const missing = 'not in sidecar';

// come SIDECAR_FIELDS di nifti_viewer: solo parametri di acquisizione, mai istituto, date o dati del paziente
const SIDECAR_SHOWN = ['Modality', 'Manufacturer', 'ManufacturersModelName', 'MagneticFieldStrength',
    'SoftwareVersions', 'ProtocolName', 'SeriesDescription', 'SequenceName', 'PulseSequenceType', 'ScanningSequence',
    'SequenceVariant', 'ScanOptions', 'ImageType', 'MRAcquisitionType', 'ReceiveCoilName', 'TransmitCoilName',
    'BodyPartExamined', 'TaskName', 'RepetitionTime', 'EchoTime', 'InversionTime', 'FlipAngle', 'SliceThickness',
    'SpacingBetweenSlices', 'SliceTiming', 'EchoTrainLength', 'PhaseEncodingDirection', 'EffectiveEchoSpacing',
    'TotalReadoutTime', 'PixelBandwidth', 'ParallelReductionFactorInPlane', 'PartialFourier', 'PercentPhaseFOV',
    'AcquisitionMatrixPE', 'ConversionSoftware', 'ConversionSoftwareVersion'];

const shown = (v) => {
    const text = [v].flat().join(', ');
    return text.length > 100 ? `${text.slice(0, 100)}…` : text;
};

/** Metadati BIDS di un'immagine in tre gruppi [titolo, [[etichetta, valore]]]: nome, header NIfTI, sidecar. */
export function imageMetadata({ file }, sidecar = {}) {
    const { suffix, entities } = parse(file.name);
    const meta = file.nifti?.meta ?? {};
    const header = [
        ['Dimensions', meta.dimensions?.join(' × ')],
        ['Voxel size', meta.pixelSpacing && `${meta.pixelSpacing.slice(0, 3).map((v) => +v?.toFixed(3)).join(' × ')} mm`],
        ['Orientation', meta.orientation],
        ['Data type', meta.dataType],
        ['Format', meta.file_type],
        ['qform / sform code', meta.qform_code !== undefined ? `${meta.qform_code} / ${meta.sform_code}` : undefined],
    ];
    return [
        ['File name', [...entities.map((e) => [e.slice(0, e.indexOf('-')), e.slice(e.indexOf('-') + 1)]),
            ['suffix', suffix]]],
        ['NIfTI header', header.filter(([, v]) => v)],
        // unita' BIDS: tempi in secondi, FlipAngle in gradi
        ['Sidecar', SIDECAR_SHOWN.filter((k) => sidecar[k] !== undefined && sidecar[k] !== null)
            .map((k) => [k, shown(sidecar[k])])],
    ].filter(([, rows]) => rows.length);
}

/** Parametri della modalita', [etichetta, valore]; il sidecar usa i nomi e le unita' BIDS (secondi, tesla). */
export function parameters({ datatype, file, sidecars, inherited }, { sidecar = {}, bvals = null }) {
    const meta = file.nifti?.meta;
    const volumes = volumesOf(meta);
    const tr = sidecar.RepetitionTime ?? (meta?.time_units === 'sec' && volumes > 1 ? meta.pixelSpacing?.[3] : null);
    const pe = ['PhaseEncodingDirection', sidecar.PhaseEncodingDirection ?? missing];
    if (datatype === 'anat') {
        return [['TE', seconds(sidecar.EchoTime) ?? missing], ['TR', seconds(tr) ?? missing],
            ['TI', seconds(sidecar.InversionTime) ?? missing],
            ['Field strength', sidecar.MagneticFieldStrength ? `${sidecar.MagneticFieldStrength} T` : missing]];
    }
    if (datatype === 'func') {
        const run = parse(file.name).entities.find((e) => e.startsWith('run-'));
        const all = [...sidecars, ...inherited];
        return [['Task', sidecar.TaskName ?? missing], ['Run', run?.slice(4) ?? '—'], ['TR', seconds(tr) ?? missing],
            ['Duration', tr && volumes ? `${Math.round(tr * volumes)} s` : '—'],
            ['events.tsv', all.some((f) => kindOf(f.name) === 'events.tsv') ? 'present' : 'absent']];
    }
    if (datatype === 'dwi') {
        const s = bvals?.length ? shells(bvals) : null;
        return [['Directions', s ? String(s.directions) : '—'], ['b-values', s ? s.text : '—'], pe];
    }
    if (datatype === 'fmap') {
        return [pe, ['IntendedFor', [sidecar.IntendedFor ?? []].flat().join(', ') || missing]];
    }
    return [];
}

// sequenze ANSI (colori e cursore) scritte dai tool
// eslint-disable-next-line no-control-regex
const ANSI = /\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])/g;
export const cleanLog = (text) => (text ?? '').replace(ANSI, '').replace(/\r\n/g, '\n');

const ERROR_LINE = /\b(errors?|exception|failed|fatal|killed|denied|not found|no such|cannot|could not|out of memory|aborted?)\b|\w+Error\b/i;
// righe di chiusura del worker: dicono solo che il comando e' finito male
const WRAPPER = /^Error: RuntimeError: .+ failed \(exit -?\d+\)$| finished in \d+ s \(exit -?\d+\)$/;

/** L'ultima riga del log che dice cosa e' andato storto; in mancanza, l'ultima riga. */
export function errorLine(text) {
    const lines = cleanLog(text).split(/[\r\n]+/).map((l) => l.trim()).filter((l) => /[a-z]/i.test(l));
    const found = lines.findLast((l) => ERROR_LINE.test(l) && !WRAPPER.test(l)) ?? lines.at(-1) ?? '';
    return found.length > 240 ? `${found.slice(0, 240)}…` : found;
}

/** "MRIQC v25.1.0" -> "25.1.0"; senza numero il testo cosi' com'e'. */
export const shortVersion = (raw) => (raw ? String(raw).match(/\d+(?:\.\d+)+/)?.[0] ?? String(raw) : '');

/**
 * IntendedFor -> percorsi dalla radice del dataset. Accetta l'URI BIDS "bids::sub-01/..." e la forma storica
 * relativa al soggetto ("ses-1/func/..."). Riferimenti ad altri dataset (bids:<nome>:) non si controllano.
 */
export function intendedPaths(value, subject) {
    return [value ?? []].flat().filter((v) => typeof v === 'string' && !/^bids:[^:]+:/.test(v)).map((v) => {
        const path = v.replace(/^bids::/, '').replace(/^\/+/, '');
        return path.startsWith('sub-') ? path : `${subject}/${path}`;
    });
}

/** Cose da sistemare, in parole. `broken` = percorsi IntendedFor inesistenti; `unread` = file non letti. */
export function problems({ datatype, file, sidecars, inherited }, { bvals = null, bvecs = null, broken = [], unread = [] }) {
    const all = [...sidecars, ...inherited];
    const has = (kind) => all.some((f) => kindOf(f.name) === kind);
    const volumes = volumesOf(file.nifti?.meta);
    const out = [];
    if (!file.nifti?.meta) out.push('Header not read yet: matrix, voxel size and volumes are unknown.');
    if (DATATYPES.includes(datatype) && !has('json')) out.push('Sidecar missing: no .json here or inherited.');
    if (datatype === 'dwi') {
        for (const [kind, values] of [['bval', bvals], ['bvec', bvecs]]) {
            if (!has(kind)) out.push(`No .${kind} file.`);
            else if (values && volumes && values.length !== volumes) {
                out.push(`.${kind} has ${values.length} values, the image has ${volumes} volumes.`);
            }
        }
    }
    broken.forEach((path) => out.push(`IntendedFor points to a missing file: ${path}`));
    unread.forEach((name) => out.push(`Could not read ${name}.`));
    return out;
}

/**
 * Report HTML per un riquadro chiuso: via script, base e refresh, niente risorse esterne, e i link interni
 * (#sezione) restano nel riquadro.
 */
export function safeReport(html, Parser = globalThis.DOMParser) {
    const doc = new Parser().parseFromString(html, 'text/html');
    doc.querySelectorAll('script, base, meta[http-equiv="refresh" i], iframe, object, embed, form')
        .forEach((node) => node.remove());
    doc.querySelectorAll('a[href]').forEach((a) => {
        const href = a.getAttribute('href');
        if (href.startsWith('#')) a.setAttribute('href', `about:srcdoc${href}`);
        else a.removeAttribute('href');
    });
    const csp = doc.createElement('meta');
    csp.setAttribute('http-equiv', 'Content-Security-Policy');
    csp.setAttribute('content', "default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src data:");
    doc.head.prepend(csp);
    return `<!doctype html>${doc.documentElement.outerHTML}`;
}
