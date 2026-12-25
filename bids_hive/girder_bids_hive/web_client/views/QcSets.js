/**
 * QcSets.js – Pagina QC (#bids_hive/qc): elenco degli insiemi di revisione, creazione da regola BIDS o da batch con anteprima,
 * gestione dei valutatori e chiusura per il creatore. Permessi, casi e cieca sono del server.
 */

import $ from 'jquery';
import View from '@girder/core/views/View';
import events from '@girder/core/events';
import { getCurrentUser } from '@girder/core/auth';
import { getApiRoot } from '@girder/core/rest';

import * as api from './qcApi';
import {
    MAX_OVERLAYS, alertHtml, batchLabel, batchPreviewHtml, buildRule, derivativesConfirmHtml, derivativesText, overlayRowHtml, parseLogins, parseReasons, previewHtml, setTableHtml,
} from './qcHtml';
import { esc } from './html';

const message = (err) => err?.message || 'The request failed.';

const QcSetsView = View.extend({

    events: {
        'click .g-qc-add-overlay':       '_onAddOverlay',
        'click .g-qc-remove-overlay':    '_onRemoveOverlay',
        'input .g-qc-create :input':     '_onFormChange',
        'change .g-qc-create :input':    '_onFormChange',
        'change [name="source"]':        '_onSource',
        'click .g-qc-preview':           '_onPreview',
        'submit .g-qc-create':           '_onCreate',
        'click .g-qc-manage':            '_onManage',
        'click .g-qc-raters-save':       '_onRaters',
        'click .g-qc-close-ask':         '_onCloseAsk',
        'click .g-qc-close-no':          '_onCloseNo',
        'click .g-qc-close-yes':         '_onClose',
        'click .g-qc-derivatives':       '_onDerivativesAsk',
        'click .g-qc-derivatives-no':    '_onDerivativesNo',
        'click .g-qc-derivatives-yes':   '_onDerivatives',
    },

    initialize() {
        this.user = getCurrentUser();
        this.rows = [];         // {set, cases, error} per insieme
        this.managing = null;   // id dell'insieme in gestione (solo il creatore)
        this.preview = null;    // {seq, rule, reasons, data}: l'anteprima vale solo per il form com'era
        this._seq = 0;          // cambia a ogni modifica del form: un'anteprima in volo non si applica piu'
        this.overlayN = 0;      // numero dell'ultimo overlay aggiunto (per le etichette)
        this.render();          // la route non passa renderNow
    },

    destroy() {
        this._gone = true;
        return View.prototype.destroy.apply(this, arguments);
    },

    render() {
        if (!this.user) {
            this.$el.html(`<div class="g-qc-page">${alertHtml('info', 'Sign in to work with QC review sets.')}</div>`);
            return this;
        }
        this.$el.html(`
          <div class="g-qc-page">
            <h3>BIDS Hive – QC review sets <span class="label label-warning" title="Alpha: the QC features may change and are not covered by the beta.">Alpha</span></h3>
            <div class="g-qc-banner" aria-live="polite"></div>
            <div class="g-qc-list"><p class="text-muted" role="status">Loading…</p></div>
            <div class="g-qc-manage-box"></div>
            <h4>New review set</h4>
            <form class="g-qc-create">
              <div class="form-group">
                <label for="g-qc-source">Source</label>
                <select id="g-qc-source" name="source" class="form-control input-sm">
                  <option value="rule">From a BIDS rule</option>
                  <option value="batch">From a batch</option></select>
              </div>
              <div class="g-qc-from-batch form-group hidden">
                <label for="g-qc-batch">Batch</label>
                <select id="g-qc-batch" name="batchId" class="form-control input-sm">
                  <option value="">Choose a batch…</option></select>
                <small class="text-muted">Layers and reasons come from the approved manifest of the tool.</small>
              </div>
              <div class="g-qc-from-rule">
              <div class="form-group">
                <label for="g-qc-root">Dataset</label>
                <select id="g-qc-root" name="rootId" class="form-control input-sm">
                  <option value="">Choose a dataset…</option></select>
              </div>
              <div class="form-group">
                <label for="g-qc-base">Base image suffix</label>
                <input id="g-qc-base" name="base" class="form-control input-sm" maxlength="32" placeholder="T1w">
                <small class="text-muted">The base is one image per session. Overlays are looked up in the same session.</small>
              </div>
              <fieldset>
                <legend>Overlays</legend>
                <div class="g-qc-overlays"></div>
                <button type="button" class="btn btn-default btn-sm g-qc-add-overlay">Add overlay</button>
                <small class="text-muted">Pipeline empty: raw data. With a pipeline: derivatives/&lt;pipeline&gt;/.</small>
              </fieldset>
              </div>
              <div class="form-group">
                <label for="g-qc-name">Name</label>
                <input id="g-qc-name" name="name" class="form-control input-sm" maxlength="100"
                       placeholder="Do not use patient data">
              </div>
              <div class="form-group">
                <label for="g-qc-reasons">Extra reasons (one per line, as id: Label)</label>
                <textarea id="g-qc-reasons" name="reasons" rows="3" class="form-control input-sm"
                          placeholder="ghosting: Ghosting"></textarea>
              </div>
              <button type="button" class="btn btn-default g-qc-preview">Preview</button>
              <button type="submit" class="btn btn-primary g-qc-submit" disabled>Create</button>
              <small class="text-muted"> Create is enabled after a preview of the same form.</small>
              <div class="g-qc-preview-out" aria-live="polite"></div>
            </form>
          </div>`);
        this._fillDatasets();
        this._fillBatches();
        this._addOverlay();
        this._load();
        return this;
    },

    _banner(type, text) {
        this.$('.g-qc-banner').html(text ? alertHtml(type, text) : '');
    },

    // ── Elenco ────────────────────────────────────────────────────────────────

    _load() {
        api.listSets().then((sets) => Promise.all(sets.map((s) => Promise.all([api.getSet(s.id), api.listCases(s.id)])
            .then(([set, cases]) => ({ set, cases, error: null }))
            .catch((err) => ({ set: s, cases: [], error: message(err) }))))
        ).then((rows) => {
            if (this._gone) return;
            this.rows = rows;
            this.$('.g-qc-list').html(setTableHtml(rows, this.user.id, getApiRoot()));
            this._renderManage();
        }).catch((err) => {
            if (!this._gone) this.$('.g-qc-list').html(alertHtml('danger', message(err)));
        });
    },

    // ── Creazione ─────────────────────────────────────────────────────────────

    _fillDatasets() {
        const $select = this.$('[name="rootId"]');
        api.listDatasets().then((datasets) => {
            if (this._gone) return;
            datasets.forEach((d) => {
                $('<option>').val(d.id).text(d.parent ? `${d.name} (${d.parent})` : d.name).appendTo($select);
            });
        }).catch((err) => this._banner('danger', `Datasets: ${message(err)}`));
    },

    _fillBatches() {
        const $select = this.$('[name="batchId"]');
        api.listBatches().then((batches) => {
            if (this._gone) return;
            batches.forEach((b) => {
                $('<option>').val(b.batch_id).text(batchLabel(b)).appendTo($select);
            });
            if (!batches.length) {  // l'elenco ha solo le proprie batch: spiegarlo invece di un menu vuoto
                $('<option>').val('').prop('disabled', true)
                    .text('You have no batches yet: launch one from a dataset first').appendTo($select);
            }
        }).catch((err) => this._banner('danger', `Batches: ${message(err)}`));
    },

    _onSource(e) {
        const batch = $(e.currentTarget).val() === 'batch';
        this.$('.g-qc-from-batch').toggleClass('hidden', !batch);
        this.$('.g-qc-from-rule').toggleClass('hidden', batch);
    },

    _addOverlay() {
        const n = ++this.overlayN;  // contatore: dopo una rimozione le etichette restano distinte
        this.$('.g-qc-overlays').append(overlayRowHtml(n));
        this._onFormChange();
    },

    _onAddOverlay() {
        this._addOverlay();
    },

    _onRemoveOverlay(e) {
        $(e.currentTarget).closest('.g-qc-overlay').remove();
        this._onFormChange();
    },

    /** Valori del form. Nessun modello: il DOM e' la fonte, come nelle altre view del plugin. */
    _readForm() {
        const $form = this.$('.g-qc-create');
        return {
            source: $form.find('[name="source"]').val(),
            batchId: $form.find('[name="batchId"]').val(),
            rootId: $form.find('[name="rootId"]').val(),
            base: $form.find('[name="base"]').val(),
            name: $form.find('[name="name"]').val(),
            reasonsText: $form.find('[name="reasons"]').val(),
            overlays: this.$('.g-qc-overlay').map((_, el) => {
                const $row = $(el);
                return {
                    suffix: $row.find('.g-qc-ov-suffix').val(),
                    entity: $row.find('.g-qc-ov-entity').val(),
                    pipeline: $row.find('.g-qc-ov-pipeline').val(),
                    role: $row.find('.g-qc-ov-role').val(),
                };
            }).get(),
        };
    },

    /** Ogni modifica invalida l'anteprima: Create si riattiva solo dopo una nuova anteprima. */
    _onFormChange(e) {
        if (e && e.target && e.target.name === 'name') return;  // il nome non fa parte della regola
        this._seq += 1;
        this.preview = null;
        this.$('.g-qc-submit').prop('disabled', true);
        this.$('.g-qc-preview-out').empty();
        this.$('.g-qc-add-overlay').prop('disabled', this.$('.g-qc-overlay').length >= MAX_OVERLAYS);
    },

    _formError(text) {
        this.$('.g-qc-preview-out').html(alertHtml('danger', text));
    },

    /** Parametri della richiesta (regola o batch, e motivi) dal form, o il messaggio di errore da mostrare. */
    _validate(f) {
        const reasons = parseReasons(f.reasonsText);
        if (f.source === 'batch') {
            if (!f.batchId) return { error: 'Choose a batch.' };
            return reasons.error ? reasons : { request: { batchId: f.batchId, reasons: reasons.reasons } };
        }
        if (!f.rootId) return { error: 'Choose a dataset.' };
        const built = buildRule(f);
        if (built.error) return built;
        if (reasons.error) return reasons;
        return { request: { rootId: f.rootId, rule: built.rule, reasons: reasons.reasons } };
    },

    _onPreview(e) {
        e.preventDefault();
        const f = this._readForm();
        const check = this._validate(f);
        if (check.error) return this._formError(check.error);
        if (this._creating) return;
        const seq = this._seq;
        const $button = this.$('.g-qc-preview').prop('disabled', true);
        api.createSet({ ...check.request, dryRun: true })
            .then((data) => {
                if (this._gone || seq !== this._seq) return;
                const batch = !!check.request.batchId;
                this.preview = { seq, request: check.request, data };
                this.$('.g-qc-preview-out').html(batch ? batchPreviewHtml(data) : previewHtml(data, f.overlays));
                if (!data.cases.length && batch) {
                    this.$('.g-qc-preview-out').append(alertHtml('danger', 'No case to review in this batch.'));
                } else if (!data.cases.length) {
                    this._formError('No case matches the rule: check the suffixes and the dataset.');
                }
                this.$('.g-qc-submit').prop('disabled', !data.cases.length);
            })
            .catch((err) => { if (!this._gone && seq === this._seq) this._formError(message(err)); })
            .finally(() => $button.prop('disabled', false));
    },

    _onCreate(e) {
        e.preventDefault();
        const name = (this._readForm().name || '').trim();
        if (!this.preview || this.preview.seq !== this._seq) {
            return this._formError('Preview first.');
        }
        if (!name || name.length > 100) {
            return this._formError('Name: 1 to 100 characters. Do not use patient data.');
        }
        const { request } = this.preview;
        if (this._creating) return;
        const seq = this._seq;
        // niente Preview ne' secondo Create finche' il server non risponde: eviterebbe un insieme doppio
        this._creating = true;
        this.$('.g-qc-submit, .g-qc-preview').prop('disabled', true);
        api.createSet({ ...request, name, dryRun: false })
            .then((set) => {
                if (this._gone) return;
                events.trigger('g:alert', { icon: 'ok', type: 'success', timeout: 4000,
                    text: `QC review set created with ${set.cases} cases.` });
                this._onFormChange();
                this._load();
            })
            .catch((err) => {
                if (this._gone) return;
                if (seq === this._seq) this.$('.g-qc-submit').prop('disabled', false);
                this._formError(message(err));
            })
            .finally(() => {
                this._creating = false;
                if (!this._gone) this.$('.g-qc-preview').prop('disabled', false);
            });
    },

    // ── Gestione (solo il creatore) ───────────────────────────────────────────

    _onManage(e) {
        this.managing = $(e.currentTarget).attr('data-id'); // attr: data() convertirebbe in numero un id tutto cifre
        this._banner('', '');
        this._renderManage();
    },

    _renderManage() {
        const row = this.rows.find((r) => r.set.id === this.managing);
        if (!row) {
            this.managing = null;
            this.$('.g-qc-manage-box').empty();
            return;
        }
        const { set } = row;
        const open = set.status === 'open';
        this.$('.g-qc-manage-box').html(`
          <div class="panel panel-default">
            <div class="panel-heading"><h4 class="panel-title">Manage: ${esc(set.name)}</h4></div>
            <div class="panel-body">
              <p>${open
                ? 'Open: raters can record outcomes, and you see all of them.'
                : 'Closed: outcomes can no longer be recorded.'}</p>
              ${open ? `
              <div class="form-group">
                <label for="g-qc-raters">Raters (logins, one per line)</label>
                <textarea id="g-qc-raters" class="form-control input-sm g-qc-raters-text" rows="4"></textarea>
                <small class="text-muted">Replaces the whole list of raters. The server does not return the current list yet.</small>
              </div>
              <button type="button" class="btn btn-default btn-sm g-qc-raters-save" data-id="${esc(set.id)}">Save raters</button>
              <button type="button" class="btn btn-danger btn-sm g-qc-close-ask" data-id="${esc(set.id)}">Close set…</button>
              <div class="g-qc-close-box"></div>` : `
              <button type="button" class="btn btn-default btn-sm g-qc-derivatives">Write to derivatives/qc</button>
              <div class="g-qc-derivatives-box"></div>`}
            </div>
          </div>`);
    },

    _onRaters() {
        const logins = parseLogins(this.$('.g-qc-raters-text').val());
        if (!logins.length) {
            return this._banner('warning', 'Write at least one login.');
        }
        const id = this.managing;
        const $button = this.$('.g-qc-raters-save').prop('disabled', true);
        api.resolveLogins(logins)
            .then((ids) => api.setRaters(id, ids))
            .then((res) => {
                if (this._gone) return;
                this._banner('success', `Raters saved: ${res.raters.length}.`);
            })
            .catch((err) => { if (!this._gone) this._banner('danger', message(err)); })
            .finally(() => $button.prop('disabled', false));
    },

    _onDerivativesAsk() {
        const row = this.rows.find((r) => r.set.id === this.managing);
        this.$('.g-qc-derivatives-box').html(derivativesConfirmHtml(row.set.key));
        this.$('.g-qc-derivatives-yes').trigger('focus');
    },

    _onDerivativesNo() {
        this.$('.g-qc-derivatives-box').empty();
        this.$('.g-qc-derivatives').trigger('focus');
    },

    _onDerivatives() {
        const $button = this.$('.g-qc-derivatives-yes').prop('disabled', true);
        api.writeDerivatives(this.managing)
            .then((res) => {
                if (this._gone) return;
                this.$('.g-qc-derivatives-box').empty();
                this._banner('success', derivativesText(res));
            })
            .catch((err) => { if (!this._gone) this._banner('danger', message(err)); })
            .finally(() => $button.prop('disabled', false));
    },

    /** Chiusura con conferma in pagina (niente confirm() del browser): e' irreversibile. */
    _onCloseAsk() {
        this.$('.g-qc-close-box').html(`${alertHtml('warning',
            'Closing is final: raters can no longer record outcomes and the set cannot be reopened.')}
            <button type="button" class="btn btn-danger btn-sm g-qc-close-yes">Close set now</button>
            <button type="button" class="btn btn-default btn-sm g-qc-close-no">Cancel</button>`);
        this.$('.g-qc-close-yes').trigger('focus');
    },

    _onCloseNo() {
        this.$('.g-qc-close-box').empty();
        this.$('.g-qc-close-ask').trigger('focus');
    },

    _onClose() {
        const id = this.managing;
        this.$('.g-qc-close-yes').prop('disabled', true);
        api.closeSet(id)
            .then(() => {
                if (this._gone) return;
                events.trigger('g:alert', { icon: 'ok', type: 'success', timeout: 4000, text: 'QC review set closed.' });
                this._load();
            })
            .catch((err) => {
                if (this._gone) return;
                this.$('.g-qc-close-yes').prop('disabled', false);
                this._banner('danger', message(err));
            });
    },
});

export default QcSetsView;
