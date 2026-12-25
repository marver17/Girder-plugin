/**
 * BatchPanel.js – Pannello DIADEMA a livello dataset / soggetto.
 *
 * Si monta sulla radice di un dataset BIDS o su una cartella sub-XX, dove il
 * pannello di sessione non compare. Resta volutamente compatto: intestazione,
 * conteggio sessioni, riepilogo stato per tool e un bottone per tool che apre
 * la modale di lancio (BatchLaunchDialog). La tabella dei target vive nella
 * modale, non qui: su un dataset da 80 sessioni schiaccerebbe la pagina.
 *
 * Quando un batch è attivo il pannello ospita il BatchMonitor.
 */

import $ from 'jquery';
import View from '@girder/core/views/View';
import { restRequest } from '@girder/core/rest';

import { TOOLS } from './tools/index';

import BatchLaunchDialog from './BatchLaunchDialog';
import BatchMonitor from './BatchMonitor';
import { isPending } from './status';
import { batchPanelHeadingHtml, batchWarningsHtml, esc } from './html';


// Chiave localStorage con cui riagganciare il monitor dopo un reload: è
// l'equivalente batch di DiademaPanel._resumeActiveJobs.
const lastBatchKey = (rootFolderId) => `diadema.batch.${rootFolderId}`;

// senza manifest approvato il server rifiuta batch/targets: niente richiesta ne' riga
const launchable = () => TOOLS.filter(t => !t.unavailable);

const BatchPanel = View.extend({

    className: 'g-diadema-panel g-diadema-batch-panel panel panel-default',

    events: {
        'click .g-batch-launch-tool': '_onLaunchTool',
    },

    initialize(settings = {}) {
        this.rootFolderId = settings.rootFolderId;
        this.rootFolderName = settings.rootFolderName || '';
        this.canLaunch = settings.canLaunch !== false;  // il server lo verifica comunque
        this.targetsByTool = {};   // toolId → array target (cache per la modale)
        this.monitor = null;
        this.warnings = [];
        this.$el.attr('data-diadema-mode', 'batch');
        this.$el.data('diadema-id', this.rootFolderId);
    },

    render() {
        this.$el.html(`
            ${batchPanelHeadingHtml(this.rootFolderName)}
            <div class="panel-body">
              <div class="g-batch-summary text-muted">Looking for BIDS sessions…</div>
              <div class="g-batch-monitor-slot" style="margin-top:12px;"></div>
            </div>`);
        this._loadSummary();
        this._resumeLastBatch();
        return this;
    },

    remove() {
        if (this.monitor) this.monitor.remove();
        return View.prototype.remove.apply(this, arguments);
    },

    // ── Riepilogo ─────────────────────────────────────────────────────────────

    /**
     * Carica i target una volta per tool. La stessa risposta alimenta sia il
     * riepilogo sia la modale, così aprire il wizard non rifà la scansione.
     */
    _loadSummary() {
        const requests = launchable().map(tool =>
            restRequest({
                method: 'GET',
                url: 'bids_hive/batch/targets',
                data: { folderId: this.rootFolderId, toolId: tool.id },
                error: null,
            }).then((resp) => {
                this.targetsByTool[tool.id] = resp.targets || [];
                this.warnings = resp.warnings || [];  // uguali per ogni tool
                return resp;
            }).catch(() => {
                this.targetsByTool[tool.id] = [];
                return null;
            })
        );

        $.when(...requests).always(() => this._renderSummary());
    },

    _renderSummary() {
        const anyTargets = launchable().some(t => (this.targetsByTool[t.id] || []).length);
        if (!anyTargets) {
            this.$('.g-batch-summary').html(
                batchWarningsHtml(this.warnings) +
                '<span class="text-muted">No BIDS session or subject without sessions with NIfTI files under this folder.</span>'
            );
            return;
        }

        const rows = launchable().map(tool => {
            const targets = this.targetsByTool[tool.id] || [];
            const done = targets.filter(t => t.status === 'completed').length;
            const active = targets.filter(t => isPending(t.status)).length;
            const failed = targets.filter(t => t.status === 'error').length;
            const todo = targets.length - done - active - failed;

            return `
                <tr>
                  <td style="font-weight:600;">${esc(tool.label)}</td>
                  <td class="text-muted">
                    ${done} completed · ${active} running · ${todo} to do${failed ? ` · ${failed} failed` : ''}
                    <span class="text-muted">(of ${targets.length})</span>
                  </td>
                  <td style="text-align:right;">
                    ${this.canLaunch ? `<button class="btn btn-sm btn-primary g-batch-launch-tool"
                            data-tool-id="${tool.id}"
                            ${targets.length ? '' : 'disabled'}>
                      Run in batch…
                    </button>` : ''}
                  </td>
                </tr>`;
        }).join('');

        this.$('.g-batch-summary').html(
            `${batchWarningsHtml(this.warnings)}<table class="table table-condensed" style="margin-bottom:0;"><tbody>${rows}</tbody></table>`
        );
    },

    // ── Lancio ────────────────────────────────────────────────────────────────

    _onLaunchTool(e) {
        const toolId = $(e.currentTarget).data('tool-id');
        const tool = TOOLS.find(t => t.id === toolId);
        if (!tool) return;

        const dialog = new BatchLaunchDialog({
            el: $('#g-dialog-container'),
            parentView: this,
            tool,
            rootFolderId: this.rootFolderId,
            targets: this.targetsByTool[toolId] || [],
            warnings: this.warnings,
        });
        dialog.on('g:batchLaunched', (resp) => {
            this._rememberBatch(resp.batch_id);
            this._mountMonitor(resp.batch_id);
        });
        dialog.render();
    },

    // ── Monitor ───────────────────────────────────────────────────────────────

    _mountMonitor(batchId) {
        if (this.monitor) this.monitor.remove();
        // Il monitor vive in un div creato ogni volta: passargli direttamente
        // lo slot significherebbe che il suo remove() cancella l'ancora, e il
        // mount successivo non troverebbe più dove attaccarsi.
        const $host = $('<div>').appendTo(this.$('.g-batch-monitor-slot').empty());
        this.monitor = new BatchMonitor({
            el: $host,
            parentView: this,
            batchId,
            // A batch concluso i conteggi del riepilogo sono obsoleti.
            onDone: () => this._loadSummary(),
        });
        this.monitor.render().start();
    },

    _rememberBatch(batchId) {
        try {
            window.localStorage.setItem(lastBatchKey(this.rootFolderId), batchId);
        } catch (err) {
            // localStorage può essere disabilitato: la persistenza è un extra,
            // non deve impedire il monitoraggio nella sessione corrente.
        }
    },

    /** Riaggancia il monitor dell'ultimo batch lanciato su questa cartella. */
    _resumeLastBatch() {
        let batchId = null;
        try {
            batchId = window.localStorage.getItem(lastBatchKey(this.rootFolderId));
        } catch (err) {
            return;
        }
        if (batchId) this._mountMonitor(batchId);
    },
});

export default BatchPanel;
