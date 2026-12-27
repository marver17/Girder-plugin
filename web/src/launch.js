/** Lancio e risultati: le definizioni dei tool e le regole del web client di bids_hive, senza jQuery. */
import {
    launchParams, metricsWidgetHtml, staticTool, toolFromManifest, VARIANT_PARAM,
} from '../../bids_hive/girder_bids_hive/web_client/views/manifest.js';
import { freesurferSectionHtml, lstaiSectionHtml } from '../../bids_hive/girder_bids_hive/web_client/views/html.js';
import FreesurferTool from '../../bids_hive/girder_bids_hive/web_client/views/tools/freesurfer.js';
import LstaiTool from '../../bids_hive/girder_bids_hive/web_client/views/tools/lstai.js';
import MriqcTool from '../../bids_hive/girder_bids_hive/web_client/views/tools/mriqc.js';

const STATIC = [MriqcTool, FreesurferTool, LstaiTool];

/** Come views/tools/index.js: dal manifest approvato; senza, si lancia solo MRIQC; poi i tool solo a manifest. */
export const launchTools = (manifests = {}) => [
    ...STATIC.map((tool) => staticTool(tool, manifests[tool.id])),
    ...Object.values(manifests).filter((m) => m.level === 'session' && !STATIC.some((t) => t.id === m.tool))
        .map((m) => toolFromManifest(m)),
];

export const formParams = (tool) => [...tool.params, VARIANT_PARAM];
export const defaults = (tool) => Object.fromEntries(formParams(tool).map((p) => [p.name, p.default]));

// file da scegliere per ruolo; MRIQC invece spunta le immagini
export const FILE_ROLES = {
    freesurfer: [{ key: 't1wFileId', label: 'T1w', required: true }, { key: 't2wFileId', label: 'T2w' }],
    lstai: [{ key: 't1wFileId', label: 'T1w', required: true }, { key: 'flairFileId', label: 'FLAIR', required: true }],
};
/** Come `roleOptionsHtml`: il primo della modalita', mai `ce-`; '' se non c'e' un file adatto. */
export const roleDefault = (files, label) => files.find((f) => f.modality?.toLowerCase() === label.toLowerCase()
    && !/(^|_)ce-/i.test(f.name))?.file_id ?? '';

/** Modulo di MRIQC aperto e nessuna immagine spuntata: il server, senza elenco, le elaborerebbe tutte. */
export const nothingPicked = (tool, open, picked) => open && tool.id === 'mriqc' && picked.selected?.length === 0;

/**
 * I parametri della richiesta. `form` = valori del modulo (i default se non aperto); `files` = scelta dei file,
 * solo se il modulo e' stato aperto: {selected: [file_id]} per MRIQC, {t1wFileId: id, ...} per gli altri.
 */
export function requestParams(tool, form, files, prefilled) {
    const params = { ...form };
    if (files) {
        const { selected, ...roles } = files;
        if (selected?.length) params.selectedFileIds = selected.join(',');
        for (const [key, id] of Object.entries(roles)) if (id) params[key] = id;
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
