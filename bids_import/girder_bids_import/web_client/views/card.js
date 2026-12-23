/**
 * card.js – markup puro della scheda del dataset BIDS (nessun import di jquery/girder: `node --test`).
 * Ogni valore viene dall'indice `bids`, cioè da file caricati dagli utenti: passa sempre da esc(), e i link
 * sono ammessi solo http(s) o DOI.
 */

export function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, (c) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
}

/** Link solo per URL http(s) e DOI; tutto il resto resta testo. */
export function linkHtml(value) {
    const v = String(value ?? '').trim();
    const doi = v.match(/^(?:doi:|https?:\/\/(?:dx\.)?doi\.org\/)?(10\.\d{4,9}\/\S+)$/i);
    const href = doi ? `https://doi.org/${doi[1]}` : (/^https?:\/\/\S+$/i.test(v) ? v : null);
    if (!href) return esc(v);
    return `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(doi ? `doi:${doi[1]}` : v)}</a>`;
}

const list = (v) => (Array.isArray(v) ? v : (v ? [v] : []));

function row(label, html) {
    return html ? `<dt>${esc(label)}</dt><dd>${html}</dd>` : '';
}

function pipelineHtml(g) {
    const name = [esc(g.Name), g.Version ? `<span class="g-bids-muted">${esc(g.Version)}</span>` : '']
        .filter(Boolean).join(' ');
    const container = g.Container
        ? `<div class="g-bids-muted">${esc([g.Container.Type, g.Container.Tag || g.Container.URI].filter(Boolean).join(' · '))}</div>`
        : '';
    const code = g.CodeURL ? `<div>${linkHtml(g.CodeURL)}</div>` : '';
    const desc = g.Description ? `<div>${esc(g.Description)}</div>` : '';
    return `<li><strong>${name}</strong>${desc}${code}${container}</li>`;
}

function sourceHtml(s) {
    const ref = s.DOI || s.URL;
    return `<li>${ref ? linkHtml(ref) : '—'}${s.Version ? ` <span class="g-bids-muted">${esc(s.Version)}</span>` : ''}</li>`;
}

/** Barre orizzontali dei conteggi: larghezza in proporzione al totale della colonna. */
function countsHtml(col) {
    const entries = Object.entries(col.counts || {});
    if (col.other) entries.push([null, col.other]);
    if (col.missing) entries.push([undefined, col.missing]);
    const total = entries.reduce((s, [, n]) => s + (typeof n === 'number' ? n : 0), 0) || 1;
    const labels = col.labels || {};
    return entries.map(([value, n]) => {
        const label = value === null ? 'other' : value === undefined ? 'n/a' : (Object.hasOwn(labels, value) ? `${labels[value]} (${value})` : value);
        const cls = value === null || value === undefined ? ' g-bids-bar-muted' : '';
        const pct = typeof n === 'number' ? Math.max(2, Math.round((100 * n) / total)) : 2;
        return `<div class="g-bids-bar-row"><span class="g-bids-bar-label" title="${esc(label)}">${esc(label)}</span>`
            + `<span class="g-bids-bar"><span class="g-bids-bar-fill${cls}" style="width:${pct}%"></span></span>`
            + `<span class="g-bids-bar-n">${esc(n)}</span></div>`;
    }).join('');
}

function columnHtml(col) {
    const title = esc(col.LongName || col.name);
    const same = !col.LongName || col.LongName.toLowerCase() === String(col.name).toLowerCase();
    const sub = same ? '' : ` <code>${esc(col.name)}</code>`;
    const desc = col.Description ? `<div class="g-bids-muted">${esc(col.Description)}</div>` : '';
    let body = '';
    if (col.kind === 'numeric') {
        const unit = col.Units ? ` ${esc(col.Units)}` : '';
        body = col.median !== undefined
            ? `<div class="g-bids-stat"><strong>${esc(col.median)}</strong>${unit} <span class="g-bids-muted">median · IQR ${esc(col.q1)}–${esc(col.q3)}${unit}</span></div>`
            : '';
        body += `<div class="g-bids-muted">${esc(col.n)} values</div>`;
    } else if (col.kind === 'categorical' && col.counts) {
        body = countsHtml(col);
    } else if (col.n !== undefined) {
        body = `<div class="g-bids-muted">${esc(col.n)} values (not shown)</div>`;
    }
    return `<div class="g-bids-column"><div class="g-bids-column-title">${title}${sub}</div>${desc}${body}</div>`;
}

