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
