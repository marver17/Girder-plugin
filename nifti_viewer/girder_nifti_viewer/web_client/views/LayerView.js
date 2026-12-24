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
    COLORMAPS, KINDS, MAX_LAYERS, bidsEntities, boundingBox, boxesOverlap, compareRoute,
    isSoftwareRenderer, moveLayer, parseTriple, relPath,
    loadFailedText, remapLayers, round4, sharedSpace, shortcutKey, skippedNotice, surfacesForUrl, switchLayers,
    addVolumes, layerViewState, voxelToMm,
} from '../utils/layers';
import { carryNotice, takeNotice } from '../utils/notice';
import {
    applyStack, bindCanvasInput, cursorText, freesurferTable, labelInfo, newLayer, perLayerOutline,
} from '../utils/render';
import { panelsRoute } from '../utils/panels';
import {
    SURFACE_COLORS, assertSurfaceSize, canShowSurfaces, centerRas, hideFooterCras, isAxisAligned, readSurfaceHeader,
    surfaceFolderOf, surfacePlan, surfacesOfBase,
} from '../utils/surfaces';
import SubjectPicker from './SubjectPicker';
import OpenImageDialog from './OpenImageDialog';
import LayerViewTemplate from '../templates/layerView.pug';
import LayerListTemplate from '../templates/layerList.pug';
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

