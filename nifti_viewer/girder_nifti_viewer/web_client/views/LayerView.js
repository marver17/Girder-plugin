import $ from 'jquery';
import View from '@girder/core/views/View';
import router from '@girder/core/router';
import { Niivue } from '@niivue/niivue';

import FreeSurferColorLUT from '../constants/FreeSurferColorLUT.json';
import { NIFTI_CONFIG } from '../constants/NiftiConfig';
import { loadVolume } from '../models/volumeCache';
import { findCandidates, itemContext, sidecarText, volumeFile } from '../models/layerSources';
import {
    COLORMAPS, KINDS, MAX_LAYERS, boundingBox, boxesOverlap, buildLabelLut, compareRoute, fileVoxel,
    freesurferPreset, keyStep, moveLayer, parseDsegTsv, parseTriple, round4, segmentationKind, sidecarTsvName,
    voxelToMm, voxelValue,
} from '../utils/layers';
import LayerViewTemplate from '../templates/layerView.pug';
import LayerListTemplate from '../templates/layerList.pug';
import '../stylesheets/layerView.styl';

const freesurferTable = new Map(FreeSurferColorLUT.map(([id, name, r, g, b]) => [id, { name, rgb: [r, g, b] }]));

/** Valori interi presenti in un volume di etichette (calcolati una volta per volume). */
function presentLabels(volume) {
    if (!volume.presentLabels) {
        const slope = volume.hdr.scl_slope || 1;
        const inter = volume.hdr.scl_inter || 0;
        const values = new Set();
        for (const raw of volume.img) {
            values.add(Math.round(raw * slope + inter));
        }
        volume.presentLabels = [...values];
    }
    return volume.presentLabels;
}

/**
 * Viewer a strati: `layers[0]` e' lo strato in cima, l'ultimo e' la base (griglia di riferimento).
 * NiiVue riallinea gli altri volumi sulla base con l'affine di ciascuno.
 */
