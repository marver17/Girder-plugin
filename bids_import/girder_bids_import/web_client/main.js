/**
 * main.js – web client di bids_import: scheda del dataset BIDS in cima alla cartella radice del dataset
 * (dataset_description.json indicizzato, D1/D5). Nessuna scheda per le cartelle non indicizzate.
 */
import $ from 'jquery';
import events from '@girder/core/events';
import { restRequest } from '@girder/core/rest';
import { wrap } from '@girder/core/utilities/PluginUtils';
import HierarchyWidget from '@girder/core/views/widgets/HierarchyWidget';

import './card.css';
import { cardHtml } from './views/card.js';

const WRITE = 1;  // AccessType.WRITE
let _current = null;  // cartella dell'ultima richiesta: una risposta arrivata tardi non monta una scheda vecchia

function _remove() {
    $('.g-bids-card').remove();
}

function _mount(folderId, data, folder) {
    if (_current !== folderId) return;
    _remove();
    const $anchor = $('.g-hierarchy-widget').first();
    if (!$anchor.length || !data || !data.present) return;
    const $card = $(cardHtml(data, { canIndex: (folder._accessLevel ?? -1) >= WRITE }));
    $card.on('click', '.g-bids-reindex', (e) => {
        e.preventDefault();
        restRequest({ method: 'POST', url: `bids_import/dataset/${folderId}/index` })
            .then((fresh) => _mount(folderId, fresh, folder));
    });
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
    ]).then(([data, folder]) => _mount(folderId, data, folder), () => {
        if (_current === folderId) _remove();
    });
}

// clic su una sottocartella: Girder non rinavigua, emette solo g:hierarchy.route
events.on('g:hierarchy.route', ({ route }) => {
    const m = (route || '').match(/folder\/([a-f0-9]{24})$/);
    _show(m ? m[1] : null);
});

// URL diretto o ricarica: la prima cartella arriva senza g:hierarchy.route; _routing e' falso nei dialog
wrap(HierarchyWidget, 'initialize', function (initialize, settings) {
    initialize.call(this, settings);
    if (this._routing) {
        _show(this.parentModel && this.parentModel.resourceName === 'folder' ? this.parentModel.id : null);
    }
});
