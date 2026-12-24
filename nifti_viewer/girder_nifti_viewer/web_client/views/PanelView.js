/**
 * Un pannello della vista affiancata: un canvas NiiVue con i suoi strati (visibili, colormap, window/level,
 * opacita'). Il cursore e la vista globale li coordina PanelGridView. Ogni pannello ha il proprio selettore di
 * soggetto/sessione, che serve solo a scegliere da dove aggiungere un volume: non sposta gli strati gia' presenti.
 */
import $ from 'jquery';
import View from '@girder/core/views/View';
import { Niivue } from '@niivue/niivue';

import { findCandidates, loadLayer, sessionCandidates } from '../models/layerSources';
import {
    COLORMAPS, MAX_LAYERS, addVolumes, asLabel16, bidsEntities, segmentationKind, sharedCopy,
} from '../utils/layers';
import {
    applyStack, bindCanvasInput, cursorText, newLayer, perLayerOutline, presentLabels,
} from '../utils/render';
import { MAX_PANEL_LAYERS } from '../utils/panels';
import SubjectPicker from './SubjectPicker';
import PanelViewTemplate from '../templates/panelView.pug';
import PanelLayersTemplate from '../templates/panelLayers.pug';

const PanelView = View.extend({
    events: {
        'click .g-panel-close': function () {
            this.grid.closePanel(this);
        },
        'click .g-add': function () {
            const id = this.$('.g-candidates').val();
            if (id) {
                this._add(id);
            }
        },
        'change .g-visible': function (e) {
            this._layerOf(e).visible = e.currentTarget.checked;
            this._refresh();
        },
        'input .g-opacity': function (e) {
            this._layerOf(e).opacity = Number(e.currentTarget.value);
            this._refresh();
        },
        'change .g-outline': function (e) {
            this._layerOf(e).outline = e.currentTarget.checked;
            this._refresh();
        },
        'change .g-colormap': function (e) {
            this._layerOf(e).colormap = e.currentTarget.value;
            this._refresh();
        },
        'change .g-window, .g-level': function (e) {
            const layer = this._layerOf(e);
            const key = e.currentTarget.classList.contains('g-window') ? 'window' : 'level';
            const value = Number(e.currentTarget.value);
            if (Number.isFinite(value) && (key === 'level' || value > 0)) {
                layer[key] = value;
                this._refresh();
            }
        },
        'click .g-remove': function (e) {
            this._remove(this._indexOf(e));
        },
    },

    initialize: function ({ grid }) {
        this.grid = grid;
        this.layers = []; // dall'alto in basso, come LayerView: l'ultimo e' la base
        this.dataset = null; // risultato di findCandidates / scelta del soggetto: root BIDS e derivatives
        this.session = null; // {sub, ses} del selettore: da dove si elencano i volumi da aggiungere
        this.candidates = [];
        this.picker = null;
        this.render();
    },

    render: function () {
        this.$el.html(PanelViewTemplate());
        const canvas = this.$('canvas')[0];
        canvas.addEventListener('contextmenu', (e) => e.preventDefault());
        this.nv = new Niivue({
            backColor: [0, 0, 0, 1],
            isRadiologicalConvention: true,
            crosshairWidth: 1,
            // come LayerView: rotella = fette, tasto destro = pan
            dragMode: 0,
            mouseEventConfig: { rightButton: 3 },
            logging: false,
            sliceType: this.grid.view,
            multiplanarLayout: 2,
            // niente 3D nel riquadro di ogni pannello: con quattro pannelli il rendering costa troppo (vedi report)
            multiplanarShowRender: 0,
            fontColor: [1, 0.9, 0.2, 1],
            fontMinPx: 18,
            onLocationChange: ({ mm }) => this.grid.onCursor(this, mm),
        });
        this.nv.attachToCanvas(canvas);
        bindCanvasInput(this.nv, canvas.parentElement, {
            step: (move) => {
                this.nv.moveCrosshairInVox(...move);
                this.nv.drawScene();
            },
            // V cambia la vista di tutti i pannelli: il 3D sta solo nella vista singola, quindi il ciclo e' sulle quattro piane
            key: (code) => {
                if (code === 'KeyV') {
                    this.grid.setView((this.grid.view + 1) % 4);
                }
            },
            // doppio clic: come il pulsante della griglia (il contrasto non si azzera)
            dblClick: (plane) => {
                if ([0, 1, 2, 3].includes(plane)) {
                    this.grid.setView(plane);
                }
            },
        });
        this.outlineOk = perLayerOutline(this.nv);
        this._renderLayers();
        return this;
    },

    /** Geometria della base (per riportare il cursore), o null se il pannello e' vuoto. */
    geometry: function () {
        const base = this.bottomUp().at(0);
        return base ? { affine: base.volume.hdr.affine, dims: base.volume.hdr.dims } : null;
    },

    /** Nome, soggetto e sessione della base: servono a scegliere il modo del cursore (cursorMode). */
    identity: function () {
        const base = this.bottomUp().at(0);
        return { name: base.name, ...bidsEntities([base.name, ...base.context.chain.map((c) => c.name)]) };
    },

    bottomUp: function () {
        return [...this.layers].reverse();
    },

    /**
     * Posizione corrente del mirino in mm (RAS), tre numeri in un array normale: frac2mm torna un Float32Array a
     * quattro valori (omogenee), e i suoi map restano typed array (l'URL ne uscirebbe sporco).
     */
    currentMm: function () {
        return Array.from(this.nv.frac2mm(this.nv.scene.crosshairPos)).slice(0, 3);
    },

    /** Sposta il mirino al punto `mm` (senza avvisare il coordinatore). */
    setCursor: function (mm) {
        if (!this.layers.length || this._destroyed) {
            return;
        }
        const frac = this.nv.mm2frac(mm, 0, true);
        this.nv.scene.crosshairPos = [frac[0], frac[1], frac[2]];
        this.nv.drawScene();
        this.showCursor(mm);
    },

    showCursor: function (mm) {
        if (this.layers.length && !this._destroyed) {
            this.$('.g-panel-cursor').text(cursorText(this.layers, [mm[0], mm[1], mm[2]]));
        }
    },

    /**
     * Aggiunge gli strati caricati (`entries` = [[dati, salvato]], base per prima); i nuovi vanno sopra.
     * Ogni pannello ha una copia del volume (stesso array di voxel, stile proprio): vedi sharedCopy.
     */
    addLayers: function (entries) {
        if (this._destroyed) {
            return 0; // chiuso durante il caricamento: nv non c'e' piu'
        }
        const build = ([entry, saved]) => {
            const { volume, tsv, file } = entry;
            const kind = saved?.kind || (tsv !== null ? 'labels' : segmentationKind(file.name));
            // le etichette si convertono sulla copia: convertire la cache cambierebbe le immagini gia' copiate
            const copy = sharedCopy(volume);
            if (kind !== 'image') {
                asLabel16(copy);
                presentLabels(copy);
            }
            return newLayer({ ...entry, volume: copy }, !this.nv.volumes.length, saved);
        };
        const added = addVolumes(this.nv, entries, build, ([{ id }], e) => this.grid.loadFailed(id, e));
        this.layers.unshift(...added.reverse());
        this._renderLayers();
        this.applyAll();
        return added.length;
    },

    /** Stile, ordine e ridisegno dei volumi; il cursore resta dov'e'. */
    applyAll: function () {
        if (!this.layers.length || this._destroyed) {
            return;
        }
        applyStack(this.nv, this.bottomUp(), this.outlineOk);
        this.nv.drawScene();
        this.showCursor(this.currentMm());
    },

    /** Ridisegno al massimo una volta per fotogramma; poi l'URL segue la modifica. */
    _refresh: function () {
        this._frame = this._frame || requestAnimationFrame(() => {
            this._frame = 0;
            this.applyAll();
            this.grid.syncUrl();
        });
    },

    /** Soggetto e sessione iniziali: quelli della base, con i volumi della sua sessione. */
    initSession: async function () {
        try {
            const base = this.bottomUp().at(0);
            const dataset = await findCandidates(base.context);
            if (this._destroyed) {
                return;
            }
            const { sub, ses } = bidsEntities([base.name, ...base.context.chain.map((c) => c.name)]);
            this._useSession(dataset, { sub, ses }, dataset.candidates);
        } catch {
            if (!this._destroyed) {
                this._status('Could not list the other volumes of this session.');
            }
        }
    },

    /** Pannello vuoto: si parte dalla sessione di un pannello gia' caricato (stesso dataset BIDS). */
    adoptSession: async function (dataset, target) {
        try {
            const { candidates } = await sessionCandidates(dataset, target.sub, target.ses);
            if (!this._destroyed) {
                this._useSession(dataset, target, candidates);
            }
        } catch {
            if (!this._destroyed) {
                this._status('Could not list the volumes of this session.');
            }
        }
    },

    /** Imposta sessione e volumi scelti; con una root BIDS ricrea il selettore (il precedente ricorda il vecchio soggetto). */
    _useSession: function (dataset, target, candidates) {
        this.dataset = dataset;
        this.session = target;
        this.candidates = candidates;
        this._renderCandidates();
        this.picker?.destroy();
        const $slot = this.$('.g-panel-picker').empty();
        this.picker = null;
        if (dataset?.root && target?.sub) {
            this.picker = new SubjectPicker({
                el: $('<div>').appendTo($slot),
                root: dataset.root,
                current: target,
                keys: false, // P/N valgono solo per il viewer a pannello singolo: qui ci sono piu' selettori
                parentView: this,
                onSelect: (next) => this.adoptSession(dataset, next),
            });
        }
    },

    _add: async function (itemId) {
        if (this.layers.length >= MAX_LAYERS || this.grid.layerCount() >= MAX_PANEL_LAYERS
            || this.layers.some((l) => l.id === itemId)) {
            return;
        }
        const wasEmpty = !this.layers.length;
        this.$('.g-add').prop('disabled', true);
        this._status('Loading…');
        try {
            const data = await loadLayer(itemId);
            if (this._destroyed) {
                return;
            }
            this.addLayers([[data, undefined]]);
            this._status('');
            this.grid.changed(this, wasEmpty);
        } catch (e) {
            if (!this._destroyed) {
                this._status('');
                this.grid.loadFailed(itemId, e);
            }
        } finally {
            if (!this._destroyed) {
                this._renderCandidates();
            }
        }
    },

    /** Come in LayerView: l'ultimo strato non si toglie (il pannello resterebbe senza immagine). */
    _remove: function (index) {
        if (this.layers.length <= 1) {
            return;
        }
        const [layer] = this.layers.splice(index, 1);
        this.nv.removeVolume(layer.volume);
        this._renderLayers();
        this.applyAll();
        this.grid.changed(this, false);
    },

    _renderLayers: function () {
        this.$('.g-panel-title').text(this.layers.length ? this.bottomUp().at(0).name : 'Empty panel');
        this.$('.g-panel-path').text(this.layers.length ? this.bottomUp().at(0).path : '');
        this.$('.g-panel-layers').html(PanelLayersTemplate({ layers: this.layers, colormaps: COLORMAPS }));
        this._renderCandidates();
    },

    /** Volumi della sessione scelta che non sono gia' nel pannello, raggruppati per cartella. */
    _renderCandidates: function () {
        const $select = this.$('.g-candidates').empty();
        const loaded = new Set(this.layers.map((l) => l.id));
        // le label (segmentazioni) non sono nei pannelli in questo primo giro: si aggiungono dal viewer singolo
        const list = this.candidates.filter((x) => !loaded.has(x.id) && segmentationKind(x.name) === 'image');
        // percorso relativo alla radice del dataset: la lista e' piatta, con mri/T1.mgz non basta a distinguere
        for (const c of list) {
            $('<option>').val(c.id).text(`${c.path}/${c.name}`).appendTo($select);
        }
        const full = this.layers.length >= MAX_LAYERS || this.grid.layerCount() >= MAX_PANEL_LAYERS;
        const none = full || !list.length;
        if (none) {
            let text = 'No other volume available';
            if (full) {
                text = 'Limit of layers reached';
            } else if (!this.session) {
                text = 'Choose a subject first';
            }
            $select.html($('<option value="">').text(text));
        }
        $select.add(this.$('.g-add')).prop('disabled', none);
    },

    _status: function (text) {
        this.$('.g-panel-status').text(text);
    },

    _indexOf: function (e) {
        return Number($(e.currentTarget).closest('.g-panel-layer').data('index'));
    },

    _layerOf: function (e) {
        return this.layers[this._indexOf(e)];
    },

    destroy: function () {
        this._destroyed = true;
        cancelAnimationFrame(this._frame);
        this.picker?.destroy();
        if (this.nv) {
            this.nv.cleanup();
            this.nv.gl?.getExtension('WEBGL_lose_context')?.loseContext();
            this.nv = null;
        }
        View.prototype.destroy.apply(this, arguments);
    },
});

export default PanelView;
