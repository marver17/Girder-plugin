/**
 * ResultsWidget.js – Widget nifti_viewer per BIDS Hive
 *
 * Mostra i risultati dei tool DIADEMA nel pannello del viewer NIfTI.
 * Registrato in main.js con nifti_viewer tramite doppio meccanismo
 * (immediato + event).
 *
 * Struttura dati attesa sull'item:
 *   diadema_mriqc_results     → { metrics: {...}, modality, mriqc_version, ... }
 *   diadema_mriqc_status      → 'completed' | 'error' | 'processing'
 *   diadema_freesurfer_results → { stats: { subcortical: {...}, global: {...}, cortical: {...} }, ... }
 *   diadema_lstai_results     → { lesion_count, total_volume_ml, ... }
 */

import $ from 'jquery';
import { restRequest } from '@girder/core/rest';
import View from '@girder/core/views/View';
import { esc, statusBadgeHtml, freesurferSectionHtml, lstaiSectionHtml, emptyAlertHtml } from './html';
import { metricsWidgetHtml, filesWidgetHtml } from './manifest';
import { loadToolManifests } from './tools/index';
import { mountLogs } from './logs';

// ── Etichette per chiavi metriche ────────────────────────────────────────────
const MRIQC_LABELS = {
    snr_total: 'SNR (total)',    snr_wm: 'SNR (WM)',     snr_gm: 'SNR (GM)',
    cnr:       'CNR',           cjv:    'CJV',          fwhm_avg: 'FWHM avg',
    efc:       'EFC',           fber:   'FBER',         wm2max: 'WM2MAX',
    inu_range: 'INU range',     qi_1:   'QI-1',         qi_2: 'QI-2',
    tsnr:      'tSNR',          fd_mean: 'FD (mean)',   fd_perc: 'FD % >0.2mm',
    gsr_x:     'GSR x',         gsr_y:  'GSR y',        dvars_nstd: 'DVARS (nstd)',
    aor:       'AOR',
};
const DiademaResultsWidget = View.extend({
    className: 'g-diadema-results-widget',

    initialize(settings) {
        this.item         = settings.item;
        this.parentView   = settings.parentView;
        this.widgetConfig = settings.widgetConfig;
    },

    fetchData() {
        // Legge widget_settings (accessibile a ogni utente) per sapere quali campi mostrare,
        // poi combina con i dati in item.diadema (campo dedicato).
        const diadema = this.item.get('diadema') || {};
        const mriqcData = diadema.mriqc || {};
        const fsData    = diadema.freesurfer || {};
        const lstaiData = diadema.lstai || {};

        return restRequest({
            method: 'GET',
            url: 'bids_hive/widget_settings',
            error: null,
        }).then((settings) => {
            const enabled     = settings['diadema.widget_enabled']          || {};
            const fieldsMriqc = settings['diadema.widget_fields_mriqc']     || [];
            const fieldsFs    = settings['diadema.widget_fields_freesurfer'] || [];

            // ── MRIQC ──────────────────────────────────────────────────────
            let mriqcResults = mriqcData.results || null;
            if (mriqcResults && fieldsMriqc.length && mriqcResults.metrics) {
                const filtered = {};
                fieldsMriqc.forEach(k => {
                    if (mriqcResults.metrics[k] !== undefined) filtered[k] = mriqcResults.metrics[k];
                });
                mriqcResults = { ...mriqcResults, metrics: filtered };
            }

            // ── FreeSurfer ─────────────────────────────────────────────────
            let fsResults = fsData.results || null;
            if (fsResults && fieldsFs.length && fsResults.stats) {
                const s = fsResults.stats;
                const filtSub  = {};
                const filtGlob = {};
                fieldsFs.forEach(k => {
                    if (s.subcortical?.[k] !== undefined) filtSub[k]  = s.subcortical[k];
                    if (s.global?.[k]      !== undefined) filtGlob[k] = s.global[k];
                });
                fsResults = { ...fsResults, stats: { ...s, subcortical: filtSub, global: filtGlob } };
            }

            return {
                enabled,
                mriqcResults:  enabled.mriqc      !== false ? mriqcResults   : null,
                mriqcStatus:   mriqcData.status,
                mriqcRaw:      enabled.mriqc !== false ? mriqcData.results : null,
                fsResults:     enabled.freesurfer  !== false ? fsResults      : null,
                fsStatus:      fsData.status,
                fsRaw:         enabled.freesurfer  !== false ? fsData.results : null,
                lstaiResults:  enabled.lstai       ? lstaiData.results        : null,
                lstaiStatus:   lstaiData.status,
            };
        }).catch(() => {
            // Settings non accessibili (utente non admin): mostra tutto senza filtro
            return {
                mriqcResults:  mriqcData.results,
                mriqcStatus:   mriqcData.status,
                mriqcRaw:      mriqcData.results,
                fsResults:     fsData.results,
                fsStatus:      fsData.status,
                fsRaw:         fsData.results,
                lstaiResults:  lstaiData.results,
                lstaiStatus:   lstaiData.status,
            };
        });
    },

    render() {
        this.$el.html('<div class="g-widget-loading"><i class="icon-spin4 animate-spin"></i> Loading…</div>');
        $.when(this.fetchData(), loadToolManifests())
            .then((data, manifests) => this._renderContent({ ...data, manifests, diadema: this.item.get('diadema') || {} }))
            .catch(err => this._renderEmpty(err));
        return this;
    },

    _renderContent(data) {
        let html = '<div class="g-diadema-results">';

        // manifest approvato con widget (F1.h): la vista nasce dal manifest e i campi li sceglie il
        // manifest (risultati non filtrati da widget_fields_mriqc); senza, la vista scritta a mano
        const manifests = data.manifests || {};
        const mriqcDisplay = (manifests.mriqc || {}).display || [];
        const widgets = (tool, display, results, status) => display.map((w, i) => (w.widget === 'metrics'
            ? metricsWidgetHtml(w, results, status)
            : `<div class="g-diadema-files" data-tool="${esc(tool)}" data-widget="${i}"></div>`)).join('');
        const filled = [];
        if (data.mriqcRaw && mriqcDisplay.length) {
            html += widgets('mriqc', mriqcDisplay, data.mriqcRaw, data.mriqcStatus);
            filled.push(['mriqc', mriqcDisplay, data.mriqcRaw]);
        } else if (data.mriqcResults) {
            html += this._renderMriqcSection(data.mriqcResults, data.mriqcStatus);
        }
        // i risultati delle vecchie run Celery non hanno `metrics`: restano nella vista scritta a mano
        const fsDisplay = (manifests.freesurfer || {}).display || [];
        if (data.fsRaw && data.fsRaw.metrics && fsDisplay.length) {
            html += widgets('freesurfer', fsDisplay, data.fsRaw, data.fsStatus);
            filled.push(['freesurfer', fsDisplay, data.fsRaw]);
        } else if (data.fsResults) {
            html += freesurferSectionHtml(data.fsResults, data.fsStatus);
        }
        // come sopra: le vecchie run Celery non hanno `metrics`
        const lstDisplay = (manifests.lstai || {}).display || [];
        if (data.lstaiResults && data.lstaiResults.metrics && lstDisplay.length) {
            html += widgets('lstai', lstDisplay, data.lstaiResults, data.lstaiStatus);
            filled.push(['lstai', lstDisplay, data.lstaiResults]);
        } else if (data.lstaiResults) {
            html += lstaiSectionHtml(data.lstaiResults, data.lstaiStatus);
        }
        // tool descritti solo dal manifest: i widget del loro manifest, se l'item ha risultati
        Object.values(manifests)
            .filter((m) => !['mriqc', 'freesurfer', 'lstai'].includes(m.tool) && (m.display || []).length
                && (data.enabled || {})[m.tool] !== false)
            .forEach((m) => {
                const own = (data.diadema || {})[m.tool] || {};
                if (!own.results) return;
                html += widgets(m.tool, m.display, own.results, own.status);
                filled.push([m.tool, m.display, own.results]);
            });

        html += '</div>';
        if (html === '<div class="g-diadema-results"></div>') return this._renderEmpty({ message: 'No results to show.' });  // niente da mostrare
        this.$el.html(html);
        mountLogs(this.$('.g-diadema-results'), 'item', this.item.id);
        filled.forEach(([tool, display, results]) => this._fillFiles(tool, display, results));
    },

    // Widget `files`: nomi dei derivati letti con i permessi dell'utente (quelli senza READ spariscono)
    _fillFiles(tool, display, results) {
        const ids = (results.derivative_item_ids || []).slice(0, 50);
        if (!ids.length) return;
        $.when(...ids.map(id => restRequest({ url: `item/${id}`, error: null }).then(it => it, () => $.Deferred().resolve(null))))
            .then((...items) => {
                const found = items.map(it => (Array.isArray(it) ? it[0] : it)).filter(Boolean);
                this.$(`.g-diadema-files[data-tool="${tool}"]`).each((_, el) => {
                    const w = display[Number(el.getAttribute('data-widget'))];
                    if (w && w.widget === 'files') el.innerHTML = filesWidgetHtml(w, found);
                });
            });
    },

    // ── MRI QC ────────────────────────────────────────────────────────────────

    _renderMriqcSection(results, status) {
        const badge = this._statusBadge(status);
        const metrics = results.metrics || {};

        // Le metriche sono già filtrate lato client con widget_settings (vale per ogni utente).
        // MRIQC_LABELS fornisce etichette leggibili; per chiavi sconosciute
        // si usa la chiave originale come fallback.
        const rows = Object.entries(metrics)
            .map(([key, val]) => {
                const label = MRIQC_LABELS[key] || key;
                const display = typeof val === 'number' ? val.toFixed(4).replace(/\.?0+$/, '') : val;
                return `<tr><td>${esc(label)}</td><td>${esc(display)}</td></tr>`;
            })
            .join('');

        const quickCheck = results.quick_check;
        const qcRows = quickCheck ? this._quickCheckRows(quickCheck) : '';;

        return `
            <div class="g-diadema-section" style="margin-bottom: 14px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
                    <strong><i class="icon-chart-bar"></i> MRI QC</strong>
                    ${badge}
                </div>
                ${results.modality ? `<p style="margin: 0 0 6px; font-size: 12px; color: #666;">Modality: <strong>${esc(results.modality)}</strong></p>` : ''}

                ${qcRows ? `
                    <table class="table table-condensed table-striped" style="font-size: 12px; margin-bottom: 6px;">
                        <thead><tr><th>Check</th><th>Value</th></tr></thead>
                        <tbody>${qcRows}</tbody>
                    </table>` : ''}

                ${rows ? `
                    <details style="margin-top: 4px;">
                        <summary style="cursor: pointer; font-size: 12px; color: #555;">
                            MRIQC metrics (${Object.keys(metrics).length})
                        </summary>
                        <table class="table table-condensed table-striped" style="font-size: 12px; margin-top: 6px;">
                            <thead><tr><th>Metric</th><th>Value</th></tr></thead>
                            <tbody>${rows}</tbody>
                        </table>
                    </details>` : ''}

                ${results.mriqc_version
                    ? `<small class="text-muted" style="font-size: 11px;">MRIQC ${esc(results.mriqc_version)}</small>`
                    : ''}
                ${results.timestamp ? `<br><small class="text-muted" style="font-size: 11px;">${esc(new Date(results.timestamp).toLocaleString())}</small>` : ''}
            </div>`;
    },

    _quickCheckRows(qc) {
        let rows = '';
        if (qc.shape)
            rows += `<tr><td>Shape</td><td>${esc(qc.shape.join(' × '))}</td></tr>`;
        if (qc.voxel_size_mm || qc.voxel_size) {
            const v = (qc.voxel_size_mm || qc.voxel_size).map(x => x.toFixed(2)).join(' × ');
            rows += `<tr><td>Voxel size</td><td>${esc(v)} mm</td></tr>`;
        }
        if (qc.orientation) {
            const o = Array.isArray(qc.orientation) ? qc.orientation.join('') : qc.orientation;
            rows += `<tr><td>Orientation</td><td>${esc(o)}</td></tr>`;
        }
        if (qc.data_range) {
            const dr = qc.data_range;
            rows += `<tr><td>Min / Max</td><td>${esc(dr.min.toFixed(2))} / ${esc(dr.max.toFixed(2))}</td></tr>`;
            rows += `<tr><td>Mean ± Std</td><td>${esc(dr.mean.toFixed(2))} ± ${esc(dr.std.toFixed(2))}</td></tr>`;
        }
        return rows;
    },

    // ── Helpers ───────────────────────────────────────────────────────────────

    _statusBadge(status) {
        return statusBadgeHtml(status);
    },

    _renderEmpty(err) {
        this.$el.html(emptyAlertHtml(err.message));
    },
});

export default DiademaResultsWidget;
