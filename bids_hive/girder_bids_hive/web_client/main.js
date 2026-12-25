/**
 * main.js – Entry point web client BIDS Hive
 *
 * 1. Estende la Item View di Girder con il pannello DIADEMA
 * 2. Registra il ResultsWidget con il viewer NIfTI
 * 3. Registra la route di configurazione admin
 */

import $ from 'jquery';
import events from '@girder/core/events';
import { restRequest } from '@girder/core/rest';
import { wrap } from '@girder/core/utilities/PluginUtils';
import ItemView from '@girder/core/views/body/ItemView';
import HierarchyWidget from '@girder/core/views/widgets/HierarchyWidget';
import GlobalNavView from '@girder/core/views/layout/GlobalNavView';
import { getCurrentUser } from '@girder/core/auth';

import './routes';

import DiademaPanel      from './views/DiademaPanel';
import DiademaResultsWidget from './views/ResultsWidget';
import BatchPanel        from './views/BatchPanel';
import { uiConfig as _uiConfig, modeFor, makeCollapsible } from './views/panelMode';
import { loadToolManifests } from './views/tools/index';
import { reviewSource } from './views/qcApi';

// i pannelli si montano dopo i manifest approvati: form e widget nascono gia' da quelli
const uiConfig = () => loadToolManifests().then(() => _uiConfig());

// ── 1a. Inietta il pannello nella Item View (item singolo) ─────────────────────
wrap(ItemView, 'render', function (render) {
    this.once('g:rendered', () => {
        if (this.model && this.model.get('_modelType') === 'item') {
            uiConfig().then((cfg) => {
                const mode = modeFor(cfg, 'item');
                if (mode !== 'hidden') DiademaPanel.addPanel(this, mode);
            });
        }
    });
    return render.call(this);
});

// ── 1b. Inietta il pannello sulla Folder View (sessione BIDS) ──────────────────
//
// Girder ha due percorsi di navigazione verso una folder:
//
// A) URL diretta (#folder/ID): router → FolderView.fetchAndInit → g:navigateTo
//    con settings.folder disponibile.
//
// B) Click sottocartella in HierarchyWidget: router.navigate senza trigger →
//    g:navigateTo NON viene emesso. L'unico evento è g:hierarchy.route con
//    il route string (es. "collection/ID/folder/ID2").
//
// Gestiamo entrambi i casi con _onFolderRoute: B da g:hierarchy.route, A dal
// wrap di HierarchyWidget.initialize più sotto (in A g:hierarchy.route non scatta).
//
// Route format: "collection/{id}/folder/{folderId}" o "folder/{id}/folder/{folderId}"
let _mountInFlight = false;
let _pendingFolderId = null;  // ultima cartella chiesta durante un montaggio in corso

// Riferimento al pannello batch attualmente montato (serve a smontarlo
// correttamente: è una View Backbone, non solo del DOM da rimuovere).
let _batchPanel = null;

function _removeSessionPanel() {
    $('.g-diadema-panel[data-diadema-mode="session"]').remove();
}

function _removeBatchPanel() {
    if (_batchPanel) {
        _batchPanel.remove();     // ferma anche il polling del monitor
        _batchPanel = null;
    }
    $('.g-diadema-panel[data-diadema-mode="batch"]').remove();
}