const folderLink = (id, text) => `<a href="#folder/${esc(id)}">${esc(text)}</a>`;

/** Derivati di un dataset raw: cartelle indicizzate in derivatives/ (GET folder, campo `bids`). */
export function derivativesHtml(folders, truncated = false) {
    const items = (folders || []).filter((f) => f.bids);
    if (!items.length) return '';
    const rows = items.map((f) => {
        const desc = (f.bids && f.bids.description) || {};
        const tools = list(desc.GeneratedBy).map((g) => [g.Name, g.Version].filter(Boolean).join(' ')).filter(Boolean);
        const title = desc.Name && desc.Name !== f.name ? ` <span class="g-bids-muted">${esc(desc.Name)}</span>` : '';
        return `<li>${folderLink(f._id, f.name)}${title}${tools.length ? `<div class="g-bids-muted">${esc(tools.join(' · '))}</div>` : ''}</li>`;
    }).join('');
    return `<div class="g-bids-section"><h5>Derivatives <span class="badge">${items.length}</span>${truncated ? ' <span class="g-bids-muted">among the first 100 folders</span>' : ''}</h5><ul class="g-bids-list">${rows}</ul></div>`;
}

/** Dataset di origine di un derivato in <raw>/derivatives/<pipeline>. */
export function derivedFromHtml(source) {
    if (!source) return '';
    const name = (source.bids && source.bids.description && source.bids.description.Name) || source.name;
    return `<div class="g-bids-derived">Derived from ${folderLink(source._id, name)}</div>`;
}

export const MAX_TEXT_BYTES = 256 * 1024;
export const TEXT_FILE = /^(README|CHANGES)(\.(md|txt|rst))?$/i;

/**
 * README e CHANGES della radice: testo semplice (niente markdown: nessun HTML del file arriva nella pagina).
 * @param {Array} files [{name, url, text}] oppure, senza testo, missing: 'large' | 'multiple' | 'error'
 */
const MISSING = {
    large: 'Too large to show here',
    multiple: 'This item holds more than one file',
    error: 'Could not be read',
};

/**
 */
export function textFilesHtml(files) {
    return (files || []).map((f) => {
        const isReadme = /^README/i.test(f.name);
        const body = typeof f.text === 'string'
            ? `<pre class="g-bids-text">${esc(f.text)}</pre>`
            : `<div class="g-bids-muted">${esc(MISSING[f.missing] || MISSING.error)}: <a href="${esc(f.url)}">download ${esc(f.name)}</a></div>`;
        return `<details class="g-bids-section g-bids-textfile"${isReadme ? ' open' : ''}><summary><h5>${esc(f.name)}</h5></summary>${body}</details>`;
    }).join('');
}

export function participantsHtml(p) {
    if (!p) return '';
    const cols = (p.columns || []).filter((c) => c.name !== 'participant_id');
    return `<div class="g-bids-section"><h5>Participants <span class="badge">${esc(p.count)}</span></h5>`
        + `<div class="g-bids-columns">${cols.map(columnHtml).join('')}</div></div>`;
}

/**
 * @param {object} d risposta di GET bids_import/dataset/:id (present=true)
 * @param {object} [opts] {canIndex}: pulsante per rileggere i file; {derivatives}: cartelle di derivatives/;
 *   {source}: cartella del dataset di origine (per un derivato); {textFiles}: README e CHANGES
 */
export const VALIDATOR = 'bids-validator';
export const VALIDATION_ACTIVE = ['queued', 'running', 'processing', 'uploading', 'cancelling'];
const MAX_CODES_SHOWN = 10;

/**
 * Stato della validazione (I4): `state` e' GET bids_import/dataset/:id/validation, `canValidate` vale solo con
 * WRITE e validatore approvato. Gli errori del validatore sono avvisi: non bloccano niente.
 */
