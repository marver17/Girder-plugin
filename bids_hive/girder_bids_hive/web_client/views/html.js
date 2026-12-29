/**
 * html.js – Markup puro (stringhe) dei view DIADEMA.
 *
 * Nessun import di jquery/@girder/core: testabile con `node --test`.
 * Ogni valore interpolato passa da esc() (nomi di item/file e campi `diadema.*`
 * sono scelti dall'utente o dal worker e non vanno mai trattati come HTML).
 */

import { badgeHtml, STATUS_LABELS } from './status.js';

/** Escape minimale per i valori interpolati in testo e attributi HTML. */
export function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, (c) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
}

// Etichette del widget risultati (nifti_viewer)
const FS_LABELS = {
    'Left-Hippocampus':                'Hippocampus (L)',
    'Right-Hippocampus':               'Hippocampus (R)',
    'Left-Amygdala':                   'Amygdala (L)',
    'Right-Amygdala':                  'Amygdala (R)',
    'Left-Thalamus-Proper':            'Thalamus (L)',
    'Right-Thalamus-Proper':           'Thalamus (R)',
    'Left-Caudate':                    'Caudate (L)',
    'Right-Caudate':                   'Caudate (R)',
    'Left-Putamen':                    'Putamen (L)',
    'Right-Putamen':                   'Putamen (R)',
    'Left-Pallidum':                   'Pallidum (L)',
    'Right-Pallidum':                  'Pallidum (R)',
    'Left-Lateral-Ventricle':          'Lateral ventricle (L)',
    'Right-Lateral-Ventricle':         'Lateral ventricle (R)',
    'BrainSegVol':                     'Brain segmentation vol.',
    'EstimatedTotalIntraCranialVol':   'eTIV',
};

export function statusBadgeHtml(status) {
    if (!status) return '';
    const info = STATUS_LABELS[status] || { cls: 'default', text: status };
    return `<span class="label label-${info.cls}" style="font-size:11px;">${esc(info.text)}</span>`;
}

// ── DiademaPanel ─────────────────────────────────────────────────────────────

export function sessionFileRowHtml(f) {
    return `
                <label style="display:flex;align-items:center;gap:6px;margin-bottom:4px;font-weight:normal;cursor:pointer;">
                    <input type="checkbox" class="g-session-file-check"
                           data-file-id="${esc(f.file_id || '')}"
                           data-modality="${esc(f.modality || '?')}"
                           ${f.file_id ? 'checked' : 'disabled'}>
                    <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"
                          title="${esc(f.name)}">${esc(f.name)}</span>
                    <span class="label label-default" style="font-size:10px;flex-shrink:0;">
                        ${esc(f.modality || '?')}
                    </span>
                </label>`;
}

export function fileOptionHtml(f, selected) {
    return `<option value="${esc(f.file_id || '')}" ${selected ? 'selected' : ''}>${esc(f.name)}</option>`;
}

/** Opzioni del file di un ruolo (T1w, FLAIR...): preselezionato il primo della modalita', mai `ce-`, come il
 * server. La voce vuota manca solo se il ruolo e' obbligatorio e c'e' un file adatto: senza, resta, cosi'
 * non parte per errore il primo file della lista. */
export function roleOptionsHtml(files, label, required) {
    const matches = files.filter(f => f.modality && f.modality.toLowerCase() === label.toLowerCase()
        && !/(^|_)ce-/i.test(f.name));
    // con piu' candidati niente preselezione: decide chi lancia (file o regola)
    const match = matches.length === 1 ? matches[0] : undefined;
    const choose = matches.length > 1 || (required && !match) ? '<option value="">— choose —</option>' : '';
    const empty = choose + (required ? '' : '<option value="none">— none —</option>');
    return empty + files.map(f => fileOptionHtml(f, !!match && f.file_id === match.file_id)).join('');
}

export function statusFallbackBadgeHtml(status) {
    return `<span class="label label-default" style="font-size:11px;">${esc(status)}</span>`;
}

// ── BatchPanel / BatchMonitor ────────────────────────────────────────────────

export function batchPanelHeadingHtml(name) {
    return `
            <div class="panel-heading" style="font-weight:600;">
              BIDS Hive – batch analysis
              <small class="text-muted" style="font-weight:normal;">
                ${esc(name)}
              </small>
            </div>`;
}

