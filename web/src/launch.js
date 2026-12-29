/** Lancio e risultati: le definizioni dei tool e le regole del web client di bids_hive, senza jQuery. */
import {
    confirmText, launchParams, metricsWidgetHtml, staticTool, toolFromManifest, VARIANT_PARAM,
} from '../../bids_hive/girder_bids_hive/web_client/views/manifest.js';
import { freesurferSectionHtml, lstaiSectionHtml } from '../../bids_hive/girder_bids_hive/web_client/views/html.js';
import FreesurferTool from '../../bids_hive/girder_bids_hive/web_client/views/tools/freesurfer.js';
import LstaiTool from '../../bids_hive/girder_bids_hive/web_client/views/tools/lstai.js';
import MriqcTool from '../../bids_hive/girder_bids_hive/web_client/views/tools/mriqc.js';

const STATIC = [MriqcTool, FreesurferTool, LstaiTool];

// flag della riga di comando e `advanced` vengono dal manifest: i moduli condivisi non li portano
// Un flag che ha gia' il suo parametro si toglie dalla lista `flags`: comparirebbe due volte
const withManifest = (tool) => {
    const owned = new Set(Object.values(tool.manifest?.params ?? {}).map((p) => p.flag).filter(Boolean));
    return { ...tool, params: tool.params.map((p) => {
        const { flag, advanced } = tool.manifest?.params?.[p.name] ?? {};
        const options = p.type === 'flags' && { options: p.options.filter((o) => !owned.has(o)) };
        return { ...p, ...options, ...(flag && { flag }), ...(advanced && { advanced }) };
    }) };
};

/** Come views/tools/index.js: dal manifest approvato; senza, si lancia solo MRIQC; poi i tool solo a manifest. */
export const launchTools = (manifests = {}) => [
    ...STATIC.map((tool) => staticTool(tool, manifests[tool.id])),
    ...Object.values(manifests).filter((m) => m.level === 'session' && !STATIC.some((t) => t.id === m.tool))
        .map((m) => toolFromManifest(m)),
].map(withManifest);

export const paramLabel = (tool, name) => {
    const p = tool?.params.find((x) => x.name === name);
    if (!p) return name.replaceAll('_', ' ');
    return p.flag ? `${p.label} (${p.flag})` : p.label;
};

const shownValue = (value) => (Array.isArray(value) ? value.join(' ') : value === true ? 'yes'
    : value === false ? 'no' : value);

/** Parametri effettivi a parole, senza chiavi interne: [[etichetta (flag), valore]]; vuoti omessi. */
export const paramList = (tool, params = {}) => Object.entries(params ?? {})
    .filter(([, v]) => v !== '' && v !== null && v !== undefined && !(Array.isArray(v) && !v.length))
    .map(([name, v]) => [paramLabel(tool, name), shownValue(v)]);

/** Le immagini in ingresso per la conferma, come le dichiara il dry-run (`selected`; MRIQC: per modalita'). */
export const inputLines = (tool, plan) => (plan.selected ?? []).map((s) => {
    const label = rolesOf(tool).find((r) => r.role === s.role)?.label ?? s.role;
    const rule = s.rule ? ` (rule: ${ruleText(s.rule)})` : '';
    return `${label}: ${s.files.join(', ') || 'none'}${rule}`;
});

/**
 * Il lancio come riga di comando del client Python (`girder-bids run`): solo id e parametri diversi dal default.
 * '' senza manifest (il client non lo lancerebbe). Nessuna credenziale: il client la legge dall'ambiente.
 */
export function cliCommand(tool, targets, params, { force = false, skipCompleted = true } = {}) {
    const specs = tool.manifest?.params;
    if (!specs) return '';
    const option = (name, value) => (String(value).startsWith('-') ? `--${name}=${value}` : `--${name} ${value}`);
    const out = [];
    for (const [name, value] of Object.entries(params)) {
        if (name === 'variant' || name === 'selection') {
            if (value) out.push(option(name, value));
        } else if (name.endsWith('FileId')) {
            out.push(...String(value).split(',').map((id) => option(name.slice(0, -6), id)));
        } else if (name in specs && value !== '' && String(value) !== String(tool.params
            .find((p) => p.name === name)?.default ?? '')) {
            if (typeof value === 'boolean') out.push(value ? `--${name}` : `--no-${name}`);
            else {
                const list = String(value).startsWith('[') ? JSON.parse(value) : [value];
                out.push(...list.map((v) => option(name, v)));
            }
        }
    }
    if (params.replace) out.push('--replace');
    if (force) out.push('--force');
    if (!skipCompleted) out.push('--no-skip-completed');
    return targets.map((t) => ['girder-bids run', tool.id, t, ...out].join(' ')).join('\n');
}