const itemsKey = (bottomUp) => bottomUp.map((l) => l.id).join();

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
            if (factor) {
                // stessa formula dello zoom con la rotella di NiiVue: il punto sotto il mirino resta fermo
                const zoom = pan[3] * factor;
                const mm = this.nv.frac2mm(this.nv.scene.crosshairPos);
                this.nv.scene.pan2Dxyzmm = [...[0, 1, 2].map((i) => pan[i] + (pan[3] - zoom) * mm[i]), zoom];
            } else {
                this.nv.scene.pan2Dxyzmm = [0, 0, 0, 1];
            }
            this.nv.drawScene();
        },
        'change .g-crosshair': function (e) {
            this.nv.setCrosshairWidth(e.currentTarget.checked ? 1 : 0);
        },
        'change .g-smooth': function (e) {
            this.nv.setInterpolation(!e.currentTarget.checked);
            this.nv.drawScene();
        },
        'change .g-render': function (e) {
            this.nv.opts.multiplanarShowRender = e.currentTarget.checked ? 1 : 0; // SHOW_RENDER.ALWAYS / NEVER
            this.nv.drawScene();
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
        'click .g-side': function () {
            this._openSideBySide();
        },
        'click .g-open-image': function () {
            this._openImage();
        },
        'change .g-surface': function (e) {
            const surface = (this.surfaces || []).find((s) => s.id === e.currentTarget.dataset.id);
            if (surface) {
                surface.visible = e.currentTarget.checked;
                this._surfacesChosen = true;
                this._applySurfaces();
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
        this.layers = [];
        this.candidates = [];
        this.surfaces = null; // superfici della sessione, da findCandidates: stato di ciascuna
        this._surfaceErrors = new Map(); // id -> messaggio, per le superfici che non si caricano
        this.nv = null;
        this.render();
    },

    render: function () {
        this.$el.html(LayerViewTemplate());
        this.memory = remembered.get(this.itemIds.join()) || { missing: [], label: '' };
        // gli avvisi della navigazione (strati mancanti, soggetti saltati) stanno sulla stessa riga
        const notices = [];
        if (this.memory.missing.length) {
            notices.push(`Not available for ${this.memory.label}: ${this.memory.missing.map((m) => m.name).join(', ')}`);
        }
        const carried = takeNotice();
        if (carried) {
            notices.push(carried);
        }
        if (notices.length) {
            this._notify(notices.join(' '));
        }
        this.nv = new Niivue({
            backColor: [0, 0, 0, 1],
            isRadiologicalConvention: true,
            crosshairWidth: 1,
            // rotella = scorri le fette (con dragMode pan farebbe zoom); tasto destro = pan
            dragMode: 0,
            mouseEventConfig: { rightButton: 3 },
            logging: false,
            // testo del canvas finche' non c'e' un volume (al posto di "loading ...")
            loadingText: 'Open an image to start',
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
        this._surfaceShaders();
        this._software = isSoftwareRenderer(rendererName(this.nv.gl));
        this.$('.g-nifti-layers-software').toggle(this._software);
        this._perLayerOutline();
        this._bindInput(canvas);
        this._keys = (e) => this._shortcut(e);
        document.addEventListener('keydown', this._keys, true);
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
        this._setCanvasText('Loading…');
        // scaricati in parallelo; il primo item e' la base: gli altri vanno sopra, nell'ordine dell'URL
        const loaded = await Promise.all(this.itemIds.map((id) => this._fetch(id)));
        if (this._destroyed) {
            return;
        }
        // un link con strati non caricati non si riscrive: resta ricaricabile quando si avra' l'accesso
        this._keepUrl = loaded.includes(null);
        const entries = loaded.map((data, i) => [data, this.viewState.layers[i]]).filter(([data]) => data);
        if (this._insert(entries) < entries.length) {
            this._keepUrl = true;
        }
        if (this.layers.length) {
            this._warnOverlap(); // ora si sa se l'URL va lasciato com'e'
        } else {
            this._setCanvasText(this._failed || 'Open an image to start');
            return;
        }
        this._restoreView();
        for (const layer of this.layers) {
            if (layer.lutItemId) {
                this._loadLut(layer, layer.lutItemId);
            }
        }
        if (this._failed) {
            this._status(this._failed);
        }
        console.debug(`[nifti_viewer] ${this.layers.length} layer(s) opened in ${Math.round(performance.now() - start)} ms`);
        let dataset = null;
        try {
            dataset = await findCandidates(this.layers[this.layers.length - 1].context);
        } catch {
            if (!this._destroyed) {
                this._status('Could not list the other volumes of this session.');
            }
        }
        if (this._destroyed) {
            return;
        }
        this.candidates = dataset?.candidates || [];
        this._setSurfaces(dataset);
        this.$('.g-open-image').prop('disabled', false); // le immagini da aprire si conoscono solo ora
        this._addPicker(dataset);
    },

    /** Testo del canvas finche' non c'e' un volume: al posto di "loading ..." di NiiVue. */
    _setCanvasText: function (text) {
        if (this.nv && !this._destroyed) {
            this.nv.opts.loadingText = text;
            this.nv.drawScene();
        }
    },

    /**
     * Finestra "Open image": si apre sul soggetto e la sessione dell'immagine, e offre "New panel" (vista affiancata
     * con questa immagine e le attuali) e "Overlay" (sovrapposta qui).
     */
    _openImage: function () {
        if (this._destroyed || !this.layers.length || this.$('.g-open-image').prop('disabled')) {
            return;
        }
        const base = this.layers[this.layers.length - 1];
        const newBlocked = this.layers.every((l) => l.kind === 'image') ? null
            : 'Side by side shows images only: remove the label layers first.';
        new OpenImageDialog({
            el: $('#g-dialog-container'),
            parentView: this,
            dataset: this.dataset || null,
            current: bidsEntities([base.name, ...base.context.chain.map((c) => c.name)]),
            candidates: this.candidates,
            loaded: this.layers.map((l) => l.id),
            overlayLabel: 'Overlay on this view',
            overlayBlocked: this.layers.length >= MAX_LAYERS ? `Limit of ${MAX_LAYERS} layers reached.` : null,
            newBlocked,
            newImagesOnly: true, // la vista affiancata non accetta label (vedi _openSideBySide)
            onOpen: (action, id) => (action === 'new' ? this._openSideBySide(id) : this._addLayer(id)),
        }).render();
    },

    /** Selettore soggetto/sessione: solo dentro un dataset BIDS. */
    _addPicker: function (dataset) {
        // il soggetto corrente e' quello della base (o del primo strato che ne ha uno)
        const current = [...this.layers].reverse()
            .map((l) => bidsEntities([l.name, ...l.context.chain.map((c) => c.name)]))
            .find((e) => e.sub);
        if (!dataset?.root || !current) {
            return;
        }
        this.dataset = dataset;
        this.current = current;
        this.picker = new SubjectPicker({
            el: this.$('.g-subject-picker'),
            parentView: this,
            root: dataset.root,
            current,
            onSelect: (target, opts) => this._switchTo(target, opts),
        });
    },

    /** Stessi strati nella sessione `target` ({sub, ses}): nuovo URL, "Indietro" torna a quella attuale. */
    /** Ritorna false, senza cambiare nulla, se la sessione non ha nessuno dei volumi mostrati (P/N passa oltre). */
    _switchTo: async function (target, { skipped = 0 } = {}) {
        const bottomUp = [...this.layers].reverse();
        const { candidates, surfaces } = await sessionCandidates(this.dataset, target.sub, target.ses);
        if (this._destroyed) {
            return true; // fermo: il chiamante non deve cercare altro
        }
        const present = bottomUp.map((l) => ({
            id: l.id,
            name: l.name,
            path: relPath(l.context.chain, this.dataset),
            state: layerViewState(l),
        }));
        const { kept, missing } = switchLayers(present, this.memory.missing, this.current, target, candidates);
        const label = [target.sub, target.ses].filter(Boolean).join(' ');
        if (!kept.length) {
            return false;
        }
        const base = bottomUp[0];
        const newBase = candidates.find((c) => c.id === kept[0].id);
        const route = compareRoute(kept.map((k) => k.id), {
            view: this.nv.opts.sliceType,
            at: newBase && sharedSpace(base.name, newBase.name) ? this._mm?.map((v) => Number(v.toFixed(2))) : null,
            // window/level dipendono dal volume: si ricalcolano (i preset FreeSurfer tornano da soli)
            layers: kept.map(({ state }) => state),
            // le superfici accese restano se la nuova sessione ha lo stesso file (nome BIDS)
            surfaces: surfacesForUrl({
                // solo una scelta (casella o link) passa al soggetto successivo: altrimenti li' valgono i default
                found: surfaces.length > 0 && this._surfacesChosen,
                visible: remapLayers((this.surfaces || []).filter((s) => s.visible), this.current, target, surfaces)
                    .filter(Boolean),
                fromLink: undefined, // il link era di un altro soggetto
                software: this._software,
            }),
        });
        remembered.set(itemsKey(kept), { missing, label });
        this._writeUrl(); // la voce di cronologia che si lascia deve avere lo stato attuale
        this._clearSurfaces();
        carryNotice(skipped ? skippedNotice(skipped) : null);
        router.navigate(route, { trigger: true });
        return true;
    },

    /** `surfaces=` dell'URL: le superfici viste dopo la ricerca, altrimenti quelle del link (vedi surfacesForUrl). */
    _surfaceIds: function () {
        return surfacesForUrl({
            found: !!this.surfaces?.length && this._surfacesChosen,
            visible: (this.surfaces || []).filter((s) => s.visible).map((s) => s.id),
            fromLink: this.viewState.surfaces,
            software: this._software,
        });
    },

    /** Cartella della base nel dataset (es. `derivatives/freesurfer/sub-x/mri`), o null. */
    _baseFolder: function () {
        const base = this.layers[this.layers.length - 1];
        return base && this._dataset ? relPath(base.context.chain, this._dataset) : null;
    },

    /** Superfici della cartella `<recon>/surf` della base: le sole che si possono mostrare su di essa. */
    _ownSurfaces: function () {
        return surfacesOfBase(this.surfaces || [], this._baseFolder());
    },

    /**
     * Il contorno Crosscut confronta i vertici (mm mondo) col piano della fetta, che coincide col mondo solo se la
     * base e' allineata agli assi: su una base obliqua le superfici sarebbero spostate, quindi non si disegnano.
     * shortcut: niente superfici su basi oblique; se servono, provare nv.setSliceMM(true) (fette nel mondo).
     */
    _baseAligned: function () {
        const base = this.layers[this.layers.length - 1];
        return !!base && isAxisAligned(base.volume.hdr.affine);
    },

    /** Base utilizzabile: volume FreeSurfer allineato agli assi e nella sua cartella di soggetto. */
    _surfacesUsable: function () {
        const base = this.layers[this.layers.length - 1];
        return !!base && canShowSurfaces(base.name, base.volume.hdr.affine) && surfaceFolderOf(this._baseFolder()) !== null;
    },

    /** Stato di tutte le superfici della sessione. Accese se il link le elenca; altrimenti, con la GPU, quelle della base. */
    _setSurfaces: function (dataset) {
        this._dataset = dataset || null;
        const listed = this.viewState.surfaces;
        const list = dataset?.surfaces || [];
        this._surfacesChosen = !!listed;
        this.surfaces = list.map((s) => ({
            ...s,
            visible: !!listed?.includes(s.id),
            mesh: null,
            baseId: null,
            loading: false,
        }));
        this._applySurfaces();
    },

    /**
     * Gruppo "Surfaces": tutte le superfici della sessione, come in freeview (non solo quelle della base). Con piu'
     * ricostruzioni il nome dice la cartella. Le caselle esistenti si aggiornano sul posto (il focus resta).
     */
    _renderSurfaces: function () {
        const all = this.surfaces || [];
        const own = new Set(this._surfacesUsable() ? this._ownSurfaces().map((s) => s.id) : []);
        const aligned = this._baseAligned();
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
            $input.prop({ checked: s.visible, disabled: !aligned });
        }
        const notes = [...this._surfaceErrors].filter(([id]) => ids.has(id)).map(([, text]) => text);
        const away = all.filter((s) => s.visible && !own.has(s.id));
        if (!aligned) {
            notes.unshift('Surfaces are drawn only over an axis-aligned base: this base is oblique.');
        } else if (away.some((s) => s.hasCras !== false)) {
            notes.unshift('Positioned in scanner coordinates from the surface file, as in freeview: correct if the base '
                + 'is the recon-all input or registered to it.');
        }
        for (const s of away.filter((x) => x.hasCras === false)) {
            notes.push(`${s.name} has no scanner position (cras): open a FreeSurfer volume of its recon as base.`);
        }
        this.$('.g-surface-note').text(notes.join(' '));
    },

    /** Accende, spegne e carica le superfici accese. Senza cras il mesh dipende dalla base (c_ras): si ricarica. */
    _applySurfaces: function () {
        const base = this.layers[this.layers.length - 1];
        // prima della ricerca (this.surfaces null) non c'e' nulla da fare: e il volume di base puo' non essere ancora impostato
        if (!this.nv || !base || !this.surfaces) {
            return;
        }
        const own = new Set(this._surfacesUsable() ? this._ownSurfaces().map((s) => s.id) : []);
        const aligned = this._baseAligned();
        for (const s of this.surfaces) {
            if (!this._surfacesChosen) {
                // finche' nessuno sceglie, con la GPU si accendono quelle della ricostruzione della base; non quelle
                // fallite, o il catch le spegne e qui si riaccendono in un ciclo senza fine
                s.visible = !this._software && own.has(s.id) && !this._surfaceErrors.has(s.id);
            }
            const plan = surfacePlan(s, own.has(s.id), base.id, aligned);
            if (plan.load) {
                this._loadSurface(s, base, own.has(s.id));
            }
            if (s.mesh) {
                s.mesh.visible = plan.visible;
            }
        }
        this._renderSurfaces();
        if (this.surfaces.length) {
            this.nv.drawScene();
        }
    },

    /** Carica una superficie e la aggiunge alla vista; un errore la spegne e resta nell'elenco degli errori. */
    _loadSurface: async function (s, base, own) {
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
            const mesh = await NVMesh.readMesh(buffer, s.name, this.nv.gl, 1, new Uint8Array([r, g, b, 255]));
            if (this._destroyed) {
                return;
            }
            if (!hasCras) {
                const c = centerRas(base.volume.hdr.affine, base.volume.hdr.dims);
                for (let i = 0; i < mesh.pts.length; i++) {
                    mesh.pts[i] += c[i % 3];
                }
                mesh.updateMesh(this.nv.gl);
            }
            this._clearSurface(s);
            this.nv.addMesh(mesh);
            this.nv.setMeshThicknessOn2D(0.5); // fetta di 0,5 mm attorno al piano
            Object.assign(s, { mesh, baseId: base.id });
            this._surfaceErrors.delete(s.id);
        } catch (e) {
            if (!this._destroyed) {
                s.visible = false;
                this._surfaceErrors.set(s.id, `Could not show ${s.name} (${e.message || 'request failed'}).`);
            }
        } finally {
            s.loading = false;
        }
        if (!this._destroyed) {
            this._applySurfaces();
        }
    },

    /**
     * Crosscut disegna solo l'intersezione con il piano della fetta: giusto in 2D, ma in 3D la superficie sparirebbe.
     * NiiVue passa a drawMesh3D se disegna una fetta (is2D, sesto argomento): lo shader si sceglie a ogni disegno,
     * cosi' anche il riquadro 3D della griglia mostra la superficie piena. In 3D il volume coprirebbe le superfici,
     * che stanno dentro: si vedono in trasparenza (meshXRay; in 2D il secondo passaggio e' solo estetico).
     */
    _surfaceShaders: function () {
        const nv = this.nv;
        const crosscut = nv.meshShaderNameToNumber('Crosscut');
        const phong = nv.meshShaderNameToNumber('Phong');
        const draw = nv.drawMesh3D.bind(nv);
        nv.drawMesh3D = (...args) => {
            // col picking di profondita' (clic nel 3D) il passaggio x-ray coprirebbe i colori di profondita'
            nv.opts.meshXRay = nv.uiData.mouseDepthPicker ? 0 : 0.4;
            const index = args[5] ? crosscut : phong;
            for (const s of this.surfaces || []) {
                if (s.mesh) {
                    s.mesh.meshShaderIndex = index;
                }
            }
            return draw(...args);
        };
    },

    _clearSurface: function (s) {
        if (s.mesh) {
            this.nv.removeMesh(s.mesh);
            Object.assign(s, { mesh: null, baseId: null });
        }
    },

    /** Toglie i mesh dalla vista (cambio soggetto o chiusura). */
    _clearSurfaces: function () {
        if (this.nv) {
            for (const s of this.surfaces || []) {
                this._clearSurface(s);
            }
        }
    },

    _notify: function (text) {
        this.$('.g-nifti-layers-notice').text(text).show();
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

    _addLayer: async function (itemId) {
        if (this._destroyed || this.layers.length >= MAX_LAYERS || this.layers.some((l) => l.id === itemId)) {
            return;
        }
        this._status('Loading…');
        const data = await this._fetch(itemId);
        if (this._destroyed) {
            return;
        }
        if (data) {
            this._failed = null;
            this._insert([[data]]);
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

    /** Aggiunge gli strati caricati (dal basso in alto) con un solo ridisegno. */
    _insert: function (entries) {
        // isBase: il primo volume aggiunto a NiiVue e' la base della griglia
        const build = ([entry, saved]) => newLayer(entry, !this.nv.volumes.length, saved);
        const added = addVolumes(this.nv, entries, build, ([{ id }], e) => this._loadFailed(id, e));
        this.layers.unshift(...added.reverse());
        if (added.length) {
            this._update();
            this._apply();
        }
        this._status(this._failed || '');
        return added.length;
    },

    _loadFailed: function (itemId, e) {
        console.debug(`[nifti_viewer] item ${itemId}: layer not loaded (${e.status || e.name})`);
        this._failed = loadFailedText(e);
        this._status(this._failed);
    },

    /** Dopo ogni cambio dell'insieme o dell'ordine degli strati. */
    _update: function () {
        this._renderList();
        this._refresh();
        this._warnOverlap();
        this._applySurfaces(); // la base puo' essere cambiata
    },

    /** URL condivisibile: id e soli parametri di visualizzazione. Ritardato: il cursore cambia di continuo. */
    _syncUrl: function () {
        clearTimeout(this._urlTimer);
        if (!this._ready || !this.layers.length) {
            return;
        }
        this._urlTimer = setTimeout(() => this._writeUrl(), 300);
    },

    _writeUrl: function () {
        clearTimeout(this._urlTimer);
        if (!this._ready || !this.layers.length) {
            return;
        }
        const bottomUp = [...this.layers].reverse();
        remembered.set(itemsKey(bottomUp), this.memory); // aggiungendo o togliendo strati la memoria resta
        if (this._keepUrl) {
            return;
        }
        router.navigate(compareRoute(bottomUp.map((l) => l.id), {
            view: this.nv.opts.sliceType,
            at: this._mm?.map((v) => Number(v.toFixed(2))),
            layers: bottomUp,
            surfaces: this._surfaceIds(),
        }), { replace: true });
    },

    /** NiiVue ha un solo `atlasOutline`: lo si imposta strato per strato mentre lo disegna. */
    _perLayerOutline: function () {
        this._outlineUnsupported = !perLayerOutline(this.nv);
    },

    /** Tastiera sulle fette e trascinamento per window/level, intercettati prima di NiiVue. */
    _bindInput: function (canvas) {
        const stage = canvas.parentElement;
        const capture = (type, handler) => stage.addEventListener(type, handler, true);
        bindCanvasInput(this.nv, stage, {
            step: (move) => {
                this.nv.moveCrosshairInVox(...move);
                this.nv.drawScene();
            },
            // doppio clic: ingrandisce il riquadro della griglia, o torna alla griglia (e non azzera il contrasto)
            dblClick: (plane) => {
                if ([0, 1, 2, 3, 4].includes(plane)) {
                    this.$(`.g-view[data-view="${plane}"]`).trigger('click');
                }
            },
        });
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

    /** C mirino, I interpolazione, V strato in cima (confronto prima/dopo), O apre un'immagine. */
    _shortcut: function (e) {
        const key = shortcutKey(e);
        if ($('.modal.in').length || !this.layers.length) {
            return;
        }
        if (key === 'c') {
            this.$('.g-crosshair').trigger('click');
        } else if (key === 'i') {
            this.$('.g-smooth').trigger('click');
        } else if (key === 'o') {
            this._openImage();
        } else if (key === 'v') {
            this.layers[0].visible = !this.layers[0].visible;
            this._renderList();
            this._refresh();
        }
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

    /** Ridisegno richiesto: al massimo uno per fotogramma (slider e trascinamento emettono piu' eventi). */
    _refresh: function () {
        this._frame = this._frame || requestAnimationFrame(() => this._apply());
    },

    /** Riporta lo stato degli strati nei volumi NiiVue. */
    _apply: function () {
        cancelAnimationFrame(this._frame);
        this._frame = 0;
        const bottomUp = [...this.layers].reverse();
        if (!bottomUp.length) {
            return;
        }
        applyStack(this.nv, bottomUp, !this._outlineUnsupported);
        this.$('.g-nifti-layers-disclaimer').toggle(
            this.layers.some((l) => l.kind !== 'image' || l.context.isDerivative));
        this.nv.createOnLocationChange(); // aggiorna le letture e l'URL
    },

    /**
     * Vista affiancata con gli strati correnti nel pannello 1; `extraId` (da "New panel") va in un pannello a parte.
     * "Indietro" torna a questa vista. Le superfici non passano: se ce ne sono accese lo si dice nella vista nuova.
     */
    _openSideBySide: function (extraId) {
        if (!this.layers.length || this.layers.some((l) => l.kind !== 'image')) {
            return;
        }
        this._writeUrl(); // la voce di cronologia che si lascia deve avere lo stato attuale
        const bottomUp = [...this.layers].reverse();
        const specs = [{ items: bottomUp.map((l) => l.id), layers: bottomUp }];
        if (extraId) {
            // senza stato salvato il nuovo strato prende i default (come in layerParam, i campi vuoti)
            specs.push({ items: [extraId], layers: [{ outline: false, visible: true }] });
        }
        const surfacesOn = (this.surfaces || []).some((s) => s.visible);
        carryNotice(surfacesOn ? 'Surfaces are not shown in side by side.' : null);
        router.navigate(panelsRoute(specs, {
            view: this.nv.opts.sliceType,
            at: this._mm?.map((v) => Number(v.toFixed(2))),
        }), { trigger: true });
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
        if (this._keepUrl) {
            $('<div class="alert alert-warning">')
                .text('This link has a layer you cannot open: changes are not saved in the URL.')
                .appendTo($warnings);
        }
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
        this.$('.g-nifti-layers-cursor').text(cursorText(this.layers, xyz));
        this._syncUrl();
    },

    _renderList: function () {
        // la vista affiancata per ora mostra solo immagini (niente label): il pulsante resta spento con altri strati
        this.$('.g-side').prop('disabled', !this.layers.length || this.layers.some((l) => l.kind !== 'image'));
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
        this.$('.g-outline').prop('disabled', !!this._outlineUnsupported);
        // una riga per strato piu' le coordinate
        this.$('.g-nifti-layers-cursor').css('height', `${(this.layers.length + 1) * 1.5}em`);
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

    /** Legge la LUT di un item: se e' valida sostituisce la tabella dello strato, altrimenti dice perche'. */
    _loadLut: async function (layer, itemId, name) {
        let text;
        try {
            text = await itemText(itemId);
        } catch (e) {
            if (!this._destroyed) {
                layer.lutError = `Could not read the LUT item (${[401, 403].includes(e.status) ? 'access denied' : e.message || 'request failed'}).`;
                this._renderList();
            }
            return;
        }
        if (this._destroyed) {
            return;
        }
        const parsed = parseLut(text);
        if (!parsed.table.size) {
            const first = parsed.errors[0];
            layer.lutError = `Not a valid LUT: ${first?.reason || 'no entries'}${first?.line ? ` (line ${first.line})` : ''}.`;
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
        this._update();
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
        cancelAnimationFrame(this._frame);
        document.removeEventListener('keydown', this._keys, true);
        clearTimeout(this._urlTimer); // un navigate in ritardo riscriverebbe l'URL della pagina successiva
        this._stopDrag?.();
        this._clearSurfaces();
        if (this.nv) {
            this.nv.cleanup();
            this.nv.gl?.getExtension('WEBGL_lose_context')?.loseContext();
            this.nv = null;
        }
        View.prototype.destroy.apply(this, arguments);
    },
});

export default LayerView;