/** Riquadro con gli avvisi di batch/targets (soggetti misti); vuoto se non ce ne sono. */
export function batchWarningsHtml(warnings) {
    if (!warnings?.length) return '';
    return `<div class="alert alert-warning">${warnings.map((w) => `<div>${esc(w)}</div>`).join('')}</div>`;
}

export const filesLabel = (n) => `${esc(n)} file${n === 1 ? '' : 's'}`;

export function batchRowHtml(t) {
    let progress = '<span class="text-muted">—</span>';
    if (t.progress && t.progress.total) {
        const pct = Math.round((t.progress.current / t.progress.total) * 100) || 0;
        progress = `<div style="min-width:120px;">
                <div class="progress" style="height:8px;margin:0 0 2px;">
                  <div class="progress-bar" style="width:${pct}%;"></div>
                </div>
                <small class="text-muted">${esc(t.progress.message || '')}</small>
              </div>`;
    } else if (t.progress?.message) { // motivo dell'attesa di un job in coda (#70)
        progress = `<small class="text-muted">${esc(t.progress.message)}</small>`;
    } else if (t.message) {
        progress = `<small class="text-muted">${esc(t.message)}</small>`;
    }

    const dash = '<span class="text-muted">—</span>';
    const link = (text) => `<a href="#folder/${esc(t.folderId)}">${esc(text)}</a>`;
    // soggetto senza sessioni: il link alla cartella sta sul soggetto
    const bySubject = !t.sessionLabel && t.subjectLabel;
    return `<tr>
            <td>${bySubject ? link(t.subjectLabel) : (t.subjectLabel ? esc(t.subjectLabel) : dash)}</td>
            <td>${bySubject ? dash : link(t.sessionLabel || t.folderId)}</td>
            <td>${badgeHtml(t.status) || esc(t.status || '')}</td>
            <td>${progress}</td>
          </tr>`;
}

/** Anteprima del participant label; `folderLabel` e' quello della cartella sub- (il server rifiuta un valore diverso). */
export function participantPreviewHtml(label, hint, folderLabel) {
    const warn = (text) => `<span style="color:#a05000;">${text}</span>`;
    if (hint && folderLabel && hint !== folderLabel) {
        return warn(`Invalid participant label: it does not match the subject folder sub-${esc(folderLabel)}`);
    }
    if (!label || (hint && !/^[a-zA-Z0-9]{1,64}$/.test(hint))) {  // stessa regola di _validate_participant_label
        return warn(hint ? 'Invalid participant label'
            : 'No sub-XX folder above the session: enter the participant label');
    }
    return `<span style="color:${hint ? '#2a5a99' : '#7a5a00'}; font-weight:600;">
                    <i class="${hint ? 'icon-pencil' : 'icon-folder'}"></i>
                    sub-<strong>${esc(label)}</strong>
                </span>
                <span style="color:#999; margin-left:6px;">(${hint ? 'manual' : 'from folder'})</span>`;
}

// ── ResultsWidget ────────────────────────────────────────────────────────────

export function freesurferSectionHtml(results, status) {
    const badge = statusBadgeHtml(status);
    const stats = results.stats || {};
    const volumes = { ...(stats.subcortical || {}), ...(stats.global || {}) };

    // I volumi sono già filtrati lato client con widget_settings (vale per ogni utente).
    const rows = Object.entries(volumes)
        .map(([key, vol]) => `<tr><td>${esc(FS_LABELS[key] || key)}</td><td>${esc(Number(vol).toFixed(0))} mm³</td></tr>`)
        .join('');

    return `
            <div class="g-diadema-section" style="margin-bottom: 14px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
                    <strong><i class="icon-cog"></i> FreeSurfer</strong>
                    ${badge}
                </div>
                ${results.directive ? `<p style="margin: 0 0 6px; font-size: 12px; color: #666;">Directive: <strong>${esc(results.directive)}</strong></p>` : ''}

                ${rows ? `
                    <table class="table table-condensed table-striped" style="font-size: 12px;">
                        <thead><tr><th>Structure</th><th>Volume</th></tr></thead>
                        <tbody>${rows}</tbody>
                    </table>` : '<p class="text-muted" style="font-size:12px;">Volumes not available.</p>'}

                ${results.freesurfer_version
                    ? `<small class="text-muted" style="font-size:11px;">FreeSurfer ${esc(results.freesurfer_version)}</small>`
                    : ''}
            </div>`;
}