/** Il testo di conferma dei web client (`confirmText`) con le etichette al posto delle chiavi interne. */
export function planText(tool, plan, sessions, named, selection = '', inputs = []) {
    const rule = selection ? `Several images for one input: use ${ruleText(selection)}.\n` : '';
    const effective = Object.fromEntries(paramList(tool, plan.effective));
    const text = confirmText({ ...plan, effective }, sessions, named)
        .replace(/^Parameters:\n(?! {2})/m, 'Parameters: tool defaults\n');
    // sotto la destinazione e il suo motivo (`destinationReason`, che scrive confirmText)
    return rule + (inputs.length ? text.replace(/^Destination: .*(\n {2}\(.*\))?$/m,
        (head) => `${head}\nInputs:\n  ${inputs.join('\n  ')}`) : text);
}

/**
 * Le immagini che il tool non accetta, con il motivo: le modalita' vengono dal manifest, senza manifest (MRIQC)
 * dalle opzioni del filtro di modalita'. '' = accettata.
 */
export function refusal(tool, file) {
    const accepted = tool.manifest?.inputs?.modalities
        ?? tool.params.find((p) => p.name === 'modality')?.options?.map((o) => o.value).filter(Boolean);
    if (!accepted?.length) return '';
    if (accepted.some((m) => m.toLowerCase() === file.modality?.toLowerCase())) return '';
    return `${file.modality ? `${file.modality} is not accepted` : 'Modality not recognised'}. ${
        tool.manifest?.name ?? tool.label} accepts ${accepted.join(', ')}.`;
}

/** "Default: 4." accanto al campo; niente per i default vuoti. */
export function shownDefault(p) {
    if (p.type === 'checkbox') return `Default: ${p.default ? 'on' : 'off'}.`;
    if (p.default === '' || p.default === undefined) return '';
    const option = p.type === 'select' && p.options.find((o) => o.value === p.default);
    return `Default: ${option ? option.label : p.type === 'flags' ? JSON.parse(p.default).join(' ') : p.default}.`;
}
export const changed = (params, form) => params.filter((p) => String(form[p.name] ?? '') !== String(p.default ?? ''))
    .length;

export const formParams = (tool) => [...tool.params, VARIANT_PARAM];
// `selection` non e' un campo di testo: lo compila SelectionChoice quando il server segnala l'ambiguita'
export const fieldParams = (tool) => formParams(tool).filter((p) => p.name !== 'selection');

// `selection`: regole separate da virgola, applicate dal server in quest'ordine
const RUN_RE = /_run-\d+/;
const suffixOf = (name) => name.split('.')[0].split('_').pop();
const acqOf = (name) => /_acq-([A-Za-z0-9]+)/.exec(name)?.[1];
const RULE_PARTS = ['modality', 'acq', 'keep'];
const partOf = (rule) => (rule.startsWith('modality:') ? 'modality' : rule.startsWith('acq:') ? 'acq' : 'keep');

/** La stringa `selection` come { modality, acq, keep }, '' dove la regola manca. */
export const ruleParts = (selection = '') => ({ modality: '', acq: '', keep: '',
    ...Object.fromEntries(selection.split(',').filter(Boolean).map((r) => [partOf(r), r])) });
export const joinRules = (parts) => RULE_PARTS.map((k) => parts[k]).filter(Boolean).join(',');

export function ruleText(selection) {
    return selection.split(',').filter(Boolean).map((r) => {
        const [name, value] = r.split(':');
        if (value) return name === 'modality' ? `${value} images` : `acquisition acq-${value}`;
        return r === 'highest-run' ? 'the highest run number' : 'all of them';
    }).join(', then ');
}

