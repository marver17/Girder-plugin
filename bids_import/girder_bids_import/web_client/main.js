/**
 * main.js – web client di bids_import: scheda del dataset BIDS in cima alla cartella radice del dataset
 * (dataset_description.json indicizzato, D1/D5). Nessuna scheda per le cartelle non indicizzate.
 */
import $ from 'jquery';
import events from '@girder/core/events';
import { getApiRoot, restRequest } from '@girder/core/rest';
import { wrap } from '@girder/core/utilities/PluginUtils';
import HierarchyWidget from '@girder/core/views/widgets/HierarchyWidget';

import './card.css';
import { cardHtml, MAX_TEXT_BYTES, TEXT_FILE, VALIDATION_ACTIVE, VALIDATOR } from './views/card.js';
import UploadDialog from './views/UploadDialog.js';
import { uploadAllowed } from './views/upload.js';

const quiet = (opts) => restRequest({ ...opts, error: null }).catch(() => null);
const MAX_DERIVATIVES = 100;
const childFolders = (parentId, extra = {}) => quiet({
    url: 'folder', data: { parentType: 'folder', parentId, limit: MAX_DERIVATIVES, sort: 'name', ...extra },
});

/** README e CHANGES nella radice del dataset, README prima; testo scaricato solo sotto MAX_TEXT_BYTES. */
function _textFiles(folderId) {
    return quiet({ url: 'item', data: { folderId, limit: 200, sort: 'name' } }).then((items) => {
        const files = (items || []).filter((i) => TEXT_FILE.test(i.name))
            .sort((a, b) => (/^README/i.test(b.name) - /^README/i.test(a.name)));
        return Promise.all(files.map(_textFile));
    });
}

/** Un solo file: il testo; piu' file: solo il link (il download dell'item sarebbe uno zip). */
function _textFile(item) {
    const base = { name: item.name, url: `${getApiRoot()}/item/${item._id}/download` };
    if (item.size > MAX_TEXT_BYTES) return Promise.resolve({ ...base, missing: 'large' });
    return quiet({ url: `item/${item._id}/files`, data: { limit: 2 } }).then((files) => {
        if (!files || files.length !== 1) return { ...base, missing: files && files.length ? 'multiple' : 'error' };
        return quiet({ url: `file/${files[0]._id}/download`, dataType: 'text' })
            .then((text) => (typeof text === 'string' ? { ...base, text } : { ...base, missing: 'error' }));
    });
}

/** Raw: cartelle di <dataset>/derivatives. Derivato in <raw>/derivatives/<x>: il dataset di origine. */
function _related(folderId, data, folder) {
    const desc = data && data.present ? (data.description || {}) : null;
    if (!desc) return Promise.resolve({});
    return Promise.all([_lineage(folderId, desc, folder), _textFiles(folderId), _validation(folderId, folder)])
        .then(([lineage, textFiles, validation]) => ({ ...lineage, textFiles, ...validation }));
}

/** Validatore approvato nel catalogo dei tool di BIDS Hive (assente: niente pulsante, il resto funziona). */
const validatorAvailable = () => quiet({ url: 'bids_hive/tools' }).then((tools) => !!(tools && tools[VALIDATOR]));

function _validation(folderId, folder) {
    return Promise.all([quiet({ url: `bids_import/dataset/${folderId}/validation` }), validatorAvailable()])
        .then(([validation, available]) => ({
            validation: validation || {},
            canValidate: available && (folder._accessLevel ?? -1) >= WRITE,
        }));
}

function _lineage(folderId, desc, folder) {
    if (desc.DatasetType !== 'derivative') {
        return childFolders(folderId, { name: 'derivatives' })
            .then((d) => (d && d.length ? childFolders(d[0]._id) : []))
            .then((derivatives) => ({
                derivatives: derivatives || [],
                derivativesTruncated: (derivatives || []).length >= MAX_DERIVATIVES,
            }));
    }
    if (folder.parentCollection !== 'folder') return Promise.resolve({});
    return quiet({ url: `folder/${folder.parentId}` })
        .then((parent) => (parent && parent.name === 'derivatives' && parent.parentCollection === 'folder'
            ? quiet({ url: `folder/${parent.parentId}` }) : null))
        .then((source) => ({ source: source && source.bids ? source : null }));
}

const WRITE = 1;  // AccessType.WRITE
const POLL_MS = 5000;
let _current = null;
let _poll = null;  // un solo aggiornamento programmato: rimontare la scheda non moltiplica il polling  // cartella dell'ultima richiesta: una risposta arrivata tardi non monta una scheda vecchia

function _remove() {
    clearTimeout(_poll);
    $('.g-bids-card').remove();
}