function _onFolderRoute({ route }) {
    const match = (route || '').match(/folder\/([a-f0-9]{24})$/);
    if (!match) {
        // fuori da una cartella: se un montaggio è in volo, lo si annulla a fine catena
        if (_mountInFlight) _pendingFolderId = 'none';
        _removeSessionPanel();
        _removeBatchPanel();
        return;
    }
    const folderId = match[1];

    // Una catena alla volta (l'evento scatta a volte due volte di fila); una navigazione arrivata
    // nel frattempo non si perde: si rifà il montaggio per l'ultima cartella a fine catena.
    if (_mountInFlight) {
        _pendingFolderId = folderId;
        return;
    }
    _mountInFlight = true;
    _pendingFolderId = null;

    // Risale la gerarchia fino a ses-XX (o sub-XX senza sessioni),
    // poi verifica che la sessione contenga davvero almeno un item NIfTI
    // (il nome cartella da solo non basta: una ses-XX vuota o senza dati
    // BIDS non deve mostrare il pannello, altrimenti "Run" appare senza
    // nulla su cui girare).
    let cfg;
    uiConfig()
        .then((c) => { cfg = c; return _findSessionAncestor(folderId); })
        .then(({ sessionId, sessionName }) => {
            if (!sessionId) {
                // Non siamo in una sessione: può essere una radice batch
                // (dataset root o sub-XX). I due pannelli sono mutuamente
                // esclusivi.
                _removeSessionPanel();
                return _tryMountBatchPanel(folderId, cfg);
            }
            _removeBatchPanel();
            return DiademaPanel._folderHasNiftiItems(sessionId)
                .then(hasNifti => {
                    const existing = $('.g-diadema-panel[data-diadema-mode="session"]');
                    const mode = modeFor(cfg, 'session');
                    if (hasNifti && mode !== 'hidden') {
                        if (existing.data('diadema-id') === sessionId) return;
                        existing.remove();
                        const $panel = DiademaPanel.mountPanelByIdAndName(sessionId, sessionName);
                        if (!cfg.canLaunch) {
                            $panel.find('.g-diadema-actions, .g-diadema-advanced-panel').remove();
                            $panel.find('.g-diadema-header small')
                                .text('Running tools is restricted to users enabled by the administrator');
                        }
                        if (mode === 'collapsed') makeCollapsible($panel);
                    } else {
                        existing.remove();
                    }
                });
        })
        .catch(() => {})
        .then(() => {
            _mountInFlight = false;
            const next = _pendingFolderId;
            _pendingFolderId = null;
            if (next === 'none') {
                _removeSessionPanel();
                _removeBatchPanel();
            } else if (next && next !== folderId) {
                _onFolderRoute({ route: `folder/${next}` });
            }
        });
}

events.on('g:hierarchy.route', _onFolderRoute);

// Caso A (URL diretta, reload, link condiviso): al primo caricamento HierarchyWidget
// usa setCurrentModel(..., {setRoute: false}) e g:hierarchy.route non scatta.
// _routing è false nei widget dei dialog (scelta cartella): lì niente pannello.
wrap(HierarchyWidget, 'initialize', function (initialize, settings) {
    initialize.call(this, settings);
    if (this._routing && this.parentModel && this.parentModel.resourceName === 'folder') {
        _onFolderRoute({ route: `folder/${this.parentModel.id}` });
    }
});

/**
 * Monta il pannello batch se la cartella è una radice valida:
 *   - una cartella sub-XX, oppure
 *   - la radice di un dataset BIDS (contiene dataset_description.json).
 * In caso contrario rimuove un eventuale pannello batch precedente.
 */
function _tryMountBatchPanel(folderId, cfg) {
    let level = 'dataset';
    return restRequest({ method: 'GET', url: `folder/${folderId}` })
        .then(folder => {
            const name = folder.name || '';
            const isSubject = /^sub-[a-zA-Z0-9]+$/i.test(name);
            if (isSubject) {
                level = 'subject';
                return { folder, mount: modeFor(cfg, level) !== 'hidden' };
            }

            // Radice dataset: la si riconosce da dataset_description.json.
            return restRequest({
                method: 'GET',
                url: 'item',
                data: { folderId, name: 'dataset_description.json', limit: 1 },
                error: null,
            }).then(items => ({
                folder, mount: (items || []).length > 0 && modeFor(cfg, level) !== 'hidden',
            }))
              .catch(() => ({ folder, mount: false }));
        })
        .then(({ folder, mount }) => {
            const existing = $('.g-diadema-panel[data-diadema-mode="batch"]');
            if (!mount) {
                _removeBatchPanel();
                return;
            }
            // Già montato sulla stessa cartella: non rifare la scansione.
            if (_batchPanel && existing.data('diadema-id') === folder._id) return;
            _removeBatchPanel();
            _mountBatchPanel(folder, cfg, modeFor(cfg, level));
        })
        .catch(() => { _removeBatchPanel(); });
}

