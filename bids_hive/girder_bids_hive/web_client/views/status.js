/**
 * status.js – Vocabolario condiviso degli stati DIADEMA.
 *
 * Gli stessi stati vengono resi in tre punti (pannello item/sessione, widget
 * risultati, monitor batch): tenerne una sola definizione evita che una nuova
 * transizione venga aggiunta in un posto e dimenticata negli altri.
 *
 * I valori rispecchiano `_ACTIVE_STATUSES` e gli stati scritti in
 * `folder.diadema.<tool>.status` lato server (rest.py).
 */

// Stati con un job ancora in volo: il polling continua e il Run resta bloccato.
export const ACTIVE_STATUSES = ['queued', 'running', 'processing', 'uploading', 'cancelling'];

// Alias: 'cancelling' e' attivo anche lato server (il job non è ancora terminato).
export const PENDING_STATUSES = ACTIVE_STATUSES;

// Badge compatto (pannello inline): solo un simbolo.
export const STATUS_CLASSES = {
    completed:  { cls: 'success', text: '✓' },
    uploading:  { cls: 'info',    text: '↑' },
    processing: { cls: 'warning', text: '…' },
    running:    { cls: 'warning', text: '…' },
    queued:     { cls: 'info',    text: '⏳' },
    cancelling: { cls: 'default', text: '⏹' },
    cancelled:  { cls: 'default', text: '⏹' },
    error:      { cls: 'danger',  text: '✗' },
};

// Badge esteso (widget risultati, monitor batch): stato per esteso.
export const STATUS_LABELS = {
    completed:  { cls: 'success', text: 'Completed' },
    uploading:  { cls: 'info',    text: 'Uploading' },
    processing: { cls: 'warning', text: 'Processing' },
    running:    { cls: 'warning', text: 'Running' },
    queued:     { cls: 'info',    text: 'Queued' },
    cancelling: { cls: 'default', text: 'Cancelling' },
    cancelled:  { cls: 'default', text: 'Cancelled' },
    error:      { cls: 'danger',  text: 'Error' },
    // Esiti di dispatch batch, non stati di esecuzione
    skipped:    { cls: 'default', text: 'Skipped' },
    failed:     { cls: 'danger',  text: 'Dispatch failed' },
    not_implemented: { cls: 'muted', text: 'Not available' },
};

export function isPending(status) {
    return PENDING_STATUSES.includes(status);
}

/** Riepilogo per tool della pagina del dataset: i job in coda non sono "running". */
export function summaryText(targets) {
    const count = (test) => targets.filter((t) => test(t.status)).length;
    const done = count((s) => s === 'completed');
    const queued = count((s) => s === 'queued');
    const running = count((s) => isPending(s) && s !== 'queued');
    const failed = count((s) => s === 'error');
    const todo = targets.length - done - queued - running - failed;
    return [`${done} completed`, `${running} running`, queued && `${queued} queued`, `${todo} to do`,
        failed && `${failed} failed`].filter(Boolean).join(' · ');
}

/** HTML di un badge Bootstrap per uno stato, o stringa vuota se sconosciuto. */
export function badgeHtml(status, { extended = true } = {}) {
    const map = extended ? STATUS_LABELS : STATUS_CLASSES;
    const info = map[status];
    if (!info) return '';
    return `<span class="label label-${info.cls}">${info.text}</span>`;
}
