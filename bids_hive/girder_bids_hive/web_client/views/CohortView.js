/**
 * CohortView.js – Pagina coorte (#bids_hive/cohort[/:rootId]): filtri, tabella, export, coorti
 * salvate e lancio in batch. Permessi, filtri e paginazione sono del server.
 */

import $ from 'jquery';
import View from '@girder/core/views/View';
import events from '@girder/core/events';
import { restRequest, getApiRoot } from '@girder/core/rest';
import router from '@girder/core/router';
import { confirm } from '@girder/core/dialog';

import BatchLaunchDialog from './BatchLaunchDialog';
import BatchMonitor from './BatchMonitor';
import { esc } from './html';
import { isPending } from './status';
import { uiConfig } from './panelMode';
import { TOOLS, loadToolManifests } from './tools/index';
import {
    RESEARCH, NUMERIC, TEXT_FILTERS, buildParams, exportUrl, pageUrl, parseStatus, parseRanges, launchPlan,
    savedFiltersText, columnLabel, tableHtml, savedHtml,
} from './cohortHtml';

const anyTool = () => TOOLS.some((t) => !t.unavailable);
const PAGE = 50;
const DATATYPES = ['anat', 'func', 'dwi', 'fmap', 'perf', 'pet'];
const STATUSES = ['none', 'queued', 'uploading', 'processing', 'running', 'cancelling',
    'completed', 'error', 'cancelled'];

// suggerimento sotto i campi a testo libero: i valori visti nelle righe caricate
const HINTED = ['suffix', 'sex', 'group', 'handedness'];
const options = (values) => ['', ...values].map((v) => `<option value="${esc(v)}">${esc(v || 'any')}</option>`).join('');
const message = (err, fallback) => err?.responseJSON?.message || fallback;
const get = (url, data) => restRequest({ url, data, error: null });
const field = (name, label, control) => `<div class="col-sm-3 form-group">
    <label for="g-cohort-${name}">${label}</label>${control}</div>`;
const input = (name, label, placeholder = '') => field(name, label,
    `<input id="g-cohort-${name}" name="${name}" class="form-control input-sm" placeholder="${placeholder}">
    ${HINTED.includes(name) ? `<small class="text-muted g-cohort-hint" data-name="${name}">Comma separated</small>` : ''}`);
const select = (name, label, html) => field(name, label,
    `<select id="g-cohort-${name}" name="${name}" class="form-control input-sm">${html}</select>`);