/**
 * Le regole che hanno senso per i file segnalati dal server ([{ role, files, max }]), dopo quelle gia' scelte:
 * { modality, acq, keep }, ognuno [[valore, testo]]. La regola in uso resta sempre in elenco.
 */
export function selectionRules(ambiguous, selection = '') {
    const chosen = ruleParts(selection);
    const names = ambiguous.flatMap((a) => a.files);
    const unique = (of) => [...new Set(names.map(of).filter(Boolean))].sort();
    const left = ambiguous.map((a) => ({ max: a.max, files: a.files.filter((n) =>
        (!chosen.modality || `modality:${suffixOf(n)}` === chosen.modality)
        && (!chosen.acq || `acq:${acqOf(n)}` === chosen.acq)) }));
    // highest-run solo se quei file differiscono soltanto per run-
    const byRun = left.some(({ files }) => files.length > 1 && files.every((n) => RUN_RE.test(n))
        && new Set(files.map((n) => n.replace(RUN_RE, ''))).size === 1);
    const out = {
        modality: unique(suffixOf).map((m) => [`modality:${m}`, `${m} images only`]),
        acq: unique(acqOf).map((label) => [`acq:${label}`, `Acquisition acq-${label}`]),
        keep: [...(byRun ? [['highest-run', 'The highest run number']] : []),
            ...(left.some(({ files, max }) => files.length && files.length <= max) ? [['all', 'All of them']] : [])],
    };
    for (const part of RULE_PARTS) {
        if (chosen[part] && !out[part].some(([v]) => v === chosen[part])) {
            out[part].push([chosen[part], ruleText(chosen[part])]);
        }
    }
    return out;
}
export const defaults = (tool) => Object.fromEntries(formParams(tool).map((p) => [p.name, p.default]));

// --- file in ingresso: tutto dai `roles` del manifest ---
const same = (modalities, modality) => !!modality && modalities.some((m) => m.toLowerCase() === modality.toLowerCase());
const CONTRAST_RE = /(^|_)ce-/i; // mezzo di contrasto: mai scelto da solo (come il server)
const roleName = (role, modalities) => (modalities.length === 1 && modalities[0].toLowerCase() === role ? modalities[0]
    : `${role[0].toUpperCase()}${role.slice(1).replaceAll('_', ' ')} (${modalities.join(' or ')})`);

/** I ruoli d'ingresso nell'ordine del manifest; [] per i tool che prendono tutte le immagini adatte. */
export const rolesOf = (tool) => Object.entries(tool.manifest?.inputs?.roles ?? {}).map(([role, r]) => ({
    ...r, role, key: `${role}FileId`, label: roleName(role, r.modalities),
    min: r.min ?? 0, max: r.max ?? 1, auto: r.auto ?? r.max ?? 1,
}));

/** Il tool fa spuntare le immagini (all_matching; MRIQC anche senza manifest). */
export const picksImages = (tool) => (tool.manifest ? tool.manifest.inputs.mode === 'all_matching'
    : tool.id === 'mriqc');

const eligible = (role, files) => files.filter((f) => same(role.modalities, f.modality) && !CONTRAST_RE.test(f.name));
/** Piu' immagini adatte di quante se ne prenderebbero da sole: non si sceglie in silenzio. */
export const severalFit = (role, files) => role.auto > 0 && eligible(role, files).length > role.auto;

/**
 * La scelta iniziale: per ruolo le immagini adatte (mai `ce-`) se non sono piu' di `auto`; altrimenti niente, e
 * sara' il server a chiedere una regola o i file. Dei ruoli `after` (si escludono) se ne riempie uno solo.
 */
export function rolePicks(tool, files) {
    const used = new Set();
    let refined = false;
    const sorted = [...files].sort((a, b) => (a.name < b.name ? -1 : 1));
    return Object.fromEntries(rolesOf(tool).map((r) => {
        const free = sorted.filter((f) => !used.has(f.file_id));
        const ids = (r.after && refined) || severalFit(r, free) ? []
            : eligible(r, free).slice(0, r.auto).map((f) => f.file_id);
        ids.forEach((id) => used.add(id));
        refined ||= !!(r.after && ids.length);
        return [r.key, ids];
    }));
}

