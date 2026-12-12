/**
 * html.js – Markup puro (stringhe) dei view DIADEMA.
 *
 * Nessun import di jquery/@girder/core: testabile con `node --test`.
 * Ogni valore interpolato passa da esc() (nomi di item/file e campi `diadema.*`
 * sono scelti dall'utente o dal worker e non vanno mai trattati come HTML).
 */

import { badgeHtml } from './status.js';

/** Escape minimale per i valori interpolati in testo e attributi HTML. */
export function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, (c) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
}

// Etichette del widget risultati (nifti_viewer)
const FS_LABELS = {
    'Left-Hippocampus':                'Ippocampo (sx)',
    'Right-Hippocampus':               'Ippocampo (dx)',
    'Left-Amygdala':                   'Amigdala (sx)',
    'Right-Amygdala':                  'Amigdala (dx)',
    'Left-Thalamus-Proper':            'Talamo (sx)',
    'Right-Thalamus-Proper':           'Talamo (dx)',
    'Left-Caudate':                    'Caudato (sx)',
    'Right-Caudate':                   'Caudato (dx)',
    'Left-Putamen':                    'Putamen (sx)',
    'Right-Putamen':                   'Putamen (dx)',
    'Left-Pallidum':                   'Pallidum (sx)',
    'Right-Pallidum':                  'Pallidum (dx)',
    'Left-Lateral-Ventricle':          'Ventricolo lat. (sx)',
    'Right-Lateral-Ventricle':         'Ventricolo lat. (dx)',
    'BrainSegVol':                     'Vol. segm. cerebrale',
    'EstimatedTotalIntraCranialVol':   'eTIV',
};

const STATUS_LABELS = {
    completed:  { cls: 'success', text: 'Completed' },
    uploading:  { cls: 'info',    text: 'Uploading' },
    processing: { cls: 'warning', text: 'Processing' },
    running:    { cls: 'warning', text: 'Running' },
    queued:     { cls: 'info',    text: 'Queued' },
    error:      { cls: 'danger',  text: 'Error' },
    cancelled:  { cls: 'default', text: 'Cancelled' },
    not_implemented: { cls: 'muted', text: 'Not available' },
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

export function statusFallbackBadgeHtml(status) {
    return `<span class="label label-default" style="font-size:11px;">${esc(status)}</span>`;
}

// ── BatchPanel / BatchMonitor ────────────────────────────────────────────────

export function batchPanelHeadingHtml(name) {
    return `
            <div class="panel-heading" style="font-weight:600;">
              DIADEMA – analisi batch
              <small class="text-muted" style="font-weight:normal;">
                ${esc(name)}
              </small>
            </div>`;
}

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
    } else if (t.message) {
        progress = `<small class="text-muted">${esc(t.message)}</small>`;
    }

    const label = t.sessionLabel || t.folderId;
    return `<tr>
            <td>${t.subjectLabel ? esc(t.subjectLabel) : '<span class="text-muted">—</span>'}</td>
            <td><a href="#folder/${esc(t.folderId)}">${esc(label)}</a></td>
            <td>${badgeHtml(t.status) || esc(t.status || '')}</td>
            <td>${progress}</td>
          </tr>`;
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
                ${results.directive ? `<p style="margin: 0 0 6px; font-size: 12px; color: #666;">Direttiva: <strong>${esc(results.directive)}</strong></p>` : ''}

                ${rows ? `
                    <table class="table table-condensed table-striped" style="font-size: 12px;">
                        <thead><tr><th>Struttura</th><th>Volume</th></tr></thead>
                        <tbody>${rows}</tbody>
                    </table>` : '<p class="text-muted" style="font-size:12px;">Volumi non disponibili.</p>'}

                ${results.freesurfer_version
                    ? `<small class="text-muted" style="font-size:11px;">FreeSurfer ${esc(results.freesurfer_version)}</small>`
                    : ''}
            </div>`;
}

export function lstaiSectionHtml(results, status) {
    const badge = statusBadgeHtml(status);

    const rows = [
        results.lesion_count    !== undefined ? `<tr><td>Numero lesioni</td><td>${esc(results.lesion_count)}</td></tr>` : '',
        results.total_volume_ml !== undefined ? `<tr><td>Volume totale</td><td>${esc(Number(results.total_volume_ml).toFixed(2))} mL</td></tr>` : '',
        results.input_type      !== undefined ? `<tr><td>Input type</td><td>${esc(results.input_type)}</td></tr>` : '',
        results.threshold       !== undefined ? `<tr><td>Soglia</td><td>${esc(results.threshold)}</td></tr>` : '',
    ].filter(Boolean).join('');

    return `
            <div class="g-diadema-section" style="margin-bottom: 14px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
                    <strong><i class="icon-search"></i> LST-AI</strong>
                    ${badge}
                </div>
                <p class="text-muted" style="margin: 0 0 6px; font-size: 11px;"><em>Risultati di ricerca, non diagnosi.</em></p>

                ${rows ? `
                    <table class="table table-condensed table-striped" style="font-size: 12px;">
                        <tbody>${rows}</tbody>
                    </table>` : '<p class="text-muted" style="font-size:12px;">Risultati non disponibili.</p>'}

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
