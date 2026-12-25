/**
 * qcHtml.js – Parte pura della pagina QC (#bids_hive/qc): validazione del form, regola BIDS, markup.
 *
 * Nessun import di jquery/@girder/core: testabile con `node --test`. Il server valida di nuovo tutto; qui
 * si controlla quello che serve a dare un messaggio chiaro prima della chiamata.
 * Ogni testo del server o dell'utente passa da esc().
 */

import { esc } from './html.js';

export const MAX_OVERLAYS = 8;     // come _MAX_OVERLAYS in qc_sources.py
export const MAX_REASONS = 20;     // come _MAX_EXTRA_REASONS in qc.py
const SUFFIX = /^[A-Za-z0-9]{1,32}$/;
const ENTITY = /^[A-Za-z0-9]{1,32}$/;
const PIPELINE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;
const REASON_ID = /^[a-z0-9_]{1,32}$/;

/**
 * Regola BIDS dal form. `overlays`: [{suffix, entity: "key=value" | "", pipeline, role}].
 * Ritorna {rule} (forma attesa dal server) oppure {error} con il testo per l'utente.
 */
export function buildRule({ base, overlays }) {
    if (!SUFFIX.test((base || '').trim())) {
        return { error: 'Base suffix: letters and digits only, e.g. T1w.' };
    }
    if (!overlays.length) {
        return { error: 'Add at least one overlay.' };
    }
    if (overlays.length > MAX_OVERLAYS) {
        return { error: `At most ${MAX_OVERLAYS} overlays.` };
    }
    const out = [];
    for (const [i, ov] of overlays.entries()) {
        const n = i + 1;
        const suffix = (ov.suffix || '').trim();
        if (!SUFFIX.test(suffix)) {
            return { error: `Overlay ${n}: suffix with letters and digits only.` };
        }
        const entities = {};
        const entity = (ov.entity || '').trim();
        if (entity) {
            const [key, value, ...rest] = entity.split('=').map((s) => s.trim());
            if (rest.length || !ENTITY.test(key || '') || !ENTITY.test(value || '') || key === 'sub' || key === 'ses') {
                return { error: `Overlay ${n}: entity as key=value (e.g. space=T1w).` };
            }
            entities[key] = value;
        }
        const pipeline = (ov.pipeline || '').trim();
        if (pipeline && !PIPELINE.test(pipeline)) {
            return { error: `Overlay ${n}: pipeline with letters, digits, - or _ only.` };
        }
        if (ov.role !== 'overlay' && ov.role !== 'labels') {
            return { error: `Overlay ${n}: role must be overlay or labels.` };
        }
        out.push({ suffix, entities, role: ov.role, ...(pipeline ? { pipeline } : {}) });
    }
    return { rule: { base: { suffix: base.trim() }, overlays: out } };
}

/**
 * Motivi extra, una riga per motivo come `id: Label`. Ritorna {reasons} o {error}.
 */
export function parseReasons(text) {
    const lines = String(text || '').split('\n').map((l) => l.trim()).filter(Boolean);
    if (lines.length > MAX_REASONS) {
        return { error: `At most ${MAX_REASONS} extra reasons.` };
    }
    const reasons = [];
    for (const line of lines) {
        const at = line.indexOf(':');
        const id = at < 0 ? '' : line.slice(0, at).trim();
        const label = at < 0 ? '' : line.slice(at + 1).trim();
        if (!REASON_ID.test(id) || !label || label.length > 100) {
            return { error: `Reason "${line.slice(0, 40)}": use id: Label (id with a-z, 0-9, _).` };
        }
        reasons.push({ id, label });
    }
    return { reasons };
}

/** Logins dei valutatori, una riga per login; duplicati e righe vuote tolti. */
export function parseLogins(text) {
    return [...new Set(String(text || '').split('\n').map((l) => l.trim()).filter(Boolean))];
}

/** Primo caso senza un mio esito valido (superato = da rifare, in ordine), altrimenti il primo; null se la coda e' vuota. */
export function firstOpenCase(cases) {
    const sorted = [...cases].sort((a, b) => a.order - b.order);
    return sorted.find((c) => !c.myOutcome || c.myOutcome.stale) || sorted[0] || null;
}

/** Link alla revisione del primo caso da fare (route della pagina viewer). */
export function reviewHref(setId, cases) {
    const next = firstOpenCase(cases);
    const params = new URLSearchParams({ set: setId });
    if (next) params.set('case', next.id);
    return `#nifti/review?${params}`;
}

