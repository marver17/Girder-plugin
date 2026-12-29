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
        default: spec.default ?? '', min: spec.min, max: spec.max, ...(spec.type === 'float' ? { step: 'any' } : {}),
    };
}

/** Regola quando piu' immagini vanno bene per lo stesso ingresso: il server non sceglie in silenzio. */
const SELECTION_PARAM = {
    name: 'selection', label: 'Several images per input', type: 'text', default: '',
    placeholder: 'e.g. modality:T1w,highest-run',
    hint: 'all, highest-run, acq:<label>, modality:<suffix>, comma-separated. Needed only when more images '
        + 'fit one input; empty: the launch is refused and lists them.',
};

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
        params: [...baseParams, ...added, ...((m.inputs || {}).mode === 'roles' ? [SELECTION_PARAM] : [])],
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

/** Campo comune a tutti i tool: nome della variante (derivatives/<tool>-<nome>/). */
export const VARIANT_PARAM = {
    name: 'variant', label: 'Variant name', type: 'text', default: '',
    placeholder: 'letters and digits',
    hint: '1-32 letters and digits (no - or _: the folder is <tool>-<name>). '
        + 'Empty: default parameters go to <tool> when possible, otherwise to a fingerprint of the parameters. '
        + 'An existing name reuses its parameters.',
};

/** Con un nome di variante si mandano solo i parametri cambiati: gli altri li mette il server (quelli della
 *  variante, se esiste gia'). Senza nome, tutti come prima. */
export function launchParams(tool, params, prefilled) {
    // form precompilato con la variante: si manda tutto, una modifica deve dare il 400 del server
    if (!params.variant || params.variant === prefilled) return params;
    const defaults = Object.fromEntries((tool.params || []).map(p => [p.name, p.default]));
    return Object.fromEntries(Object.entries(params)
        .filter(([name, value]) => name === 'variant' || String(value) !== String(defaults[name] ?? '')));
}

/** Valori da mettere nel form quando il nome e' di una variante esistente (`parameters` del dry-run): solo i
 *  parametri che la definiscono; booleani e liste assenti sono falsi/vuoti. */
export function variantFormValues(tool, parameters) {
    const specs = (tool.manifest && tool.manifest.params) || {};
    return Object.fromEntries(Object.entries(specs)
        .filter(([name, spec]) => name !== 'modality' && name !== 'timeout' && spec.variant !== false)
        .map(([name, spec]) => {
            const value = parameters[name];
            if (spec.type === 'boolean') return [name, value === true];
            if (spec.type === 'flags') return [name, value && value.length ? JSON.stringify(value) : ''];
            return [name, value ?? ''];
        }));
}

const shortList = names => names.slice(0, 10).join(', ') + (names.length > 10 ? `, +${names.length - 10} more` : '');

/** Testo (per window.confirm) mostrato prima di ogni lancio, dal dry-run. `sessions`: il piano stesso (lancio di
 *  sessione) o i `targets` del batch; `named`: il nome di variante scritto dall'utente. */
export function confirmText(plan, sessions, named) {
    const folders = [...new Set(sessions.map(t => t.folder).filter(Boolean))];
    const variant = named
        ? `${plan.variant || named}${plan.variantExists ? ' (existing)' : ' (new)'}`
        : plan.variant ? `automatic (from parameters): ${plan.variant}` : 'none (default parameters)';
    const list = Object.entries(plan.effective || {})
        .map(([name, value]) => `  ${name}: ${Array.isArray(value) ? value.join(' ') : value}`);
    const why = plan.destinationReason ? [`  (${plan.destinationReason})`] : [];
    const out = [`Destination: ${folders.join(', ') || '-'}`, ...why, `Variant: ${variant}`, 'Parameters:', ...list];

    const replaced = sessions.filter(t => t.existing);
    const legacy = sessions.filter(t => t.legacy && t.code !== 'legacy_results');
    if (plan.wouldQueue !== undefined) {
        // i target con results_exist partono dopo la conferma (replace=true)
        const overwritten = sessions.filter(t => t.code === 'results_exist').length;
        out.push('', `Sessions to run: ${plan.wouldQueue + overwritten}, skipped: ${plan.wouldSkip - overwritten}`);
        const running = sessions.filter(t => t.dispatch === 'would_queue' || t.code === 'results_exist')
            .map(t => t.path || t.sessionLabel || t.folderId);
        if (running.length) out.push(`  will run: ${shortList(running)}`);
        const reasons = new Map();
        sessions.filter(t => t.dispatch !== 'would_queue' && t.code !== 'results_exist').forEach((t) => {
            const reason = (t.code === 'legacy_results' && 'completed before variants (set a variant name to run)')
                || (t.activeJobId && 'job already running') || t.message;
            reasons.set(reason, [...(reasons.get(reason) || []), t.path || t.sessionLabel || t.folderId]);
        });
        reasons.forEach((names, reason) => out.push(`  ${reason} (${names.length}): ${shortList(names)}`));
    }
    if (legacy.length) {
        const { folder, jobId, finished } = legacy[0].legacy;
        const when = [jobId && `job ${jobId}`, finished && finished.slice(0, 10)].filter(Boolean).join(', ');
        out.push('', `${legacy.length} session(s) have results from before variants in ${folder}`
            + `${when ? ` (${when})` : ''}: they stay there, this run writes to the destination above.`);
    }
    const replacing = replaceText(replaced);
    out.push('', replacing || (legacy.length ? 'Run anyway?' : 'Run?'));
    return out.join('\n');
}

/** Testo (per window.confirm) di cio' che il lancio sovrascrive, dal piano del dry-run; null se niente.
 *  `plans`: [{folder, existing}] (uno per sessione). */
export function replaceText(plans) {
    const hit = plans.filter(p => p.existing);
    if (!hit.length) return null;
    const jobs = hit.flatMap(p => p.existing.jobs);
    const modified = hit.reduce((n, p) => n + p.existing.modified, 0);
    const last = jobs.map(j => j.date).sort().pop();
    return `${hit.length} session(s) already have results in ${hit[0].folder}`
        + `${last ? ` (last run ${last.slice(0, 10)}, job ${jobs.find(j => j.date === last).jobId})` : ''}.\n`
        + (modified ? `${modified} file(s) were added or changed outside a job (e.g. manual edits) and may be lost.\n`
            : '')
        + '\nOverwrite them?';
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
        ${w.disclaimer ? `<p class="text-muted" style="margin: 0 0 6px; font-size: 11px;"><em>${esc(w.disclaimer)}</em></p>` : ''}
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