function _mountBatchPanel(folder, cfg, mode) {
    const $anchor = $('.g-hierarchy-widget').first();
    if (!$anchor.length) return;

    _batchPanel = new BatchPanel({
        parentView: null,
        rootFolderId: folder._id,
        rootFolderName: folder.name || '',
        canLaunch: cfg.canLaunch,
    });
    $anchor.before(_batchPanel.$el);
    _batchPanel.render();
    _batchPanel.$el.children('.panel-heading').append(
        `<a class="pull-right" href="#bids_hive/cohort/${folder._id}">Cohort view</a>`);
    if (mode === 'collapsed') makeCollapsible(_batchPanel.$el);
}

/**
 * Cerca l'unità di lancio risalendo la gerarchia BIDS (cartella corrente e max `levels` parent):
 * la prima ses-XX, oppure la sub-XX se il server la dichiara unità (soggetto senza sessioni).
 * Ritorna Promise<{ sessionId, sessionName }> o Promise<{ sessionId: null }>.
 */
function _findSessionAncestor(folderId, levels = 3) {
    const none = { sessionId: null, sessionName: null };
    function checkFolder(id, remaining) {
        return restRequest({ method: 'GET', url: `folder/${id}` })
            .then(function (folder) {
                const name = folder.name || '';
                const found = { sessionId: folder._id, sessionName: name };
                if (DiademaPanel._isSessionFolderName(name)) return found;
                if (/^sub-[a-zA-Z0-9]+$/i.test(name)) {
                    // la regola sta nel server: non si duplica qui
                    return restRequest({ method: 'GET', url: `bids_hive/session/${folder._id}/files`, error: null })
                        .then((data) => (data.unit ? found : none));
                }
                if (remaining <= 0 || folder.parentCollection !== 'folder' || !folder.parentId) return none;
                return checkFolder(folder.parentId, remaining - 1);
            });
    }
    return checkFolder(folderId, levels).catch(() => none);
}

// voci di menu per coorte e QC (servono un utente: ricerca e revisione non sono anonime)
wrap(GlobalNavView, 'render', function (render) {
    render.call(this);
    if (getCurrentUser()) {
        this.$('.g-global-nav').append(`<li class="g-global-nav-li">
            <a class="g-nav-link" g-target="bids_hive/cohort" g-name="Cohort" href="#bids_hive/cohort">
            <i class="icon-search"></i><span>Cohort</span></a></li>`);
        this.$('.g-global-nav').append(`<li class="g-global-nav-li">
            <a class="g-nav-link" g-target="bids_hive/qc" g-name="QC" href="#bids_hive/qc">
            <i class="icon-ok"></i><span>QC (alpha)</span></a></li>`);
    }
    return this;
});

// ── 2. Registra il widget con nifti_viewer ─────────────────────────────────────

function _registerWidget(registry) {
    registry.register({
        id: 'diadema_results',
        title: 'BIDS Hive',
        component: DiademaResultsWidget,
        priority: 15,
        shouldRender: (item) => {
            // qualunque tool con risultati sull'item, anche quelli descritti solo dal manifest
            return Object.values(item.get('diadema') || {}).some((t) => t && t.results !== undefined);
        },
    });
    console.log('[bids_hive] Widget registered with nifti_viewer');
}

// La sorgente della revisione QC: il viewer legge casi ed esiti da qui, senza REST propria
function _registerReviewSource(registry) {
    registry.registerReviewSource(reviewSource);
}

// Caso A: nifti_viewer già caricato
const _existingRegistry = window.GirderPlugins?.NiftiWidgetRegistry;
if (window.GirderPlugins?._niftiWidgetRegistryReady && _existingRegistry) {
    _registerWidget(_existingRegistry);
    _registerReviewSource(_existingRegistry);
} else {
    // Caso B: nifti_viewer caricato dopo questo plugin
    events.on('nifti_viewer:widgets:register', ({ registry }) => {
        _registerWidget(registry);
        _registerReviewSource(registry);
    });
}

console.log('[bids_hive] Web client loaded');
