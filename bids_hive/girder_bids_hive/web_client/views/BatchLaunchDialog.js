/**
 * BatchLaunchDialog.js – Modale di lancio job DIADEMA (wizard a 2 step).
 *
 * Step 1  Selezione dei target (sessioni BIDS) con checkbox, shift-click per
 *         range, filtro e "seleziona tutto".
 * Step 2  Parametri comuni applicati a tutti i target selezionati + riepilogo.
 *
 * È l'unico punto di lancio dell'interfaccia: la stessa modale serve il batch
 * (N target, si parte dallo step 1) e la singola sessione (un target fissato,
 * si parte dallo step 2). Un solo componente = una sola resa dei parametri e
 * un solo posto in cui aggiungere un tool.
 *
 * Il lancio è una sola POST su `batch/run/:toolId` con l'array dei target nel
 * payload: nessun fan-out lato client.
 */

import $ from 'jquery';
import View from '@girder/core/views/View';
import events from '@girder/core/events';
import { restRequest } from '@girder/core/rest';

import { renderParamForm, collectParamValues, applyParamValues } from './paramForm';
import { launchParams, confirmText, variantFormValues } from './manifest';
import { badgeHtml, isPending } from './status';
import { batchWarningsHtml, esc, filesLabel } from './html';

const BatchLaunchDialog = View.extend({

    events: {
        'click .g-batch-next':      '_onNext',
        'click .g-batch-back':      '_onBack',
        'click .g-batch-launch':    '_onLaunch',
        'click .g-batch-check':     '_onCheck',
        'click .g-batch-check-all': '_onCheckAll',
        'input .g-batch-filter':    '_onFilter',
        'change .g-batch-hide-done': '_onFilter',
        'change [data-param="variant"]': '_onVariant',
    },

    /**
     * @param {Object} settings
     * @param {Object} settings.tool          descrittore da views/tools/
     * @param {String} settings.rootFolderId  cartella radice (dataset o sub-XX)
     * @param {Array}  [settings.targets]     target già noti; se assenti si
     *                                        caricano da batch/targets
     * @param {String[]} [settings.warnings] avvisi di batch/targets sui soggetti misti
     * @param {Boolean} [settings.singleTarget] modalità sessione singola
     * @param {Object} [settings.presetParams]  valori iniziali del form
     */
    initialize(settings = {}) {
        this.tool = settings.tool;
        this.rootFolderId = settings.rootFolderId;
        this.singleTarget = !!settings.singleTarget;
        this.presetParams = settings.presetParams || {};
        this.targets = settings.targets || [];
        this.warnings = settings.warnings || [];
        this.selected = new Set();
        // Indice dell'ultima checkbox toccata: ancora per lo shift-click.
        this._lastCheckedIndex = null;
        this.step = this.singleTarget ? 2 : 1;

        if (this.singleTarget) {
            this.targets.forEach(t => this.selected.add(t.folder_id));
        }
    },

    render() {
        this.$el.html(this._templateShell()).girderModal(this);
        if (this.step === 1 && !this.targets.length) {
            this._loadTargets();
        } else {
            this._renderStep();
        }
        return this;
    },

    // ── Caricamento target ────────────────────────────────────────────────────

    _loadTargets() {
        this.$('.g-batch-body').html(
            '<p class="text-muted" style="padding:20px;">Looking for BIDS sessions…</p>'
        );
        restRequest({
            method: 'GET',
            url: 'bids_hive/batch/targets',
            data: { folderId: this.rootFolderId, toolId: this.tool.id },
        }).done((resp) => {
            this.targets = resp.targets || [];
            this.warnings = resp.warnings || [];
            // Preselezione: tutto ciò che non ha già un job in volo. È il caso
            // d'uso normale (lanciare su tutto il dataset) e resta modificabile.
            this.targets.forEach(t => {
                if (!isPending(t.status)) this.selected.add(t.folder_id);
            });
            this._renderStep();
        }).fail((err) => {
            const msg = err?.responseJSON?.message || 'Failed to load the sessions';
            this.$('.g-batch-body').html(
                `<div class="alert alert-danger" style="margin:15px;">${esc(msg)}</div>`
            );
        });
    },

    // ── Rendering ─────────────────────────────────────────────────────────────

    _templateShell() {
        const title = this.singleTarget
            ? `Run ${this.tool.label}`
            : `Run ${this.tool.label} in batch`;
        return `
            <div class="modal-dialog modal-lg">
              <div class="modal-content">
                <div class="modal-header">
                  <button class="close" data-dismiss="modal" type="button">&times;</button>
                  <h4 class="modal-title">${esc(title)}</h4>
                  <div class="g-batch-steps text-muted" style="font-size:12px;margin-top:4px;"></div>
                </div>
                <div class="modal-body g-batch-body" style="max-height:60vh;overflow-y:auto;"></div>
                <div class="modal-footer g-batch-footer"></div>
              </div>
            </div>`;
    },

    _renderStep() {
        this.$('.g-batch-steps').html(
            this.singleTarget
                ? ''
                : `<b${this.step === 1 ? '' : ' class="text-muted"'}>1. Sessions or subjects</b> ›
                   <b${this.step === 2 ? '' : ' class="text-muted"'}>2. Parameters</b>`
        );
        if (this.step === 1) {
            this.$('.g-batch-body').html(batchWarningsHtml(this.warnings) + this._templateTargets());
            this.$('.g-batch-footer').html(`
                <span class="g-batch-count text-muted pull-left" style="line-height:32px;"></span>
                <button class="btn btn-default" data-dismiss="modal">Cancel</button>
                <button class="btn btn-primary g-batch-next">Next ›</button>`);
            this._syncSelectionUI();
        } else {
            this.$('.g-batch-body').html(this._templateParams());
            this.$('.g-batch-footer').html(`
                ${this.singleTarget ? '' : '<button class="btn btn-default g-batch-back pull-left">‹ Back</button>'}
                <button class="btn btn-default" data-dismiss="modal">Cancel</button>
                <button class="btn btn-success g-batch-launch">
                    <i class="icon-play"></i> Run${this.singleTarget ? '' : ` (${this.selected.size})`}
                </button>`);
        }
    },

    _templateTargets() {
        if (!this.targets.length) {
            return `<div class="alert alert-warning" style="margin:15px;">
                No BIDS session or subject without sessions with NIfTI files found under this folder.
            </div>`;
        }
        const rows = this.targets.map((t, i) => {
            const pending = isPending(t.status);
            return `
                <tr class="g-batch-row" data-index="${i}"
                    data-search="${esc(((t.subject_label || '') + ' ' + (t.session_label || '')).toLowerCase())}"
                    data-status="${esc(t.status || '')}">
                  <td style="width:32px;">
                    <input type="checkbox" class="g-batch-check"
                           data-index="${i}" data-folder-id="${esc(t.folder_id)}"
                           ${this.selected.has(t.folder_id) ? 'checked' : ''}
                           ${pending ? 'disabled' : ''}>
                  </td>
                  <td>${t.subject_label ? esc(t.subject_label) : '<span class="text-muted">—</span>'}</td>
                  <td>${esc(t.session_label || '—')}</td>
                  <td class="text-muted">${filesLabel(t.nifti_count)}</td>
                  <td>${badgeHtml(t.status) || '<span class="text-muted">—</span>'}</td>
                </tr>`;
        }).join('');

        return `
            <div style="margin-bottom:10px;display:flex;gap:10px;align-items:center;">
              <input type="text" class="form-control input-sm g-batch-filter"
                     placeholder="Filter by subject or session…" style="max-width:280px;">
              <label class="text-muted" style="font-weight:normal;margin:0;font-size:12px;">
                <input type="checkbox" class="g-batch-hide-done"> hide completed
              </label>
            </div>
            <p class="text-muted" style="font-size:11px;">
              Tip: hold <kbd>Shift</kbd> while selecting to
              act on a range of rows.
            </p>
            <table class="table table-condensed table-hover" style="margin-bottom:0;">
              <thead>
                <tr>
                  <th style="width:32px;"><input type="checkbox" class="g-batch-check-all"></th>
                  <th>Subject</th><th>Session</th><th>Data</th><th>Status</th>
                </tr>
              </thead>
              <tbody>${rows}</tbody>
            </table>`;
    },

    _templateParams() {
        // In batch gli override per-file sono esclusi: un fileId non ha
        // significato applicato a N sessioni diverse (risoluzione BIDS lato task).
        const fields = renderParamForm(this.tool, {
            values: this.presetParams,
            excludePerSession: !this.singleTarget,
            idPrefix: 'g-batch-param',
        });

        const selectedList = this.targets
            .filter(t => this.selected.has(t.folder_id))
            .map(t => `<li>${esc(t.path || t.session_label)}</li>`)
            .join('');

        return `
            <form class="form-horizontal g-batch-params" onsubmit="return false;">
              ${fields}
              ${this.singleTarget ? '' : `
              <hr>
              <div class="form-group" style="margin-bottom:4px;">
                <div class="col-sm-4"></div>
                <div class="col-sm-8">
                  <div class="checkbox" style="margin:0;">
                    <label><input type="checkbox" class="g-batch-skip-completed" checked>
                      Skip sessions already completed</label>
                  </div>
                  <div class="checkbox" style="margin:0;">
                    <label><input type="checkbox" class="g-batch-force">
                      Force a re-run (ignore existing jobs)</label>
                  </div>
                </div>
              </div>`}
            </form>
            <div class="well well-sm" style="margin-top:12px;font-size:12px;">
              <b>Summary:</b> ${this.selected.size} session${this.selected.size === 1 ? '' : 's'} or subject${this.selected.size === 1 ? '' : 's'}
              · tool <b>${esc(this.tool.label)}</b>
              <ul style="max-height:110px;overflow-y:auto;margin:6px 0 0;padding-left:18px;">
                ${selectedList}
              </ul>
            </div>`;
    },

    // ── Selezione ─────────────────────────────────────────────────────────────

    _onCheck(e) {
        const $cb = $(e.currentTarget);
        const index = parseInt($cb.data('index'), 10);
        const checked = $cb.is(':checked');

        if (e.shiftKey && this._lastCheckedIndex !== null) {
            // Applica lo stato della checkbox cliccata all'intervallo, ma solo
            // sulle righe effettivamente visibili: con un filtro attivo un
            // range "logico" includerebbe righe che l'utente non sta vedendo.
            const [from, to] = [this._lastCheckedIndex, index].sort((a, b) => a - b);
            this.$('.g-batch-row:visible').each((_, row) => {
                const i = parseInt($(row).data('index'), 10);
                if (i < from || i > to) return;
                const $rowCb = $(row).find('.g-batch-check');
                if ($rowCb.is(':disabled')) return;
                $rowCb.prop('checked', checked);
                this._setSelected($rowCb.data('folder-id'), checked);
            });
        } else {
            this._setSelected($cb.data('folder-id'), checked);
        }

        this._lastCheckedIndex = index;
        this._syncSelectionUI();
    },

    _onCheckAll(e) {
        const checked = $(e.currentTarget).is(':checked');
        this.$('.g-batch-row:visible .g-batch-check:not(:disabled)').each((_, cb) => {
            const $cb = $(cb);
            $cb.prop('checked', checked);
            this._setSelected($cb.data('folder-id'), checked);
        });
        this._lastCheckedIndex = null;
        this._syncSelectionUI();
    },

    _setSelected(folderId, checked) {
        if (checked) this.selected.add(folderId);
        else this.selected.delete(folderId);
    },

    _onFilter() {
        const needle = (this.$('.g-batch-filter').val() || '').toLowerCase().trim();
        const hideDone = this.$('.g-batch-hide-done').is(':checked');
        this.$('.g-batch-row').each((_, row) => {
            const $row = $(row);
            const matches = !needle || ($row.data('search') || '').includes(needle);
            const done = $row.data('status') === 'completed';
            $row.toggle(matches && !(hideDone && done));
        });
        this._syncSelectionUI();
    },

    /** Contatore, stato del bottone Avanti e tri-state del "seleziona tutto". */
    _syncSelectionUI() {
        const n = this.selected.size;
        this.$('.g-batch-count').text(
            n ? `${n} session${n === 1 ? '' : 's'} or subject${n === 1 ? '' : 's'} selected` : 'Nothing selected'
        );
        this.$('.g-batch-next').prop('disabled', n === 0);

        const $visible = this.$('.g-batch-row:visible .g-batch-check:not(:disabled)');
        const checkedCount = $visible.filter(':checked').length;
        const $all = this.$('.g-batch-check-all');
        $all.prop('checked', $visible.length > 0 && checkedCount === $visible.length);
        $all.prop('indeterminate', checkedCount > 0 && checkedCount < $visible.length);
    },

    // ── Navigazione wizard ────────────────────────────────────────────────────

    _onNext() {
        if (!this.selected.size) return;
        this.step = 2;
        this._renderStep();
    },

    _onBack() {
        this.step = 1;
        this._renderStep();
    },

    /** Nome di una variante esistente (sulle sessioni scelte): il form mostra i suoi parametri. */
    _onVariant(e) {
        const $input = $(e.currentTarget);
        const variant = $input.val();
        $input.removeData('prefilled');
        if (!variant) return;
        restRequest({
            method: 'POST',
            url: `bids_hive/batch/run/${this.tool.id}`,
            contentType: 'application/json',
            data: JSON.stringify({
                rootFolderId: this.rootFolderId, dryRun: true,
                params: { variant, selection: this.$('[data-param="selection"]').val() || '' },
                targets: [...this.selected].map(folderId => ({ folderId })),
            }),
            error: null,
        }).done((plan) => {
            if (!plan.variantExists || $input.val() !== variant) return;
            applyParamValues(this.$('.g-batch-params'), variantFormValues(this.tool, plan.parameters));
            $input.data('prefilled', variant);
        });
    },

    // ── Lancio ────────────────────────────────────────────────────────────────

    _onLaunch() {
        const params = launchParams(this.tool, collectParamValues(this.$('.g-batch-params')),
            this.$('[data-param="variant"]').data('prefilled'));
        const payload = {
            rootFolderId: this.rootFolderId,
            targets: this.targets
                .filter(t => this.selected.has(t.folder_id))
                .map(t => ({
                    folderId: t.folder_id,
                    subjectLabel: t.subject_label,
                    sessionLabel: t.session_label,
                    path: t.path,
                })),
            params,
            force: this.$('.g-batch-force').is(':checked'),
            skipCompleted: this.singleTarget
                ? false
                : this.$('.g-batch-skip-completed').is(':checked'),
        };

        const $btn = this.$('.g-batch-launch').prop('disabled', true).text('Sending…');

        const post = (data) => restRequest({
            method: 'POST',
            url: `bids_hive/batch/run/${this.tool.id}`,
            contentType: 'application/json',
            data: JSON.stringify(data),
            error: null,
        });
        const idle = () => $btn.prop('disabled', false).html('<i class="icon-play"></i> Run');
        const failed = (err) => {
            idle();
            events.trigger('g:alert', {
                icon: 'cancel', type: 'danger', timeout: 12000,
                text: err?.responseJSON?.message || 'Failed to run the batch',
            });
        };
        const launch = () => post(payload).done((resp) => {
            this.trigger('g:batchLaunched', resp);
            if (resp.skipped || resp.failed) {
                // Non far sparire l'informazione in un alert a scomparsa: se
                // qualcosa non è partito l'utente deve poter leggere perché.
                this._renderDispatchReport(resp);
            } else {
                this.$el.modal('hide');
                events.trigger('g:alert', {
                    icon: 'ok', type: 'success', timeout: 4000,
                    text: `${resp.queued} jobs queued for ${this.tool.label}`,
                });
            }
        }).fail(failed);

        post({ ...payload, dryRun: true }).done((plan) => {
            const existing = plan.targets.filter(t => t.code === 'results_exist');
            // eslint-disable-next-line no-alert
            if (!window.confirm(confirmText(plan, plan.targets, params.variant))) {
                idle();
                return;
            }
            if (existing.length) payload.replace = true;
            launch();
        }).fail(failed);
    },

    /** Esito del dispatch quando non tutti i target sono partiti. */
    _renderDispatchReport(resp) {
        const rows = (resp.targets || [])
            .filter(t => t.dispatch !== 'queued')
            .map(t => `<tr>
                <td>${esc(t.path || t.sessionLabel || t.folderId)}</td>
                <td>${badgeHtml(t.dispatch)}</td>
                <td class="text-muted">${esc(t.message || '')}</td>
            </tr>`).join('');

        this.$('.g-batch-body').html(`
            <div class="alert alert-info">
              <b>${resp.queued}</b> jobs queued.
              ${resp.skipped ? `<b>${resp.skipped}</b> skipped. ` : ''}
              ${resp.failed ? `<b>${resp.failed}</b> failed.` : ''}
            </div>
            <table class="table table-condensed">
              <thead><tr><th>Session</th><th>Outcome</th><th>Reason</th></tr></thead>
              <tbody>${rows}</tbody>
            </table>`);
        this.$('.g-batch-footer').html(
            '<button class="btn btn-primary" data-dismiss="modal">Close</button>'
        );
    },
});

export default BatchLaunchDialog;
