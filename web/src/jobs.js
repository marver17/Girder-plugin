/** Stato, pipeline e durata di un job di Girder, col glossario dell'interfaccia. */

// codici di girder_jobs (e di girder_worker: 820-824)
const STATES = { 0: 'queued', 1: 'queued', 2: 'running', 3: 'completed', 4: 'error', 5: 'cancelled',
    820: 'running', 821: 'running', 822: 'running', 823: 'running', 824: 'cancelling' };

/** Lo stato come quello di una sessione, per StatusBadge: in coda con un motivo "Waiting". */
export function jobState(job) {
    const status = STATES[job.status] ?? 'running';
    const said = job.progress?.message ?? '';
    return { status, message: status === 'queued' && said.startsWith('Waiting') ? said : null };
}
export const isActive = (job) => ![3, 4, 5].includes(job.status);

/** Dopo un errore si riprova, ma non con un rifiuto ne' oltre tre volte di fila. */
export const giveUp = (status, failures) => status === 403 || status === 404 || failures >= 3;

export const toolOfType = (type = '') => {
    const id = type.replace(/^(diadema_|bids_hive\.)/, '');
    return { id, title: id.replaceAll('_', ' ') };
};

/** Job di sistema di Girder (cancellazioni, copie, import su `celery`/`local`): non sono pipeline. */
export const isSystem = (job) => !/^(diadema_|bids_hive\.)/.test(job.type ?? '');

/** Soggetto e sessione dal titolo del job ("... – sub-01 / ses-1"): senza permesso il server li toglie. */
export const titleLabel = (job) => / – (sub-[A-Za-z0-9]+(?: \/ ses-[A-Za-z0-9]+)?)$/.exec(job.title ?? '')?.[1] ?? '';
export const MASK_KEY = 'ng.maskLabels';
export const titleWithoutLabel = (job) => (job.title ?? '').split(' – ')[0];

/**
 * Dataset e unita' di un job dalla catena di cartelle della sua sessione (dalla radice alla cartella compresa):
 * il dataset e' cio' che sta sopra la `sub-*`.
 */
export function placeOf(chain) {
    const at = chain.findIndex((f) => /^sub-/i.test(f.name));
    if (at < 1) return null;
    return { dataset: chain[at - 1], unit: chain.slice(at).map((f) => f.name).join(' / ') };
}

/** Da quando ha cominciato a girare alla fine (o a `now`); '' se non e' mai partito. */
export function duration(job, now = Date.now()) {
    const times = job.timestamps ?? [];
    const start = times.find((t) => t.status === 2)?.time;
    if (!start) return '';
    const end = isActive(job) ? now : new Date(job.updated).getTime();
    const s = Math.max(0, Math.round((end - new Date(start).getTime()) / 1000));
    if (s < 60) return `${s} s`;
    return s < 3600 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}

/** La cartella della sessione, se il job la dice (`meta.session` = "#folder/<id>"). */
export const sessionLink = (job) => /^#(\/folder\/[a-f0-9]{24})$/.exec(job.meta?.session?.replace('#', '#/') ?? '')?.[1];
