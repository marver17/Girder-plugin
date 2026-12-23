/**
 * UploadDialog.js – finestra di upload di un dataset BIDS: scelta della cartella, anteprima, upload nello
 * staging privato (I1), controllo del server, promozione nella destinazione.
 * Gli avvisi del controllo non bloccano (decisione dell'utente). Un upload interrotto lascia lo staging nel
 * proprio spazio utente ("BIDS staging"): "Retry" riparte dal file non riuscito.
 * Limite: un 401 durante l'upload (sessione scaduta) dentro FileModel apre il login di Girder al posto della
 * finestra; i file gia' inviati restano nello staging.
 */
import $ from 'jquery';
import View from '@girder/core/views/View';
import FileModel from '@girder/core/models/FileModel';
import FolderModel from '@girder/core/models/FolderModel';
import router from '@girder/core/router';
import { restRequest } from '@girder/core/rest';

import { esc } from './card.js';
import { collectEntries, datasetName, formatSize, preview, previewHtml, warningsHtml, DATASET_NAME } from './upload.js';

/**
 * Upload di un file come promise, con cancel(): FileModel di Girder non emette g:upload.error se la risposta
 * non e' JSON (502 di nginx, riavvio): senza cancel la promise resterebbe appesa per sempre.
 * shortcut: cancel non interrompe la richiesta in volo (l'upload parziale resta orfano in Girder) e Retry
 * riparte dall'inizio del file, non da resumeUpload; da rivedere per file molto grandi.
 */
function uploadFile(folderId, file, onProgress) {
    let cancel;
    const promise = new Promise((resolve, reject) => {
        const model = new FileModel();
        cancel = () => { model.off(); reject(new Error('stopped')); };
        model.on('g:upload.complete', () => resolve(model));
        model.on('g:upload.progress', (p) => onProgress((p.startByte || 0) + (p.loaded || 0)));
        model.on('g:upload.error g:upload.errorStarting', (e) => reject(new Error((e && e.message) || 'Upload failed')));
        // non uploadToFolder: riassegna file.name, che su un File del browser e' in sola lettura (TypeError)
        model.upload(new FolderModel({ _id: folderId }), file);
    });
    return { promise, cancel };
}

const STOPPED = 'Upload stopped. The files sent so far stay in your private "BIDS staging" folder.';

const errorText = (err) => (err && err.responseJSON && err.responseJSON.message) || (err && err.message) || 'Request failed';

