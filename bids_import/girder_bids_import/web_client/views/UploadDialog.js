/**
 * UploadDialog.js – finestra di upload di un dataset BIDS: scelta della cartella, anteprima, upload nello
 * staging privato (I1), controllo del server, promozione nella destinazione.
 * Gli avvisi del controllo non bloccano (decisione dell'utente). Un upload interrotto lascia lo staging nel
 * proprio spazio utente ("BIDS staging"). Ripresa:
 * - Retry riprende il file interrotto dal byte gia' ricevuto dal server;
 * - i file gia' presenti nello staging (stesso nome e dimensione) si saltano: niente doppioni se si e' persa
 *   solo la risposta dell'ultimo chunk;
 * - riscegliendo la stessa cartella (dopo una finestra chiusa, un login per sessione scaduta, un altro
 *   computer) la finestra propone di continuare lo staging non pubblicato dello stesso dataset.
 * Limiti: un 401 dentro FileModel apre il login di Girder al posto della finestra (si riapre e si riprende);
 * un Retry mentre il chunk fermato e' ancora in volo ricarica quel file da capo, e se poi la richiesta
 * vecchia si chiude restano due item ("nome (1)"); due finestre sullo stesso staging caricano doppioni;
 * riprendendo uno staging, permessi e nome alla destinazione si ricontrollano solo alla pubblicazione;
 * con l'orologio del server indietro rispetto al client un file appena salvato non si salta (doppione);
 * un file interrotto chiudendo la finestra lascia un upload parziale che solo un admin puo' eliminare
 * (system/uploads), e alla ripresa quel file riparte da capo.
 */
import $ from 'jquery';
import View from '@girder/core/views/View';
import FileModel from '@girder/core/models/FileModel';
import FolderModel from '@girder/core/models/FolderModel';
import router from '@girder/core/router';
import { getCurrentUser } from '@girder/core/auth';
import { restRequest } from '@girder/core/rest';

import { esc, validationHtml, VALIDATION_ACTIVE, VALIDATOR } from './card.js';
import {
    alreadyThere, collectEntries, datasetName, findResumable, formatSize, preview, previewHtml, resumeHtml,
    warningsHtml,
    DATASET_NAME, STAGING_ROOT,
} from './upload.js';

/**
 * Registra l'id dell'upload a ogni chunk e ferma la catena quando _halted: FileModel salva resumeInfo solo
 * su un errore JSON (con un 502 di nginx il suo gestore si rompe prima) e non ha un modo per interrompersi.
 * shortcut: si appoggia al metodo interno _uploadChunk di FileModel (Girder 5), da ricontrollare se cambia.
 */
function trackChunks(model) {
    const original = model._uploadChunk;
    model._uploadChunk = function (file, uploadId) {
        this.bidsUpload = { uploadId, file };
        // bidsBusy: un chunk e' in volo. Stop non interrompe la richiesta: finche' e' in volo il server sta
        // ancora scrivendo e GET file/offset darebbe un punto a meta' del chunk (file corrotto alla ripresa)
        this.bidsBusy = !this.halted;
        if (this.halted) return undefined;  // Stop: nessun chunk dopo quello in volo
        return original.call(this, file, uploadId);
    };
    model.on('g:upload.complete g:upload.error', () => { model.bidsBusy = false; });
}

/**
 * Upload di un file come promise, con cancel(). Con `previous` (lo stesso file, fallito o fermato in questa
 * finestra) riprende dal byte che il server ha gia' ricevuto (GET file/offset) invece che da capo; se un
 * suo chunk e' ancora in volo (o la richiesta e' rimasta appesa) carica il file da capo con un upload nuovo.
 */
function uploadFile(folderId, file, onProgress, previous = null) {
    const resume = !!(previous && previous.bidsUpload && !previous.bidsBusy);
    const model = resume ? previous : new FileModel();
    const ctx = {};  // solo i listener di questa promise: quello di trackChunks resta
    let cancel;
    const promise = new Promise((resolve, reject) => {
        if (model.bidsCtx) model.off(null, null, model.bidsCtx);
        model.bidsCtx = ctx;
        model.halted = false;
        cancel = () => { model.halted = true; model.off(null, null, ctx); reject(new Error('stopped')); };
        model.on('g:upload.complete', () => resolve(model), ctx);
        model.on('g:upload.progress', (p) => onProgress((p.startByte || 0) + (p.loaded || 0)), ctx);
        model.on('g:upload.error g:upload.errorStarting', (e) => reject(new Error((e && e.message) || 'Upload failed')), ctx);
        if (resume) {
            model.resumeInfo = model.bidsUpload;
            model.bidsBusy = true;  // anche durante GET file/offset: un altro Retry non deve riprendere in parallelo
            model.resumeUpload();
        } else {
            trackChunks(model);
            // non uploadToFolder: riassegna file.name, che su un File del browser e' in sola lettura (TypeError)
            model.upload(new FolderModel({ _id: folderId }), file);
        }
    });
    return { promise, cancel, model };
}

