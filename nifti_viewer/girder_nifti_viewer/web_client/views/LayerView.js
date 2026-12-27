import $ from 'jquery';
import View from '@girder/core/views/View';
import events from '@girder/core/events';
import router from '@girder/core/router';
import { Niivue, NVMesh } from '@niivue/niivue';
import BrowserWidget from '@girder/core/views/widgets/BrowserWidget';

import { NIFTI_CONFIG } from '../constants/NiftiConfig';
import { loadSurfaceBytes } from '../models/volumeCache';
import {
    findCandidates, itemText, loadLayer, sessionCandidates, surfaceFile,
} from '../models/layerSources';
import {
    MAX_LEGEND_LABELS, displayRgb, hiddenExcept, legendEntries, legendFileName, legendTsv, matchesQuery,
    nearestLabelVoxel, parseLut, labelCentroidVoxel,
} from '../utils/labels.js';
import {
    COLORMAPS, KINDS, MAX_LAYERS, VOLUME_RE, bidsEntities, boundingBox, boxesOverlap, compareRoute,
    isSoftwareRenderer, moveLayer, parseTriple, relPath,
    loadFailedText, remapLayers, round4, sharedSpace, shortcutKey, skippedNotice, surfacesForUrl, switchLayers,
    addVolumes, asLabel16, layerViewState, segmentationKind, sharedCopy, voxelToMm,
} from '../utils/layers';
import { coalesceDraws } from '../utils/drawing';
import { addNotice, carryNotice, removeNotice, takeNotice } from '../utils/notice';
import { orientationLabelsSaved, saveOrientationLabels } from '../utils/orientation';
import {
    applyStack, bindCanvasInput, cursorText, freesurferTable, labelInfo, newLayer, perLayerOutline,
} from '../utils/render';
import {
    MAX_PANELS, MAX_PANEL_LAYERS, cursorMode, cursorTargets, linkedPans, nextFrame, panelsRoute, pickerPane, sharedFromPan, zoomPan,
} from '../utils/panels';
import {
    SURFACE_COLORS, assertSurfaceSize, canShowSurfaces, centerRas, hideFooterCras, isAxisAligned, readSurfaceHeader,
    surfaceFolderOf, surfacePlan, surfacesOfBase,
} from '../utils/surfaces';
import SubjectPicker from './SubjectPicker';
import OpenImageDialog from './OpenImageDialog';
import LayerViewTemplate from '../templates/layerView.pug';
import LayerListTemplate from '../templates/layerList.pug';
import PanelViewTemplate from '../templates/panelView.pug';
import '../stylesheets/layerView.styl';

/** Nome del renderer WebGL (con SwiftShader o llvmpipe non c'e' accelerazione). */
function rendererName(gl) {
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    return gl.getParameter(ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER);
}

// Strati richiesti che la sessione a video non ha: id degli item mostrati -> {missing, label}. Contengono nomi
// di file, quindi restano in memoria e mai nell'URL: ricaricando la pagina si perdono.
const remembered = new Map();
events.on('g:login', () => remembered.clear());

const bottomUpOf = (pane) => [...pane.layers].reverse();
const itemsKey = (lists) => lists.filter((l) => l.length).map((l) => l.map((x) => x.id).join()).join('|');
const entitiesOf = (l) => bidsEntities([l.name, ...l.context.chain.map((c) => c.name)]);
// numeri arrotondati per l'URL: vale anche per un Float32Array (che `map` lascerebbe tale)
const round2 = (mm) => mm && Array.from(mm, (v) => Number(v.toFixed(2))).slice(0, 3);

/** Nome, soggetto e sessione della base di un pannello (per il cursore); un pannello svuotato da P/N li ricorda. */
function identity(pane) {
    const base = pane.layers[pane.layers.length - 1];
    return base ? { name: base.name, ...entitiesOf(base) } : pane.slot;
}

const AXIAL_NOTICE = 'Showing the axial plane with 3 or more panels: choose "4 views" to see all planes.';

/**
 * Viewer a strati con 1-4 pannelli. Ogni pannello (`this.panes`) ha il suo NiiVue, i suoi strati e le sue superfici;
 * la colonna di controlli agisce su quello attivo, a cui puntano `this.nv`, `this.layers`, `this.surfaces`...
 * (vedi PANE_FIELDS). In un pannello `layers[0]` e' lo strato in cima, l'ultimo e' la base (griglia di riferimento):
 * NiiVue riallinea gli altri volumi sulla base con l'affine di ciascuno. Cursore, scala, zoom e pan sono collegati.
 */
