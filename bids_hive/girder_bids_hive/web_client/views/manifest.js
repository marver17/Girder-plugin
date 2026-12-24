/**
 * manifest.js – Dal manifest approvato di un tool (GET bids_hive/tools, F1.h) al form di lancio
 * e ai widget dei risultati. Modulo puro (niente jquery/@girder/core): testabile con `node --test`.
 * Ogni testo del manifest passa da esc(); i widget sono un insieme chiuso (metrics, files).
 */

import { esc, statusBadgeHtml } from './html.js';

// Parametri che il manifest governa: assenti dal manifest => tolti dal form
// (extraFlags: testo libero, il worker a manifest non lo accetta)
const MANIFEST_PARAMS = ['modality', 'timeout', 'openmpThreads', 'extraFlags'];

function _param(name, spec, baseParam) {
    if (spec.type === 'flags') {
        return {
            name, label: spec.label, type: 'flags', hint: spec.hint || '', options: spec.allowed,
            default: (spec.default || []).length ? JSON.stringify(spec.default) : '',
        };
    }
    if (spec.type === 'enum' && spec.multiple) {
        // piu' valori insieme: stesso controllo dei flag (select multiplo, lista in JSON); vuoto = tutti
        return { name, label: spec.label, type: 'flags', hint: spec.hint || '', options: spec.values, default: '' };
    }
    if (spec.type === 'enum') {
        const known = Object.fromEntries(((baseParam && baseParam.options) || []).map(o => [o.value, o.label]));
        const options = spec.values.map(v => ({ value: v, label: known[v] || v }));
        return {
            name, label: spec.label, type: 'select', hint: spec.hint || '',
            default: spec.optional ? '' : (spec.default ?? spec.values[0]),
            options: spec.optional ? [{ value: '', label: known[''] || (name === 'modality' ? 'All' : 'Default') }, ...options] : options,
        };
    }
    if (spec.type === 'boolean') {
        return { name, label: spec.label || name, type: 'checkbox', hint: spec.hint || '', default: !!spec.default };
    }
    return {
        name, label: spec.label, type: 'number', hint: spec.hint || '',
        default: spec.default ?? '', min: spec.min, max: spec.max,
    };
}

/** Definizione del tool per paramForm.js: quella statica `base`, con i parametri del manifest. */
export function toolFromManifest(m, base = {}) {
    const specs = m.params || {};
    const baseParams = (base.params || [])
        .filter(p => !MANIFEST_PARAMS.includes(p.name) || specs[p.name])
        .map(p => (specs[p.name] ? _param(p.name, specs[p.name], p) : p));
    const added = Object.keys(specs)
        .filter(n => !baseParams.some(p => p.name === n))
        .map(n => _param(n, specs[n]));
    // testo grezzo: lo escapano i template HTML (alert e confirm lo mostrano cosi' com'e')
    return {
        ...base,
        id: m.tool,
        label: base.label || m.name || m.tool,
        description: m.description || base.description || '',
        params: [...baseParams, ...added],
        manifest: m,
    };
}

/** Tool storico: dal manifest se approvato; senza, solo MRIQC si lancia (gli altri `unavailable`). */
export function staticTool(tool, manifest) {
    if (manifest) return toolFromManifest(manifest, tool);
    return tool.id === 'mriqc' ? tool : { ...tool, unavailable: true };
}

/** Controllo del tipo `flags`: select multiplo sulle sole voci ammesse; `value` e' la lista in JSON. */
export function flagsFieldHtml(id, param, value) {
    const selected = value ? JSON.parse(value) : [];
    const options = param.options.map(f =>
        `<option value="${esc(f)}"${selected.includes(f) ? ' selected' : ''}>${esc(f)}</option>`).join('');
    return `<select multiple class="form-control input-sm" id="${esc(id)}" data-param="${esc(param.name)}" size="6">${options}</select>`;
}