const UploadDialog = View.extend({
    events: {
        'change .g-bids-up-input': '_onChoose',
        'click .g-bids-up-choose': '_onPick',
        'input .g-bids-up-name': '_onName',
        'click .g-bids-up-start': '_onStart',
        'click .g-bids-up-stop': '_onStop',
        'click .g-bids-up-publish': '_onPublish',
    },

    /** @param {object} settings {destinationType: 'folder'|'collection', destination: {_id, name}} */
    initialize(settings) {
        this.destinationType = settings.destinationType;
        this.destination = settings.destination;
        this.entries = [];
        this.staging = null;
        this.next = 0;  // indice del prossimo file da caricare (per Retry)
        this.folders = {};  // percorso relativo -> id della cartella nello staging
        this.stopped = false;
        this.current = null;  // upload in corso, per Stop e chiusura
    },

    render() {
        this.$el.html(`<div class="modal-dialog modal-lg"><div class="modal-content g-bids-up">
  <div class="modal-header"><button type="button" class="close" data-dismiss="modal">&times;</button>
    <h4 class="modal-title">Upload a BIDS dataset <small>into ${esc(this.destination.name)}</small></h4></div>
  <div class="modal-body">
    <input type="file" class="g-bids-up-input" webkitdirectory multiple style="display:none">
    <div class="g-bids-up-pick">
      <button class="btn btn-default g-bids-up-choose"><i class="icon-folder-open"></i> Choose the dataset folder…</button>
      <div class="g-bids-muted">The folder that contains <code>dataset_description.json</code>. Files stay private
      until you publish the dataset.</div>
    </div>
    <div class="g-bids-up-body"></div>
    <div class="g-bids-up-error"></div>
  </div>
  <div class="modal-footer">
    <button class="btn btn-default" data-dismiss="modal">Close</button>
    <button class="btn btn-default g-bids-up-stop" style="display:none">Stop</button>
    <button class="btn btn-primary g-bids-up-start" disabled>Upload</button>
    <button class="btn btn-success g-bids-up-publish" style="display:none">Publish dataset</button>
  </div></div></div>`).girderModal(this);
        // dopo girderModal (che fa off()): chiudere la finestra ferma l'upload, che altrimenti continuerebbe
        // nascosto e scriverebbe nella finestra aperta dopo nello stesso contenitore
        this.$el.one('hidden.bs.modal', () => { this.closed = true; this._halt(); });
        return this;
    },

    _error(text) {
        this.$('.g-bids-up-error').html(text ? `<div class="alert alert-danger">${esc(text)}</div>` : '');
    },

    _onPick(e) {
        e.preventDefault();
        this.$('.g-bids-up-input').trigger('click');
    },

    _onChoose(e) {
        const { top, entries, skipped } = collectEntries(Array.from(e.target.files || []));
        this.entries = entries;
        this._error('');
        if (!entries.length) {
            this.$('.g-bids-up-body').html('<div class="alert alert-warning">The folder is empty.</div>');
            this.$('.g-bids-up-start').prop('disabled', true);
            return;
        }
        this.$('.g-bids-up-body').html(`<div class="form-group g-bids-up-namegroup">
  <label>Dataset name at the destination</label>
  <input class="form-control g-bids-up-name" value="${esc(datasetName(top))}" maxlength="100">
  <div class="help-block">Letters, digits, ".", "_" or "-".</div></div>
<div class="g-bids-up-preview">${previewHtml(preview(entries), skipped)}</div>`);
        this.$('.g-bids-up-start').prop('disabled', false);
    },

    _onName() {
        const ok = DATASET_NAME.test(this.$('.g-bids-up-name').val());
        this.$('.g-bids-up-namegroup').toggleClass('has-error', !ok);
        this.$('.g-bids-up-start').prop('disabled', !ok);
    },

    _halt() {
        this.stopped = true;
        if (this.current) this.current.cancel();
    },

    _progress(done, total, label) {
        if (this.closed) return;
        const pct = total ? Math.min(100, Math.round((100 * done) / total)) : 100;
        this.$('.g-bids-up-progress').html(`<div class="progress"><div class="progress-bar" style="width:${pct}%">${pct}%</div></div>`
            + `<div class="g-bids-muted">${esc(formatSize(done))} of ${esc(formatSize(total))} · ${esc(label)}</div>`);
    },

    async _folderFor(path) {
        const dir = path.split('/').slice(0, -1);
        let parentId = this.staging._id;
        for (let i = 0; i < dir.length; i += 1) {
            const key = dir.slice(0, i + 1).join('/');
            if (!this.folders[key]) {
                const folder = await restRequest({ method: 'POST', url: 'folder', error: null, data: {
                    parentType: 'folder', parentId, name: dir[i], reuseExisting: true,
                } });
                this.folders[key] = folder._id;
            }
            parentId = this.folders[key];
        }
        return parentId;
    },

    async _onStart(e) {
        e.preventDefault();
        this.stopped = false;
        this._error('');
        this.$('.g-bids-up-start, .g-bids-up-choose').prop('disabled', true);
        this.$('.g-bids-up-name').prop('disabled', true);
        this.$('.g-bids-up-stop').prop('disabled', false).text('Stop').show();
        if (!this.$('.g-bids-up-progress').length) this.$('.g-bids-up-body').append('<div class="g-bids-up-progress"></div>');
        const total = this.entries.reduce((s, x) => s + x.size, 0);
        let done = this.entries.slice(0, this.next).reduce((s, x) => s + x.size, 0);
        try {
            if (!this.staging) {
                this.staging = await restRequest({ method: 'POST', url: 'bids_import/staging', error: null, data: {
                    name: this.$('.g-bids-up-name').val(), destinationType: this.destinationType,
                    destinationId: this.destination._id,
                } });
            }
            for (; this.next < this.entries.length; this.next += 1) {
                if (this.stopped) throw new Error(STOPPED);
                const entry = this.entries[this.next];
                const label = `${this.next + 1} of ${this.entries.length}: ${entry.path}`;
                this._progress(done, total, label);
                const folderId = await this._folderFor(entry.path);
                if (this.stopped) throw new Error(STOPPED);
                this.current = uploadFile(folderId, entry.file, (sent) => this._progress(done + sent, total, label));
                try {
                    await this.current.promise;
                } finally {
                    this.current = null;
                }
                done += entry.size;
            }
            this._progress(total, total, 'checking the structure…');
            const report = await restRequest({ url: `bids_import/staging/${this.staging._id}/check`, error: null });
            if (this.closed) return;
            this._progress(total, total, `${this.entries.length} files uploaded`);
            this.$('.g-bids-up-preview').html(warningsHtml(report));
            this.$('.g-bids-up-stop, .g-bids-up-start').hide();
            this.$('.g-bids-up-publish').show();
        } catch (err) {
            if (this.closed) return;
            this._error(this.stopped ? STOPPED : errorText(err));
            this.$('.g-bids-up-stop').hide();
            this.$('.g-bids-up-start').prop('disabled', false).text(this.staging ? 'Retry' : 'Upload');
            if (!this.staging) this.$('.g-bids-up-name, .g-bids-up-choose').prop('disabled', false);
        }
    },

    _onStop(e) {
        e.preventDefault();
        this.$('.g-bids-up-stop').prop('disabled', true).text('Stopping…');
        this._halt();  // anche un upload rimasto appeso: Retry riparte da quel file
    },

    async _onPublish(e) {
        e.preventDefault();
        this.$('.g-bids-up-publish').prop('disabled', true).text('Publishing…');
        this._error('');
        try {
            const result = await restRequest({ method: 'POST', url: `bids_import/staging/${this.staging._id}/promote`, error: null });
            this.$el.modal('hide');
            router.navigate(`folder/${result.folder._id}`, { trigger: true });
        } catch (err) {
            this._error(errorText(err));
            this.$('.g-bids-up-publish').prop('disabled', false).text('Publish dataset');
        }
    },
});

export default UploadDialog;