export function validationHtml(state, canValidate) {
    const s = state || {};
    const active = VALIDATION_ACTIVE.includes(s.status);
    if (!s.status && !canValidate) return '';
    const button = (cls, text) => (canValidate ? ` <a class="${cls}" role="button">${text}</a>` : '');
    let body;
    if (active) {
        body = `<span class="label label-info">${esc(s.status === 'cancelling' ? 'cancelling' : 'running')}</span>`
            + ' The dataset is being validated with bids-validator.'
            + (s.status === 'cancelling' ? '' : button('g-bids-validate-cancel', 'Cancel'));
    } else if (s.status === 'completed' && s.results) {
        const r = s.results;
        const codes = (r.codes || []).slice(0, MAX_CODES_SHOWN).map((c) => `<li><span class="label ${
            c.severity === 'error' ? 'label-danger' : 'label-warning'}">${esc(c.severity)}</span> <code>${esc(c.code)}</code>`
            + ` × ${esc(c.count)}${c.message ? ` <span class="g-bids-muted">${esc(c.message)}</span>` : ''}</li>`).join('');
        const more = (r.codes || []).length > MAX_CODES_SHOWN ? `<li class="g-bids-muted">… see the full report in derivatives/bids-validator/reports</li>` : '';
        body = `<span class="label ${r.valid ? 'label-success' : 'label-danger'}">${r.valid ? 'valid' : 'not valid'}</span>`
            + ` ${esc(r.errors || 0)} errors, ${esc(r.warnings || 0)} warnings`
            + (r.validator_version ? ` <span class="g-bids-muted">(${esc(r.validator_version)})</span>` : '')
            + button('g-bids-validate', 'Validate again')
            + (codes ? `<ul class="g-bids-list g-bids-issues">${codes}${more}</ul>` : '');
    } else if (s.status) {
        const msg = s.status === 'cancelled' ? 'Validation cancelled.' : ((s.error && s.error.message) || 'Validation failed.');
        body = `<span class="label label-default">${esc(s.status)}</span> ${esc(msg)}${button('g-bids-validate', 'Validate')}`;
    } else {
        body = `<span class="g-bids-muted">Not validated yet.</span>${button('g-bids-validate', 'Validate')}`;
    }
    return `<div class="g-bids-section g-bids-validation"><h5>Validation</h5>${body}</div>`;
}

export function cardHtml(d, opts = {}) {
    const desc = d.description || {};
    const type = desc.DatasetType || 'raw';
    const badges = [
        `<span class="label ${type === 'derivative' ? 'label-info' : 'label-primary'}">${esc(type)}</span>`,
        desc.BIDSVersion ? `<span class="label label-default">BIDS ${esc(desc.BIDSVersion)}</span>` : '',
        d.readable === false ? '<span class="label label-danger">dataset_description.json unreadable</span>'
            : (d.valid === false ? '<span class="label label-warning">incomplete description</span>' : ''),
    ].filter(Boolean).join(' ');
    const authors = list(desc.Authors);
    const meta = [
        row('Authors', authors.map(esc).join(', ')),
        row('License', esc(desc.License)),
        row('DOI', desc.DatasetDOI ? linkHtml(desc.DatasetDOI) : ''),
        row('Funding', list(desc.Funding).map(esc).join('<br>')),
        row('Ethics approvals', list(desc.EthicsApprovals).map(esc).join('<br>')),
        row('How to acknowledge', esc(desc.HowToAcknowledge)),
        row('Acknowledgements', esc(desc.Acknowledgements)),
        row('References', list(desc.ReferencesAndLinks).map(linkHtml).join('<br>')),
        row('HED', list(desc.HEDVersion).map(esc).join(', ')),
    ].join('');
    const generated = list(desc.GeneratedBy);
    const sources = list(desc.SourceDatasets);
    const indexed = d.indexed ? new Date(d.indexed.$date || d.indexed) : null;
    const when = indexed && !Number.isNaN(indexed.getTime()) ? `indexed ${esc(indexed.toLocaleString())}` : '';
    return `<div class="g-bids-card panel panel-default">
  <div class="panel-heading g-bids-heading">
    <span class="g-bids-title">${esc(desc.Name || 'BIDS dataset')}</span> ${badges}
  </div>
  <div class="panel-body">
    ${derivedFromHtml(opts.source)}
    ${meta ? `<dl class="dl-horizontal g-bids-meta">${meta}</dl>` : ''}
    ${generated.length ? `<div class="g-bids-section"><h5>Generated by</h5><ul class="g-bids-list">${generated.map(pipelineHtml).join('')}</ul></div>` : ''}
    ${sources.length ? `<div class="g-bids-section"><h5>Source datasets</h5><ul class="g-bids-list">${sources.map(sourceHtml).join('')}</ul></div>` : ''}
    ${validationHtml(opts.validation, opts.canValidate)}
    ${textFilesHtml(opts.textFiles)}
    ${derivativesHtml(opts.derivatives, opts.derivativesTruncated)}
    ${participantsHtml(d.participants)}
    <div class="g-bids-footer g-bids-muted">${when}${opts.canIndex ? ' <a class="g-bids-reindex" role="button">Re-read files</a>' : ''}</div>
  </div>
</div>`;
}