const LayerView = View.extend({
    events: {
        'click .g-view': function (e) {
            this.$('.g-view').removeClass('active');
            e.currentTarget.classList.add('active');
            this._setView(Number(e.currentTarget.dataset.view));
            this._hideAxialNotice(); // la vista scelta a mano rende superato l'avviso
        },
        'click .g-zoom': function (e) {
            const factor = Number(e.currentTarget.dataset.zoom);
            if (!factor) {
                this.shared = { zoom: 1, offset: [0, 0, 0] };
                this._link();
                return;
            }
            // la geometria si legge prima di toccare il pan: vale per l'ultimo disegno
            this._capture(this.active, zoomPan(this.nv.scene.pan2Dxyzmm, factor, this.nv.frac2mm(this.nv.scene.crosshairPos)));
        },
        'change .g-crosshair': function (e) {
            this.panes.forEach((p) => p.nv.setCrosshairWidth(e.currentTarget.checked ? 1 : 0));
        },
        'change .g-orient': function (e) {
            saveOrientationLabels(e.currentTarget.checked);
            this.panes.forEach((p) => {
                p.nv.opts.isOrientationTextVisible = e.currentTarget.checked;
                p.nv.drawScene();
            });
        },
        'change .g-smooth': function (e) {
            this.panes.forEach((p) => {
                p.nv.setInterpolation(!e.currentTarget.checked);
                p.nv.drawScene();
            });
        },
        'change .g-render': function (e) {
            this.nv.opts.multiplanarShowRender = e.currentTarget.checked ? 1 : 0; // SHOW_RENDER.ALWAYS / NEVER
            this.nv.drawScene();
            this._scheduleLink(); // il riquadro 3D in piu' o in meno cambia la scala
        },
        'click .g-panel-title': function (e) {
            this._setActive(this._paneAt(e));
        },
        'click .g-panel-close': function (e) {
            this._closePane(this._paneAt(e));
        },
        'change .g-frame': function (e) {
            const layer = this._layerOf(e);
            const frame = Math.round(Number(e.currentTarget.value));
            layer.frame = Math.min(Math.max(frame || 1, 1), layer.volume.nFrame4D) - 1;
            this._cancelIsolation(layer); // l'isolamento vale per le etichette del frame di prima
            this._renderList();
            this._refresh();
        },
        'click .g-collapse': function (e) {
            const layer = this._layerOf(e);
            layer.collapsed = !layer.collapsed;
            this._renderList();
        },
        'change .g-outline': function (e) {
            this._layerOf(e).outline = e.currentTarget.checked;
            this._refresh();
        },
        'submit .g-goto': function (e) {
            e.preventDefault();
            this._goTo(parseTriple(this.$('.g-goto-value').val()), this.$('.g-goto-unit').val());
        },
        'click .g-open-image': function () {
            this._openImage();
        },
        'click .g-choose-image': function () {
            this._chooseImage();
        },
        'change .g-surface': function (e) {
            const surface = (this.surfaces || []).find((s) => s.id === e.currentTarget.dataset.id);
            if (surface) {
                surface.visible = e.currentTarget.checked;
                this.active.surfacesChosen = true;
                this._applySurfaces(this.active);
                this._syncUrl();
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
            const layer = this._layerOf(e);
            layer.kind = e.currentTarget.value;
            this._resetLegend(layer);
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
            this.nv.removeVolume(layer.shown);
            this._update();
        },
        'click .g-legend-toggle': function (e) {
            const layer = this._layerOf(e);
            layer.legendOpen = !layer.legendOpen;
            this._renderList();
            this._layerEl(layer).find('.g-legend-toggle').trigger('focus'); // il ridisegno non fa perdere il focus
        },
        'input .g-legend-search': function (e) {
            const layer = this._layerOf(e);
            layer.legendQuery = e.currentTarget.value;
            this._syncLegend(layer);
        },
        'click .g-legend-vis': function (e) {
            const layer = this._layerOf(e);
            const label = this._labelOf(e);
            if (layer.hidden.has(label)) {
                layer.hidden.delete(label);
            } else {
                layer.hidden.add(label);
            }
            this._legendChanged(layer);
        },
        'click .g-legend-name': function (e) {
            this._isolate(this._layerOf(e), this._labelOf(e));
        },
        'click .g-legend-all': function (e) {
            this._legendBulk(this._layerOf(e), 'show');
        },
        'click .g-legend-showall': function (e) {
            this._legendShowAll(this._layerOf(e));
        },
        'click .g-legend-none': function (e) {
            this._legendBulk(this._layerOf(e), 'hide');
        },
        'click .g-legend-only': function (e) {
            this._legendBulk(this._layerOf(e), 'only');
        },
        'click .g-legend-export': function (e) {
            this._exportLegend(this._layerOf(e));
        },
        'click .g-lut-choose': function (e) {
            this._chooseLut(this._layerOf(e));
        },
        'click .g-lut-reset': function (e) {
            const layer = this._layerOf(e);
            Object.assign(layer, { table: layer.defaultTable, lutItemId: undefined, lutName: null, lutError: null, lutNote: null });
            this._resetLegend(layer);
            this._update();
            this._syncUrl();
        },
    },

    initialize: function (settings) {
        this.itemIds = settings.itemIds;
        this.viewState = settings.viewState;
        // strati di ogni pannello, dal basso in alto: `panels=` nell'URL, altrimenti `items=` e un pannello solo
        this.specs = settings.panels || [{ items: this.itemIds, layers: this.viewState.layers }];
        this.view = this.viewState.view ?? NIFTI_CONFIG.SLICE_TYPES.multiplanar;
        this.shared = { zoom: 1, offset: [0, 0, 0] }; // zoom e pan comuni ai pannelli (vedi linkedPans)
        this.panes = [];
        this.active = null;
        this.notices = [];
        this.render();
    },

    render: function () {
        this.$el.html(LayerViewTemplate());
        this.$('.g-orient').prop('checked', orientationLabelsSaved());
        this.memory = remembered.get(this.specs.map((p) => p.items.join()).join('|')) || { panes: [], label: '' };
        // gli avvisi della navigazione (strati mancanti, soggetti saltati) stanno sulla stessa riga
        const lost = this.memory.panes.flatMap((p) => p.missing);
        if (lost.length) {
            this._notify(`Not available for ${this.memory.label}: ${lost.map((m) => m.name).join(', ')}`);
        }
        const carried = takeNotice();
        if (carried) {
            this._notify(carried);
        }
        this.active = this._newPane();
        this._software = isSoftwareRenderer(rendererName(this.nv.gl));
        this.$('.g-nifti-layers-software').toggle(this._software);
        this._keys = (e) => this._shortcut(e);
        document.addEventListener('keydown', this._keys, true);
        this._open();
        return this;
    },

    /** Pannello nuovo (vuoto) in coda alla griglia, con le opzioni della barra. */
    _newPane: function () {
        const $el = $(PanelViewTemplate()).appendTo(this.$('.g-panels-grid'));
        const pane = {
            $el,
            layers: [], // dall'alto in basso: l'ultimo e' la base
            surfaces: null, // superfici della sessione, da findCandidates: stato di ciascuna
            surfaceErrors: new Map(), // id -> messaggio, per le superfici che non si caricano
            surfacesChosen: false,
            dataset: null, // root BIDS e derivatives
            candidates: [], // volumi della sessione della base (per il dialogo)
            slot: {}, // {name, sub, ses} di un pannello svuotato da P/N
            missing: [], // strati che la sessione a video non ha: stanno sul pannello, non sulla sua posizione
            mm: null,
        };
        pane.nv = new Niivue({
            backColor: [0, 0, 0, 1],
            isRadiologicalConvention: true,
            crosshairWidth: this.$('.g-crosshair').prop('checked') ? 1 : 0,
            // lettere di orientamento nell'angolo, non a meta' dei bordi sopra l'anatomia
            isCornerOrientationText: true,
            isOrientationTextVisible: this.$('.g-orient').prop('checked'),
            // rotella = scorri le fette (con dragMode pan farebbe zoom); tasto destro = pan
            dragMode: 0,
            mouseEventConfig: { rightButton: 3 },
            logging: false,
            // testo del canvas finche' non c'e' un volume (al posto di "loading ...")
            loadingText: 'Open an image to start',
            sliceType: this.view,
            // griglia 2x2 come ITK-SNAP: tre piani col cursore condiviso + 3D (MULTIPLANAR_TYPE.GRID, SHOW_RENDER.ALWAYS)
            multiplanarLayout: 2,
            multiplanarShowRender: 1,
            // lettere di orientamento ben leggibili
            fontColor: [1, 0.9, 0.2, 1],
            fontMinPx: 18,
            onLocationChange: (location) => this._showCursor(pane, location),
        });
        this.panes.push(pane);
        this.$('.g-panels-grid').attr('data-count', this.panes.length); // prima dell'attach: il canvas ha gia' la sua misura
        const canvas = $el.find('canvas')[0];
        canvas.addEventListener('contextmenu', (e) => e.preventDefault());
        pane.nv.attachToCanvas(canvas);
        pane.stopDraws = coalesceDraws(pane.nv); // rotazione del 3D fluida (#77)
        pane.nv.setInterpolation(!this.$('.g-smooth').prop('checked'));
        pane.outlineOk = perLayerOutline(pane.nv);
        this._surfaceShaders(pane);
        // il pannello toccato diventa quello attivo (prima che NiiVue possa fermare il clic)
        $el[0].addEventListener('pointerdown', (e) => {
            if (!$(e.target).closest('.g-panel-close').length) {
                this._setActive(pane);
            }
        }, true);
        canvas.addEventListener('focus', () => this._setActive(pane)); // anche da tastiera
        this._bindInput(pane, canvas);
        pane.resize = new ResizeObserver(() => this._scheduleLink());
        pane.resize.observe(canvas.parentElement);
        this._layout();
        return pane;
    },

    _destroyPane: function (pane) {
        pane.dead = true;
        cancelAnimationFrame(pane.frame);
        pane.stopDraws?.();
        pane.resize.disconnect();
        this._clearSurfaces(pane);
        pane.nv.cleanup();
        pane.nv.gl?.getExtension('WEBGL_lose_context')?.loseContext();
        pane.$el.remove();
    },

    _closePane: function (pane) {
        if (this.panes.length <= 1 || !this.panes.includes(pane)) {
            return;
        }
        this.panes.splice(this.panes.indexOf(pane), 1);
        this._destroyPane(pane);
        if (this.active === pane) {
            this.active = null;
            this._setActive(this.panes[0]);
        }
        if (this.panes.length < 3) {
            this._hideAxialNotice();
        }
        this._layout();
        this._warnOverlap();
        this._link();
        this._addPicker(); // se era l'ultimo pannello del soggetto attuale, P/N passa a uno rimasto
        this._syncUrl();
    },

    _paneAt: function (e) {
        const el = $(e.currentTarget).closest('.g-panel')[0];
        return this.panes.find((p) => p.$el[0] === el);
    },

    _paneOf: function (layer) {
        return this.panes.find((p) => p.layers.includes(layer)) || null;
    },

    /** Pannello su cui agisce la colonna di controlli. */
    _setActive: function (pane) {
        if (!pane || pane === this.active) {
            return;
        }
        this.active = pane;
        this._layout();
        this._renderList();
        this._renderSurfaces();
    },

    /** Numero di pannelli, intestazioni e pannello attivo; il 3D sta solo nella vista con un pannello. */
    _layout: function () {
        this._disclaimer();
        const many = this.panes.length > 1;
        this.$('.g-panels-grid').attr('data-count', this.panes.length);
        this.panes.forEach((p, i) => {
            const on = p === this.active;
            const base = p.layers[p.layers.length - 1];
            const name = `Panel ${i + 1} · ${base ? base.name : 'empty'}${many && on ? ' (active)' : ''}`;
            p.$el.toggleClass('g-panel-active', on);
            p.$el.find('canvas').attr('aria-label', `Volume viewer, panel ${i + 1}`);
            p.$el.find('.g-panel-close').attr('aria-label', `Close panel ${i + 1}`);
            p.$el.find('.g-panel-title').text(name).attr({ 'aria-pressed': String(on), title: base ? `${base.path}/${base.name}` : null });
            p.nv.opts.multiplanarShowRender = !many && this.$('.g-render').prop('checked') ? 1 : 0;
            if (on) {
                this.$('.g-active-title').text(name).toggle(many);
            }
        });
        this.$('.g-view[data-view="4"]').prop('disabled', many)
            .attr('title', many ? '3D is available with one panel: close the others' : null);
        this.$('.g-render').prop('disabled', many);
        if (many && this.view === 4) {
            this._setView(NIFTI_CONFIG.SLICE_TYPES.multiplanar);
        }
    },

    /** Una sola regola per il richiamo: c'e' almeno un'etichetta o un derivato fra gli strati a video. */
    _disclaimer: function () {
        this.$('.g-nifti-layers-disclaimer').toggle(this.panes.some((p) => p.layers.some(
            (l) => l.kind !== 'image' || l.context.isDerivative)));
    },

    /** Vista globale: si applica a tutti i pannelli (il cursore non si sposta). */
    _setView: function (view) {
        this.view = view;
        this.$('.g-view').removeClass('active').filter(`[data-view="${view}"]`).addClass('active');
        this.panes.forEach((p) => p.nv.setSliceType(view));
        this._scheduleLink();
        this._syncUrl();
    },

    /**
     * Geometria della base per la scala collegata: pixel per mm a zoom 1 (dall'ultimo disegno) e centro del campo di
     * vista, nelle mm del pan di NiiVue. Null per un pannello vuoto o non ancora disegnato.
     * shortcut: con volumi obliqui le mm del pan non sono quelle scanner, il centro comune e' approssimato.
     */
    _geometry: function (pane) {
        if (!pane.layers.length) {
            return null;
        }
        const { nv } = pane;
        const tile = nv.screenSlices.find((t) => t.axCorSag >= 0 && t.axCorSag < 3 && t.fovMM?.length);
        if (!tile) {
            return null;
        }
        const ppm = tile.leftTopWidthHeight[2] / Math.abs(tile.fovMM[0]) / nv.scene.pan2Dxyzmm[3];
        const { mnMM, mxMM } = nv.opts.isSliceMM ? nv.screenFieldOfViewExtendedMM(0) : nv.screenFieldOfViewExtendedVox(0);
        return ppm > 0 && Number.isFinite(ppm) ? { ppm, center: [0, 1, 2].map((i) => (mnMM[i] + mxMM[i]) / 2) } : null;
    },

    _mode: function () {
        return cursorMode(this.panes.filter((p) => p.layers.length).map(identity)).mode;
    },

    _scheduleLink: function () {
        this._cancelLink = this._cancelLink || nextFrame(() => this._link());
    },

    /** Stessa scala in mm, stesso zoom e stesso pan in tutti i pannelli (3D a parte). */
    _link: function () {
        this._cancelLink?.();
        this._cancelLink = null;
        if (this._destroyed) {
            return;
        }
        // la geometria si legge da un disegno aggiornato, alla misura attuale del riquadro: il ResizeObserver di
        // NiiVue puo' non essere ancora passato (e in una finestra nascosta non passa)
        this.panes.forEach(({ nv }) => {
            const { canvas, uiData } = nv;
            if (Math.abs(canvas.width - canvas.offsetWidth * uiData.dpr) > 1
                || Math.abs(canvas.height - canvas.offsetHeight * uiData.dpr) > 1) {
                nv.resizeListener();
            } else {
                nv.drawScene();
            }
        });
        const pans = linkedPans(this.panes.map((p) => this._geometry(p)), this.shared, this._mode());
        this.panes.forEach((p, i) => {
            if (pans[i]) {
                p.nv.scene.pan2Dxyzmm = pans[i];
                p.nv.drawScene();
            }
        });
    },

    /** L'utente ha cambiato zoom o pan di un pannello: diventa quello di tutti. */
    _capture: function (pane, pan = pane.nv.scene.pan2Dxyzmm) {
        const geoms = this.panes.map((p) => this._geometry(p));
        const index = this.panes.indexOf(pane);
        if (geoms[index]) {
            this.shared = sharedFromPan(geoms, index, Array.from(pan), this._mode());
            this._link();
        }
    },

    /** Riporta il cursore di `source` sugli altri pannelli: in mm, o per posizione relativa fra soggetti diversi. */
    _syncCursor: function (source) {
        this._syncing = true;
        try {
            cursorTargets(this._mode(), this.panes.indexOf(source), source.mm, this._bases()).forEach((mm, i) => {
                if (mm) {
                    this._moveCursor(this.panes[i], mm);
                }
            });
        } finally {
            this._syncing = false;
        }
    },

    _bases: function () {
        return this.panes.map((p) => {
            const base = p.layers[p.layers.length - 1];
            return base ? { affine: base.volume.hdr.affine, dims: base.volume.hdr.dims } : null;
        });
    },

    _moveCursor: function (pane, mm) {
        const frac = pane.nv.mm2frac(mm, 0, true);
        pane.nv.scene.crosshairPos = [frac[0], frac[1], frac[2]];
        pane.nv.drawScene();
        pane.nv.createOnLocationChange(); // aggiorna le letture
    },

    _open: async function () {
        // i pannelli svuotati da P/N non stanno nell'URL: la memoria dice dov'erano
        const queue = [...this.specs];
        const slots = this.memory.panes.length > queue.length
            ? this.memory.panes.map((p) => (p.empty ? { items: [], layers: [] } : queue.shift())).filter(Boolean)
            : queue;
        if (!slots.some((s) => s.items.length)) {
            // aperto dal menu, senza immagini: si sceglie un item fra quelli leggibili
            this._status('Choose an image to start.');
            this._setCanvasText(this.panes[0], 'Choose an image to start');
            this.$('.g-choose-image').show();
            this._chooseImage();
            return;
        }
        const start = performance.now();
        this._status('Loading…');
        const panes = slots.map((spec, i) => (i ? this._newPane() : this.panes[0]));
        if (this.viewState.view === null && panes.length > 2) {
            this.view = NIFTI_CONFIG.SLICE_TYPES.axial; // un link senza view=: vedi _planeForMany
            this._setView(this.view);
            this._notify(AXIAL_NOTICE);
        }
        panes.forEach((p, i) => {
            p.slot = this.memory.panes[i]?.slot || {};
            p.missing = this.memory.panes[i]?.missing || [];
            this._setCanvasText(p, slots[i].items.length ? 'Loading…' : 'No displayed volume for this subject');
        });
        // scaricati in parallelo; il primo item di un pannello e' la base: gli altri vanno sopra, nell'ordine dell'URL
        const loaded = await Promise.all(slots.map((spec) => Promise.all(spec.items.map((id) => this._fetch(id)))));
        if (this._destroyed) {
            return;
        }
        // un link con strati non caricati non si riscrive: resta ricaricabile quando si avra' l'accesso
        this._keepUrl = loaded.some((list) => list.includes(null));
        panes.forEach((pane, i) => {
            const entries = loaded[i].map((data, j) => [data, slots[i].layers[j]]).filter(([data]) => data);
            if (this._insert(entries, pane) < entries.length) {
                this._keepUrl = true;
            }
            if (slots[i].items.length && !pane.layers.length) {
                this._setCanvasText(pane, this._failed || 'Open an image to start');
            }
        });
        const filled = panes.filter((p) => p.layers.length);
        if (!filled.length) {
            return;
        }
        this._setActive(filled[0]);
        this._warnOverlap(); // ora si sa se l'URL va lasciato com'e'
        this._restoreView();
        for (const layer of filled.flatMap((p) => p.layers)) {
            if (layer.lutItemId) {
                this._loadLut(layer, layer.lutItemId);
            }
        }
        this._status(this._failed || '');
        console.debug(`[nifti_viewer] ${filled.length} panel(s) opened in ${Math.round(performance.now() - start)} ms`);
        await Promise.all(filled.map((p) => this._findSession(p)));
        if (this._destroyed) {
            return;
        }
        this.$('.g-open-image').prop('disabled', false); // le immagini da aprire si conoscono solo ora
        this._addPicker();
    },

    /** Volumi e superfici della sessione della base di un pannello. */
    _findSession: async function (pane) {
        let dataset = null;
        try {
            dataset = await findCandidates(pane.layers[pane.layers.length - 1].context);
        } catch {
            if (!this._destroyed) {
                this._status('Could not list the other volumes of this session.');
            }
        }
        if (this._destroyed || pane.dead) {
            return;
        }
        pane.candidates = dataset?.candidates || [];
        this._setSurfaces(pane, dataset);
    },

    /** Testo del canvas finche' non c'e' un volume: al posto di "loading ..." di NiiVue. */
    _setCanvasText: function (pane, text) {
        if (!this._destroyed && !pane.dead) {
            pane.nv.opts.loadingText = text;
            pane.nv.drawScene();
        }
    },

    /**
     * Finestra "Open image": si apre sul soggetto e la sessione del pannello attivo (se vuoto, del primo pieno) e
     * offre "New panel" (accanto) e "Overlay" (sovrapposta al pannello attivo).
     */
    _openImage: function () {
        const source = this.layers.length ? this.active : this.panes.find((p) => p.layers.length);
        if (this._destroyed || !source || this.$('.g-open-image').prop('disabled')) {
            return;
        }
        const target = this.active;
        const base = source.layers[source.layers.length - 1];
        const total = this.panes.reduce((n, p) => n + p.layers.length, 0);
        const full = total >= MAX_PANEL_LAYERS ? `Limit of ${MAX_PANEL_LAYERS} layers in the viewer reached.` : null;
        new OpenImageDialog({
            el: $('#g-dialog-container'),
            parentView: this,
            dataset: source.dataset,
            current: entitiesOf(base),
            candidates: source.candidates,
            loaded: target.layers.map((l) => l.id),
            overlayLabel: this.panes.length > 1 ? `Overlay on panel ${this.panes.indexOf(target) + 1}` : 'Overlay on this view',
            overlayBlocked: target.layers.length >= MAX_LAYERS ? `Limit of ${MAX_LAYERS} layers reached.` : full,
            newBlocked: this.panes.length >= MAX_PANELS ? `Limit of ${MAX_PANELS} panels reached.` : full,
            onOpen: (action, id) => (action === 'new' ? this._addPane(id) : this._addLayer(id, target)),
        }).render();
    },

    /** "New panel": un pannello accanto con l'immagine; se non si carica il pannello sparisce. */
    _addPane: async function (itemId) {
        if (this._destroyed || this.panes.length >= MAX_PANELS) {
            return;
        }
        const pane = this._newPane();
        this._setCanvasText(pane, 'Loading…');
        await this._addLayer(itemId, pane);
        if (this._destroyed || pane.dead) {
            return;
        }
        if (pane.layers.length) {
            this._planeForMany(); // solo se il terzo pannello si e' davvero aperto
            this._setActive(pane);
        } else {
            this._closePane(pane);
        }
    },

    /** Con 3 o 4 pannelli i quattro riquadri sono troppo piccoli: si passa al piano assiale (e lo si dice). */
    _planeForMany: function () {
        if (this.panes.length === 3 && this.view === NIFTI_CONFIG.SLICE_TYPES.multiplanar) {
            this._setView(NIFTI_CONFIG.SLICE_TYPES.axial);
            this._notify(AXIAL_NOTICE);
        }
    },

    /** Selettore soggetto/sessione: solo dentro un dataset BIDS. */
    _addPicker: function () {
        const index = pickerPane(this.panes.map((p) => ({ ...identity(p), root: p.dataset?.root?._id })),
            this.picker && { ...this.current, root: this.dataset.root._id });
        if (index === null) {
            return;
        }
        const { sub, ses } = identity(this.panes[index]);
        this.picker?.destroy();
        this.dataset = this.panes[index].dataset;
        this.current = { sub, ses };
        this.picker = new SubjectPicker({
            el: this.$('.g-subject-picker'),
            parentView: this,
            root: this.dataset.root,
            current: this.current,
            onSelect: (target, opts) => this._switchTo(target, opts),
        });
    },

    /**
     * Stessi strati nella sessione `target` ({sub, ses}) in tutti i pannelli del soggetto attuale: nuovo URL,
     * "Indietro" torna a quella di prima. I pannelli di altri soggetti o dataset restano. Ritorna false, senza cambiare
     * nulla, se nessun pannello ha qualcosa nel bersaglio (P/N passa oltre).
     */
    _switchTo: async function (target, { skipped = 0 } = {}) {
        const plan = this.panes.map((pane) => {
            const { sub, ses } = identity(pane);
            const moves = sub === this.current.sub && (!pane.dataset || pane.dataset.root?._id === this.dataset.root._id);
            // un pannello su un'altra sessione dello stesso soggetto tiene la sua: cambia solo il soggetto
            const to = moves ? { sub: target.sub, ses: ses === this.current.ses ? target.ses : ses } : null;
            return { pane, to: to && (to.sub !== sub || to.ses !== ses) ? to : null, from: { sub, ses } };
        });
        const sessions = await Promise.all(plan.map((p) => p.to && sessionCandidates(this.dataset, p.to.sub, p.to.ses)));
        if (this._destroyed) {
            return true; // fermo: il chiamante non deve cercare altro
        }
        let surfacesFound = false;
        const surfacesOn = [];
        const results = plan.map(({ pane, to, from }, i) => {
            const bottomUp = bottomUpOf(pane);
            const on = (pane.surfaces || []).filter((s) => s.visible);
            if (!to) {
                surfacesOn.push(...on.map((s) => s.id));
                return { kept: bottomUp.map((l) => ({ id: l.id, state: l })), missing: pane.missing, slot: pane.slot };
            }
            const { candidates, surfaces } = sessions[i];
            surfacesFound = surfacesFound || surfaces.length > 0;
            // le superfici accese restano se la nuova sessione ha lo stesso file (nome BIDS)
            surfacesOn.push(...remapLayers(on, from, to, surfaces).filter(Boolean));
            const present = bottomUp.map((l) => ({
                id: l.id, name: l.name, path: relPath(l.context.chain, this.dataset), state: layerViewState(l),
            }));
            const found = switchLayers(present, pane.missing, from, to, candidates);
            const newBase = candidates.find((c) => c.id === found.kept[0]?.id);
            return { ...found, moved: true, slot: { name: newBase?.name || bottomUp[0]?.name, ...to }, newBase };
        });
        if (!results.some((r) => r.moved && r.kept.length)) {
            return false;
        }
        const label = [target.sub, target.ses].filter(Boolean).join(' ');
        const first = results[0];
        const oldBase = this.panes[0].layers[this.panes[0].layers.length - 1];
        const state = {
            view: this.view,
            at: first.moved && first.newBase && oldBase && sharedSpace(oldBase.name, first.newBase.name)
                ? round2(this.panes[0].mm) : null,
            // solo una scelta (casella o link) passa al soggetto successivo: altrimenti li' valgono i default
            surfaces: surfacesForUrl({
                found: surfacesFound && this.panes.some((p) => p.surfacesChosen),
                visible: [...new Set(surfacesOn)],
                fromLink: undefined, // il link era di un altro soggetto
                software: this._software,
            }),
        };
        // window/level dipendono dal volume: si ricalcolano (i preset FreeSurfer tornano da soli)
        const shown = results.filter((r) => r.kept.length).map((r) => ({
            items: r.kept.map((k) => k.id), layers: r.kept.map((k) => k.state),
        }));
        const route = this.panes.length === 1
            ? compareRoute(shown[0].items, { ...state, layers: shown[0].layers })
            : panelsRoute(shown, state);
        remembered.set(itemsKey(results.map((r) => r.kept)), {
            label,
            panes: results.map((r) => ({ missing: r.missing, empty: !r.kept.length, slot: r.slot })),
        });
        this._writeUrl(); // la voce di cronologia che si lascia deve avere lo stato attuale
        this.panes.forEach((p) => this._clearSurfaces(p));
        const stay = plan.map((p, i) => (p.to || this.panes.length === 1 || identity(p.pane).sub === target.sub ? null : i + 1))
            .filter(Boolean);
        carryNotice([
            skipped ? skippedNotice(skipped) : null,
            stay.length ? `Panel ${stay.join(', ')} not changed (other subject or dataset).` : null,
        ].filter(Boolean).join(' ') || null);
        router.navigate(route, { trigger: true });
        return true;
    },

    /** `surfaces=` dell'URL: le superfici viste dopo la ricerca, altrimenti quelle del link (vedi surfacesForUrl). */
    _surfaceIds: function () {
        const all = this.panes.flatMap((p) => p.surfaces || []);
        return surfacesForUrl({
            found: !!all.length && this.panes.some((p) => p.surfacesChosen),
            visible: [...new Set(all.filter((s) => s.visible).map((s) => s.id))],
            fromLink: this.viewState.surfaces,
            software: this._software,
        });
    },

    /** Cartella della base nel dataset (es. `derivatives/freesurfer/sub-x/mri`), o null. */
    _baseFolder: function (pane) {
        const base = pane.layers[pane.layers.length - 1];
        return base && pane.dataset ? relPath(base.context.chain, pane.dataset) : null;
    },

    /** Superfici della cartella `<recon>/surf` della base: le sole che si accendono da sole. */
    _ownSurfaces: function (pane) {
        return surfacesOfBase(pane.surfaces || [], this._baseFolder(pane));
    },

    /**
     * Base allineata agli assi: la griglia dei voxel coincide col mondo. Su una base obliqua, con superfici accese, le
     * fette si disegnano nello spazio scanner (setSliceMM), dove stanno i vertici.
     */
    _baseAligned: function (pane) {
        const base = pane.layers[pane.layers.length - 1];
        return !!base && isAxisAligned(base.volume.hdr.affine);
    },

    /** Base su cui le superfici si accendono da sole: volume FreeSurfer allineato, nella sua cartella di soggetto. */
    _surfacesUsable: function (pane) {
        const base = pane.layers[pane.layers.length - 1];
        return !!base && canShowSurfaces(base.name, base.volume.hdr.affine) && surfaceFolderOf(this._baseFolder(pane)) !== null;
    },

    /** Stato di tutte le superfici della sessione. Accese se il link le elenca; altrimenti, con la GPU, quelle della base. */
    _setSurfaces: function (pane, dataset) {
        this._clearSurfaces(pane); // quelle di prima non resterebbero nell'elenco, quindi nemmeno spegnibili
        pane.dataset = dataset || null;
        const listed = this.viewState.surfaces;
        pane.surfacesChosen = !!listed;
        pane.surfaces = (dataset?.surfaces || []).map((s) => ({
            ...s,
            visible: !!listed?.includes(s.id),
            mesh: null,
            baseId: null,
            loading: false,
        }));
        this._applySurfaces(pane);
    },

    _renderSurfaces: function () {
        const pane = this.active;
        const all = pane.surfaces || [];
        const own = new Set(this._surfacesUsable(pane) ? this._ownSurfaces(pane).map((s) => s.id) : []);
        const aligned = this._baseAligned(pane);
        this.$('.g-nifti-surfaces').toggle(all.length > 0);
        const many = new Set(all.map((s) => s.path)).size > 1;
        const $list = this.$('.g-surface-list');
        const ids = new Set(all.map((s) => s.id));
        $list.children('label').filter((_, el) => !ids.has($(el).find('input').attr('data-id'))).remove();
        for (const s of all) {
            let $input = $list.find('input.g-surface').filter((_, el) => el.dataset.id === s.id);
            if (!$input.length) {
                const [r, g, b] = SURFACE_COLORS[s.name.split('.')[1]];
                const recon = s.path.replace(/\/surf$/, '').split('/').slice(-2).join('/');
                const $label = $('<label class="checkbox-inline">').attr('title', s.path)
                    .append($('<input class="g-surface" type="checkbox">').attr('data-id', s.id))
                    .append($('<span class="g-surface-swatch">').css('background', `rgb(${r}, ${g}, ${b})`))
                    .append($('<span>').text(many ? `${s.name} (${recon})` : s.name))
                    .appendTo($list);
                $input = $label.find('input');
            }
            $input.prop('checked', s.visible);
        }
        const notes = [...pane.surfaceErrors].filter(([id]) => ids.has(id)).map(([, text]) => text);
        const away = all.filter((s) => s.visible && !own.has(s.id));
        if (away.some((s) => s.hasCras !== false)) {
            notes.unshift('Positioned in scanner coordinates from the surface file, as in freeview: correct if the base '
                + 'is the recon-all input or registered to it.');
        }
        if (!aligned && all.some((s) => s.visible)) {
            notes.unshift('Oblique base: slices are drawn in scanner space while surfaces are shown.');
        }
        for (const s of away.filter((x) => x.hasCras === false)) {
            notes.push(`${s.name} has no scanner position (cras): open a FreeSurfer volume of its recon as base.`);
        }
        this.$('.g-surface-note').text(notes.join(' '));
    },

    /** Accende, spegne e carica le superfici accese. Senza cras il mesh dipende dalla base (c_ras): si ricarica. */
    _applySurfaces: function (pane) {
        const base = pane.layers[pane.layers.length - 1];
        // prima della ricerca (surfaces null) non c'e' nulla da fare: e il volume di base puo' non essere ancora impostato
        if (pane.dead || !base || !pane.surfaces) {
            return;
        }
        const own = new Set(this._surfacesUsable(pane) ? this._ownSurfaces(pane).map((s) => s.id) : []);
        for (const s of pane.surfaces) {
            if (!pane.surfacesChosen) {
                // finche' nessuno sceglie, con la GPU si accendono quelle della ricostruzione della base; non quelle
                // fallite, o il catch le spegne e qui si riaccendono in un ciclo senza fine
                s.visible = !this._software && own.has(s.id) && !pane.surfaceErrors.has(s.id);
            }
            const plan = surfacePlan(s, own.has(s.id), base.id);
            if (plan.load) {
                this._loadSurface(pane, s, base, own.has(s.id));
            }
            if (s.mesh) {
                s.mesh.visible = plan.visible;
            }
        }
        const world = !this._baseAligned(pane) && pane.surfaces.some((s) => s.visible);
        if (world !== pane.nv.opts.isSliceMM) {
            pane.nv.setSliceMM(world);
            this._scheduleLink();
        }
        if (pane === this.active) {
            this._renderSurfaces();
        }
        if (pane.surfaces.length) {
            pane.nv.drawScene();
        }
    },

    /** Carica una superficie e la aggiunge al pannello; un errore la spegne e resta nell'elenco degli errori. */
    _loadSurface: async function (pane, s, base, own) {
        s.loading = true;
        try {
            const file = await surfaceFile(s.id, s.name);
            if (!file) {
                throw new Error('no file in the item');
            }
            assertSurfaceSize(file.size); // prima del download
            const original = await loadSurfaceBytes(file);
            const { hasCras } = readSurfaceHeader(original); // lancia se il file non e' una superficie
            s.hasCras = hasCras;
            if (!hasCras && !own) {
                throw new Error('no scanner position (cras) in the file: open a FreeSurfer volume of its recon as base');
            }
            // NiiVue applica il cras del footer: se il footer non vale (assente o valid 0) lo si nasconde e si usa la base
            const buffer = hasCras ? original : hideFooterCras(original);
            const [r, g, b] = SURFACE_COLORS[s.name.split('.')[1]];
            if (this._destroyed || pane.dead) {
                return;
            }
            const mesh = await NVMesh.readMesh(buffer, s.name, pane.nv.gl, 1, new Uint8Array([r, g, b, 255]));
            if (this._destroyed || pane.dead || !pane.surfaces.includes(s)) {
                return; // elenco sostituito mentre si leggeva: il mesh resterebbe senza casella
            }
            if (!hasCras) {
                const c = centerRas(base.volume.hdr.affine, base.volume.hdr.dims);
                for (let i = 0; i < mesh.pts.length; i++) {
                    mesh.pts[i] += c[i % 3];
                }
                mesh.updateMesh(pane.nv.gl);
            }
            this._clearSurface(pane, s);
            pane.nv.addMesh(mesh);
            pane.nv.setMeshThicknessOn2D(0.5); // fetta di 0,5 mm attorno al piano
            Object.assign(s, { mesh, baseId: base.id });
            pane.surfaceErrors.delete(s.id);
        } catch (e) {
            if (!this._destroyed) {
                s.visible = false;
                pane.surfaceErrors.set(s.id, `Could not show ${s.name} (${e.message || 'request failed'}).`);
            }
        } finally {
            s.loading = false;
        }
        if (!this._destroyed) {
            this._applySurfaces(pane);
        }
    },

    /**
     * Crosscut disegna solo l'intersezione con il piano della fetta: giusto in 2D, ma in 3D la superficie sparirebbe.
     * NiiVue passa a drawMesh3D se disegna una fetta (is2D, sesto argomento): lo shader si sceglie a ogni disegno,
     * cosi' anche il riquadro 3D della griglia mostra la superficie piena. In 3D il volume coprirebbe le superfici,
     * che stanno dentro: si vedono in trasparenza (meshXRay; in 2D il secondo passaggio e' solo estetico).
     */
    _surfaceShaders: function (pane) {
        const { nv } = pane;
        const crosscut = nv.meshShaderNameToNumber('Crosscut');
        const phong = nv.meshShaderNameToNumber('Phong');
        const draw = nv.drawMesh3D.bind(nv);
        nv.drawMesh3D = (...args) => {
            // col picking di profondita' (clic nel 3D) il passaggio x-ray coprirebbe i colori di profondita'
            nv.opts.meshXRay = nv.uiData.mouseDepthPicker ? 0 : 0.4;
            const index = args[5] ? crosscut : phong;
            for (const s of pane.surfaces || []) {
                if (s.mesh) {
                    s.mesh.meshShaderIndex = index;
                }
            }
            return draw(...args);
        };
    },

    _clearSurface: function (pane, s) {
        if (s.mesh) {
            pane.nv.removeMesh(s.mesh);
            Object.assign(s, { mesh: null, baseId: null });
        }
    },

    /** Toglie i mesh di un pannello (cambio soggetto o chiusura). */
    _clearSurfaces: function (pane) {
        for (const s of pane.surfaces || []) {
            this._clearSurface(pane, s);
        }
    },

    _hideAxialNotice: function () {
        this.notices = removeNotice(this.notices, AXIAL_NOTICE);
        this._showNotices();
    },

    /** Un avviso si aggiunge a quelli presenti: uno nuovo non ne cancella un altro (es. "Not available" e asse). */
    _notify: function (text) {
        this.notices = addNotice(this.notices, text);
        this._showNotices();
    },

    _showNotices: function () {
        this.$('.g-nifti-layers-notice').text(this.notices.join(' ')).toggle(this.notices.length > 0);
    },

    /** Vista e cursore dell'URL; da qui in poi l'URL segue le modifiche. */
    _restoreView: function () {
        const { at } = this.viewState;
        this._setView(this.view);
        const first = this.panes.find((p) => p.layers.length);
        if (at) {
            this._goTo(at, 'mm', first);
        }
        // i pannelli partono dallo stesso punto
        first.mm = Array.from(first.nv.frac2mm(first.nv.scene.crosshairPos, 0, true)).slice(0, 3);
        this._syncCursor(first);
        this._link();
        this._ready = true;
        this._syncUrl();
    },

    _addLayer: async function (itemId, pane = this.active) {
        if (this._destroyed || pane.layers.length >= MAX_LAYERS || pane.layers.some((l) => l.id === itemId)) {
            return;
        }
        this._status('Loading…');
        const data = await this._fetch(itemId);
        if (this._destroyed || pane.dead || !data) {
            return;
        }
        this._failed = null;
        const wasEmpty = !pane.layers.length;
        const added = this._insert([[data]], pane);
        this._link(); // subito, non al prossimo fotogramma: il pannello nuovo parte gia' alla scala degli altri
        if (added && wasEmpty) {
            await this._findSession(pane);
        }
    },

    /** Contesto, volume e tabella di un item; null (con avviso) se non si carica. */
    _fetch: async function (itemId) {
        try {
            return await loadLayer(itemId);
        } catch (e) {
            if (this._destroyed) {
                return null; // `this.$` ora punterebbe alla vista successiva
            }
            this._loadFailed(itemId, e);
            return null;
        }
    },

    /** Aggiunge a un pannello gli strati caricati (dal basso in alto) con un solo ridisegno. */
    _insert: function (entries, pane = this.active) {
        const ref = pane.layers.length ? null : this.panes.find((p) => p !== pane && p.layers.length);
        // isBase: il primo volume aggiunto a NiiVue e' la base della griglia. Ogni pannello ha una copia del volume in
        // cache (stessi voxel, stile proprio): convertire le etichette cambierebbe le immagini gia' mostrate altrove
        const build = ([entry, saved]) => {
            const volume = sharedCopy(entry.volume);
            if ((saved?.kind || (entry.tsv !== null ? 'labels' : segmentationKind(entry.file.name))) !== 'image') {
                asLabel16(volume);
            }
            return newLayer({ ...entry, volume }, !pane.nv.volumes.length, saved);
        };
        this._syncing = true; // il mirino di default di un volume nuovo non sposta gli altri pannelli
        let added;
        try {
            added = addVolumes(pane.nv, entries, build, ([{ id }], e) => this._loadFailed(id, e));
            pane.layers.unshift(...added.reverse());
            if (added.length) {
                this._update(pane);
                this._apply(pane);
                if (ref?.mm) {
                    cursorTargets(this._mode(), this.panes.indexOf(ref), ref.mm, this._bases()).forEach((mm, i) => this.panes[i] === pane && mm && this._moveCursor(pane, mm));
                }
            }
        } finally {
            this._syncing = false;
        }
        this._status(this._failed || '');
        return added.length;
    },

    _loadFailed: function (itemId, e) {
        console.debug(`[nifti_viewer] item ${itemId}: layer not loaded (${e.status || e.name})`);
        this._failed = loadFailedText(e);
        this._status(this._failed);
    },

    /** Dopo ogni cambio dell'insieme o dell'ordine degli strati di un pannello. */
    _update: function (pane = this.active) {
        if (pane === this.active) {
            this._renderList();
        }
        this._refresh(pane);
        this._layout();
        this._warnOverlap();
        this._applySurfaces(pane); // la base puo' essere cambiata
        this._scheduleLink();
    },

    /** URL condivisibile: id e soli parametri di visualizzazione. Ritardato: il cursore cambia di continuo. */
    _syncUrl: function () {
        clearTimeout(this._urlTimer);
        if (!this._ready) {
            return;
        }
        this._urlTimer = setTimeout(() => this._writeUrl(), 300);
    },

    _writeUrl: function () {
        clearTimeout(this._urlTimer);
        const filled = this.panes.filter((p) => p.layers.length);
        if (!this._ready || !filled.length) {
            return;
        }
        // aggiungendo o togliendo strati la memoria di cio' che manca resta
        remembered.set(itemsKey(this.panes.map(bottomUpOf)), {
            label: this.memory.label,
            panes: this.panes.map((p) => ({ missing: p.missing, empty: !p.layers.length, slot: p.slot })),
        });
        if (this._keepUrl) {
            return;
        }
        const state = { view: this.view, at: round2(filled[0].mm), surfaces: this._surfaceIds() };
        const shown = filled.map((p) => ({ items: p.layers.map((l) => l.id).reverse(), layers: bottomUpOf(p) }));
        router.navigate(this.panes.length === 1
            ? compareRoute(shown[0].items, { ...state, layers: shown[0].layers })
            : panelsRoute(shown, state), { replace: true });
    },

    /** Tastiera sulle fette, pan e trascinamento per window/level, intercettati prima di NiiVue. */
    _bindInput: function (pane, canvas) {
        const { nv } = pane;
        const stage = canvas.parentElement;
        const capture = (type, handler) => stage.addEventListener(type, handler, true);
        bindCanvasInput(nv, stage, {
            step: (move) => {
                nv.moveCrosshairInVox(...move);
                nv.drawScene();
            },
            // doppio clic: ingrandisce il riquadro della griglia, o torna alla griglia (e non azzera il contrasto)
            dblClick: (plane) => {
                if ([0, 1, 2, 3, 4].includes(plane)) {
                    this.$(`.g-view[data-view="${plane}"]`).not(':disabled').trigger('click');
                }
            },
        });
        // pan col tasto destro: dopo che NiiVue l'ha applicato vale per tutti
        for (const type of ['mousemove', 'mouseup']) {
            stage.addEventListener(type, (e) => {
                if ((e.buttons & 2 || (type === 'mouseup' && e.button === 2)) && !pane.panFrame) {
                    pane.panFrame = requestAnimationFrame(() => {
                        pane.panFrame = 0;
                        if (!this._destroyed && !pane.dead) {
                            this._capture(pane);
                        }
                    });
                }
            });
        }
        capture('mousedown', (e) => {
            canvas.focus({ preventScroll: true });
            const base = pane.layers[pane.layers.length - 1];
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
                this._refresh(pane);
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

    /** C mirino, L lettere di orientamento, I interpolazione, V strato in cima (confronto prima/dopo), O apre un'immagine. */
    _shortcut: function (e) {
        const key = shortcutKey(e);
        if ($('.modal.in').length || !this.panes.some((p) => p.layers.length)) {
            return;
        }
        if (key === 'c') {
            this.$('.g-crosshair').trigger('click');
        } else if (key === 'l') {
            this.$('.g-orient').trigger('click');
        } else if (key === 'i') {
            this.$('.g-smooth').trigger('click');
        } else if (key === 'o') {
            this._openImage();
        } else if (key === 'v' && this.layers.length) {
            this.layers[0].visible = !this.layers[0].visible;
            this._renderList();
            this._refresh();
        }
    },

    _goTo: function (values, unit, pane = this.active) {
        const base = pane.layers[pane.layers.length - 1];
        if (!values || !base) {
            this._status('Enter three numbers, e.g. "10 -20 5".');
            return;
        }
        const mm = unit === 'voxel' ? voxelToMm(base.volume.hdr.affine, values) : values;
        const frac = pane.nv.mm2frac(mm, 0, true);
        if (![0, 1, 2].every((i) => frac[i] >= 0 && frac[i] <= 1)) {
            this._status('That point is outside the base volume.');
            return;
        }
        this._status('');
        this._moveCursor(pane, mm);
    },

    /** Ridisegno richiesto: al massimo uno per fotogramma (slider e trascinamento emettono piu' eventi). */
    _refresh: function (pane = this.active) {
        pane.frame = pane.frame || requestAnimationFrame(() => this._apply(pane));
    },

    /** Riporta lo stato degli strati di un pannello nei volumi NiiVue. */
    _apply: function (pane) {
        cancelAnimationFrame(pane.frame);
        pane.frame = 0;
        if (pane.dead || !pane.layers.length) {
            return;
        }
        applyStack(pane.nv, bottomUpOf(pane), pane.outlineOk);
        this._disclaimer(); // il tipo di uno strato puo' essere cambiato
        pane.nv.createOnLocationChange(); // aggiorna le letture e l'URL
    },

    _reorder: function (e, delta) {
        this.layers = moveLayer(this.layers, this._indexOf(e), delta);
        this._update();
    },

    _warnOverlap: function () {
        const box = (l) => boundingBox(l.volume.hdr.affine, l.volume.hdr.dims);
        const $warnings = this.$('.g-nifti-layers-warnings').empty();
        const add = (kind, text) => $(`<div class="alert alert-${kind}">`).text(text).appendTo($warnings);
        const { warning } = cursorMode(this.panes.filter((p) => p.layers.length).map(identity));
        if (warning) {
            add('warning', warning);
        }
        if (this._keepUrl) {
            add('warning', 'This link has a layer you cannot open: changes are not saved in the URL.');
        }
        this.panes.forEach((pane, i) => {
            const base = pane.layers[pane.layers.length - 1];
            const where = this.panes.length > 1 ? `Panel ${i + 1}: ` : '';
            for (const layer of base ? pane.layers.filter((l) => !boxesOverlap(box(base), box(l))) : []) {
                add('danger', `${where}"${layer.name}" does not overlap the base volume in space: check the affines.`);
            }
        });
    },

    /** Il mirino di un pannello si e' mosso: lettura sotto l'intestazione e, se l'ha mosso l'utente, gli altri. */
    _showCursor: function (pane, { mm }) {
        if (!pane.layers.length || pane.dead) {
            return;
        }
        pane.mm = [mm[0], mm[1], mm[2]];
        pane.$el.find('.g-nifti-layers-cursor').text(cursorText(pane.layers, pane.mm));
        // prima della fine dell'apertura il mirino e' quello di default: non deve spostare gli altri
        if (this._ready && !this._syncing) {
            this._syncCursor(pane);
        }
        this._syncUrl();
    },

    _renderList: function () {
        for (const layer of this.layers.filter((l) => l.kind !== 'image')) {
            this._prepareLegend(layer);
        }
        // il ridisegno ricrea la lista: si ricordano lo scroll di ogni legenda e l'elemento con il focus
        const scrolls = new Map();
        this.$('.g-layer').each((_, el) => {
            const scroll = el.querySelector('.g-legend-scroll');
            if (scroll) {
                scrolls.set(el.dataset.id, scroll.scrollTop); // per id: dopo Move o Remove resta sul proprio strato
            }
        });
        const list = this.$('.g-layer-list')[0];
        const active = document.activeElement;
        const focus = active && list.contains(active) ? this._focusKey(active) : null;
        this.$('.g-layer-list').html(LayerListTemplate({ layers: this.layers, kinds: KINDS, colormaps: COLORMAPS }));
        this.layers.forEach((layer, i) => {
            if (layer.kind !== 'image') {
                this._paintLegend(layer, this.$('.g-layer').eq(i));
            }
        });
        this.$('.g-layer').each((_, el) => {
            const scroll = el.querySelector('.g-legend-scroll');
            if (scroll && scrolls.has(el.dataset.id)) {
                scroll.scrollTop = scrolls.get(el.dataset.id);
            }
        });
        if (focus) {
            this._restoreFocus(focus);
        }
        this.$('.g-outline').prop('disabled', !this.active.outlineOk);
    },

    /** Posto di un elemento con il focus nella lista: strato, classe `g-...` e, per una riga, l'etichetta. */
    _focusKey: function (el) {
        const $el = $(el);
        return {
            // per id e non per posizione: dopo Remove o Move il focus non deve finire su un altro strato
            layer: String($el.closest('.g-layer').attr('data-id')),
            cls: Array.from(el.classList).find((c) => c.startsWith('g-')) || null,
            label: $el.closest('tr').data('label') ?? null,
        };
    },

    _restoreFocus: function ({ layer, cls, label }) {
        if (!cls) {
            return;
        }
        const $layer = this.$('.g-layer').filter((_, el) => el.dataset.id === layer);
        const row = label === null ? '' : `.g-legend-row[data-label="${label}"] `;
        $layer.find(`${row}.${cls}`).first().trigger('focus');
    },

    _status: function (text) {
        this.$('.g-nifti-layers-status').text(text);
    },

    /** Righe della legenda di uno strato, dal frame corrente; la LUT copre tutti i frame (vedi labelInfo). */
    _prepareLegend: function (layer) {
        const { frames, values } = labelInfo(layer.volume);
        layer.legendTooMany = values.length > MAX_LEGEND_LABELS ? values.length : 0;
        if (layer.legendTooMany) {
            layer.legendRows = [];
            layer.legendUnknown = 0;
            return;
        }
        const stats = frames[Math.min(layer.frame, frames.length - 1)];
        const table = layer.table || (layer.kind === 'freesurfer' ? freesurferTable : null);
        layer.legendRows = legendEntries(stats, table, layer.volume.hdr.affine);
        layer.legendUnknown = layer.legendRows.filter((r) => r.unknown).length;
    },

    /** Colore di ogni riga (un colore nero diventa visibile: vedi displayRgb). */
    _paintLegend: function (layer, $layer) {
        for (const row of layer.legendRows) {
            const [r, g, b] = displayRgb(row, row.index);
            $layer.find(`.g-legend-row[data-label="${row.index}"] .g-legend-swatch`).css('background', `rgb(${r}, ${g}, ${b})`);
        }
        this._syncLegend(layer, $layer);
    },

    _layerEl: function (layer) {
        return this.$('.g-layer').eq(this.layers.indexOf(layer));
    },

    /** Stato della legenda sul posto (niente ricreazione: il focus da tastiera resta). */
    _syncLegend: function (layer, $layer = this._layerEl(layer)) {
        const query = layer.legendQuery || '';
        const byLabel = new Map(layer.legendRows.map((r) => [r.index, r]));
        $layer.find('.g-legend-row').each((_, tr) => {
            const label = Number(tr.dataset.label);
            const hidden = layer.hidden.has(label);
            const $tr = $(tr);
            $tr.toggleClass('g-hidden', hidden);
            $tr.toggleClass('g-filtered-out', !matchesQuery(byLabel.get(label), query));
            $tr.find('.g-legend-vis').attr('aria-pressed', String(hidden)).text(hidden ? 'Hidden' : 'Hide');
            $tr.find('.g-legend-name').attr('aria-pressed', String(layer.isolated?.label === label));
        });
        const shown = layer.legendRows.filter((r) => r.unknown || !layer.hidden.has(r.index)).length;
        const matches = layer.legendRows.filter((r) => matchesQuery(r, query)).length;
        $layer.find('.g-legend-count').text(`${shown} of ${layer.legendRows.length} labels shown, ${matches} match the search`);
    },

    _labelOf: function (e) {
        return Number($(e.currentTarget).closest('tr').data('label'));
    },

    /** Cambio di LUT o di tipo: nessuna etichetta nascosta, nessun isolamento. */
    _resetLegend: function (layer) {
        layer.hidden = new Set();
        layer.isolated = null;
    },

    /** Annulla l'isolamento e ripristina le nascoste di prima. */
    _cancelIsolation: function (layer) {
        if (layer.isolated) {
            layer.hidden = new Set(layer.isolated.saved);
            layer.isolated = null;
        }
    },

    /** Dopo un cambio di nascoste: l'isolamento non vale piu'. */
    _legendChanged: function (layer) {
        layer.isolated = null;
        this._refresh();
        this._syncLegend(layer);
    },

    /** Tutte le etichette tornano visibili, ricerca compresa (e si annulla l'isolamento). */
    _legendShowAll: function (layer) {
        layer.hidden = new Set();
        layer.legendQuery = ''; // la ricerca si azzera anche nel campo, altrimenti le righe resterebbero filtrate
        this._layerEl(layer).find('.g-legend-search').val('');
        this._legendChanged(layer);
    },

    /** Show / hide / isolate sulle etichette che corrispondono alla ricerca (le sconosciute restano sempre visibili). */
    _legendBulk: function (layer, mode) {
        const matched = new Set(layer.legendRows.filter((r) => matchesQuery(r, layer.legendQuery)).map((r) => r.index));
        if (mode === 'only') {
            layer.hidden = hiddenExcept(layer.legendRows, matched);
        } else {
            for (const row of layer.legendRows) {
                if (!row.unknown && matched.has(row.index)) {
                    if (mode === 'show') {
                        layer.hidden.delete(row.index);
                    } else {
                        layer.hidden.add(row.index);
                    }
                }
            }
        }
        this._legendChanged(layer);
    },

    /** Clic sul nome: isola l'etichetta e va al suo voxel piu' vicino al centroide; un secondo clic ripristina. */
    _isolate: function (layer, label) {
        if (layer.isolated?.label === label) {
            layer.hidden = new Set(layer.isolated.saved);
            layer.isolated = null;
        } else {
            const saved = layer.isolated ? layer.isolated.saved : new Set(layer.hidden);
            layer.hidden = hiddenExcept(layer.legendRows, new Set([label]));
            layer.isolated = { label, saved };
            this._goToLabel(layer, label);
        }
        this._refresh();
        this._syncLegend(layer);
    },

    _goToLabel: function (layer, label) {
        const { volume, frame } = layer;
        const { frames } = labelInfo(volume);
        const stat = frames[Math.min(frame, frames.length - 1)].get(label);
        if (!stat) {
            return;
        }
        const { hdr } = volume;
        const voxel = nearestLabelVoxel(volume.img, hdr.dims.slice(1, 4), frame, label, labelCentroidVoxel(stat),
            hdr.scl_slope || 1, hdr.scl_inter || 0);
        if (voxel) {
            this._goTo(voxelToMm(hdr.affine, [voxel.i, voxel.j, voxel.k]), 'mm');
        }
    },

    /** TSV della legenda (tutte le etichette, non solo le visibili): voxel e mm³ come sono nel file. */
    _exportLegend: function (layer) {
        const text = legendTsv(layer.legendRows.map((r) => ({
            index: r.index,
            name: r.name ?? `Label ${r.index}`,
            voxels: r.voxels,
            volume_mm3: r.mm3.toFixed(3),
        })));
        const entities = bidsEntities([layer.name, ...layer.context.chain.map((c) => c.name)]);
        const desc = /desc-([A-Za-z0-9]+)/.exec(layer.name)?.[1];
        const url = URL.createObjectURL(new Blob([text], { type: 'text/tab-separated-values' }));
        const link = document.createElement('a');
        link.href = url;
        link.download = legendFileName(entities, desc);
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    },

    /** Scelta di una LUT da un item Girder con il selettore del core. */
    _chooseLut: function (layer) {
        const widget = new BrowserWidget({
            parentView: this,
            titleText: 'Choose a label table (LUT)',
            helpText: 'Pick the item that holds the LUT: a dseg.tsv, an ITK-SNAP label file or a FreeSurferColorLUT.txt.',
            submitText: 'Use this LUT',
            selectItem: true,
            showItems: true,
            validate: (model) => (model ? undefined : 'Select an item.'),
        });
        this.listenTo(widget, 'g:saved', (item) => this._loadLut(layer, item.id, item.get('name')));
        widget.setElement($('#g-dialog-container')).render();
    },

    /** Scelta della prima immagine (viewer aperto dal menu): un item NIfTI o MGZ, poi la route normale. */
    _chooseImage: function () {
        const widget = new BrowserWidget({
            parentView: this,
            titleText: 'Choose an image',
            helpText: 'Pick a NIfTI (.nii, .nii.gz) or FreeSurfer (.mgz) item.',
            submitText: 'Open',
            selectItem: true,
            showItems: true,
            validate: (model) => (model && VOLUME_RE.test(model.get('name')) ? undefined : 'Select a .nii, .nii.gz or .mgz item.'),
        });
        this.listenTo(widget, 'g:saved', (item) => router.navigate(compareRoute([item.id]), { trigger: true }));
        widget.setElement($('#g-dialog-container')).render();
    },

    /** Legge la LUT di un item: se e' valida sostituisce la tabella dello strato, altrimenti dice perche'. */
    _loadLut: async function (layer, itemId, name) {
        let text;
        let failure = null;
        try {
            text = await itemText(itemId);
        } catch (e) {
            failure = `Could not read the LUT item (${[401, 403].includes(e.status) ? 'access denied' : e.message || 'request failed'}).`;
        }
        const pane = this._destroyed ? null : this._paneOf(layer);
        if (!pane) {
            return;
        }
        const parsed = failure ? null : parseLut(text);
        if (parsed && !parsed.table.size) {
            const first = parsed.errors[0];
            failure = `Not a valid LUT: ${first?.reason || 'no entries'}${first?.line ? ` (line ${first.line})` : ''}.`;
        }
        if (failure) {
            layer.lutError = failure;
            this._renderList();
            return;
        }
        Object.assign(layer, {
            table: parsed.table,
            lutItemId: itemId,
            lutName: name || 'from item',
            lutError: null,
            lutNote: parsed.errors.length ? `${parsed.errors.length} line(s) of the LUT skipped` : null,
        });
        this._resetLegend(layer);
        this._update(pane);
        this._syncUrl();
    },

    _indexOf: function (e) {
        return Number($(e.currentTarget).closest('.g-layer').data('index'));
    },

    _layerOf: function (e) {
        return this.layers[this._indexOf(e)];
    },

    destroy: function () {
        this._destroyed = true;
        this._cancelLink?.();
        document.removeEventListener('keydown', this._keys, true);
        clearTimeout(this._urlTimer); // un navigate in ritardo riscriverebbe l'URL della pagina successiva
        this._stopDrag?.();
        this.panes.forEach((p) => this._destroyPane(p));
        this.panes = [];
        View.prototype.destroy.apply(this, arguments);
    },
});

// i metodi dei controlli lavorano sul pannello attivo
const PANE_FIELDS = ['nv', 'layers', 'surfaces'];
for (const name of PANE_FIELDS) {
    Object.defineProperty(LayerView.prototype, name, {
        get() {
            return this.active?.[name];
        },
        set(value) {
            this.active[name] = value;
        },
    });
}

export default LayerView;
