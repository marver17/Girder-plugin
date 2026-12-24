/**
 * Vista affiancata: da 1 a 4 pannelli (PanelView), ciascuno con i propri strati. Le immagini si aprono dal dialogo
 * "Open image" (O): in un nuovo pannello, o sovrapposte al pannello attivo. Il cursore si condivide in mm quando
 * i pannelli sono dello stesso soggetto (o dello stesso `space-`), altrimenti per frazione del volume con un avviso.
 * `view=` e `at=` sono globali; i pannelli stanno nell'URL come `panels=` (vedi utils/panels.js).
 */
import $ from 'jquery';
import View from '@girder/core/views/View';
import router from '@girder/core/router';

import { NIFTI_CONFIG } from '../constants/NiftiConfig';
import { loadLayer } from '../models/layerSources';
import {
    MAX_LAYERS, compareRoute, loadFailedText, shortcutKey,
} from '../utils/layers';
import {
    MAX_PANELS, MAX_PANEL_LAYERS, cursorMode, cursorTargets, panelsRoute,
} from '../utils/panels';
import { takeNotice } from '../utils/notice';
import PanelView from './PanelView';
import OpenImageDialog from './OpenImageDialog';
import PanelGridTemplate from '../templates/panelGrid.pug';
import '../stylesheets/panelGrid.styl';

// tre numeri per l'URL, arrotondati: vale anche per un Float32Array (che `map` lascerebbe tale)
const round2 = (mm) => Array.from(mm, (v) => Number(v.toFixed(2))).slice(0, 3);

