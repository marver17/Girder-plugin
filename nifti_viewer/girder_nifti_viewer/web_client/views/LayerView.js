import $ from 'jquery';
import View from '@girder/core/views/View';
import events from '@girder/core/events';
import router from '@girder/core/router';
import { Niivue, NVMesh } from '@niivue/niivue';

import FreeSurferColorLUT from '../constants/FreeSurferColorLUT.json';
import { NIFTI_CONFIG } from '../constants/NiftiConfig';
import { loadSurfaceBytes, loadVolume } from '../models/volumeCache';
import {
    findCandidates, itemContext, sessionCandidates, sidecarText, surfaceFile, volumeFile,
} from '../models/layerSources';
import {
    COLORMAPS, KINDS, MAX_LAYERS, bidsEntities, boundingBox, boxesOverlap, buildLabelLut, compareRoute,
    fileVoxel, freesurferPreset, isSoftwareRenderer, keyStep, moveLayer, parseDsegTsv, parseTriple, relPath,
    remapLayers, round4, segmentationKind, sharedSpace, shortcutKey, sidecarTsvName, surfacesForUrl, switchLayers,
    addVolumes, toLabel16, voxelToMm, voxelValue,
} from '../utils/layers';
import {
    SURFACE_COLORS, assertSurfaceSize, canShowSurfaces, centerRas, hideFooterCras, readSurfaceHeader,
    surfaceFolderOf, surfacesOfBase,
} from '../utils/surfaces';
import SubjectPicker from './SubjectPicker';
import LayerViewTemplate from '../templates/layerView.pug';
import LayerListTemplate from '../templates/layerList.pug';
import '../stylesheets/layerView.styl';

const freesurferTable = new Map(FreeSurferColorLUT.map(([id, name, r, g, b]) => [id, { name, rgb: [r, g, b] }]));

/** Etichette int32/float a 16 bit, sul volume in cache: conversione senza perdita, fatta una volta. */
function asLabel16(volume) {
    const { hdr } = volume;
    // 2 uint8, 4 int16, 512 uint16: gia' adatti
    if (![2, 4, 512].includes(hdr.datatypeCode) && !volume.label16Done) {
        volume.label16Done = true; // anche quando non si converte: niente nuova scansione a ogni ridisegno
        const img = toLabel16(volume.img, hdr.scl_slope, hdr.scl_inter);
        if (img) {
            volume.img = img;
            hdr.datatypeCode = img instanceof Int16Array ? 4 : 512;
            hdr.numBitsPerVoxel = 16;
            hdr.scl_slope = 1;
            hdr.scl_inter = 0;
        }
    }
}