function _mount(folderId, data, folder, related = {}) {
    if (_current !== folderId) return;
    _remove();
    const $anchor = $('.g-hierarchy-widget').first();
    if (!$anchor.length || !data || !data.present) return;
    const $card = $(cardHtml(data, { canIndex: (folder._accessLevel ?? -1) >= WRITE, ...related }));
    $card.on('click', '.g-bids-reindex', (e) => {
        e.preventDefault();
        const $link = $(e.currentTarget);
        if ($link.hasClass('disabled')) return;  // un secondo clic montarebbe la risposta piu' vecchia
        $link.addClass('disabled').text('Reading…');
        restRequest({ method: 'POST', url: `bids_import/dataset/${folderId}/index` })
            .then((fresh) => _related(folderId, fresh, folder).then((rel) => _mount(folderId, fresh, folder, rel)))
            .catch(() => $link.removeClass('disabled').text('Re-read files'));
    });
    const refresh = () => _related(folderId, data, folder).then((rel) => _mount(folderId, data, folder, rel));
    $card.on('click', '.g-bids-validate, .g-bids-validate-cancel', (e) => {
        e.preventDefault();
        if ($(e.currentTarget).hasClass('disabled')) return;
        const cancel = $(e.currentTarget).hasClass('g-bids-validate-cancel');
        $(e.currentTarget).addClass('disabled').text(cancel ? 'Cancelling…' : 'Starting…');
        restRequest({ method: 'POST', url: `bids_import/dataset/${folderId}/validate${cancel ? '/cancel' : ''}`,
            data: cancel ? {} : { force: false } }).then(refresh, refresh);
    });
    // validazione in corso: la scheda si aggiorna da sola finche' si resta sulla cartella
    if (VALIDATION_ACTIVE.includes((related.validation || {}).status)) {
        _poll = setTimeout(() => { if (_current === folderId) refresh(); }, POLL_MS);
    }
    // sempre in cima: sopra i pannelli di bids_hive gia' montati (quelli che arrivano dopo vanno sotto)
    const $first = $anchor.prevAll('.g-diadema-panel').last();
    ($first.length ? $first : $anchor).before($card);
}

function _show(folderId) {
    _current = folderId;
    if (!folderId) return _remove();
    // error: null: una cartella senza permesso o sparita non deve mostrare l'errore di Girder
    Promise.all([
        restRequest({ url: `bids_import/dataset/${folderId}`, error: null }),
        restRequest({ url: `folder/${folderId}`, error: null }),
    ]).then(([data, folder]) => _related(folderId, data, folder)
        .then((related) => _mount(folderId, data, folder, related)), () => {
        if (_current === folderId) _remove();
    });
}

// clic su una sottocartella: Girder non rinavigua, emette solo g:hierarchy.route
events.on('g:hierarchy.route', ({ route }) => {
    const m = (route || '').match(/folder\/([a-f0-9]{24})$/);
    _show(m ? m[1] : null);
});

// Upload di un dataset BIDS (I2): pulsante e voce di menu nelle cartelle e collection con WRITE
function _openUpload(widget) {
    const model = widget.parentModel;
    new UploadDialog({
        el: $('#g-dialog-container'),
        parentView: widget,
        destinationType: model.resourceName,
        destination: { _id: model.id, name: model.get('name') },
    }).render();
}

wrap(HierarchyWidget, 'render', function (render) {
    render.call(this);
    const model = this.parentModel;
    if (this._routing && model && ['folder', 'collection'].includes(model.resourceName)
        && (model.getAccessLevel() ?? -1) >= WRITE && !this.$('.g-bids-upload-button').length
        && uploadAllowed((this.breadcrumbs || [model]).map((m) => ({ name: m.get('name'), bids: m.get('bids') })))) {
        const $button = $('<button class="g-bids-upload-button btn btn-sm btn-success" title="Upload a BIDS dataset here">'
            + '<i class="icon-upload"></i> BIDS</button>');
        this.$('.g-folder-header-buttons > .btn-group').first().before($button);
        const $item = $('<li role="presentation"><a class="g-bids-upload-menu" role="menuitem">'
            + '<i class="icon-upload"></i> Upload BIDS dataset here</a></li>');
        this.$('.g-folder-actions-menu .g-create-subfolder').closest('li').after($item);
        $button.add($item.find('a')).on('click', (e) => { e.preventDefault(); _openUpload(this); });
    }
    return this;
});

// URL diretto o ricarica: la prima cartella arriva senza g:hierarchy.route; _routing e' falso nei dialog
wrap(HierarchyWidget, 'initialize', function (initialize, settings) {
    initialize.call(this, settings);
    if (this._routing) {
        _show(this.parentModel && this.parentModel.resourceName === 'folder' ? this.parentModel.id : null);
    }
});
