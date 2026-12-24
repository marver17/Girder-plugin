/**
 * Vista affiancata: da 2 a 4 pannelli (PanelView), ciascuno con i propri strati. Il cursore si condivide in mm quando
 * i pannelli sono dello stesso soggetto (o dello stesso `space-`), altrimenti per frazione del volume con un avviso.
 * `view=` e `at=` sono globali; i pannelli stanno nell'URL come `panels=` (vedi utils/panels.js).
 */
import $ from 'jquery';
import View from '@girder/core/views/View';
import router from '@girder/core/router';

import { NIFTI_CONFIG } from '../constants/NiftiConfig';
import { loadLayer } from '../models/layerSources';
import { compareRoute } from '../utils/layers';
import {
    MAX_PANELS, cursorMode, cursorTargets, panelsRoute,
} from '../utils/panels';
import PanelView from './PanelView';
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
        'click .g-add-panel': function () {
            this._addPanel();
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
        this._keepUrl = false; // un pannello non caricato: il link non si riscrive
        this._syncing = false; // il cursore di un pannello sposta gli altri: non si rimbalza
        this.render();
    },

    render: function () {
        this.$el.html(PanelGridTemplate());
        this.setView(this.view);
        this._open();
        return this;
    },

    /** Pannelli dal link, poi caricamento in parallelo; sempre almeno due pannelli (il secondo vuoto non va nell'URL). */
    _open: async function () {
        if (!this.specs.length) {
            this._status('No item to display: open this page from an item viewer.');
            this._newPanel();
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
        while (this.panels.length < 2) {
            this._newPanel();
        }
        const ref = this._reference();
        if (ref) {
            for (const p of this.panels.filter((q) => !q.layers.length)) {
                p.adoptSession(ref.dataset, ref.session);
            }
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
        if (this._failed) {
            this._status(this._failed);
        }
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

    /** Un pannello vuoto dalla sessione di un pannello caricato (stesso dataset BIDS). */
    _addPanel: function () {
        const ref = this._reference();
        if (!ref || this.panels.length >= MAX_PANELS) {
            return;
        }
        this._newPanel().adoptSession(ref.dataset, ref.session);
        this._changed();
    },

    closePanel: function (panel) {
        if (this.panels.length <= 1) {
            return;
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

    /** Un pannello caricato dal quale si parte per il soggetto e la sessione dei pannelli vuoti. */
    _reference: function () {
        const p = this.panels.find((q) => q.layers.length && q.dataset?.root && q.session?.sub);
        return p ? { dataset: p.dataset, session: p.session } : null;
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
        this.$('.g-add-panel').prop('disabled', !this._reference() || this.panels.length >= MAX_PANELS);
        this.$('.g-single').prop('disabled', !filled);
        this.syncUrl();
    },

    /** Numero di pannelli nella griglia (per la larghezza) e pulsanti di chiusura solo se ce n'e' piu' di uno. */
    _layout: function () {
        this.$('.g-panels-grid').attr('data-count', this.panels.length);
        for (const p of this.panels) {
            p.$('.g-panel-close').toggle(this.panels.length > 1);
        }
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
        const reason = [401, 403].includes(e.status) ? 'access denied'
            : e.responseJSON?.message || e.message || 'request failed';
        this._failed = `Could not load a layer (${reason}).`;
        this._status(this._failed);
    },

    _status: function (text) {
        this.$('.g-panels-status').text(text);
    },

    destroy: function () {
        this._destroyed = true;
        clearTimeout(this._urlTimer);
        this.panels.forEach((p) => p.destroy());
        this.panels = [];
        View.prototype.destroy.apply(this, arguments);
    },
});

export default PanelGridView;