/** Perche' un file non si puo' scegliere per un ruolo; '' = si puo'. Un nome non riconosciuto resta ammesso. */
export function fileRefusal(tool, role, file, picks) {
    const mine = picks[role.key] ?? [];
    if (mine.includes(file.file_id)) return '';
    if (file.modality && !same(role.modalities, file.modality)) return `${file.modality} is not accepted`;
    const taken = rolesOf(tool).find((r) => r.key !== role.key && picks[r.key]?.includes(file.file_id));
    if (taken) return `already used as ${taken.label}`;
    return role.max > 1 && mine.length >= role.max ? `at most ${role.max}` : '';
}

export const NO_FILE = 'none'; // `<ruolo>FileId=none`: ruolo facoltativo lasciato vuoto di proposito
/** Si puo' chiedere di lasciarlo vuoto: facoltativo, ma il server lo riempirebbe da solo. */
export const canLeaveEmpty = (role) => !role.min && role.auto > 0;
const hasFile = (ids) => !!ids?.length && ids[0] !== NO_FILE;

/** Scrive la scelta di un ruolo; due superfici di rifinitura (`after`) non convivono. Ritorna cio' che ha tolto. */
export function setPick(tool, picks, role, ids) {
    picks[role.key] = ids;
    if (!role.after || !hasFile(ids)) return [];
    return rolesOf(tool).filter((r) => r.after && r.key !== role.key && hasFile(picks[r.key])).map((r) => {
        picks[r.key] = [];
        return r.label;
    });
}

/** Un ruolo obbligatorio che ne' l'utente ne' la scelta automatica riempiono. */
export const unfilled = (tool, picks) => rolesOf(tool)
    .filter((r) => r.min > (picks[r.key]?.length ?? 0) && (picks[r.key]?.length || r.auto < r.min));

/** Elenco di immagini aperto e nessuna spuntata: il server, senza elenco, le elaborerebbe tutte. */
export const nothingPicked = (tool, open, picked) => open && picksImages(tool) && picked.selected?.length === 0;

/**
 * I parametri della richiesta. `form` = valori del modulo (i default se non aperto); `files` = scelta dei file,
 * solo se il modulo e' stato aperto: {selected: [file_id]} o {<ruolo>FileId: [id]}.
 */
export function requestParams(tool, form, files, prefilled) {
    const params = { ...form };
    // la regola vale solo per i tool a ruoli: per gli altri il server risponde 400
    if (!params.selection || !rolesOf(tool).length) delete params.selection;
    if (files) {
        const { selected, ...roles } = files;
        if (selected?.length) params.selectedFileIds = selected.join(',');
        for (const [key, id] of Object.entries(roles)) if (id?.length) params[key] = [id].flat().join(',');
    }
    return launchParams(tool, params, prefilled);
}

/**
 * I risultati di un tool come li mostra la UI classica (HTML con escape di ogni valore): widget `metrics` del
 * manifest, altrimenti le viste scritte a mano. `settings` = GET bids_hive/widget_settings.
 */
export function resultsHtml(tool, results, settings = {}) {
    const id = tool.id;
    if (!results || settings['diadema.widget_enabled']?.[id] === false) return '';
    const widgets = (tool.manifest?.display ?? []).filter((w) => w.widget === 'metrics');
    if (results.metrics && widgets.length) return widgets.map((w) => metricsWidgetHtml(w, results, null)).join('');
    const fields = settings[`diadema.widget_fields_${id}`] ?? [];
    const only = (all) => (fields.length && all
        ? Object.fromEntries(fields.filter((k) => all[k] !== undefined).map((k) => [k, all[k]])) : all);
    if (id === 'freesurfer' && results.stats) {
        const { subcortical, global } = results.stats;
        return freesurferSectionHtml({ ...results,
            stats: { subcortical: only(subcortical), global: only(global) } }, null);
    }
    if (id === 'lstai') return lstaiSectionHtml(results, null);
    if (!results.metrics) return '';
    return metricsWidgetHtml({ title: `${tool.label} metrics`, fields: [], others: true },
        { ...results, metrics: only(results.metrics) }, null);
}