/** Valore di un controllo `[data-param]` (elemento jQuery); le liste viaggiano come stringa JSON. */
export function fieldValue($el) {
    if ($el.attr('type') === 'checkbox') return $el.is(':checked');
    const value = $el.val();
    if (Array.isArray(value)) return value.length ? JSON.stringify(value) : '';
    return value;
}

export function formatValue(value, field = {}) {
    if (typeof value !== 'number') return esc(value);
    const decimals = field.format ? (field.format.split('.')[1] || '').length : null;
    const text = decimals === null ? value.toFixed(4).replace(/\.?0+$/, '') : value.toFixed(decimals);
    return esc(field.unit ? `${text} ${field.unit}` : text);
}

function _warn(value, f) {
    return typeof value === 'number' && ((f.warn_above != null && value > f.warn_above)
        || (f.warn_below != null && value < f.warn_below));
}

function _row(label, cell, warn = false, title = '') {
    const cls = warn ? ' class="text-danger"' : '';
    const t = title ? ` title="${esc(title)}"` : '';
    return `<tr${cls}><td${t}>${esc(label)}</td><td>${cell}${warn ? ' &#9888;' : ''}</td></tr>`;
}

/** Widget `metrics`: campi del manifest in tabella, le altre metriche in una sezione richiudibile. */
export function metricsWidgetHtml(w, results, status) {
    const metrics = (results && results.metrics) || {};
    const fields = (w.fields || []).filter(f => metrics[f.key] !== undefined);
    const rows = fields.map(f => _row(
        f.label, formatValue(metrics[f.key], f), _warn(metrics[f.key], f),
        f.better ? `${f.better === 'lower' ? 'Lower' : 'Higher'} is better` : '',
    )).join('');
    const shown = new Set(fields.map(f => f.key));
    const rest = w.others ? Object.keys(metrics).filter(k => !shown.has(k) && typeof metrics[k] !== 'object') : [];
    const table = (body) => `<table class="table table-condensed table-striped" style="font-size: 12px; margin-bottom: 6px;">
        <thead><tr><th>Metric</th><th>Value</th></tr></thead><tbody>${body}</tbody></table>`;
    return `<div class="g-diadema-section" style="margin-bottom: 14px;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
            <strong><i class="icon-chart-bar"></i> ${esc(w.title)}</strong>${statusBadgeHtml(status)}
        </div>
        ${results && results.modality ? `<p style="margin: 0 0 6px; font-size: 12px; color: #666;">Modality: <strong>${esc(results.modality)}</strong></p>` : ''}
        ${results && results.message ? `<div class="alert alert-warning" style="font-size: 12px;">${esc(results.message)}</div>` : ''}
        ${rows ? table(rows) : ''}
        ${rest.length ? `<details style="margin-top: 4px;">
            <summary style="cursor: pointer; font-size: 12px; color: #555;">All metrics (${rest.length})</summary>
            ${table(rest.map(k => _row(k, formatValue(metrics[k]))).join(''))}
        </details>` : ''}
        ${!rows && !rest.length ? '<p class="text-muted" style="font-size: 12px;">No metrics.</p>' : ''}
    </div>`;
}

/** Widget `files`: link alla pagina Girder dei derivati con il suffisso dato (mai aperti inline). */
export function filesWidgetHtml(w, items) {
    const links = (items || [])
        .filter(it => String(it.name || '').toLowerCase().endsWith(w.suffix.toLowerCase()))
        .map(it => `<li><a href="#item/${encodeURIComponent(it._id)}" target="_blank" rel="noopener noreferrer">${esc(it.name)}</a></li>`)
        .join('');
    if (!links) return '';
    return `<div class="g-diadema-section" style="margin-bottom: 14px;">
        <strong><i class="icon-doc-text"></i> ${esc(w.label)}</strong>
        <ul style="margin: 6px 0 0; padding-left: 18px; font-size: 12px;">${links}</ul>
    </div>`;
}