const LayerView = View.extend({
    events: {
        'click .g-view': function (e) {
            this.$('.g-view').removeClass('active');
            e.currentTarget.classList.add('active');
            this.nv.setSliceType(Number(e.currentTarget.dataset.view));
            this._syncUrl();
        },
        'click .g-zoom': function (e) {
            const factor = Number(e.currentTarget.dataset.zoom);
            const pan = this.nv.scene.pan2Dxyzmm;
            this.nv.scene.pan2Dxyzmm = factor ? [pan[0], pan[1], pan[2], pan[3] * factor] : [0, 0, 0, 1];
            this.nv.drawScene();
        },
        'change .g-outline': function (e) {
            this._layerOf(e).outline = e.currentTarget.checked;
            this._refresh();
        },
        'submit .g-goto': function (e) {
            e.preventDefault();
            this._goTo(parseTriple(this.$('.g-goto-value').val()), this.$('.g-goto-unit').val());
        },
        'click .g-add': function () {
            const id = this.$('.g-candidates').val();
            if (id) {
                this._addLayer(id);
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
        'change .g-kind': function (e) {
            this._layerOf(e).kind = e.currentTarget.value;
            this._renderList();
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
        'click .g-up': function (e) {
            this._reorder(e, -1);
        },
        'click .g-down': function (e) {
            this._reorder(e, 1);
        },
        'click .g-remove': function (e) {
            const [layer] = this.layers.splice(this._indexOf(e), 1);
            this.nv.removeVolume(layer.volume);
            this._update();
        },
    },

    initialize: function (settings) {
        this.itemIds = settings.itemIds;
        this.viewState = settings.viewState;
        this.layers = [];
        this.candidates = [];
        this.nv = null;
        this.render();
    },

    render: function () {
        this.$el.html(LayerViewTemplate());
        this.nv = new Niivue({
            backColor: [0, 0, 0, 1],
            isRadiologicalConvention: true,
            crosshairWidth: 1,
            // rotella = scorri le fette (con dragMode pan farebbe zoom); tasto destro = pan
            dragMode: 0,
            mouseEventConfig: { rightButton: 3 },
            logging: false,
            sliceType: NIFTI_CONFIG.SLICE_TYPES.multiplanar,
            // griglia 2x2 come ITK-SNAP: tre piani col cursore condiviso + 3D (MULTIPLANAR_TYPE.GRID, SHOW_RENDER.ALWAYS)
            multiplanarLayout: 2,
            multiplanarShowRender: 1,
            // lettere di orientamento ben leggibili
            fontColor: [1, 0.9, 0.2, 1],
            fontMinPx: 18,
            onLocationChange: (location) => this._showCursor(location),
        });
        const canvas = this.$('canvas')[0];
        canvas.addEventListener('contextmenu', (e) => e.preventDefault());
        this.nv.attachToCanvas(canvas);
        this._perLayerOutline();
        this._bindInput(canvas);
        this._open();
        return this;
    },

    _open: async function () {
        if (!this.itemIds.length) {
            this._status('No item to display: open this page from an item viewer.');
            return;
        }
        const start = performance.now();
        this._status('Loading…');
        // il primo item e' la base: gli altri vanno sopra, nell'ordine dell'URL
        for (const [index, id] of this.itemIds.entries()) {
            if (this._destroyed) {
                return;
            }
            await this._addLayer(id, this.viewState.layers[index]);
        }
        if (this._destroyed) {
            return;
        }
        if (!this.layers.length) {
            this._searched = true;
            this._renderCandidates();
            return;
        }
        this._restoreView();
        if (this._failed) {
            this._status(this._failed);
        }
        console.debug(`[nifti_viewer] ${this.layers.length} layer(s) opened in ${Math.round(performance.now() - start)} ms`);
        try {
            this.candidates = await findCandidates(this.layers[this.layers.length - 1].context);
        } catch (e) {
            this._status('Could not list the other volumes of this session.');
        }
        this._searched = true;
        if (!this._destroyed) {
            this._renderCandidates();
        }
    },

    /** Vista e cursore dell'URL; da qui in poi l'URL segue le modifiche. */
    _restoreView: function () {
        const { view, at } = this.viewState;
        if (view !== null) {
            this.$(`.g-view[data-view="${view}"]`).trigger('click');
        }
        if (at) {
            this._goTo(at, 'mm');
        }
        this._ready = true;
        this._syncUrl();
    },

    _addLayer: async function (itemId, saved) {
        if (this._destroyed || this.layers.length >= MAX_LAYERS || this.layers.some((l) => l.id === itemId)) {
            return;
        }
        this.$('.g-add').prop('disabled', true);
        this._status('Loading…');
        try {
            const context = await itemContext(itemId);
            const file = await volumeFile(itemId);
            if (!file) {
                throw new Error('no NIfTI/MGZ file in the item');
            }
            const volume = await loadVolume(file);
            // nomi ed etichette dal tsv solo per le segmentazioni BIDS (`*_dseg`): una richiesta in meno per gli altri
            const tsv = /_dseg\./.test(file.name)
                ? await sidecarText(context.item.folderId, sidecarTsvName(file.name)).catch(() => null) : null;
            if (this._destroyed) {
                return;
            }
            const kind = tsv !== null ? 'labels' : segmentationKind(file.name);
            const isBase = !this.layers.length;
            const preset = freesurferPreset(file.name, isBase);
            const layer = {
                id: itemId,
                context,
                volume,
                name: context.item.name,
                path: context.chain.slice(0, 3).map((c) => c.name).reverse().join('/'),
                table: tsv ? parseDsegTsv(tsv) : null,
                kind,
                visible: true,
                opacity: isBase ? 1 : kind === 'image' ? 0.5 : 0.6,
                colormap: 'gray',
                window: volume.robust_max - volume.robust_min || 1, // volume costante
                level: (volume.robust_max + volume.robust_min) / 2,
                outline: false,
                ...preset,
                ...saved,
            };
            layer.window = round4(layer.window);
            layer.level = round4(layer.level);
            this.layers.unshift(layer);
            this.nv.addVolume(volume);
            this._status('');
            this._update();
        } catch (e) {
            console.debug(`[nifti_viewer] item ${itemId}: layer not loaded (${e.status || e.name})`);
            const reason = [401, 403].includes(e.status) ? 'access denied'
                : e.responseJSON?.message || e.message || 'request failed';
            this._failed = `Could not load a layer (${reason}).`;
            this._status(this._failed);
        }
        this._renderCandidates();
    },

    /** Dopo ogni cambio dell'insieme o dell'ordine degli strati. */
    _update: function () {
        this._renderList();
        this._renderCandidates();
        this._refresh();
        this._warnOverlap();
        this.nv.createOnLocationChange();
    },

    /** URL condivisibile: id e soli parametri di visualizzazione. Ritardato: il cursore cambia di continuo. */
    _syncUrl: function () {
        clearTimeout(this._urlTimer);
        if (!this._ready || !this.layers.length) {
            return;
        }
        this._urlTimer = setTimeout(() => {
            const bottomUp = [...this.layers].reverse();
            router.navigate(compareRoute(bottomUp.map((l) => l.id), {
                view: this.nv.opts.sliceType,
                at: this._mm?.map((v) => Number(v.toFixed(2))),
                layers: bottomUp,
            }), { replace: true });
        }, 300);
    },

    /** NiiVue ha un solo `atlasOutline`: lo si imposta strato per strato mentre lo disegna. */
    _perLayerOutline: function () {
        const nv = this.nv;
        // shortcut: aggancia un metodo interno di niivue (verificato su 0.65); se sparisce, niente contorno
        if (typeof nv.refreshLayers !== 'function') {
            this._outlineUnsupported = true;
            return;
        }
        const refreshLayers = nv.refreshLayers.bind(nv);
        nv.refreshLayers = (volume, index) => {
            // il valore e' l'alpha del bordo: segue l'opacita', cosi' uno strato nascosto sparisce
            nv.opts.atlasOutline = volume.outline ? volume.opacity : 0;
            return refreshLayers(volume, index);
        };
    },

    /** Tastiera sulle fette e trascinamento per window/level, intercettati prima di NiiVue. */
    _bindInput: function (canvas) {
        const stage = canvas.parentElement;
        const capture = (type, handler) => stage.addEventListener(type, handler, true);
        capture('mousemove', (e) => {
            this._pointer = [e.offsetX, e.offsetY];
        });
        capture('keydown', (e) => {
            if (e.key === 'Tab' || e.ctrlKey || e.metaKey || e.altKey) {
                return;
            }
            // le scorciatoie di NiiVue cambierebbero vista e rotella senza aggiornare i controlli
            e.stopPropagation();
            const step = keyStep(e.code, this._plane());
            if (step) {
                e.preventDefault();
                this.nv.moveCrosshairInVox(...step);
                this.nv.drawScene();
            }
        });
        capture('keyup', (e) => e.stopPropagation());
        capture('mousedown', (e) => {
            canvas.focus({ preventScroll: true });
            const base = this.layers[this.layers.length - 1];
            if (!base || base.kind !== 'image' || !(e.button === 1 || (e.button === 0 && e.shiftKey))) {
                return;
            }
            e.preventDefault();
            e.stopPropagation();
            // proporzionale alla finestra iniziale: la modalita' windowing di NiiVue va a passi di 1 unita'
            const start = { x: e.clientX, y: e.clientY, window: base.window, level: base.level };
            const move = (m) => {
                base.window = round4(start.window * Math.exp((m.clientX - start.x) / 200));
                base.level = round4(start.level + (start.window * (m.clientY - start.y)) / 300);
                this._refresh();
            };
            const up = () => {
                window.removeEventListener('mousemove', move);
                this._stopDrag = null;
                this._renderList();
            };
            window.addEventListener('mousemove', move);
            window.addEventListener('mouseup', up, { once: true });
            this._stopDrag = () => window.removeEventListener('mousemove', move);
        });
    },

    /** Piano su cui agiscono i tasti: la vista singola, o il riquadro sotto il puntatore. */
    _plane: function () {
        const type = this.nv.opts.sliceType;
        if (type < 3) {
            return type;
        }
        const [x, y] = this._pointer || [-1, -1];
        const tile = this.nv.tileIndex(x * this.nv.uiData.dpr, y * this.nv.uiData.dpr);
        const plane = this.nv.screenSlices[tile]?.axCorSag;
        return plane >= 0 && plane < 3 ? plane : 0;
    },

    _goTo: function (values, unit) {
        const base = this.layers[this.layers.length - 1];
        if (!values || !base) {
            this._status('Enter three numbers, e.g. "10 -20 5".');
            return;
        }
        const mm = unit === 'voxel' ? voxelToMm(base.volume.hdr.affine, values) : values;
        const frac = this.nv.mm2frac(mm, 0, true);
        if (![0, 1, 2].every((i) => frac[i] >= 0 && frac[i] <= 1)) {
            this._status('That point is outside the base volume.');
            return;
        }
        this._status('');
        this.nv.scene.crosshairPos = [frac[0], frac[1], frac[2]];
        this.nv.drawScene();
        this.nv.createOnLocationChange();
    },

    /** Riporta lo stato degli strati nei volumi NiiVue. */
    _refresh: function () {
        const bottomUp = [...this.layers].reverse();
        if (!bottomUp.length) {
            return;
        }
        bottomUp.forEach((layer, index) => {
            const { volume } = layer;
            if (layer.kind === 'image') {
                volume.colormapLabel = null;
                volume.hdr.intent_code = 0;
                volume._colormap = layer.colormap; // il setter ricalcolerebbe window/level
                volume.cal_min = layer.level - layer.window / 2;
                volume.cal_max = layer.level + layer.window / 2;
            } else {
                const table = layer.table || (layer.kind === 'freesurfer' ? freesurferTable : null);
                layer.lut = buildLabelLut(presentLabels(volume), table);
                if (layer.outline && !this._outlineUnsupported) {
                    layer.lut.A.fill(0); // niivue disegna comunque il bordo: resta il solo contorno
                }
                volume.setColormapLabel(layer.lut);
                volume.hdr.intent_code = 1002; // NIFTI_INTENT_LABEL: abilita il contorno
                volume.outline = layer.outline;
            }
            volume.opacity = layer.visible ? layer.opacity : 0;
            if (this.nv.volumes[index] !== volume) {
                this.nv.volumes.splice(this.nv.volumes.indexOf(volume), 1);
                this.nv.volumes.splice(index, 0, volume);
            }
        });
        this.nv.back = this.nv.volumes[0];
        this.nv.overlays = this.nv.volumes.slice(1);
        this.nv.updateGLVolume();
        this.$('.g-nifti-layers-disclaimer').toggle(
            this.layers.some((l) => l.kind !== 'image' || l.context.isDerivative));
        this._syncUrl();
    },

    _reorder: function (e, delta) {
        this.layers = moveLayer(this.layers, this._indexOf(e), delta);
        this._update();
    },

    _warnOverlap: function () {
        const box = (l) => boundingBox(l.volume.hdr.affine, l.volume.hdr.dims);
        const base = this.layers[this.layers.length - 1];
        const apart = base ? this.layers.filter((l) => !boxesOverlap(box(base), box(l))) : [];
        const $warnings = this.$('.g-nifti-layers-warnings').empty();
        for (const layer of apart) {
            $('<div class="alert alert-danger">')
                .text(`"${layer.name}" does not overlap the base volume in space: check the affines.`)
                .appendTo($warnings);
        }
    },

    _showCursor: function ({ mm }) {
        const base = this.layers[this.layers.length - 1];
        if (!base) {
            return;
        }
        const xyz = [mm[0], mm[1], mm[2]];
        this._mm = xyz;
        const voxelOf = (layer) => fileVoxel(layer.volume.hdr.affine, xyz);
        const lines = [`mm (RAS) ${xyz.map((v) => v.toFixed(1)).join(', ')}   base voxel ${voxelOf(base).join(', ')}`];
        for (const layer of this.layers.filter((l) => l.visible)) {
            const { img, hdr } = layer.volume;
            let value = voxelValue(img, hdr.dims, voxelOf(layer), hdr.scl_slope, hdr.scl_inter);
            if (value === null) {
                value = 'outside';
            } else if (layer.kind !== 'image') {
                const label = Math.round(value);
                value = `${label} ${layer.lut?.names.get(label) || ''}`;
            } else {
                value = Number(value.toFixed(3));
            }
            lines.push(`${layer.name}: ${value}`);
        }
        this.$('.g-nifti-layers-cursor').text(lines.join('\n'));
        this._syncUrl();
    },

    _renderList: function () {
        this.$('.g-layer-list').html(LayerListTemplate({ layers: this.layers, kinds: KINDS, colormaps: COLORMAPS }));
        this.$('.g-outline').prop('disabled', !!this._outlineUnsupported);
    },

    _renderCandidates: function () {
        const full = this.layers.length >= MAX_LAYERS;
        if (!full && !this._searched) {
            return; // ricerca in corso: resta "Searching volumes…"
        }
        const $select = this.$('.g-candidates').empty();
        const loaded = new Set(this.layers.map((l) => l.id));
        const groups = new Map();
        for (const c of this.candidates.filter((x) => !loaded.has(x.id))) {
            if (!groups.has(c.path)) {
                groups.set(c.path, $('<optgroup>').attr('label', c.path).appendTo($select));
            }
            $('<option>').val(c.id).text(c.name).appendTo(groups.get(c.path));
        }
        const none = full || !groups.size;
        if (none) {
            $select.html($('<option value="">').text(
                full ? `Limit of ${MAX_LAYERS} layers reached` : 'No other volume available'));
        }
        $select.add(this.$('.g-add')).prop('disabled', none);
    },

    _status: function (text) {
        this.$('.g-nifti-layers-status').text(text);
    },

    _indexOf: function (e) {
        return Number($(e.currentTarget).closest('.g-layer').data('index'));
    },

    _layerOf: function (e) {
        return this.layers[this._indexOf(e)];
    },

    destroy: function () {
        this._destroyed = true;
        clearTimeout(this._urlTimer); // un navigate in ritardo riscriverebbe l'URL della pagina successiva
        this._stopDrag?.();
        if (this.nv) {
            this.nv.cleanup();
            this.nv.gl?.getExtension('WEBGL_lose_context')?.loseContext();
            this.nv = null;
        }
        View.prototype.destroy.apply(this, arguments);
    },
});

export default LayerView;