export function lstaiSectionHtml(results, status) {
    const badge = statusBadgeHtml(status);

    const rows = [
        results.lesion_count    !== undefined ? `<tr><td>Lesion count</td><td>${esc(results.lesion_count)}</td></tr>` : '',
        results.total_volume_ml !== undefined ? `<tr><td>Total volume</td><td>${esc(Number(results.total_volume_ml).toFixed(2))} mL</td></tr>` : '',
        results.input_type      !== undefined ? `<tr><td>Input type</td><td>${esc(results.input_type)}</td></tr>` : '',
        results.threshold       !== undefined ? `<tr><td>Threshold</td><td>${esc(results.threshold)}</td></tr>` : '',
    ].filter(Boolean).join('');

    return `
            <div class="g-diadema-section" style="margin-bottom: 14px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
                    <strong><i class="icon-search"></i> LST-AI</strong>
                    ${badge}
                </div>
                <p class="text-muted" style="margin: 0 0 6px; font-size: 11px;"><em>Research results, not a diagnosis.</em></p>

                ${rows ? `
                    <table class="table table-condensed table-striped" style="font-size: 12px;">
                        <tbody>${rows}</tbody>
                    </table>` : '<p class="text-muted" style="font-size:12px;">Results not available.</p>'}

                ${results.lst_version
                    ? `<small class="text-muted" style="font-size:11px;">LST-AI ${esc(results.lst_version)}</small>`
                    : ''}
            </div>`;
}

export function emptyAlertHtml(message) {
    return `
            <div class="alert alert-info" style="font-size:13px; margin:0;">
                <i class="icon-info-circled"></i>
                ${esc(message)}
            </div>`;
}

// il server non restituisce i secret: `w.secret` c'e' solo per quelli appena generati
function secretCell(w) {
    const regen = '<a class="small g-diadema-worker-regen" style="cursor:pointer">Regenerate</a>';
    if (w.secret) {
        return `<input class="form-control input-sm g-dw-secret" readonly value="${esc(w.secret)}" aria-label="Secret"
                  style="font-family:monospace;min-width:200px">
           <span class="small text-warning">Copy it now</span> ${regen}`;
    }
    if (w.hasSecret && !w.regenerate) return `<span class="small" title="Changing name, mode or URL generates a new secret">set</span> ${regen}`;
    return '<span class="text-muted small">generated on save</span>';
}

// Cio' che l'admin legge prima di approvare un manifest (F1.h): testo del worker, sempre escapato.
function manifestDetailsHtml(m) {
    const lines = [];
    const add = (label, value) => { if (value) lines.push(`<small><strong>${label}</strong> ${value}</small>`); };
    const code = (v) => `<code>${esc(v)}</code>`;
    add('command', code((m.command || []).join(' ')));
    add('version command', m.version_command && code(m.version_command.join(' ')));
    add('parameters', Object.entries(m.params || {}).map(([name, p]) => {
        const accepted = p.values || p.allowed
            || (p.min !== undefined ? [`${p.min}..${p.max}`] : p.type === 'boolean' ? ['true', 'false'] : []);
        return `${code(name)} ${p.flag ? code(p.flag) : ''} ${esc(accepted.join(', '))}`;
    }).join('; '));
    const inputs = m.inputs || {};
    add('inputs', inputs.roles
        ? Object.entries(inputs.roles).map(([role, r]) => `${code(role)} ${code(r.flag)} `
            + `${esc((r.modalities || []).join('/'))} (${esc(r.min)}..${esc(r.max)})`
            + (r.after ? ` then ${code(r.after)}` : '')).join('; ')
        : esc(`${inputs.mode || ''} ${(inputs.modalities || []).join(', ')}`.trim()));
    add('resume', inputs.resume && `${code(inputs.resume.flags.join(' '))} without `
        + `${esc(inputs.resume.skip_roles.join(', ') || 'no role')}`);
    add('derivative', inputs.derivative && `reads and writes ${code(inputs.derivative)}`);
    add('outputs', m.results && code(JSON.stringify(m.results)));
    add('resources', m.resources && code(JSON.stringify(m.resources)));
    add('exit codes', m.exit_codes && esc(m.exit_codes.join(', ')));
    add('digest', esc(String(m.digest || '').slice(0, 12)));
    return `<details style="display:inline-block"><summary>details</summary>${lines.join('<br>')}</details>`;
}