/** Valori interi presenti in un volume di etichette (calcolati una volta per volume). */
function presentLabels(volume) {
    if (!volume.presentLabels) {
        const slope = volume.hdr.scl_slope || 1;
        const inter = volume.hdr.scl_inter || 0;
        const values = new Set();
        let last;
        for (const raw of volume.img) {
            if (raw !== last) { // i voxel vicini sono quasi sempre uguali: molto meno lavoro per il Set
                values.add(Math.round(raw * slope + inter));
                last = raw;
            }
        }
        volume.presentLabels = [...values];
    }
    return volume.presentLabels;
}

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
        'click .g-add': function () {
            const id = this.$('.g-candidates').val();
            if (id) {
                this._addLayer(id);
            }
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
        this.surfaces = null; // superfici della sessione, da findCandidates: stato di ciascuna
        this._surfaceErrors = new Map(); // id -> messaggio, per le superfici che non si caricano
        this.nv = null;
        this.render();
    },

    render: function () {
        this.$el.html(LayerViewTemplate());
        this.memory = remembered.get(this.itemIds.join()) || { missing: [], label: '' };
        if (this.memory.missing.length) {
            this._notify(`Not available for ${this.memory.label}: ${this.memory.missing.map((m) => m.name).join(', ')}`);
        }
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
        this._renderCandidates();
        if (this.layers.length) {
            this._warnOverlap(); // ora si sa se l'URL va lasciato com'e'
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
        this._searched = true;
        this.candidates = dataset?.candidates || [];
        this._setSurfaces(dataset);
        this._renderCandidates();
        this._addPicker(dataset);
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
            onSelect: (target) => this._switchTo(target),
        });
    },

    /** Stessi strati nella sessione `target` ({sub, ses}): nuovo URL, "Indietro" torna a quella attuale. */
    _switchTo: async function (target) {
        const bottomUp = [...this.layers].reverse();
        const { candidates, surfaces } = await sessionCandidates(this.dataset, target.sub, target.ses);
        if (this._destroyed) {
            return;
        }
        const present = bottomUp.map((l) => ({
            id: l.id,
            name: l.name,
            path: relPath(l.context.chain, this.dataset),
            state: {
                colormap: l.colormap, kind: l.kind, opacity: l.opacity, visible: l.visible, outline: l.outline,
                frame: l.frame,
            },
        }));
        const { kept, missing } = switchLayers(present, this.memory.missing, this.current, target, candidates);
        const label = [target.sub, target.ses].filter(Boolean).join(' ');
        if (!kept.length) {
            this._notify(`${label} has none of the displayed volumes.`);
            return;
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
        router.navigate(route, { trigger: true });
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
     * Gruppo "Surfaces": una casella colorata per superficie della cartella della base. Le caselle esistenti
     * si aggiornano sul posto (niente ricreazione: il focus da tastiera resta).
     */
    _renderSurfaces: function () {
        const usable = this._surfacesUsable();
        const own = this._ownSurfaces();
        // con una base usabile senza `surf` proprio il gruppo vuoto non direbbe nulla: si nasconde
        this.$('.g-nifti-surfaces').toggle((this.surfaces || []).length > 0 && (!usable || own.length > 0));
        const $list = this.$('.g-surface-list');
        const ids = new Set(own.map((s) => s.id));
        $list.children('label').filter((_, el) => !ids.has($(el).find('input').attr('data-id'))).remove();
        for (const s of own) {
            let $input = $list.find('input.g-surface').filter((_, el) => el.dataset.id === s.id);
            if (!$input.length) {
                const [r, g, b] = SURFACE_COLORS[s.name.split('.')[1]];
                const $label = $('<label class="checkbox-inline">').attr('title', s.path)
                    .append($('<input class="g-surface" type="checkbox">').attr('data-id', s.id))
                    .append($('<span class="g-surface-swatch">').css('background', `rgb(${r}, ${g}, ${b})`))
                    .append($('<span>').text(s.name))
                    .appendTo($list);
                $input = $label.find('input');
            }
            $input.prop({ checked: s.visible, disabled: !usable });
        }
        const errors = [...this._surfaceErrors].filter(([id]) => ids.has(id)).map(([, text]) => text).join(' ');
        this.$('.g-surface-note').text(usable ? errors
            : 'Surfaces need a FreeSurfer volume from the same subject folder as base layer');
    },

    /** Accende, spegne e carica le superfici accese della cartella della base. Il mesh dipende dalla base (c_ras). */
    _applySurfaces: function () {
        const base = this.layers[this.layers.length - 1];
        // prima della ricerca (this.surfaces null) non c'e' nulla da fare: e il volume di base puo' non essere ancora impostato
        if (!this.nv || !base || !this.surfaces) {
            return;
        }
        const usable = this._surfacesUsable();
        const own = new Set(this._ownSurfaces().map((s) => s.id));
        for (const s of this.surfaces || []) {
            if (!this._surfacesChosen) {
                // finche' nessuno sceglie, con la GPU si accendono quelle della base attuale (anche dopo un cambio di base)
                s.visible = !this._software && usable && own.has(s.id);
            }
            const show = usable && own.has(s.id) && s.visible;
            if (show && s.baseId !== base.id && !s.loading) {
                this._loadSurface(s, base);
            }
            if (s.mesh) {
                s.mesh.visible = show && s.baseId === base.id;
            }
        }
        this._renderSurfaces();
        if (this.surfaces.length) {
            this.nv.drawScene();
        }
    },

    /** Carica una superficie e la aggiunge alla vista; un errore la spegne e resta nell'elenco degli errori. */
    _loadSurface: async function (s, base) {
        s.loading = true;
        try {
            const file = await surfaceFile(s.id, s.name);
            if (!file) {
                throw new Error('no file in the item');
            }
            assertSurfaceSize(file.size); // prima del download
            const original = await loadSurfaceBytes(file);
            const { hasCras } = readSurfaceHeader(original); // lancia se il file non e' una superficie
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
            this.nv.setMeshShader(mesh.id, 'Crosscut');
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
        this.$('.g-add').prop('disabled', true);
        this._status('Loading…');
        const data = await this._fetch(itemId);
        if (this._destroyed) {
            return;
        }
        if (data) {
            this._failed = null;
            this._insert([[data]]);
        }
        this._renderCandidates();
    },

    /** Contesto, volume e tabella di un item; null (con avviso) se non si carica. */
    _fetch: async function (itemId) {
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
            return { id: itemId, context, file, volume, tsv };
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
        const build = ([{ id, context, file, volume, tsv }, saved]) => {
            const kind = tsv !== null ? 'labels' : segmentationKind(file.name);
            const isBase = !this.nv.volumes.length;
            const preset = freesurferPreset(file.name, isBase);
            const layer = {
                id,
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
            layer.frame = Math.min(saved?.frame || 0, (volume.nFrame4D || 1) - 1);
            layer.window = round4(layer.window);
            layer.level = round4(layer.level);
            return layer;
        };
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
        const reason = [401, 403].includes(e.status) ? 'access denied'
            : e.responseJSON?.message || e.message || 'request failed';
        this._failed = `Could not load a layer (${reason}).`;
        this._status(this._failed);
    },

    /** Dopo ogni cambio dell'insieme o dell'ordine degli strati. */
    _update: function () {
        this._renderList();
        this._renderCandidates();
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
        // doppio clic: ingrandisce il riquadro della griglia, o torna alla griglia (e non azzera il contrasto)
        capture('dblclick', (e) => {
            e.preventDefault();
            e.stopPropagation();
            const tile = this.nv.tileIndex(e.offsetX * this.nv.uiData.dpr, e.offsetY * this.nv.uiData.dpr);
            const plane = this.nv.opts.sliceType === 3 ? this.nv.screenSlices[tile]?.axCorSag : 3;
            if ([0, 1, 2, 3, 4].includes(plane)) {
                this.$(`.g-view[data-view="${plane}"]`).trigger('click');
            }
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

    /** C mirino, I interpolazione, V strato in cima (confronto prima/dopo). */
    _shortcut: function (e) {
        const key = shortcutKey(e);
        if ($('.modal.in').length || !this.layers.length) {
            return;
        }
        if (key === 'c') {
            this.$('.g-crosshair').trigger('click');
        } else if (key === 'i') {
            this.$('.g-smooth').trigger('click');
        } else if (key === 'v') {
            this.layers[0].visible = !this.layers[0].visible;
            this._renderList();
            this._refresh();
        }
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
        bottomUp.forEach((layer, index) => {
            const { volume } = layer;
            volume.frame4D = layer.frame; // il volume in cache e' condiviso fra le viste
            if (layer.kind !== 'image') {
                asLabel16(volume);
            }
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
        this.nv.createOnLocationChange(); // aggiorna le letture e l'URL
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
        const voxelOf = (layer) => fileVoxel(layer.volume.hdr.affine, xyz);
        const lines = [`mm (RAS) ${xyz.map((v) => v.toFixed(1)).join(', ')}   base voxel ${voxelOf(base).join(', ')}`];
        for (const layer of this.layers.filter((l) => l.visible)) {
            const { img, hdr } = layer.volume;
            const offset = layer.frame * hdr.dims[1] * hdr.dims[2] * hdr.dims[3];
            let value = voxelValue(offset ? img.subarray(offset) : img, hdr.dims, voxelOf(layer),
                hdr.scl_slope, hdr.scl_inter);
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
        // una riga per strato piu' le coordinate
        this.$('.g-nifti-layers-cursor').css('height', `${(this.layers.length + 1) * 1.5}em`);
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