const POLL_MS = 3000;

const STOPPED = 'Upload stopped. The files sent so far stay in your private "BIDS staging" folder.';

const errorText = (err) => (err && err.responseJSON && err.responseJSON.message) || (err && err.message) || 'Request failed';

const UploadDialog = View.extend({
    events: {
        'change .g-bids-up-input': '_onChoose',
        'click .g-bids-up-choose': '_onPick',
        'input .g-bids-up-name': '_onName',
        'change .g-bids-up-name': '_lookForStaging',
        'click .g-bids-up-start': '_onStart',
        'click .g-bids-up-stop': '_onStop',
        'click .g-bids-up-publish': '_onPublish',
        'click .g-bids-up-validate': '_onValidate',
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
        this.failed = null;  // {index, model}: il file interrotto, per riprenderlo a meta'
        this.existing = {};  // id cartella -> Map(nome -> dimensione) degli item gia' nello staging
        this.checkExisting = false;  // vero dopo un'interruzione o riprendendo uno staging
        this.resumable = null;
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
    <button class="btn btn-default g-bids-up-validate" style="display:none">Validate</button>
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
<div class="g-bids-up-resumebox"></div>
<div class="g-bids-up-preview">${previewHtml(preview(entries), skipped)}</div>`);
        this.$('.g-bids-up-start').prop('disabled', false);
        this._lookForStaging();
    },

    /**
     * Uno staging non pubblicato dello stesso dataset da continuare (solo prima di iniziare). Upload resta
     * disattivato finche' la ricerca non risponde: la proposta (spuntata) va vista prima di partire.
     */
    async _lookForStaging() {
        if (this.staging || this.starting) return;
        const name = this.$('.g-bids-up-name').val();
        this.resumable = null;
        this.$('.g-bids-up-resumebox').empty();
        const user = getCurrentUser();
        if (!user || !DATASET_NAME.test(name)) return;
        this.$('.g-bids-up-start').prop('disabled', true);
        this.looking = true;
        try {
            const roots = await restRequest({ url: 'folder', error: null, data: {
                parentType: 'user', parentId: user.id, name: STAGING_ROOT } });
            if (!roots.length) return;
            const folders = await restRequest({ url: 'folder', error: null, data: {
                parentType: 'folder', parentId: roots[0]._id, limit: 0 } });
            if (this.starting || this.$('.g-bids-up-name').val() !== name) return;  // superata da un'altra scelta
            this.resumable = findResumable(folders, name, this.destination._id);
            this.$('.g-bids-up-resumebox').html(resumeHtml(this.resumable));
        } catch (err) {
            // nessuna proposta di ripresa: si parte con uno staging nuovo
        } finally {
            this.looking = false;
            if (!this.starting && this.$('.g-bids-up-name').val() === name) {
                this.$('.g-bids-up-start').prop('disabled', false);
            }
        }
    },

    /** Item gia' presenti in una cartella dello staging (solo quando possono esserci). */
    async _existing(folderId) {
        if (!this.checkExisting) return null;
        if (!this.existing[folderId]) {
            const items = await restRequest({ url: 'item', error: null, data: { folderId, limit: 0 } });
            this.existing[folderId] = new Map(items.map((i) => [i.name, i]));
        }
        return this.existing[folderId];
    },

    async _send(index, folderId, entry, previous, onProgress) {
        this.current = uploadFile(folderId, entry.file, onProgress, previous);
        try {
            await this.current.promise;
            this.failed = null;
        } catch (err) {
            this.failed = { index, model: this.current.model };
            throw err;
        } finally {
            this.current = null;
        }
    },

    _onName() {
        const ok = DATASET_NAME.test(this.$('.g-bids-up-name').val());
        this.$('.g-bids-up-namegroup').toggleClass('has-error', !ok);
        this.$('.g-bids-up-start').prop('disabled', !ok || !!this.looking);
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
        this.starting = true;
        this.stopped = false;
        this._error('');
        this.$('.g-bids-up-start, .g-bids-up-choose').prop('disabled', true);
        this.$('.g-bids-up-name').prop('disabled', true);
        this.$('.g-bids-up-stop').prop('disabled', false).text('Stop').show();
        if (!this.$('.g-bids-up-progress').length) this.$('.g-bids-up-body').append('<div class="g-bids-up-progress"></div>');
        const total = this.entries.reduce((s, x) => s + x.size, 0);
        let done = this.entries.slice(0, this.next).reduce((s, x) => s + x.size, 0);
        let already = 0;
        this.existing = {};  // dopo un'interruzione lo stato del server puo' essere cambiato
        try {
            if (!this.staging) {
                const resume = this.resumable && this.$('.g-bids-up-resume-check').prop('checked');
                this.$('.g-bids-up-resume-check').prop('disabled', true);
                this.staging = resume ? this.resumable : await restRequest({
                    method: 'POST', url: 'bids_import/staging', error: null, data: {
                        name: this.$('.g-bids-up-name').val(), destinationType: this.destinationType,
                        destinationId: this.destination._id,
                    } });
                this.checkExisting = this.checkExisting || !!resume;
            }
            for (; this.next < this.entries.length; this.next += 1) {
                if (this.stopped) throw new Error(STOPPED);
                const entry = this.entries[this.next];
                const label = `${this.next + 1} of ${this.entries.length}: ${entry.path}`;
                this._progress(done, total, label);
                const folderId = await this._folderFor(entry.path);
                if (this.stopped) throw new Error(STOPPED);
                const name = entry.path.split('/').pop();
                const there = async () => {
                    const existing = await this._existing(folderId);
                    return !!existing && alreadyThere(existing.get(name), entry.file);
                };
                const onProgress = (sent) => this._progress(done + sent, total, label);
                const previous = this.failed && this.failed.index === this.next ? this.failed.model : null;
                if (await there()) {
                    already += 1;  // gia' caricato (anche quando si era persa solo la risposta finale)
                } else if (previous) {
                    try {
                        await this._send(this.next, folderId, entry, previous, onProgress);
                    } catch (err) {
                        if (this.stopped) throw err;
                        // ripresa non riuscita (upload gia' chiuso o scaduto): il file c'e' gia', o si rifa'
                        delete this.existing[folderId];
                        if (await there()) already += 1;
                        else await this._send(this.next, folderId, entry, null, onProgress);
                    }
                } else {
                    await this._send(this.next, folderId, entry, null, onProgress);
                }
                done += entry.size;
            }
            this._progress(total, total, 'checking the structure…');
            const report = await restRequest({ url: `bids_import/staging/${this.staging._id}/check`, error: null });
            if (this.closed) return;
            this._progress(total, total, `${this.entries.length} files uploaded`
                + (already ? ` (already there: ${already})` : ''));
            this.$('.g-bids-up-preview').html(`${warningsHtml(report)}<div class="g-bids-up-validation"></div>`);
            // validazione completa (bids-validator) facoltativa: solo se il validatore e' approvato
            restRequest({ url: 'bids_hive/tools', error: null }).then((tools) => {
                if (!this.closed && tools && tools[VALIDATOR]) this.$('.g-bids-up-validate').show();
            }, () => null);
            this.$('.g-bids-up-stop, .g-bids-up-start').hide();
            this.$('.g-bids-up-publish').show();
        } catch (err) {
            this.checkExisting = true;  // da qui in poi nello staging possono esserci file gia' arrivati
            if (this.closed) return;
            this._error(this.stopped ? STOPPED : errorText(err));
            this.$('.g-bids-up-stop').hide();
            this.$('.g-bids-up-start').prop('disabled', false).text(this.staging ? 'Retry' : 'Upload');
            if (!this.staging) {
                this.starting = false;  // nessuno staging creato: si puo' ancora cambiare nome o cartella
                this.$('.g-bids-up-name, .g-bids-up-choose').prop('disabled', false);
            }
        }
    },

    _onStop(e) {
        e.preventDefault();
        this.$('.g-bids-up-stop').prop('disabled', true).text('Stopping…');
        this._halt();  // anche un upload rimasto appeso: Retry riparte da quel file
    },

    /** Valida lo staging con bids-validator; la pubblicazione resta possibile in ogni momento. */
    async _onValidate(e) {
        e.preventDefault();
        this.$('.g-bids-up-validate').prop('disabled', true).text('Validating…');
        this._error('');
        try {
            await restRequest({ method: 'POST', url: `bids_import/dataset/${this.staging._id}/validate`, error: null });
            this._pollValidation();
        } catch (err) {
            this._error(errorText(err));
            this.$('.g-bids-up-validate').prop('disabled', false).text('Validate');
        }
    },

    async _pollValidation() {
        if (this.closed) return;
        const state = await restRequest({ url: `bids_import/dataset/${this.staging._id}/validation`, error: null })
            .catch(() => null);
        if (this.closed) return;
        if (state) this.$('.g-bids-up-validation').html(validationHtml(state, false));
        if (!state || VALIDATION_ACTIVE.includes(state.status)) {  // errore di rete: si riprova
            setTimeout(() => this._pollValidation(), POLL_MS);
        } else {
            this.$('.g-bids-up-validate').prop('disabled', false).text('Validate again');
        }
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