const CohortView = View.extend({

    events: {
        'input .g-cohort-filters :input':  '_onFilter',
        'change .g-cohort-filters :input': '_onFilter',
        'submit .g-cohort-filters':        (e) => e.preventDefault(),
        'click .g-cohort-reset':           '_onReset',
        'click .g-cohort-sort':            '_onSort',
        'click .g-cohort-prev':            '_onPrev',
        'click .g-cohort-next':            '_onNext',
        'submit .g-cohort-save':           '_onSave',
        'click .g-cohort-open':            '_onOpen',
        'click .g-cohort-delete':          '_onDelete',
        'click .g-cohort-run':             '_onRun',
        'change .g-cohort-all-columns':    '_onColumns',
    },

    initialize(settings = {}) {
        this.rootId = settings.rootId || '';
        this.query = settings.query || {};  // filtri dall'URL
        this.cohortId = this.query.cohortId || '';  // coorte salvata riaperta
        this.datasetNames = {};
        this.seen = Object.fromEntries(HINTED.map((name) => [name, new Set()]));
        this.allColumns = false;
        this._runSeq = 0;
        this.sort = 'sub';
        this.sortdir = 1;
        this.offset = 0;
        this.saved = [];
        $.when(loadToolManifests(), uiConfig()).then((_, cfg) => {
            if (this._gone) return;
            this.canLaunch = cfg.canLaunch;
            this.render();
        });
    },

    destroy() {
        this._gone = true;
        clearTimeout(this._timer);
        if (this._xhr) this._xhr.abort();
        return View.prototype.destroy.apply(this, arguments);
    },

    render() {
        const ranges = NUMERIC.map((c) => `<div class="col-sm-3 form-group">
            <label>${esc(columnLabel(c))}</label>
            <div style="display:flex;gap:4px;">
              <input type="number" step="any" class="form-control input-sm g-cohort-range" data-column="${c}"
                     data-bound="0" placeholder="min" aria-label="${esc(columnLabel(c))} min">
              <input type="number" step="any" class="form-control input-sm g-cohort-range" data-column="${c}"
                     data-bound="1" placeholder="max" aria-label="${esc(columnLabel(c))} max">
            </div></div>`).join('');

        this.$el.html(`
          <div class="g-cohort-page">
            <h3>BIDS Hive – cohort</h3>
            <p class="text-muted">"Quick search" at the top searches all of Girder. To filter this table,
              use the fields below.</p>
            <div class="g-cohort-banner"></div>
            <form class="g-cohort-filters">
              <div class="row">
                ${select('rootId', 'Dataset', '<option value="">All readable datasets</option>')}
                ${input('sub', 'Subjects', '01,02')}
                ${input('ses', 'Sessions', '01')}
                ${select('datatype', 'Datatype', options(DATATYPES))}
                ${input('suffix', 'Suffix', 'T1w,FLAIR')}
                ${input('sex', 'Sex', 'F,M')}
                ${input('group', 'Group')}
                ${input('handedness', 'Handedness', 'R,L')}
                ${TOOLS.map((t) => field(`status-${esc(t.id)}`, `${esc(t.label)} status`,
                    `<select id="g-cohort-status-${esc(t.id)}" data-tool="${esc(t.id)}"
                             class="form-control input-sm g-cohort-status">${options(STATUSES)}</select>`)).join('')}
              </div>
              <details style="margin-bottom:10px;">
                <summary style="display:list-item;cursor:pointer;">Numeric ranges</summary>
                <p class="text-warning"><small>LST-AI: ${RESEARCH}.</small></p>
                <div class="row">${ranges}</div>
              </details>
              <button type="button" class="btn btn-default btn-sm g-cohort-reset">Reset filters</button>
            </form>
            <p class="g-cohort-count" role="status" style="margin:12px 0 6px;font-weight:600;"></p>
            <div class="g-cohort-toolbar" style="display:flex;flex-wrap:wrap;gap:8px 24px;align-items:flex-start;">
              <form class="g-cohort-save form-inline">
                <input class="form-control input-sm g-cohort-name" maxlength="100" required
                       placeholder="Cohort name" aria-label="Cohort name">
                <button type="submit" class="btn btn-default btn-sm">Save cohort</button>
                <div><small class="text-muted">Do not use patient data in the name.</small></div>
              </form>
              <div>
                <a class="btn btn-default btn-sm g-cohort-export" data-format="csv"><i class="icon-download"></i> CSV</a>
                <a class="btn btn-default btn-sm g-cohort-export" data-format="tsv"><i class="icon-download"></i> TSV</a>
              </div>
              ${this.canLaunch ? `<div>
                <div class="form-inline">
                  <select class="form-control input-sm g-cohort-tool" aria-label="Tool">
                    ${TOOLS.map((t) => (t.unavailable
        ? `<option disabled>${esc(t.label)} (not enabled by the administrator)</option>`
        : `<option value="${esc(t.id)}">${esc(t.label)}</option>`)).join('')}
                  </select>
                  <button type="button" class="btn btn-primary btn-sm g-cohort-run"${anyTool() ? '' : ' disabled'}>Review launch…</button>
                </div>
                <small class="text-muted">Whole sessions or subjects without sessions, one dataset at a time.</small>
              </div>` : ''}
            </div>
            <p class="g-cohort-run-info" role="status" style="margin-top:8px;"></p>
            <div class="g-cohort-monitor"></div>
            <details style="margin-bottom:8px;">
              <summary style="display:list-item;cursor:pointer;">Saved cohorts</summary>
              <div class="g-cohort-saved"></div>
            </details>
            <label style="font-weight:normal;"><input type="checkbox" class="g-cohort-all-columns"> Show all columns</label>
            <div class="g-cohort-table" style="overflow-wrap:anywhere;"></div>
            <div class="g-cohort-pager"></div>
          </div>`);
        this._restoreFilters();
        this._loadDatasets();
        this._loadSaved();
        this._load();
        return this;
    },

    /** Riempie il form con i filtri dell'URL. */
    _restoreFilters() {
        TEXT_FILTERS.filter((n) => n !== 'rootId' && this.query[n])
            .forEach((n) => this.$(`[name="${n}"]`).val(this.query[n]));
        const status = parseStatus(this.query.status);
        this.$('.g-cohort-status').each((_, el) => {
            const value = status[$(el).data('tool')] || '';
            // uno stato sconosciuto nell'URL resta: e' il server a rifiutarlo, col suo messaggio
            if (value && !STATUSES.includes(value)) el.add(new Option(value, value));
            el.value = value;
            delete status[$(el).data('tool')];
        });
        this.extraStatus = status;  // tool senza menu (es. manifest revocato): il filtro non si perde
        const ranges = parseRanges(this.query.range);
        this.$('.g-cohort-range').each((_, el) => {
            el.value = ranges[$(el).data('column')]?.[$(el).data('bound')] ?? '';
        });
        if (this.query.range) this.$('details').first().prop('open', true);
    },

    // ── Ricerca ───────────────────────────────────────────────────────────────

    _params() {
        const state = { status: { ...this.extraStatus }, ranges: {}, cohortId: this.cohortId };
        TEXT_FILTERS.forEach((name) => { state[name] = this.$(`[name="${name}"]`).val(); });
        // l'elenco dei dataset arriva dopo: fino ad allora vale quello dell'URL
        state.rootId = this.rootId;
        this.$('.g-cohort-status').each((_, el) => { state.status[$(el).data('tool')] = el.value; });
        this.$('.g-cohort-range').each((_, el) => {
            const column = $(el).data('column');
            state.ranges[column] = state.ranges[column] || ['', ''];
            state.ranges[column][$(el).data('bound')] = el.value;
        });
        return buildParams(state);
    },

    _onFilter(e) {
        if (e.target.name === 'rootId') this.rootId = e.target.value;
        this.offset = 0;
        this._clearRun();
        this._updateExport();
        clearTimeout(this._timer);
        this._timer = setTimeout(() => this._load(), 400);
    },

    _updateExport() {
        const params = this._params();
        this.$('.g-cohort-export').each((_, a) => {
            a.href = exportUrl(getApiRoot(), params, $(a).data('format'));
        });
    },

    /** I filtri cambiano: l'esito del lancio precedente (anche in volo) non vale piu'. */
    _clearRun() {
        this._runSeq += 1;
        this.$('.g-cohort-run-info').attr('class', 'g-cohort-run-info').empty();
        this.$('.g-cohort-run').prop('disabled', !anyTool());
    },

    /** Una sola ricerca in volo: la precedente si annulla. `force` rifà anche una richiesta identica. */
    _load(force) {
        if (this._gone) return;  // es. onDone del monitor arrivato dopo aver lasciato la pagina
        clearTimeout(this._timer);
        const data = {
            ...this._params(), limit: PAGE, offset: this.offset, sort: this.sort, sortdir: this.sortdir,
        };
        const key = JSON.stringify(data);
        if (!force && key === this._key) return;
        this._key = key;
        this._updateExport();
        router.navigate(pageUrl(this._params()), { replace: true });
        if (this._xhr) this._xhr.abort();
        this.$('.g-cohort-count').removeClass('text-danger').text('Searching…');
        const xhr = get('bids_hive/cohort', data);
        this._xhr = xhr;
        xhr.done((resp) => {
            this.$('.g-cohort-count').text(`${resp.total} images · ${resp.sessions} sessions or subjects`);
            this._resp = resp;
            this._renderTable();
            this._updateHints(resp.rows);
            this.$('.g-cohort-pager').html(resp.total > PAGE ? `
                <button class="btn btn-default btn-xs g-cohort-prev" ${this.offset ? '' : 'disabled'}>‹ Previous</button>
                ${this.offset + 1}–${this.offset + resp.rows.length} of ${resp.total}
                <button class="btn btn-default btn-xs g-cohort-next"
                        ${this.offset + PAGE < resp.total ? '' : 'disabled'}>Next ›</button>` : '');
        }).fail((err) => {
            if (err.statusText === 'abort') return;
            this._key = null;
            this.$('.g-cohort-count').addClass('text-danger').text(message(err, 'Search failed'));
            this.$('.g-cohort-table, .g-cohort-pager').empty();
        });
    },

    _renderTable() {
        const resp = this._resp;
        if (!resp) return;
        this.$('.g-cohort-table').html(resp.total
            ? tableHtml(resp.columns, resp.rows, this.sort, this.sortdir, this.allColumns)
            : '<p class="text-muted">No image matches these filters.</p>');
    },

    _onColumns(e) {
        this.allColumns = e.currentTarget.checked;
        this._renderTable();
    },

    _updateHints(rows) {
        HINTED.forEach((name) => {
            rows.forEach((row) => { if (row[name]) this.seen[name].add(row[name]); });
            if (this.seen[name].size) {
                this.$(`.g-cohort-hint[data-name="${name}"]`)
                    .text(`Comma separated. Seen: ${[...this.seen[name]].sort().join(', ')}`);
            }
        });
    },

    _onSort(e) {
        const column = $(e.currentTarget).data('column');
        this.sortdir = column === this.sort ? -this.sortdir : 1;
        this.sort = column;
        this.offset = 0;
        this._load();
    },

    _onPrev() {
        this.offset = Math.max(0, this.offset - PAGE);
        this._load();
    },

    _onNext() {
        this.offset += PAGE;
        this._load();
    },

    _clearForm() {
        this.$('.g-cohort-filters')[0].reset();
        this.$('[name="rootId"]').val('');
        this.rootId = '';
        this.offset = 0;
        this.extraStatus = {};
        this._clearRun();
    },

    _onReset() {
        this._clearForm();
        this.cohortId = '';
        this._renderBanner();
        this._load();
    },

    _renderBanner() {
        if (!this.cohortId) {
            this.$('.g-cohort-banner').empty();
            return;
        }
        const cohort = this.saved.find((c) => c._id === this.cohortId);
        this.$('.g-cohort-banner').html(`<div class="alert alert-info">
            ${cohort ? `Saved cohort <b>${esc(cohort.name)}</b> (${esc(cohort.count)} images when saved).
            <div><small>${esc(savedFiltersText(cohort, this.datasetNames))}</small></div>` : 'Saved cohort not available.'}
            <button type="button" class="btn btn-default btn-xs g-cohort-reset">Close cohort</button></div>`);
    },

    _loadDatasets() {
        const $select = this.$('[name="rootId"]');
        const add = (id, name) => {
            this.datasetNames[id] = name;
            $('<option>').val(id).text(name).appendTo($select);
        };
        get('bids_hive/cohort/datasets', { limit: 0 }).done((resp) => {
            resp.datasets.forEach((d) => add(d.id, d.parent ? `${d.name} (${d.parent})` : d.name));
        }).always(() => {
            this._renderBanner();
            const id = this.rootId;
            if (!id) return;
            const select = () => $select.val(id);
            if (this.datasetNames[id]) return select();
            // cartella sub-/ses- o dataset senza immagini
            get(`folder/${encodeURIComponent(id)}`).done((folder) => add(id, `Folder ${folder.name}`))
                .fail(() => add(id, 'Selected folder')).always(select);
        });
    },

    // ── Coorti salvate ────────────────────────────────────────────────────────

    _loadSaved() {
        get('bids_hive/cohort/saved', { limit: 0, sort: 'created', sortdir: -1 }).done((cohorts) => {
            this.saved = cohorts;
            this.$('.g-cohort-saved').html(savedHtml(cohorts));
            this._renderBanner();
        }).fail((err) => {
            this.$('.g-cohort-saved').html(`<p class="text-danger">${esc(message(err, 'Failed to load'))}</p>`);
        });
    },

    _onSave(e) {
        e.preventDefault();
        const name = this.$('.g-cohort-name').val().trim();
        if (!name) return;
        restRequest({
            method: 'POST', url: 'bids_hive/cohort/saved', data: { ...this._params(), name }, error: null,
        }).done((cohort) => {
            this.$('.g-cohort-name').val('');
            events.trigger('g:alert', { icon: 'ok', type: 'success', timeout: 4000,
                text: `Cohort saved (${cohort.count} images)` });
            this._loadSaved();
        }).fail((err) => {
            events.trigger('g:alert', { icon: 'cancel', type: 'danger', timeout: 8000,
                text: message(err, 'Failed to save the cohort') });
        });
    },

    _onOpen(e) {
        this._clearForm();
        this.cohortId = $(e.currentTarget).data('id');
        this._renderBanner();
        this._load();
    },

    _onDelete(e) {
        const id = $(e.currentTarget).data('id');
        const cohort = this.saved.find((c) => c._id === id);
        confirm({
            text: `Delete the saved cohort "${cohort.name}"? The images are not touched.`,
            yesText: 'Delete',
            confirmCallback: () => {
                restRequest({ method: 'DELETE', url: `bids_hive/cohort/saved/${id}`, error: null }).done(() => {
                    if (this.cohortId === id) this._onReset();
                    this._loadSaved();
                }).fail((err) => {
                    events.trigger('g:alert', { icon: 'cancel', type: 'danger', timeout: 8000,
                        text: message(err, 'Failed to delete the cohort') });
                });
            },
        });
    },

    // ── Lancio in batch ───────────────────────────────────────────────────────

    /** Raccoglie le sessioni della coorte e apre il dialogo di lancio con quelle preselezionate. */
    _onRun() {
        const tool = TOOLS.find((t) => t.id === this.$('.g-cohort-tool').val());
        if (!tool) return;
        this._clearRun();
        const seq = this._runSeq;
        const stale = () => this._gone || seq !== this._runSeq;
        const $button = this.$('.g-cohort-run').prop('disabled', true);
        const info = (text, cls = '') => this.$('.g-cohort-run-info').attr('class', `g-cohort-run-info ${cls}`).text(text);
        const stop = (text) => { info(text, 'text-danger'); $button.prop('disabled', false); };
        const failed = (err) => { if (!stale()) stop(message(err, 'Failed to read the sessions')); };
        const filterRoot = this.rootId;
        info('Collecting the sessions…');

        // shortcut: scarica tutte le righe (fino a 20000) per ricavare le sessioni; route di soli id se pesa
        get('bids_hive/cohort', { ...this._params(), limit: 0 }).done((resp) => {
            if (stale()) return;
            const { sessions, rootId, error, notes } = launchPlan(resp.rows, filterRoot);
            const say = (text) => stop(`${text} ${notes}`.trim());
            if (error) return say(error);
            get('bids_hive/batch/targets', { folderId: rootId, toolId: tool.id }).done((batch) => {
                if (stale()) return;
                const targets = batch.targets.filter((t) => sessions.has(t.folder_id));
                if (!targets.length) return say('You cannot run tools on any session or subject of this cohort.');
                // le sessioni con un job attivo non si lanciano: fuori dal conteggio e dal limite
                const free = targets.filter((t) => !isPending(t.status)).length;
                if (free > batch.max_targets) {
                    return say(`${free} sessions or subjects: at most ${batch.max_targets} per batch. Narrow the filters.`);
                }
                info(`${free} of ${sessions.size} sessions or subjects can be launched `
                    + `(limit ${batch.max_targets} per batch). ${notes}`);
                $button.prop('disabled', false);
                this._openDialog(tool, rootId, targets, batch.warnings);
            }).fail(failed);
        }).fail(failed);
    },

    _openDialog(tool, rootFolderId, targets, warnings) {
        const dialog = new BatchLaunchDialog({
            el: $('#g-dialog-container'), parentView: this, tool, rootFolderId, targets, warnings,
        });
        targets.filter((t) => !isPending(t.status)).forEach((t) => dialog.selected.add(t.folder_id));
        dialog.on('g:batchLaunched', (resp) => {
            if (this.monitor) this.monitor.destroy();
            const $host = $('<div>').appendTo(this.$('.g-cohort-monitor').empty());
            this.monitor = new BatchMonitor({
                el: $host, parentView: this, batchId: resp.batch_id, onDone: () => this._load(true),
            });
            this.monitor.render().start();
        });
        dialog.render();
    },
});

export default CohortView;