/** Errore di una chiamata REST nella forma attesa dal viewer: {status, message} con il testo del server. */
export function toError(xhr) {
    return {
        status: xhr?.status ?? 0,
        message: xhr?.responseJSON?.message || xhr?.statusText || 'The request failed.',
    };
}

/**
 * Testo di un mancante o ambiguo della dryRun: `m` = {ses, reason: missing | ambiguous, count} dal server,
 * `ov` = l'overlay del form ({suffix, entity, pipeline}).
 */
export function reasonText({ ses, reason, count }, ov) {
    const suffix = (ov?.suffix || '').trim();
    const image = suffix ? `${suffix} image` : 'image';
    const entity = (ov?.entity || '').trim().split('=').map((s) => s.trim()).join('-');
    const pipeline = (ov?.pipeline || '').trim();
    const what = `${entity ? ` (${entity})` : ''}${pipeline ? ` in derivatives/${pipeline}` : ''}`;
    const where = ses ? 'in this session' : 'for this subject';
    if (reason === 'ambiguous') {
        return count > 1
            ? `${count} ${image}s${what} match: add an entity to choose`
            : `One ${image}${what}, but several base images ${where} could own it: add an entity to choose`;
    }
    if (reason === 'missing') {
        return count
            ? `No ${image}${what} with the run/acq of the base ${where}`
            : `No ${image}${what} ${where}`;
    }
    return String(reason || 'Unknown');
}

/** Riga di overlay del form, con etichette per lo screen reader. */
export function overlayRowHtml(n) {
    return `<div class="g-qc-overlay form-inline" data-n="${n}">
        <input class="form-control input-sm g-qc-ov-suffix" aria-label="Overlay ${n} suffix" placeholder="suffix, e.g. T2w">
        <input class="form-control input-sm g-qc-ov-entity" aria-label="Overlay ${n} entity" placeholder="entity, e.g. space=T1w">
        <input class="form-control input-sm g-qc-ov-pipeline" aria-label="Overlay ${n} pipeline" placeholder="pipeline (derivatives), e.g. lstai">
        <select class="form-control input-sm g-qc-ov-role" aria-label="Overlay ${n} role">
          <option value="overlay">overlay</option><option value="labels">labels</option></select>
        <button type="button" class="btn btn-default btn-sm g-qc-remove-overlay" aria-label="Remove overlay ${n}">Remove</button>
      </div>`;
}

/** Download del CSV: link diretto, autenticato dal cookie come l'export della coorte. */
export function exportHref(apiRoot, setId) {
    return `${apiRoot}/bids_hive/qc/${encodeURIComponent(setId)}/export`;
}

/** Conferma in pagina prima di scrivere: dove, quali file, chi li leggera'. */
export function derivativesConfirmHtml(key) {
    const stem = `qc-${key}_outcomes`;
    return `${alertHtml('warning', `This writes to derivatives/qc of the dataset: ${stem}.tsv and ${stem}.json `
        + '(replaced if present), plus dataset_description.json and .bidsignore if missing. '
        + 'Whoever can read derivatives/ will see subject labels, sessions and outcomes.')}
        <button type="button" class="btn btn-primary btn-sm g-qc-derivatives-yes">Write now</button>
        <button type="button" class="btn btn-default btn-sm g-qc-derivatives-no">Cancel</button>`;
}

/** Testo del risultato della scrittura in derivatives/qc. */
export function derivativesText({ files, rows }) {
    return `Written to derivatives/qc: ${files.join(', ')} (${rows} ${rows === 1 ? 'outcome' : 'outcomes'}).`;
}

/** Riga di un insieme nella tabella. `row` = {set, cases, error}; `me` = id dell'utente. */
export function setRowHtml({ set, cases, error }, me, apiRoot) {
    const id = esc(set.id);
    const open = set.status === 'open';
    const status = `<span class="label ${open ? 'label-success' : 'label-default'}">${open ? 'Open' : 'Closed'}</span>`;
    if (error) {
        return `<tr><td>${esc(set.name)}</td><td>${status}</td><td colspan="4" class="text-danger">${esc(error)}</td></tr>`;
    }
    const mine = cases.filter((c) => c.myOutcome && !c.myOutcome.stale).length;
    const action = cases.length
        ? `<a class="btn btn-primary btn-xs" href="${esc(reviewHref(set.id, cases))}">Start review</a>`
        : '<span class="text-muted">No readable cases</span>';
    const manage = set.creatorId === me
        ? ` <button type="button" class="btn btn-default btn-xs g-qc-manage" data-id="${id}">Manage</button>` : '';
    return `<tr>
        <td>${esc(set.name)}</td><td>${status}</td>
        <td class="text-right">${cases.length}</td>
        <td class="text-right">${esc(set.hidden ?? 0)}</td>
        <td class="text-right">${mine} / ${cases.length}</td>
        <td>${action}
            <a class="btn btn-default btn-xs" href="${esc(exportHref(apiRoot, set.id))}" download>Export CSV</a>${manage}</td></tr>`;
}