const PanelGridView = View.extend({
    events: {
        'click .g-view': function (e) {
            this.setView(Number(e.currentTarget.dataset.view));
        },
        'change .g-crosshair': function (e) {
            this.panels.forEach((p) => p.nv?.setCrosshairWidth(e.currentTarget.checked ? 1 : 0));
        },
        'change .g-smooth': function (e) {
            this.panels.forEach((p) => {
                p.nv?.setInterpolation(!e.currentTarget.checked);
                p.nv?.drawScene();
            });
        },
        'click .g-open-image': function () {
            this._openImage();
        },
        'click .g-single': function () {
            this._single();
        },
    },

    /** `specs` da panelsFromParams ({items, layers}); `view` e `at` da parseViewState. */
    initialize: function ({ specs, view, at }) {
        this.specs = specs;
        // il 3D sta solo nella vista singola: un link con view=4 torna alla vista a quattro riquadri
        this.view = view === undefined || view === null || view === 4 ? NIFTI_CONFIG.SLICE_TYPES.multiplanar : view;
        this.at = at;
        this.panels = [];
        this.active = null; // pannello su cui agisce "Overlay": quello toccato per ultimo, altrimenti il primo caricato
        this._keepUrl = false; // un pannello non caricato: il link non si riscrive
        this._syncing = false; // il cursore di un pannello sposta gli altri: non si rimbalza
        this._keys = (e) => {
            if (shortcutKey(e) === 'o' && !$('.modal.in').length) {
                this._openImage();
            }
        };
        document.addEventListener('keydown', this._keys, true);
        this.render();
    },

    render: function () {
        this.$el.html(PanelGridTemplate());
        this.setView(this.view);
        this._open();
        return this;
    },

    /** Pannelli dal link, poi caricamento in parallelo. Senza pannelli si apre dal viewer di un item. */
    _open: async function () {
        const notice = takeNotice();
        if (!this.specs.length) {
            this._status('No item to display: open this page from an item viewer.');
            this._changed();
            return;
        }
        const panels = this.specs.map(() => this._newPanel());
        const loaded = await Promise.all(this.specs.map((spec) => Promise.all(spec.items.map((id) => this._fetch(id)))));
        if (this._destroyed) {
            return;
        }
        this._keepUrl = loaded.some((list) => list.includes(null));
        panels.forEach((panel, i) => {
            const entries = loaded[i].map((data, j) => [data, this.specs[i].layers[j]]).filter(([data]) => data);
            if (entries.length) {
                panel.addLayers(entries);
            }
        });
        await Promise.all(panels.filter((p) => p.layers.length).map((p) => p.initSession()));
        if (this._destroyed) {
            return;
        }
        // un pannello senza immagini dice perche' (il messaggio di caricamento, se c'e'), non "loading ..."
        for (const p of panels.filter((q) => !q.layers.length)) {
            p.setEmptyText(this._failed || 'Empty panel');
        }
        const first = this.panels.find((p) => p.layers.length);
        if (first) {
            if (this.at) {
                first.setCursor(this.at);
            }
            this._sync(first, first.currentMm()); // i pannelli partono dallo stesso punto
        }
        this._ready = true;
        this._changed();
        this._writeUrl();
        this._status([notice, this._failed].filter(Boolean).join(' '));
    },

    /** Riquadro nuovo nella griglia (il contenitore e' il `g-panel-slot`). */
    _newPanel: function () {
        const $slot = $('<div class="g-panel-slot">').appendTo(this.$('.g-panels-grid'));
        const panel = new PanelView({ el: $slot, grid: this, parentView: this });
        this.panels.push(panel);
        // il pannello nuovo prende le opzioni della barra (come LayerView: interpolazione attiva = non "nearest")
        panel.nv.setCrosshairWidth(this.$('.g-crosshair').prop('checked') ? 1 : 0);
        panel.nv.setInterpolation(!this.$('.g-smooth').prop('checked'));
        this._layout();
        return panel;
    },

    /** "New panel": un pannello nuovo con l'immagine, nella stessa sessione (dataset) del pannello `source`. */
    _addNewPanel: async function (itemId, source) {
        if (this.panels.length >= MAX_PANELS || this.layerCount() >= MAX_PANEL_LAYERS) {
            return;
        }
        const panel = this._newPanel();
        Object.assign(panel, { dataset: source.dataset, session: source.session, candidates: source.candidates });
        const added = await panel.addItem(itemId);
        if (this._destroyed) {
            return;
        }
        if (added) {
            this.setActive(panel);
        } else {
            this.closePanel(panel);
        }
    },

    /** Il dialogo "Open image" sul pannello attivo: soggetto e sessione della sua immagine. */
    _openImage: function () {
        const source = this._active();
        // prima che il contesto (dataset e volumi della sessione) sia pronto il dialogo mentirebbe: si attende
        if (this._destroyed || !source || !this._ready) {
            return;
        }
        const index = this.panels.indexOf(source) + 1;
        const { sub, ses } = source.identity();
        let overlayBlocked = null;
        if (source.layers.length >= MAX_LAYERS) {
            overlayBlocked = `Limit of ${MAX_LAYERS} layers in one panel reached.`;
        } else if (this.layerCount() >= MAX_PANEL_LAYERS) {
            overlayBlocked = `Limit of ${MAX_PANEL_LAYERS} layers in the side-by-side view reached.`;
        }
        new OpenImageDialog({
            el: $('#g-dialog-container'),
            parentView: this,
            dataset: source.dataset || null,
            current: { sub, ses },
            candidates: source.candidates,
            loaded: source.layers.map((l) => l.id),
            overlayLabel: `Overlay on panel ${index}`,
            overlayBlocked,
            newBlocked: this._newBlocked(),
            onOpen: (action, id) => (action === 'new' ? this._addNewPanel(id, source) : source.addItem(id)),
        }).render();
    },

    /** Perche' "New panel" non si puo' fare (limite di pannelli o di strati), o null. */
    _newBlocked: function () {
        if (this.panels.length >= MAX_PANELS) {
            return `Limit of ${MAX_PANELS} panels reached.`;
        }
        if (this.layerCount() >= MAX_PANEL_LAYERS) {
            return `Limit of ${MAX_PANEL_LAYERS} layers in the side-by-side view reached.`;
        }
        return null;
    },

    /** Pannello toccato: diventa quello su cui agisce "Overlay". */
    setActive: function (panel) {
        this.active = panel;
        this._layout();
    },

    /** Il pannello attivo se ha immagini, altrimenti il primo caricato; null se nessuno ne ha. */
    _active: function () {
        if (this.active && this.panels.includes(this.active) && this.active.layers.length) {
            return this.active;
        }
        return this.panels.find((p) => p.layers.length) || null;
    },

    closePanel: function (panel) {
        // un pannello gia' chiuso (es. dalla X mentre caricava) non deve togliere quello di indice -1
        if (this.panels.length <= 1 || !this.panels.includes(panel)) {
            return;
        }
        if (this.active === panel) {
            this.active = null;
        }
        this.panels.splice(this.panels.indexOf(panel), 1);
        panel.destroy();
        panel.$el.remove();
        this._layout();
        this._changed();
    },

    /** Dal pannello: il primo strato aggiunto a un pannello vuoto si allinea agli altri; poi URL e avvisi. */
    changed: function (panel, wasEmpty) {
        if (wasEmpty) {
            const ref = this.panels.find((p) => p !== panel && p.layers.length);
            if (ref) {
                this._sync(ref, ref.currentMm());
            }
        }
        this._changed();
    },

    /** Il cursore di un pannello e' stato spostato dall'utente: si riporta sugli altri. */
    onCursor: function (source, mm) {
        // prima della fine dell'apertura il cursore dei pannelli e' quello di default: non deve spostare gli altri
        if (!this._ready || this._syncing || this._destroyed) {
            return;
        }
        this._sync(source, Array.from(mm).slice(0, 3)); // NiiVue puo' dare quattro valori (omogenee)
    },

    /** Modo del cursore e avviso (o null), sui pannelli caricati. */
    _cursor: function () {
        return cursorMode(this.panels.filter((p) => p.layers.length).map((p) => p.identity()));
    },

    /** Riporta il cursore di `source` (a `mm`) sugli altri pannelli, secondo il modo. */
    _sync: function (source, mm) {
        source.showCursor(mm);
        this._syncing = true;
        try {
            const bases = this.panels.map((p) => p.geometry());
            const targets = cursorTargets(this._cursor().mode, this.panels.indexOf(source), mm, bases);
            this.panels.forEach((p, i) => {
                if (targets[i]) {
                    p.setCursor(targets[i]);
                }
            });
        } finally {
            this._syncing = false;
        }
        this.syncUrl();
    },

    /** Vista globale: si applica a tutti i pannelli (il cursore non si sposta). */
    setView: function (view) {
        this.view = view;
        this.$('.g-view').removeClass('active').filter(`[data-view="${view}"]`).addClass('active');
        this._syncing = true;
        try {
            this.panels.forEach((p) => p.nv?.setSliceType(view));
        } finally {
            this._syncing = false;
        }
        this.syncUrl();
    },

    layerCount: function () {
        return this.panels.reduce((n, p) => n + p.layers.length, 0);
    },

    /** Dopo ogni cambio di pannelli: avvisi, pulsanti e URL. */
    _changed: function () {
        this._layout();
        const $warnings = this.$('.g-panels-warnings').empty();
        const { warning } = this._cursor();
        if (warning) {
            $('<div class="alert alert-warning">').text(warning).appendTo($warnings);
        }
        if (this._keepUrl) {
            $('<div class="alert alert-warning">')
                .text('This link has a layer you cannot open: changes are not saved in the URL.')
                .appendTo($warnings);
        }
        const filled = this.panels.some((p) => p.layers.length);
        this.$('.g-open-image').prop('disabled', !this._active());
        this.$('.g-single').prop('disabled', !filled);
        this.syncUrl();
    },

    /**
     * Numero di pannelli nella griglia (per la larghezza), numero e pulsante di chiusura (solo se ce n'e' piu' di
     * uno), pannello attivo evidenziato.
     */
    _layout: function () {
        this.$('.g-panels-grid').attr('data-count', this.panels.length);
        const active = this._active();
        this.panels.forEach((p, i) => {
            p.$('.g-panel-number').text(`Panel ${i + 1}`);
            p.$('.g-panel-close').toggle(this.panels.length > 1);
            p.setActive(p === active);
        });
    },

    /** URL condivisibile; ritardato, come in LayerView. */
    syncUrl: function () {
        clearTimeout(this._urlTimer);
        if (!this._ready) {
            return;
        }
        this._urlTimer = setTimeout(() => this._writeUrl(), 300);
    },

    _writeUrl: function () {
        clearTimeout(this._urlTimer);
        if (!this._ready || this._keepUrl || this._destroyed) {
            return;
        }
        const filled = this.panels.filter((p) => p.layers.length);
        // senza pannelli caricati (es. l'ultimo chiuso) il link non deve riaprire quello chiuso: resta vuoto
        const state = {
            view: this.view,
            at: filled.length ? round2(filled[0].currentMm()) : null,
        };
        router.navigate(panelsRoute(filled.map((p) => ({
            items: p.bottomUp().map((l) => l.id),
            layers: p.bottomUp(),
        })), state), { replace: true });
    },

    /** Vista singola con gli strati del primo pannello; "Indietro" torna alla vista affiancata. */
    _single: function () {
        const first = this.panels.find((p) => p.layers.length);
        if (!first) {
            return;
        }
        this._writeUrl();
        const bottomUp = first.bottomUp();
        router.navigate(compareRoute(bottomUp.map((l) => l.id), {
            view: this.view,
            at: round2(first.currentMm()),
            layers: bottomUp,
        }), { trigger: true });
    },

    /** Carica un item per la griglia; null (con avviso) se non si carica. */
    _fetch: async function (itemId) {
        try {
            return await loadLayer(itemId);
        } catch (e) {
            if (!this._destroyed) {
                this.loadFailed(itemId, e);
            }
            return null;
        }
    },

    loadFailed: function (itemId, e) {
        console.debug(`[nifti_viewer] item ${itemId}: panel layer not loaded (${e.status || e.name})`);
        this._failed = loadFailedText(e);
        this._status(this._failed);
    },

    _status: function (text) {
        this.$('.g-panels-status').text(text);
    },

    destroy: function () {
        this._destroyed = true;
        clearTimeout(this._urlTimer);
        document.removeEventListener('keydown', this._keys, true);
        this.panels.forEach((p) => p.destroy());
        this.panels = [];
        View.prototype.destroy.apply(this, arguments);
    },
});

export default PanelGridView;
