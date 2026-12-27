/** Batch e coorte: le regole pure (parametri comuni, selezione, riepiloghi, colonne). */
import {
    ACTIVE_STATUSES, STATUS_LABELS,
} from '../../bids_hive/girder_bids_hive/web_client/views/status.js';
import { fieldParams } from './launch.js';

/** Il server rifiuta `participantLabel` in batch: ogni sessione prende l'etichetta del suo soggetto. */
export const batchParams = (tool) => fieldParams(tool).filter((p) => p.name !== 'participantLabel');

/** Le sessioni scelte fra quelle di GET batch/targets: le attive restano fuori dal lancio e dal tetto. */
export function pickTargets(targets, folderIds) {
    const wanted = new Set(folderIds);
    const known = targets.filter((t) => wanted.has(t.folder_id));
    const free = known.filter((t) => !ACTIVE_STATUSES.includes(t.status));
    return { free, active: known.length - free.length, missing: wanted.size - known.length };
}

export const toPayload = (t) => ({
    folderId: t.folder_id, subjectLabel: t.subject_label, sessionLabel: t.session_label, path: t.path,
});

/** Quante sessioni partirebbero: quelle pronte piu' quelle con risultati, che partono dopo la conferma. */
export const runCount = (plan) => plan.wouldQueue + plan.targets.filter((t) => t.code === 'results_exist').length;

const FINISHED = ['completed', 'error', 'cancelled', 'skipped', 'failed'];
/** Dal `summary` di batch/status: finite, totale e conteggi a parole (processing e uploading sono "Running"). */
export function progressOf(summary = {}) {
    const { total = 0, ...counts } = summary;
    const words = {};
    let finished = 0;
    for (const [status, n] of Object.entries(counts)) {
        if (FINISHED.includes(status)) finished += n;
        const word = status === 'error' ? 'Failed' : ['processing', 'uploading'].includes(status) ? 'Running'
            : STATUS_LABELS[status]?.text ?? 'Not run';
        words[word] = (words[word] ?? 0) + n;
    }
    return { finished, total, text: Object.entries(words).map(([w, n]) => `${n} ${w}`).join(' · ') };
}

/** Esito di batch/cancel a parole: "2 jobs cancelled; 1 skipped: not part of this batch". */
export function cancelText({ cancelled, skipped, details }) {
    const reasons = new Map();
    for (const { reason } of details?.skipped ?? []) reasons.set(reason, (reasons.get(reason) ?? 0) + 1);
    const left = reasons.size ? [...reasons].map(([why, n]) => `${n} skipped: ${why}`)
        : skipped ? [`${skipped} skipped: not active or not part of this batch`] : [];
    return [`${cancelled} ${cancelled === 1 ? 'job' : 'jobs'} cancelled`, ...left].join('; ');
}

// l'ultimo avanzamento resta sul job anche dopo la fine: si mostra solo finche' la sessione lavora
const WORKING = ['queued', 'running', 'processing', 'uploading'];
export function progressText(target) {
    const p = target.progress;
    if (!WORKING.includes(target.status) || !p?.message) return target.message ?? '';
    return `${p.message}${p.total ? ` · ${Math.round((p.current / p.total) * 100)}%` : ''}`;
}

export const hasFailed = (t) => t.status === 'error' || t.status === 'failed';

// --- coorte ---
const HIDDEN = ['rootId', 'itemId', 'sessionFolderId'];
// le altre (metriche, entita', percorso, varianti) si mostrano a richiesta: a 1280 px niente scorrimento
const PRIMARY = ['dataset', 'sub', 'ses', 'suffix', 'age', 'sex', 'group'];
const ENTITIES = ['run', 'acq', 'task', 'echo']; // solo se qualche riga le ha
export const shownColumns = (columns, rows, sort, all) => columns.filter((c) => !HIDDEN.includes(c)
    && (all || c === sort || PRIMARY.includes(c) || c.startsWith('status_')
        || (ENTITIES.includes(c) && rows.some((r) => r[c]))));

/** Stati filtrabili: il server confronta lo stato esatto, quindi le fasi di "Running" restano distinte. */
export const COHORT_STATUSES = {
    none: 'Not run', queued: 'Queued', running: 'Running', processing: 'Running (processing)',
    uploading: 'Running (uploading results)', cancelling: 'Cancelling', completed: 'Completed', error: 'Failed',
    cancelled: 'Cancelled',
};