/** Tabella degli insiemi (o messaggio se vuota). */
export function setTableHtml(rows, me, apiRoot) {
    if (!rows.length) {
        return '<p class="text-muted">No QC review sets yet. Create one below.</p>';
    }
    return `<div class="table-responsive"><table class="table table-condensed table-hover">
        <caption class="sr-only">QC review sets</caption>
        <thead><tr><th>Set</th><th>Status</th><th class="text-right">Cases</th>
        <th class="text-right" title="Cases you cannot read or that no longer exist">Not visible</th>
        <th class="text-right">My outcomes</th><th></th></tr></thead>
        <tbody>${rows.map((r) => setRowHtml(r, me, apiRoot)).join('')}</tbody></table></div>`;
}

/** Esito della dryRun: conteggi e l'elenco dei mancanti o ambigui (al massimo `limit` righe). */
export function previewHtml(preview, overlays, limit = 200) {
    const missing = preview.missing || [];
    const shown = missing.slice(0, limit).map((m) => {
        const suffix = overlays[m.overlay]?.suffix ?? `overlay ${m.overlay + 1}`;
        return `<tr><td>${esc(m.sub)}</td><td>${esc(m.ses || '—')}</td><td>${esc(suffix)}</td>
            <td>${esc(reasonText(m, overlays[m.overlay]))}</td></tr>`;
    }).join('');
    const more = missing.length > limit ? `<p class="text-muted">…and ${missing.length - limit} more.</p>` : '';
    const table = missing.length ? `<div class="table-responsive">
        <table class="table table-condensed"><thead><tr><th>Subject</th><th>Session</th><th>Overlay</th>
        <th>Reason</th></tr></thead><tbody>${shown}</tbody></table></div>${more}` : '';
    return `<p role="status"><strong>${preview.cases.length}</strong> cases ready,
        <strong>${missing.length}</strong> missing or ambiguous (a case without a required layer is skipped).</p>${table}`;
}

/** Voce del menu delle batch: tool, radice (vuota se non piu' leggibile), data e numero di sessioni. */
export function batchLabel(b) {
    return [b.tool, b.root_folder_name, String(b.created || '').slice(0, 16).replace('T', ' '),
        `${b.targets_count} sessions or subjects`].filter(Boolean).join(' · ');
}

const BATCH_REASONS = {
    not_run: () => 'Not run by this batch',
    not_completed: () => 'The run has not completed successfully',
    missing: (m) => `No file for ${m.layer}`,
    ambiguous: (m) => `${m.count} files match ${m.layer}`,
};

/** Esito della dryRun di una batch: casi, mancanti col motivo (al massimo `limit` righe) e sessioni nascoste. */
export function batchPreviewHtml(preview, limit = 200) {
    const missing = preview.missing || [];
    const rows = missing.slice(0, limit).map((m) => `<tr><td>${esc(m.sub || '—')}</td><td>${esc(m.ses || '—')}</td>
        <td>${esc(BATCH_REASONS[m.reason]?.(m) ?? m.reason)}</td></tr>`).join('');
    const more = missing.length > limit ? `<p class="text-muted">…and ${missing.length - limit} more.</p>` : '';
    const table = missing.length ? `<div class="table-responsive"><table class="table table-condensed">
        <thead><tr><th>Subject</th><th>Session</th><th>Reason</th></tr></thead><tbody>${rows}</tbody></table></div>${more}`
        : '';
    const hidden = preview.hidden
        ? `<p class="text-muted">${esc(preview.hidden)} session(s) or subject(s) not shown: not accessible.</p>` : '';
    return `<p role="status"><strong>${preview.cases.length}</strong> cases ready,
        <strong>${missing.length}</strong> missing or ambiguous.</p>${hidden}${table}`;
}

/** Messaggio di esito (successo, errore, avviso): il testo e' sempre escapato. */
export function alertHtml(type, text) {
    return `<div class="alert alert-${esc(type)}" role="alert">${esc(text)}</div>`;
}