// Manifest sotto la riga di un worker dopo Test: quelli dei tool assegnati (Approve) e quelli offerti ma non
// assegnati (Assign).
export function workerManifestsHtml(r) {
    const line = (tool, m, state, button, warn) => {
        const suite = m.suite ? `${esc(m.suite.title)} / ` : '';
        const error = m.error ? `<br><small class="text-danger">${esc(m.error)}</small>` : '';
        return `<br><small${warn ? ' class="text-warning"' : ''}>${suite}${esc(tool)}: ${esc(state)}${button} `
            + `${manifestDetailsHtml(m)}</small>${error}`;
    };
    const assigned = Object.entries(r.manifests || {}).map(([tool, m]) => {
        // `current`: il contenuto coincide con quello approvato (impronta), non solo la versione
        const state = m.refresh ? `manifest v${m.version} approved, the worker offers new display options`
            : m.current ? `manifest v${m.version} approved`
            : m.approved ? `manifest v${m.version} changed since the approved v${m.approved}: `
                + `${tool} jobs are not sent to this worker until it is approved`
                : `manifest v${m.version} not approved (`
                    + `${tool === 'mriqc' ? 'the worker runs its built-in task' : 'the tool cannot be launched'})`;
        const approve = (m.current && !m.refresh) || m.error ? '' : ` <button class="btn btn-warning btn-xs g-diadema-manifest-approve" `
            + `data-tool="${esc(tool)}" data-digest="${esc(m.digest || '')}">${m.refresh ? 'Update' : 'Approve'}</button>`;
        return line(tool, m, state, approve, !m.current || m.refresh);
    });
    const offered = Object.entries(r.available || {}).map(([tool, m]) => line(tool, m,
        `manifest v${m.version} offered, not assigned`,
        ` <button class="btn btn-default btn-xs g-diadema-tool-assign" data-tool="${esc(tool)}">Assign</button>`,
        false));
    return assigned.join('') + offered.join('');
}

// Riga della tabella Workers (pagina admin). `pull`: il worker chiede i job, niente URL.
export function workerRowHtml(w, i) {
    const pull = w.mode === 'pull';
    const option = (value, label) => `<option value="${value}" ${(w.mode || 'push') === value ? 'selected' : ''}>${label}</option>`;
    return `
        <tr data-index="${i}">
          <td><input class="form-control input-sm g-dw-name" value="${esc(w.name)}" placeholder="mriqc-1" aria-label="Name"></td>
          <td><select class="form-control input-sm g-dw-mode" aria-label="Mode" style="min-width:140px">
            ${option('push', 'Girder delivers')}${option('pull', 'Worker asks')}
          </select></td>
          <td>${pull
        ? '<span class="text-muted small">none (outbound only)</span>'
        : `<input class="form-control input-sm g-dw-url" value="${esc(w.url)}" placeholder="http://host:8000" aria-label="URL">`}</td>
          <td><input class="form-control input-sm g-dw-tools" value="${esc((w.tools || []).join(', '))}" placeholder="mriqc" aria-label="Tools"></td>
          <td><input type="checkbox" class="g-dw-enabled" ${w.enabled !== false ? 'checked' : ''} aria-label="Enabled"></td>
          <td>${secretCell(w)}</td>
          <td style="white-space:nowrap">
            <button class="btn btn-default btn-xs g-diadema-worker-test" ${w.hasSecret ? '' : 'disabled title="Save first"'}>${pull ? 'Last contact' : 'Test'}</button>
            <a class="g-diadema-worker-remove" style="cursor:pointer" title="Remove"><i class="icon-cancel"></i></a>
            <div class="small g-dw-result"></div>
          </td>
        </tr>`;
}
