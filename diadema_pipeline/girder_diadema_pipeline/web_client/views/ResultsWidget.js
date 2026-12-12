/**
 * ResultsWidget.js – Widget nifti_viewer per DIADEMA Pipeline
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

import { restRequest } from '@girder/core/rest';
import View from '@girder/core/views/View';
import { esc, statusBadgeHtml, freesurferSectionHtml, lstaiSectionHtml, emptyAlertHtml } from './html';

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
            url: 'diadema_pipeline/widget_settings',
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
                fsResults:     enabled.freesurfer  !== false ? fsResults      : null,
                fsStatus:      fsData.status,
                lstaiResults:  enabled.lstai       ? lstaiData.results        : null,
                lstaiStatus:   lstaiData.status,
            };
        }).catch(() => {
            // Settings non accessibili (utente non admin): mostra tutto senza filtro
            return {
                mriqcResults:  mriqcData.results,
                mriqcStatus:   mriqcData.status,
                fsResults:     fsData.results,
                fsStatus:      fsData.status,
                lstaiResults:  lstaiData.results,
                lstaiStatus:   lstaiData.status,
            };
        });
    },

    render() {
        this.$el.html('<div class="g-widget-loading"><i class="icon-spin4 animate-spin"></i> Caricamento…</div>');
        this.fetchData()
            .then(data => this._renderContent(data))
            .catch(err => this._renderEmpty(err));
        return this;
    },

    _renderContent(data) {
        let html = '<div class="g-diadema-results">';

        if (data.mriqcResults) {
            html += this._renderMriqcSection(data.mriqcResults, data.mriqcStatus);
        }
        if (data.fsResults) {
            html += freesurferSectionHtml(data.fsResults, data.fsStatus);
        }
        if (data.lstaiResults) {
            html += lstaiSectionHtml(data.lstaiResults, data.lstaiStatus);
        }

        html += '</div>';
        this.$el.html(html);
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
                ${results.modality ? `<p style="margin: 0 0 6px; font-size: 12px; color: #666;">Modalità: <strong>${esc(results.modality)}</strong></p>` : ''}

                ${qcRows ? `
                    <table class="table table-condensed table-striped" style="font-size: 12px; margin-bottom: 6px;">
                        <thead><tr><th>Check</th><th>Valore</th></tr></thead>
                        <tbody>${qcRows}</tbody>
                    </table>` : ''}

                ${rows ? `
                    <details style="margin-top: 4px;">
                        <summary style="cursor: pointer; font-size: 12px; color: #555;">
                            Metriche MRIQC (${Object.keys(metrics).length})
                        </summary>
                        <table class="table table-condensed table-striped" style="font-size: 12px; margin-top: 6px;">
                            <thead><tr><th>Metrica</th><th>Valore</th></tr></thead>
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
            rows += `<tr><td>Orientamento</td><td>${esc(o)}</td></tr>`;
        }
        if (qc.data_range) {
            const dr = qc.data_range;
            rows += `<tr><td>Min / Max</td><td>${esc(dr.min.toFixed(2))} / ${esc(dr.max.toFixed(2))}</td></tr>`;
            rows += `<tr><td>Media ± Std</td><td>${esc(dr.mean.toFixed(2))} ± ${esc(dr.std.toFixed(2))}</td></tr>`;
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
