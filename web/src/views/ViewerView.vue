<script setup>
/**
 * Viewer a strati con 1-4 pannelli (porting di nifti_viewer/views/LayerView.js). Ogni pannello e' in viewerPane.js;
 * strati, etichette, LUT, lettere, superfici e scala collegata vengono dai moduli di nifti_viewer. La colonna a
 * destra agisce sul pannello attivo.
 */
import {
    mdiArrowDown, mdiArrowLeft, mdiArrowUp, mdiClose, mdiCrosshairs, mdiDockRight, mdiFolderImage, mdiLinkVariant,
    mdiMagnifyMinusOutline, mdiMagnifyPlusOutline, mdiBlur, mdiCompassOutline, mdiCubeOutline, mdiFitToScreenOutline,
} from '@mdi/js';
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import {
    findCandidates, itemText, loadLayer, sessionCandidates,
} from '../../../nifti_viewer/girder_nifti_viewer/web_client/models/layerSources.js';
import {
    MAX_LEGEND_LABELS, labelCentroidVoxel, legendEntries, legendFileName, nearestLabelVoxel, parseLut,
} from '../../../nifti_viewer/girder_nifti_viewer/web_client/utils/labels.js';
import {
    COLORMAPS, MAX_LAYERS, VOLUME_RE, bidsEntities, boundingBox, boxesOverlap, freesurferPreset, layerViewState, moveLayer,
    parseTriple, relPath, remapLayers, sharedSpace, shortcutKey, skippedNotice, surfacesForUrl, switchLayers,
    voxelToMm,
} from '../../../nifti_viewer/girder_nifti_viewer/web_client/utils/layers.js';
import { carryNotice, takeNotice } from '../../../nifti_viewer/girder_nifti_viewer/web_client/utils/notice.js';
import {
    orientationLabelsSaved, saveOrientationLabels,
} from '../../../nifti_viewer/girder_nifti_viewer/web_client/utils/orientation.js';
import {
    MAX_PANELS, MAX_PANEL_LAYERS, cursorMode, cursorTargets, linkedPans, pickerPane, sharedFromPan, zoomPan,
} from '../../../nifti_viewer/girder_nifti_viewer/web_client/utils/panels.js';
import { cursorText, freesurferTable, labelInfo } from '../../../nifti_viewer/girder_nifti_viewer/web_client/utils/render.js';
import { restRequest } from '../api/rest.js';
import ItemPicker from '../components/ItemPicker.vue';
import ReviewPanel from '../components/ReviewPanel.vue';
import ViewerHistogram from '../components/ViewerHistogram.vue';
import ViewerLabels from '../components/ViewerLabels.vue';
import ViewerOpenDialog from '../components/ViewerOpenDialog.vue';
import ViewerSubjects from '../components/ViewerSubjects.vue';
import { layerTitle } from '../bidsName.js';
import { labelAt } from '../labelList.js';
import { fromHex, surfaceSections, toHex, withExtraSurfaces } from '../surfaces.js';
import { allSubjects, linkFor, loadError, readLink } from '../viewer.js';
import { TEXT } from '../viewerText.js';
import {
    applyPane, applySurfaces, attachPane, baseOf, clearSurfaces, createPane, destroyPane, identity, insertLayers, refreshPane,
    removeLayer, setOverlay, setSurfaces, statsOf, styleSurface, surfaceNotes,
} from '../viewerPane.js';
import { COLORMAP_STOPS, MAP_DEFAULTS, findOverlays, isAnnot } from '../surfaceOverlay.js';

const VIEWS = TEXT.views;
const PANEL_KEY = 'ng.viewer.panel';
const WIDTH_KEY = 'ng.viewer.width';
const SIDE = { min: 260, max: 720, initial: 360 };
const AXIAL_NOTICE = 'Showing the axial plane with 3 or more views open: choose "4 planes" to see all planes.';

const route = useRoute();
const router = useRouter();
// la vista si ricrea a ogni percorso: confronto e rassegna non si mescolano
const review = route.path === '/nifti/review';
const reviewKey = ref(0); // cambia a ogni caso: il pannello esiti si ricrea
const reviewReady = ref(false);

// i pannelli non sono reattivi: dopo ogni modifica `bump` ricalcola l'istantanea `ui`
const panes = shallowRef([]);
const rev = ref(0);
const bump = () => {
    rev.value++;
};
const activeKey = ref(0);
const readouts = reactive({});
const errors = ref([]);
const notice = ref('');
const message = ref('');
const subject = shallowRef(null); // {dataset, sub, ses} del selettore soggetto/sessione
const view = ref(3);
const orientation = ref(orientationLabelsSaved());
const crosshair = ref(true);
const smooth = ref(true);
const render3d = ref(true);
const linked = ref(true);
const panelOpen = ref(localStorage.getItem(PANEL_KEY) !== 'closed');
// colonna di destra: larghezza trascinabile e ricordata
const clampSide = (px) => Math.round(Math.max(SIDE.min, Math.min(px, SIDE.max, window.innerWidth * 0.6)));
const sideWidth = ref(clampSide(Number(localStorage.getItem(WIDTH_KEY)) || SIDE.initial));
function setSide(px) {
    sideWidth.value = clampSide(px);
    localStorage.setItem(WIDTH_KEY, sideWidth.value);
}
function dragSide(event) {
    event.preventDefault();
    event.target.focus();
    const right = event.target.parentElement.getBoundingClientRect().right;
    const move = (m) => setSide(right - m.clientX);
    const up = () => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
}
function keySide(event) {
    const next = { ArrowLeft: sideWidth.value + 16, ArrowRight: sideWidth.value - 16,
        Home: SIDE.min, End: SIDE.max }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setSide(next);
}
const titleOf = (l) => layerTitle(l.name, bidsEntities([l.name, ...l.context.chain.map((c) => c.name)]));
const gotoText = ref('');
const gotoUnit = ref('mm');
const complete = ref(true); // un link con strati non apribili non si riscrive
const openDialog = ref(null);

const canvases = new Map();
const memory = new Map(); // id mostrati -> {label, panes: [{missing, slot, empty}]}, per P/N e "Indietro"
let shared = { zoom: 1, offset: [0, 0, 0] };
let generation = 0;
let ready = false;
let syncing = false;
let written = '';
let surfacesLink;
let urlTimer = 0;
let linkFrame = 0;

const active = () => panes.value.find((p) => p.key === activeKey.value) ?? panes.value[0] ?? null;
const filled = () => panes.value.filter((p) => p.layers.length);
const fail = (text) => {
    if (!errors.value.includes(text)) errors.value = [...errors.value, text];
};

const ui = computed(() => {
    rev.value; // eslint-disable-line no-unused-expressions
    const pane = active();
    const shown = filled();
    const many = panes.value.length > 1;
    const warnings = [];
    const { warning: said } = cursorMode(shown.map(identity));
    // nel modulo condiviso i riquadri sono "panels": qui si chiamano "views"
    const warning = allSubjects(said, shown.map(identity))?.replace(/panels/g, 'views').replace(/^Panels/, 'Views');
    if (warning && linked.value) warnings.push(`${warning}.`);
    panes.value.forEach((p, i) => {
        const base = baseOf(p);
        const box = (l) => boundingBox(l.volume.hdr.affine, l.volume.hdr.dims);
        for (const l of base ? p.layers.slice(1).filter((x) => !boxesOverlap(box(base), box(x))) : []) {
            warnings.push(`${many ? `View ${i + 1}: ` : ''}“${l.name}” does not overlap the base image in space: `
                + 'check the affines.');
        }
    });
    return {
        panes: [...panes.value],
        pane,
        many,
        warnings,
        layers: pane ? [...pane.layers].reverse() : [],
        surfaces: pane ? [...pane.surfaces] : [],
        notes: pane ? surfaceNotes(pane) : [],
        loading: panes.value.some((p) => p.loading),
        software: panes.value.some((p) => p.software),
        disclaimer: panes.value.some((p) => p.layers.some((l) => l.kind !== 'image' || l.context.isDerivative)),
    };
});

// --- istogramma ---

// lo strato di cui si mostra l'istogramma: quello scelto, o la prima immagine dall'alto
const histKey = ref('');
const histLayer = computed(() => {
    const images = ui.value.layers.filter((l) => l.kind === 'image');
    return images.find((l) => l.id === histKey.value) ?? images[images.length - 1] ?? null;
});
const histValues = computed(() => {
    rev.value; // eslint-disable-line no-unused-expressions
    const l = histLayer.value;
    return l && { layer: l, stats: statsOf(l), window: l.window, level: l.level,
        freesurfer: freesurferPreset(l.name, l === baseOf(ui.value.pane)) };
});

// --- elenco delle label ---

const labelKey = ref('');
const labelLayer = computed(() => {
    const found = ui.value.layers.filter((l) => l.kind !== 'image');
    return found.find((l) => l.id === labelKey.value) ?? found[0] ?? null;
});
function rowsOf(layer) {
    const { frames, values } = labelInfo(layer.volume);
    // un'immagine di intensita' messa a "Labels" non ha un elenco sensato
    if (values.length > MAX_LEGEND_LABELS) return null;
    const table = layer.table || (layer.kind === 'freesurfer' ? freesurferTable : null);
    return legendEntries(frames[Math.min(layer.frame, frames.length - 1)], table, layer.volume.hdr.affine);
}
const labelValues = computed(() => {
    rev.value; // eslint-disable-line no-unused-expressions
    const l = labelLayer.value;
    if (!l) return null;
    const who = bidsEntities([l.name, ...l.context.chain.map((c) => c.name)]);
    return { layer: l, rows: rowsOf(l), hidden: l.hidden, isolated: l.isolated,
        fileName: legendFileName(who, /desc-([A-Za-z0-9]+)/.exec(l.name)?.[1]) };
});
// la label sotto il mirino: la lettura cambia a ogni spostamento
const labelUnderCursor = computed(() => {
    const l = labelLayer.value;
    const pane = ui.value.pane;
    return l && pane?.mm && readouts[pane.key] ? labelAt(l, pane.mm) : null;
});
function setLabels({ hidden, isolated }) {
    const layer = labelLayer.value;
    layer.isolated = isolated;
    set(layer, 'hidden', hidden);
}
/** Porta il mirino sul voxel della label piu' vicino al suo centroide. */
function goToLabel(label) {
    const { volume, frame } = labelLayer.value;
    const { frames } = labelInfo(volume);
    const stat = frames[Math.min(frame, frames.length - 1)].get(label);
    if (!stat) return;
    const { img, hdr } = volume;
    const voxel = nearestLabelVoxel(img, hdr.dims.slice(1, 4), frame, label, labelCentroidVoxel(stat),
        hdr.scl_slope || 1, hdr.scl_inter || 0);
    if (voxel) moveCursor(ui.value.pane, voxelToMm(hdr.affine, [voxel.i, voxel.j, voxel.k]));
}

// --- URL ---

const surfaceIds = () => {
    const all = panes.value.flatMap((p) => p.surfaces);
    return surfacesForUrl({
        found: !!all.length && panes.value.some((p) => p.surfacesChosen),
        visible: [...new Set(all.filter((s) => s.visible).map((s) => s.id))],
        fromLink: surfacesLink,
        software: panes.value.some((p) => p.software),
    });
};

async function writeUrlNow() {
    clearTimeout(urlTimer);
    if (!ready || !filled().length) return;
    const shown = filled();
    const ids = shown.map((p) => p.layers.map((l) => l.id).join()).join('|');
    memory.set(ids, { label: memory.get(ids)?.label ?? '',
        panes: panes.value.map((p) => ({ missing: p.missing, empty: !p.layers.length, slot: p.slot })) });
    if (!complete.value) return;
    const link = linkFor(panes.value, { view: view.value, at: shown[0].mm, surfaces: surfaceIds() });
    written = router.resolve(link).fullPath;
    await router.replace(link);
}
function syncUrl() {
    clearTimeout(urlTimer);
    if (ready) urlTimer = setTimeout(writeUrlNow, 300);
}

// --- cursore, scala, zoom e pan collegati ---

const mode = () => cursorMode(filled().map(identity)).mode;

/** Pixel per mm a zoom 1 (dall'ultimo disegno) e centro del campo di vista del pannello, o null. */
function geometry(pane) {
    if (!pane.layers.length) return null;
    const { nv } = pane;
    const tile = nv.screenSlices.find((t) => t.axCorSag >= 0 && t.axCorSag < 3 && t.fovMM?.length);
    if (!tile) return null;
    const ppm = tile.leftTopWidthHeight[2] / Math.abs(tile.fovMM[0]) / nv.scene.pan2Dxyzmm[3];
    const { mnMM, mxMM } = nv.opts.isSliceMM ? nv.screenFieldOfViewExtendedMM(0) : nv.screenFieldOfViewExtendedVox(0);
    return ppm > 0 && Number.isFinite(ppm) ? { ppm, center: [0, 1, 2].map((i) => (mnMM[i] + mxMM[i]) / 2) } : null;
}

/** Stessa scala in mm, stesso zoom e stesso pan in tutti i pannelli. */
function link() {
    cancelAnimationFrame(linkFrame);
    linkFrame = 0;
    const list = panes.value.filter((p) => p.nv && !p.dead);
    for (const { nv } of list) {
        const { canvas, uiData } = nv;
        // la geometria si legge da un disegno alla misura attuale del riquadro
        if (Math.abs(canvas.width - canvas.offsetWidth * uiData.dpr) > 1
            || Math.abs(canvas.height - canvas.offsetHeight * uiData.dpr) > 1) nv.resizeListener();
        else nv.drawScene();
    }
    if (!linked.value || list.length < 2) return;
    linkedPans(list.map(geometry), shared, mode()).forEach((pan, i) => {
        if (pan) {
            list[i].nv.scene.pan2Dxyzmm = pan;
            list[i].nv.drawScene();
        }
    });
}
const scheduleLink = () => {
    linkFrame = linkFrame || requestAnimationFrame(link);
};

/** L'utente ha cambiato zoom o pan di un pannello: se collegati, diventa quello di tutti. */
function capture(pane, pan = pane.nv.scene.pan2Dxyzmm) {
    const geoms = panes.value.map(geometry);
    const index = panes.value.indexOf(pane);
    if (linked.value && geoms.filter(Boolean).length > 1 && geoms[index]) {
        shared = sharedFromPan(geoms, index, Array.from(pan), mode());
        link();
    } else {
        pane.nv.scene.pan2Dxyzmm = Array.from(pan);
        pane.nv.drawScene();
    }
}

function moveCursor(pane, mm) {
    const frac = pane.nv.mm2frac(mm, 0, true);
    pane.nv.scene.crosshairPos = [frac[0], frac[1], frac[2]];
    pane.nv.drawScene();
    pane.nv.createOnLocationChange();
}

/** Riporta il cursore di `source` sugli altri pannelli: in mm, o per posizione relativa fra soggetti diversi. */
function syncCursor(source) {
    if (!linked.value || !source?.mm) return;
    syncing = true;
    try {
        const bases = panes.value.map((p) => {
            const base = baseOf(p);
            return base ? { affine: base.volume.hdr.affine, dims: base.volume.hdr.dims } : null;
        });
        cursorTargets(mode(), panes.value.indexOf(source), source.mm, bases).forEach((mm, i) => {
            if (mm) moveCursor(panes.value[i], mm);
        });
    } finally {
        syncing = false;
    }
}

function onLocation(pane) {
    if (!pane.layers.length) return;
    readouts[pane.key] = cursorText([...pane.layers].reverse(), pane.mm)
        .replace('base voxel', 'voxel (base image, 0-based)');
    if (ready && !syncing) syncCursor(pane);
    syncUrl();
}

// --- pannelli e strati ---

function newPane() {
    const pane = createPane();
    pane.loading = true;
    return pane;
}

/** Aggancia NiiVue al canvas appena montato. Ritorna false se il browser non ha WebGL2. */
function attach(pane) {
    try {
        attachPane(pane, canvases.get(pane.key), {
            view: view.value, orientation: orientation.value, crosshair: crosshair.value, smooth: smooth.value,
        }, {
            location: onLocation,
            pan: capture,
            resize: scheduleLink,
            dblClick: (plane) => {
                if (VIEWS.some(([value]) => value === plane) && !(plane === 4 && panes.value.length > 1)) setView(plane);
            },
            change: (p) => {
                refreshPane(p);
                bump();
                syncUrl();
            },
        });
        return true;
    } catch {
        pane.loading = false;
        fail('This browser could not start the 3D graphics (WebGL2). Turn on hardware acceleration or use another browser.');
        return false;
    }
}

/** Il 3D sta solo con un pannello; il riquadro 3D della griglia segue l'interruttore. */
function layout() {
    const many = panes.value.length > 1;
    for (const p of panes.value) {
        if (p.nv) p.nv.opts.multiplanarShowRender = !many && render3d.value ? 1 : 0;
    }
    if (many && view.value === 4) setView(3);
}

async function fetchLayer(id) {
    try {
        return await loadLayer(id);
    } catch (e) {
        fail(loadError(e));
        return null;
    }
}

/** La LUT scelta da un item, presente nei link della UI di oggi. */
async function loadLut(pane, layer) {
    try {
        const { table } = parseLut(await itemText(layer.lutItemId));
        if (!table.size) throw new Error('no entries');
        layer.table = table;
        layer.lutName = 'from item';
    } catch (e) {
        layer.lutError = `Could not read the label table (LUT): ${e.responseJSON?.message || e.message || 'request failed'}`;
    }
    if (!pane.dead) {
        applyPane(pane);
        bump();
    }
}

function insert(pane, entries) {
    const added = insertLayers(pane, entries, (e) => fail(loadError(e)));
    if (added < entries.length) complete.value = false;
    pane.loading = false;
    for (const layer of pane.layers.filter((l) => l.lutItemId && !l.lutName)) loadLut(pane, layer);
    bump();
    return added;
}

const getJson = (url, data) => restRequest({ url, data, error: null });

// --- tabella delle label da un item ---

const imagePicker = ref(null);
const lutPicker = ref(null);
let lutTarget = null;
const openImageFromGirder = (id) => router.push(`/nifti/compare?items=${id}`);
function chooseLut(layer) {
    lutTarget = { pane: active(), layer };
    lutPicker.value.open(layer.context.chain);
}
async function lutPicked(id) {
    const { pane, layer } = lutTarget;
    if (pane.dead || !pane.layers.includes(layer)) return;
    const before = { table: layer.table, lutName: layer.lutName, lutItemId: layer.lutItemId };
    Object.assign(layer, { lutItemId: id, lutName: '', lutError: '' });
    await loadLut(pane, layer);
    // LUT non leggibile: resta quella di prima, e il link non la nomina
    if (!layer.lutName) Object.assign(layer, before);
    syncUrl();
    bump();
}

/** Volumi e superfici della sessione della base. */
async function findSession(pane) {
    let dataset;
    try {
        dataset = await findCandidates(baseOf(pane).context);
    } catch (e) {
        fail(`Could not list the other images of this session: ${e.responseJSON?.message || 'request failed'}`);
        return;
    }
    const surfaces = await withExtraSurfaces(dataset.surfaces, getJson).catch(() => dataset.surfaces);
    if (pane.dead) return;
    pane.dataset = dataset;
    pane.candidates = dataset.candidates;
    setSurfaces(pane, surfaces, surfacesLink, () => {
        bump();
        syncUrl();
    });
    updateSubject();
    bump();
    if (!surfaces.length) return;
    // stesso soggetto e sessione delle superfici: stanno nella stessa ricostruzione
    const overlays = await findOverlays(surfaces, getJson).catch(() => []);
    if (pane.dead || pane.dataset !== dataset) return;
    pane.overlays = overlays;
    bump();
}

/** Il selettore di soggetto resta finche' un pannello sta sul soggetto che mostra. */
function updateSubject() {
    const list = panes.value.map((p) => ({ ...identity(p), root: p.dataset?.root?._id }));
    const current = subject.value && { sub: subject.value.sub, ses: subject.value.ses, root: subject.value.dataset.root._id };
    const index = pickerPane(list, current);
    if (index !== null) {
        const { sub, ses } = list[index];
        subject.value = { dataset: panes.value[index].dataset, sub, ses };
    }
}

function destroyAll() {
    panes.value.forEach(destroyPane);
    canvases.clear();
    for (const key of Object.keys(readouts)) delete readouts[key];
    cancelAnimationFrame(linkFrame);
    linkFrame = 0;
}

// --- rassegna QC ---

/** Un pannello vuoto per il caso: le immagini le chiede il pannello esiti con `showCase`. Niente URL ne' sessione. */
async function loadCase() {
    const job = ++generation;
    clearTimeout(urlTimer);
    ready = false;
    reviewReady.value = false;
    destroyAll();
    errors.value = [];
    message.value = '';
    notice.value = '';
    const pane = newPane();
    pane.loading = false;
    view.value = 3;
    panes.value = [pane];
    activeKey.value = pane.key;
    bump();
    await nextTick();
    if (job !== generation || !attach(pane)) return;
    // trascinare un file sul canvas non deve sostituire l'immagine del caso
    pane.nv.opts.dragAndDropEnabled = false;
    layout();
    reviewKey.value++;
    reviewReady.value = true;
}

/** Strati del caso, dal basso in alto: la base entra per prima, senza di lei nessun overlay. */
async function showCase(layers, revision) {
    const job = generation;
    const pane = panes.value[0];
    pane.loading = true;
    bump();
    const errorsById = new Map();
    const loaded = await Promise.all(layers.map((l) => loadLayer(l.itemId, revision).catch((e) => {
        errorsById.set(l.itemId, loadError(e));
        return null;
    })));
    if (job !== generation) return { loadedIds: new Set(), errors: errorsById };
    const entry = (i) => [loaded[i], {
        ...(typeof layers[i].contour === 'boolean' && { outline: layers[i].contour }),
        ...(Number.isFinite(layers[i].opacity) && { opacity: layers[i].opacity }),
    }];
    if (loaded[0] && insert(pane, [entry(0)]) === 1) {
        insert(pane, loaded.map((_, i) => i).slice(1).filter((i) => loaded[i]).map(entry));
    }
    pane.loading = false;
    bump();
    return { loadedIds: new Set(pane.layers.map((l) => l.id)), errors: errorsById };
}

/** F: spegne tutto tranne la base, e al secondo tasto rimette com'era. */
function flicker(off) {
    const pane = panes.value[0];
    for (const layer of pane.layers.slice(1)) {
        if (off) {
            layer.flickerSaved = layer.visible;
            layer.visible = false;
        } else {
            layer.visible = layer.flickerSaved ?? true;
        }
    }
    applyPane(pane);
    bump();
}

/** Costruisce i pannelli da un link. */
async function load(query) {
    const job = ++generation;
    clearTimeout(urlTimer);
    ready = false;
    destroyAll();
    errors.value = [];
    message.value = '';
    complete.value = true;
    shared = { zoom: 1, offset: [0, 0, 0] };
    const { panels: specs, state, hasView } = readLink(query);
    surfacesLink = state.surfaces;
    const kept = memory.get(specs.map((p) => p.items.join()).join('|'));
    const notes = [];
    const lost = kept?.panes.flatMap((p) => p.missing) ?? [];
    if (lost.length) notes.push(`Not available for ${kept.label}: ${lost.map((m) => m.name).join(', ')}.`);
    const carried = takeNotice();
    if (carried) notes.push(carried);
    // i pannelli svuotati da P/N non stanno nell'URL: la memoria dice dov'erano
    const queue = [...specs];
    const slots = (kept?.panes.length ?? 0) > queue.length
        ? kept.panes.map((p) => (p.empty ? { items: [], layers: [] } : queue.shift())).filter(Boolean) : queue;
    const list = slots.map(newPane);
    list.forEach((p, i) => {
        p.slot = kept?.panes[i]?.slot ?? {};
        p.missing = kept?.panes[i]?.missing ?? [];
    });
    view.value = state.view ?? 3;
    if (!hasView && list.length > 2) {
        view.value = 0;
        notes.push(AXIAL_NOTICE);
    }
    notice.value = notes.join(' ');
    panes.value = list;
    activeKey.value = list[0]?.key ?? 0;
    bump();
    await nextTick();
    if (job !== generation || !list.every(attach)) return;
    layout();
    const loaded = await Promise.all(slots.map((spec) => Promise.all(spec.items.map(fetchLayer))));
    if (job !== generation) return;
    if (loaded.some((l) => l.includes(null))) complete.value = false;
    syncing = true;
    list.forEach((pane, i) => insert(pane, loaded[i].map((data, j) => [data, slots[i].layers[j]]).filter(([data]) => data)));
    syncing = false;
    const first = filled()[0];
    if (first) {
        activeKey.value = first.key;
        if (state.at) {
            if (inside(first, state.at)) moveCursor(first, state.at);
        }
        first.mm = Array.from(first.nv.frac2mm(first.nv.scene.crosshairPos, 0, true)).slice(0, 3);
        first.nv.createOnLocationChange();
        syncCursor(first);
        link();
        ready = true;
        syncUrl();
    }
    bump();
    // il selettore segue subito (es. "Indietro"), senza aspettare la ricerca della sessione
    if (subject.value) {
        const { dataset } = subject.value;
        for (const p of filled()) {
            if (baseOf(p).context.chain.some((c) => c._id === dataset.root._id)) p.dataset = dataset;
        }
        updateSubject();
    }
    // non si aspetta: P/N e i controlli valgono appena le immagini sono a video
    filled().forEach((p) => {
        p.session = findSession(p);
    });
}

const inside = (pane, mm) => [...pane.nv.mm2frac(mm, 0, true)].slice(0, 3).every((v) => v >= 0 && v <= 1);

async function addLayer(itemId, pane) {
    if (pane.layers.length >= MAX_LAYERS || pane.layers.some((l) => l.id === itemId)) return;
    pane.loading = true;
    bump();
    const data = await fetchLayer(itemId);
    if (pane.dead) return;
    const wasEmpty = !pane.layers.length;
    syncing = true;
    const added = data ? insert(pane, [[data]]) : 0;
    syncing = false;
    pane.loading = false;
    link();
    bump();
    syncUrl();
    if (added && wasEmpty) {
        pane.session = findSession(pane);
        await pane.session;
    }
}

async function addPane(itemId) {
    if (panes.value.length >= MAX_PANELS) return;
    const source = active();
    const pane = newPane();
    panes.value = [...panes.value, pane];
    bump();
    await nextTick();
    if (pane.dead || !attach(pane)) return;
    layout();
    await addLayer(itemId, pane);
    if (pane.dead) return;
    if (!pane.layers.length) {
        closePane(pane);
        return;
    }
    activeKey.value = pane.key;
    // con 3 o 4 pannelli i quattro riquadri sono troppo piccoli
    if (panes.value.length === 3 && view.value === 3) {
        setView(0);
        notice.value = AXIAL_NOTICE;
    }
    link();
    syncCursor(source);
    bump();
    syncUrl();
}

function closePane(pane) {
    if (panes.value.length <= 1) return;
    destroyPane(pane);
    delete readouts[pane.key];
    panes.value = panes.value.filter((p) => p !== pane);
    if (activeKey.value === pane.key) activeKey.value = panes.value[0].key;
    if (panes.value.length < 3 && notice.value === AXIAL_NOTICE) notice.value = '';
    bump();
    updateSubject();
    nextTick(() => {
        layout();
        link();
        syncUrl();
    });
}

function setActive(pane) {
    if (activeKey.value !== pane.key) {
        activeKey.value = pane.key;
        bump();
    }
}

async function openImage() {
    if (review) return;
    const target = active();
    const source = target?.layers.length ? target : filled()[0];
    if (!source || ui.value.loading) return;
    const job = generation;
    await source.session; // senza, l'elenco si aprirebbe vuoto
    if (job !== generation) return;
    const total = panes.value.reduce((n, p) => n + p.layers.length, 0);
    const full = total >= MAX_PANEL_LAYERS ? `Limit of ${MAX_PANEL_LAYERS} layers in the viewer reached.` : null;
    const who = identity(source);
    openDialog.value.open({
        dataset: source.dataset,
        current: { sub: who.sub, ses: who.ses },
        candidates: source.candidates,
        surfaces: target === source ? target.surfaces : [],
        loaded: target.layers.map((l) => l.id),
        overlayName: panes.value.length > 1 ? `${TEXT.addOnTop} on view ${panes.value.indexOf(target) + 1}` : null,
        overlayBlocked: target.layers.length >= MAX_LAYERS ? `Limit of ${MAX_LAYERS} layers reached.` : full,
        newBlocked: panes.value.length >= MAX_PANELS ? `Limit of ${MAX_PANELS} views reached.` : full,
    });
}
/** Al posto delle immagini del pannello attivo: la nuova diventa la base. */
async function replaceImage(id) {
    const pane = active();
    const data = await fetchLayer(id);
    if (!data || pane.dead) return;
    const before = pane.mm; // il punto di questa vista, da ritrovare nell'immagine nuova
    syncing = true; // gia' durante la rimozione: gli altri pannelli non seguono i mirini intermedi
    for (const layer of [...pane.layers]) removeLayer(pane, layer);
    clearSurfaces(pane);
    Object.assign(pane, { surfaces: [], surfacesChosen: false, missing: [] });
    insert(pane, [[data]]);
    if (pane.layers.length) {
        // se il punto e' fuori dal volume nuovo, quello di un'altra vista solo se dello stesso soggetto
        const { sub } = identity(pane);
        const mate = sub && panes.value.find((p) => p !== pane && p.layers.length && identity(p).sub === sub);
        const mm = [before, linked.value && mate?.mm].find((m) => m && inside(pane, m));
        if (mm) moveCursor(pane, mm);
    }
    syncing = false;
    link();
    syncUrl();
    pane.session = findSession(pane);
}

function picked(action, id) {
    if (action === 'new') return addPane(id);
    if (action === 'replace') return replaceImage(id);
    if (action === 'surface') return setSurface(active().surfaces.find((s) => s.id === id), 'visible', true);
    return addLayer(id, active());
}

/**
 * Stessi strati nella sessione `target` in tutti i pannelli del soggetto attuale: nuovo URL ("Indietro" torna a
 * quella di prima). I pannelli di altri soggetti restano. False, senza cambiare nulla, se li' non c'e' niente.
 */
async function switchTo(target, { skipped = 0 } = {}) {
    const job = generation;
    const { dataset, sub: fromSub, ses: fromSes } = subject.value;
    const plan = panes.value.map((pane) => {
        const { sub, ses } = identity(pane);
        const moves = sub === fromSub && (!pane.dataset || pane.dataset.root?._id === dataset.root._id);
        // un pannello su un'altra sessione dello stesso soggetto tiene la sua: cambia solo il soggetto
        const to = moves ? { sub: target.sub, ses: ses === fromSes ? target.ses : ses } : null;
        return { pane, to: to && (to.sub !== sub || to.ses !== ses) ? to : null, from: { sub, ses } };
    });
    const sessions = await Promise.all(plan.map(async (p) => {
        if (!p.to) return null;
        const found = await sessionCandidates(dataset, p.to.sub, p.to.ses);
        return { ...found, surfaces: await withExtraSurfaces(found.surfaces, getJson).catch(() => found.surfaces) };
    }));
    // uscendo dal viewer mentre si cercava non si deve tornare indietro da soli
    if (job !== generation) return true;
    let surfacesFound = false;
    const surfacesOn = [];
    const results = plan.map(({ pane, to, from }, i) => {
        const on = pane.surfaces.filter((s) => s.visible);
        if (!to) {
            surfacesOn.push(...on.map((s) => s.id));
            return { kept: pane.layers.map((l) => ({ id: l.id, state: l })), missing: pane.missing, slot: pane.slot };
        }
        const { candidates, surfaces } = sessions[i];
        surfacesFound = surfacesFound || surfaces.length > 0;
        // le superfici accese restano se la nuova sessione ha lo stesso file (nome BIDS)
        surfacesOn.push(...remapLayers(on, from, to, surfaces).filter(Boolean));
        // window/level dipendono dal volume: si ricalcolano
        const present = pane.layers.map((l) => ({
            id: l.id, name: l.name, path: relPath(l.context.chain, dataset), state: layerViewState(l),
        }));
        const found = switchLayers(present, pane.missing, from, to, candidates);
        const newBase = candidates.find((c) => c.id === found.kept[0]?.id);
        return { ...found, moved: true, slot: { name: newBase?.name || baseOf(pane)?.name, ...to }, newBase };
    });
    if (!results.some((r) => r.moved && r.kept.length)) return false;
    const [first] = results;
    const oldBase = baseOf(panes.value[0]);
    const chosen = surfacesFound && panes.value.some((p) => p.surfacesChosen);
    const next = linkFor(results.map((r) => ({ layers: r.kept.map((k) => ({ ...k.state, id: k.id })) })), {
        view: view.value,
        at: first.moved && first.newBase && oldBase && sharedSpace(oldBase.name, first.newBase.name)
            ? panes.value[0].mm : null,
        surfaces: surfacesForUrl({ found: chosen, visible: [...new Set(surfacesOn)],
            fromLink: undefined, software: ui.value.software }),
    });
    memory.set(results.filter((r) => r.kept.length).map((r) => r.kept.map((k) => k.id).join()).join('|'), {
        label: [target.sub, target.ses].filter(Boolean).join(' '),
        panes: results.map((r) => ({ missing: r.missing, empty: !r.kept.length, slot: r.slot })),
    });
    const stay = plan.map((p, i) => (p.to || plan.length === 1 || identity(p.pane).sub === target.sub ? null : i + 1))
        .filter(Boolean);
    await writeUrlNow(); // la voce di cronologia che si lascia ha lo stato attuale
    carryNotice([skipped ? skippedNotice(skipped) : null,
        stay.length ? `View ${stay.join(', ')} not changed (other subject or dataset).` : null]
        .filter(Boolean).join(' ') || null);
    ready = false;
    subject.value = { dataset, sub: target.sub, ses: target.ses };
    written = router.resolve(next).fullPath;
    await router.push(next);
    await load(route.query);
    return true;
}

// --- controlli ---

/** Modifica uno strato del pannello attivo. */
function set(layer, key, value) {
    layer[key] = value;
    refreshPane(active());
    bump();
    syncUrl();
}
function setFrame(layer, event) {
    set(layer, 'frame', Math.min(Math.max(Math.round(Number(event.target.value)) || 1, 1), layer.volume.nFrame4D) - 1);
}
function move(layer, delta) {
    const pane = active();
    pane.layers = moveLayer(pane.layers, pane.layers.indexOf(layer), delta);
    applyPane(pane);
    applySurfaces(pane);
    bump();
    syncUrl();
}
function remove(layer) {
    removeLayer(active(), layer);
    bump();
    syncUrl();
}
function setWindow({ window, level }) {
    const layer = histLayer.value;
    layer.window = window;
    set(layer, 'level', level);
}

function setSurface(surfaces, key, value) {
    const pane = active();
    for (const surface of [surfaces].flat()) {
        surface[key] = value;
        if (key === 'visible') pane.surfaceErrors.delete(surface.id);
        else styleSurface(pane, surface);
    }
    if (key === 'visible') {
        pane.surfacesChosen = true;
        applySurfaces(pane);
    } else {
        bump();
    }
}
const overlayNames = computed(() => [...new Set((ui.value.pane?.overlays ?? []).map((o) => o.name))]);
const overlayChoice = computed(() => {
    rev.value; // eslint-disable-line no-unused-expressions
    const choice = ui.value.pane?.overlay;
    return choice && { ...choice, gradient: COLORMAP_STOPS[choice.colormap]?.join(', ') };
});
function chooseOverlay(name) {
    setOverlay(active(), name ? { name, ...(!isAnnot(name) && MAP_DEFAULTS[name]) } : null);
    bump();
}
function styleOverlay(key, value) {
    if (value === '' || Number.isNaN(value)) return;
    setOverlay(active(), { ...active().overlay, [key]: value });
    bump();
}

/** Il preset di "Show": solo white e pial. */
function showCortex() {
    const cortex = (s) => /\.(white|pial)$/.test(s.name);
    setSurface(ui.value.surfaces.filter((s) => !cortex(s)), 'visible', false);
    setSurface(ui.value.surfaces.filter(cortex), 'visible', true);
}

function setView(value) {
    view.value = value;
    panes.value.forEach((p) => p.nv?.setSliceType(value));
    if (notice.value === AXIAL_NOTICE) notice.value = '';
    scheduleLink();
    syncUrl();
}
const redraw = (change) => panes.value.forEach((p) => {
    if (p.nv) {
        change(p.nv);
        p.nv.drawScene();
    }
});
function toggleOrientation() {
    orientation.value = !orientation.value;
    saveOrientationLabels(orientation.value);
    redraw((nv) => {
        nv.opts.isOrientationTextVisible = orientation.value;
    });
}
function toggleCrosshair() {
    crosshair.value = !crosshair.value;
    redraw((nv) => nv.setCrosshairWidth(crosshair.value ? 1 : 0));
}
function toggleSmooth() {
    smooth.value = !smooth.value;
    redraw((nv) => nv.setInterpolation(!smooth.value));
}
function toggleRender() {
    render3d.value = !render3d.value;
    layout();
    redraw(() => {});
    scheduleLink();
}
function toggleLinked() {
    linked.value = !linked.value;
    if (linked.value) {
        syncCursor(active());
        capture(active());
    }
    bump();
}
function togglePanel() {
    panelOpen.value = !panelOpen.value;
    localStorage.setItem(PANEL_KEY, panelOpen.value ? 'open' : 'closed');
}
function zoom(factor) {
    const pane = active();
    if (!factor) {
        shared = { zoom: 1, offset: [0, 0, 0] };
        redraw((nv) => {
            nv.scene.pan2Dxyzmm = [0, 0, 0, 1];
        });
        link();
    } else if (pane?.layers.length) {
        capture(pane, zoomPan(pane.nv.scene.pan2Dxyzmm, factor, pane.nv.frac2mm(pane.nv.scene.crosshairPos)));
    }
}
function goTo() {
    const pane = active();
    const values = parseTriple(gotoText.value);
    const base = pane && baseOf(pane);
    if (!values || !base) {
        message.value = 'Enter three numbers, for example "10 -20 5".';
        return;
    }
    const mm = gotoUnit.value === 'voxel' ? voxelToMm(base.volume.hdr.affine, values) : values;
    if (!inside(pane, mm)) {
        message.value = 'That point is outside the base image.';
        return;
    }
    message.value = '';
    moveCursor(pane, mm);
}

function shortcut(event) {
    const key = shortcutKey(event);
    if (!filled().length || document.querySelector('dialog[open]')) return;
    if (key === 'c') toggleCrosshair();
    else if (key === 'l') toggleOrientation();
    else if (key === 'i') toggleSmooth();
    else if (key === 'o') {
        event.preventDefault();
        openImage();
    } else if (key === 'v') {
        const top = active()?.layers.at(-1);
        if (top) set(top, 'visible', !top.visible);
    }
}

watch(() => route.fullPath, (path) => {
    if (review) {
        if (route.path === '/nifti/review') loadCase();
        return;
    }
    if (route.path !== '/nifti/compare' || path === written) return;
    written = path;
    load(route.query);
});

onMounted(() => {
    document.addEventListener('keydown', shortcut, true);
    written = route.fullPath;
    if (review) loadCase();
    else load(route.query);
});

onBeforeUnmount(() => {
    generation++;
    clearTimeout(urlTimer);
    document.removeEventListener('keydown', shortcut, true);
    destroyAll();
});
</script>

<template>
    <div class="ng-v">
        <header class="ng-v-head">
            <button v-if="ui.panes.length" type="button" class="ng-icon" :aria-label="TEXT.back" :title="TEXT.back"
                    @click="router.back()"><v-icon :icon="mdiArrowLeft" size="20" /></button>
            <h1>{{ review ? 'Image review' : TEXT.title }}</h1>
            <ViewerSubjects v-if="subject" :key="subject.dataset.root._id" :root="subject.dataset.root"
                            :current="subject" :select="switchTo" />
            <v-btn v-if="ui.panes.length && !review" class="ng-v-open" size="small" variant="outlined"
                   :prepend-icon="mdiFolderImage" :disabled="ui.loading" :title="`${TEXT.openImage} (O)`"
                   @click="openImage">{{ TEXT.openImage }}</v-btn>
        </header>

        <section v-if="!ui.panes.length" class="ng-v-empty">
            <v-icon :icon="mdiCubeOutline" size="40" />
            <h2>No image open</h2>
            <p>Pick a session and choose “Open in viewer” on one of its images, or choose a file here.</p>
            <p>
                <v-btn color="primary" class="mr-2" @click="imagePicker.open()">{{ TEXT.chooseImage }}</v-btn>
                <v-btn variant="outlined" to="/datasets">Go to datasets</v-btn>
            </p>
        </section>

        <template v-else>
            <div class="ng-v-messages">
                <p v-for="text in errors" :key="text" class="ng-v-msg ng-v-error" role="alert">{{ text }}</p>
                <p v-if="errors.length && !complete" class="ng-v-msg" role="status">
                    Part of this link could not be opened, so changes are not saved in the address.</p>
                <p v-for="text in ui.warnings" :key="text" class="ng-v-msg ng-v-warn" role="status">{{ text }}</p>
                <p v-if="notice" class="ng-v-msg" role="status">{{ notice }}</p>
                <p v-if="ui.software" class="ng-v-msg ng-v-warn" role="status">
                    Hardware acceleration is off: display will be slow.</p>
            </div>

            <div class="ng-v-bar" role="toolbar" :aria-label="TEXT.toolbar">
                <div class="ng-seg" role="group" aria-label="Layout">
                    <button v-for="[value, label] in VIEWS" :key="value" type="button" :aria-pressed="view === value"
                            :disabled="value === 4 && ui.many"
                            :title="value === 4 && ui.many ? '3D only is available with one view' : null"
                            @click="setView(value)">{{ label }}</button>
                </div>
                <div class="ng-tools">
                    <button type="button" class="ng-icon" :aria-label="TEXT.crosshair" :title="`${TEXT.crosshair} (C)`"
                            :aria-pressed="crosshair" @click="toggleCrosshair">
                        <v-icon :icon="mdiCrosshairs" size="18" /></button>
                    <button type="button" class="ng-icon" :aria-label="TEXT.orientation"
                            :title="`${TEXT.orientation} (L). Radiological convention: the patient's left is on the right of the screen.`"
                            :aria-pressed="orientation" @click="toggleOrientation">
                        <v-icon :icon="mdiCompassOutline" size="18" /></button>
                    <button type="button" class="ng-icon" :aria-label="TEXT.interpolation" :title="`${TEXT.interpolation} (I)`"
                            :aria-pressed="smooth" @click="toggleSmooth"><v-icon :icon="mdiBlur" size="18" /></button>
                    <button type="button" class="ng-icon" :aria-label="TEXT.render3d" :title="TEXT.render3d"
                            :aria-pressed="render3d && !ui.many" :disabled="ui.many" @click="toggleRender">
                        <v-icon :icon="mdiCubeOutline" size="18" /></button>
                </div>
                <div class="ng-tools">
                    <button type="button" class="ng-icon" :aria-label="TEXT.zoomIn" :title="`${TEXT.zoomIn}. ${TEXT.wheelHint}`" @click="zoom(1.2)">
                        <v-icon :icon="mdiMagnifyPlusOutline" size="18" /></button>
                    <button type="button" class="ng-icon" :aria-label="TEXT.zoomOut" :title="`${TEXT.zoomOut}. ${TEXT.wheelHint}`" @click="zoom(0.8)">
                        <v-icon :icon="mdiMagnifyMinusOutline" size="18" /></button>
                    <button type="button" class="ng-icon" :aria-label="TEXT.zoomReset" :title="TEXT.zoomReset" @click="zoom(0)">
                        <v-icon :icon="mdiFitToScreenOutline" size="18" /></button>
                </div>
                <button v-if="ui.many" type="button" class="ng-chip" :aria-pressed="linked" @click="toggleLinked">
                    <v-icon :icon="mdiLinkVariant" size="16" />{{ TEXT.link }}</button>
                <form class="ng-goto" @submit.prevent="goTo">
                    <input v-model="gotoText" type="text" placeholder="x y z" :aria-label="TEXT.goTo">
                    <select v-model="gotoUnit" aria-label="Coordinate system">
                        <option value="mm">mm (RAS)</option>
                        <option value="voxel">voxel (base image, 0-based)</option>
                    </select>
                    <button type="submit" class="ng-chip">Go</button>
                </form>
                <span class="ng-secondary" role="status">{{ message }}</span>
                <button type="button" class="ng-icon ng-v-dock" :aria-label="TEXT.panel" title="Show or hide the sidebar"
                        :aria-pressed="panelOpen" @click="togglePanel"><v-icon :icon="mdiDockRight" size="18" /></button>
            </div>

            <div class="ng-v-body" :class="{ 'ng-v-wide': !panelOpen }" :style="{ '--ng-side': `${sideWidth}px` }">
                <div class="ng-v-stage" :data-count="ui.panes.length">
                    <section v-for="(p, i) in ui.panes" :key="p.key" class="ng-pane"
                             :class="{ 'ng-pane-active': ui.many && p === ui.pane }" :aria-label="`View ${i + 1}`"
                             @pointerdown.capture="setActive(p)" @focusin="setActive(p)">
                        <div class="ng-pane-head">
                            <button type="button" class="ng-pane-title ng-id" :aria-pressed="p === ui.pane"
                                    @click="setActive(p)">
                                {{ ui.many ? `${i + 1} · ` : '' }}{{ p.layers[0] ? titleOf(p.layers[0]) : 'empty' }}{{
                                    ui.many && p === ui.pane ? ' (active)' : '' }}
                            </button>
                            <button v-if="ui.many" type="button" class="ng-icon" :aria-label="`Close view ${i + 1}`"
                                    @click.stop="closePane(p)"><v-icon :icon="mdiClose" size="16" /></button>
                        </div>
                        <div class="ng-pane-canvas">
                            <canvas :ref="(el) => el && canvases.set(p.key, el)" tabindex="0"
                                    :aria-label="`Volume viewer, view ${i + 1}`" @contextmenu.prevent />
                        </div>
                        <p v-if="p.loading" class="ng-pane-state" role="status">
                            <v-progress-circular indeterminate size="18" width="2" />Loading…</p>
                        <p v-else-if="!p.layers.length" class="ng-pane-state">
                            {{ p.missing.length ? 'This subject has no image matching the ones shown' : 'No image could be opened' }}</p>
                        <pre class="ng-readout" aria-label="Values at the crosshair">{{ readouts[p.key] }}</pre>
                    </section>
                </div>

                <div v-if="panelOpen" class="ng-v-split" role="separator" tabindex="0" aria-orientation="vertical"
                     :aria-label="TEXT.resizeSidebar" :aria-valuenow="sideWidth" :aria-valuemin="SIDE.min"
                     :aria-valuemax="SIDE.max" @pointerdown="dragSide" @keydown="keySide" />

                <aside v-show="panelOpen" class="ng-v-panel" :aria-label="TEXT.sidebar">
                    <p v-if="ui.disclaimer || review" class="ng-v-msg ng-v-warn">{{ TEXT.disclaimer }}</p>
                    <ReviewPanel v-if="review && reviewReady" :key="reviewKey" :set-id="String(route.query.set ?? '')"
                                 :case-id="String(route.query.case ?? '')" :show="showCase" :flicker="flicker"
                                 @reload="loadCase" />
                    <details open>
                    <summary><h2>{{ TEXT.layers }}</h2></summary>
                    <ul class="ng-layers">
                        <li v-for="(l, i) in ui.layers" :key="l.id" :aria-label="l.name">
                            <div class="ng-layer-head">
                                <label class="ng-id" :title="`${l.path}/${l.name}`">
                                    <input type="checkbox" :checked="l.visible"
                                           @change="set(l, 'visible', $event.target.checked)"> {{ titleOf(l) }}</label>
                                <span v-if="ui.layers.length > 1 && !review" class="ng-layer-tools">
                                    <button type="button" class="ng-icon" aria-label="Move up" :disabled="i === 0"
                                            @click="move(l, 1)"><v-icon :icon="mdiArrowUp" size="16" /></button>
                                    <button type="button" class="ng-icon" aria-label="Move down (bottom is the base)"
                                            :disabled="i === ui.layers.length - 1" @click="move(l, -1)">
                                        <v-icon :icon="mdiArrowDown" size="16" /></button>
                                    <button type="button" class="ng-icon" aria-label="Remove layer" @click="remove(l)">
                                        <v-icon :icon="mdiClose" size="16" /></button>
                                </span>
                            </div>
                            <p class="ng-secondary ng-layer-path">{{ l.path }}</p>
                            <label class="ng-row">Opacity
                                <input type="range" min="0" max="1" step="0.05" :value="l.opacity"
                                       @input="set(l, 'opacity', Number($event.target.value))"></label>
                            <label class="ng-row ng-wide">{{ TEXT.displayAs }}
                                <select :value="l.kind" @change="set(l, 'kind', $event.target.value)">
                                    <option v-for="(text, value) in TEXT.kinds" :key="value" :value="value">{{ text }}</option>
                                </select></label>
                            <label v-if="l.kind === 'image'" class="ng-row">Colormap
                                <select :value="l.colormap" @change="set(l, 'colormap', $event.target.value)">
                                    <option v-for="c in COLORMAPS" :key="c" :value="c">{{ c }}</option>
                                </select></label>
                            <template v-else>
                                <label class="ng-row">Outline
                                    <input type="checkbox" :checked="l.outline" :disabled="!ui.pane.outlineOk"
                                           @change="set(l, 'outline', $event.target.checked)"></label>
                                <p class="ng-secondary">{{ l.lutName ? 'Labels from custom LUT file'
                                    : l.table ? 'Labels from dseg.tsv next to the image'
                                        : l.kind === 'freesurfer' ? 'Labels from FreeSurferColorLUT'
                                            : 'Labels have no names' }}</p>
                                <p v-if="l.lutNote" class="ng-secondary">{{ l.lutNote }}</p>
                                <p v-if="l.lutError" role="alert">{{ l.lutError }}</p>
                                <button v-if="!review" type="button" class="ng-chip" @click="chooseLut(l)">
                                    {{ TEXT.chooseLut }}</button>
                            </template>
                            <label v-if="l.volume.nFrame4D > 1" class="ng-row">
                                Volume {{ l.frame + 1 }} of {{ l.volume.nFrame4D }}
                                <input type="range" min="1" :max="l.volume.nFrame4D" :value="l.frame + 1"
                                       @input="setFrame(l, $event)"></label>
                        </li>
                    </ul>
                    </details>

                    <details v-if="ui.surfaces.length" open>
                        <summary><h2>{{ TEXT.surfaces }}</h2></summary>
                        <p class="ng-surface-all">
                            <button type="button" class="ng-chip" @click="showCortex">{{ TEXT.showCortex }}</button>
                            <button type="button" class="ng-chip" @click="setSurface(ui.surfaces, 'visible', false)">
                                {{ TEXT.hideAll }}</button>
                        </p>
                        <div v-if="overlayNames.length" class="ng-overlay">
                            <label class="ng-row ng-wide">{{ TEXT.overlay }}
                                <select :value="overlayChoice?.name ?? ''" @change="chooseOverlay($event.target.value)">
                                    <option value="">{{ TEXT.noOverlay }}</option>
                                    <option v-for="n in overlayNames" :key="n" :value="n">{{ n }}</option>
                                </select></label>
                            <template v-if="overlayChoice?.colormap">
                                <label class="ng-row">{{ TEXT.colormap }}
                                    <select :value="overlayChoice.colormap"
                                            @change="styleOverlay('colormap', $event.target.value)">
                                        <option v-for="(_, c) in COLORMAP_STOPS" :key="c" :value="c">{{ c }}</option>
                                    </select></label>
                                <span class="ng-overlay-range">
                                    <label>Min <input type="number" step="0.1" :value="overlayChoice.min"
                                                      @change="styleOverlay('min', $event.target.valueAsNumber)"></label>
                                    <span class="ng-overlay-bar" aria-hidden="true"
                                          :style="{ background: `linear-gradient(to right, ${overlayChoice.gradient})` }" />
                                    <label>Max <input type="number" step="0.1" :value="overlayChoice.max"
                                                      @change="styleOverlay('max', $event.target.valueAsNumber)"></label>
                                </span>
                                <p v-if="overlayChoice.colormap !== 'blue-red'" class="ng-secondary">
                                    Values below Min are not colored.</p>
                            </template>
                        </div>
                        <component :is="section.key === 'other' ? 'details' : 'div'"
                                   v-for="section in surfaceSections(ui.surfaces)" :key="section.key">
                            <summary v-if="section.key === 'other'">{{ TEXT.otherSurfaces }}</summary>
                            <p v-else-if="section.key === 'inflated'" class="ng-secondary">{{ TEXT.inflated }}</p>
                            <ul class="ng-surfaces">
                                <li v-for="r in section.rows" :key="r.key" :title="r.path">
                                    <label class="ng-id">
                                        <input type="checkbox" :aria-label="`${r.kind}, both sides`"
                                               :checked="r.sides.every((s) => s.visible)"
                                               :indeterminate.prop="r.sides.some((s) => s.visible)
                                                   && !r.sides.every((s) => s.visible)"
                                               @change="setSurface(r.sides, 'visible', $event.target.checked)">
                                        {{ r.kind }}</label>
                                    <span class="ng-surface-sides">
                                        <label v-for="s in r.sides" :key="s.id" class="ng-id">
                                            <input type="checkbox" :checked="s.visible" :aria-label="s.name"
                                                   @change="setSurface(s, 'visible', $event.target.checked)">
                                            {{ s.name.slice(0, 2) }}</label>
                                    </span>
                                    <input type="color" :value="toHex(r.sides[0].color)" :aria-label="`Color of ${r.kind}`"
                                           @input="setSurface(r.sides, 'color', fromHex($event.target.value))">
                                    <input type="range" min="0.1" max="1" step="0.05" :value="r.sides[0].opacity"
                                           :aria-label="`Opacity of ${r.kind}`"
                                           @input="setSurface(r.sides, 'opacity', Number($event.target.value))">
                                </li>
                            </ul>
                        </component>
                        <p v-for="text in ui.notes" :key="text" class="ng-secondary" role="status">{{ text }}</p>
                    </details>

                    <details v-if="histValues" open>
                        <summary><h2>{{ TEXT.windowLevel }}</h2></summary>
                        <label v-if="ui.layers.filter((l) => l.kind === 'image').length > 1" class="ng-row">Image
                            <select :value="histValues.layer.id" aria-label="Histogram of"
                                    @change="histKey = $event.target.value">
                                <option v-for="l in ui.layers.filter((x) => x.kind === 'image')" :key="l.id"
                                        :value="l.id">{{ titleOf(l) }}</option>
                            </select></label>
                        <ViewerHistogram :key="histValues.layer.id" :stats="histValues.stats" :window="histValues.window"
                                         :level="histValues.level" :freesurfer="histValues.freesurfer"
                                         :name="titleOf(histValues.layer)" @change="setWindow" />
                        <p class="ng-secondary">On the image: Shift and drag.</p>
                    </details>

                    <details v-if="labelValues" open>
                        <summary><h2>{{ TEXT.labels }}</h2></summary>
                        <label v-if="ui.layers.filter((l) => l.kind !== 'image').length > 1" class="ng-row">Layer
                            <select :value="labelValues.layer.id" aria-label="Labels of"
                                    @change="labelKey = $event.target.value">
                                <option v-for="l in ui.layers.filter((x) => x.kind !== 'image')" :key="l.id"
                                        :value="l.id">{{ titleOf(l) }}</option>
                            </select></label>
                        <ViewerLabels v-if="labelValues.rows" :key="labelValues.layer.id" :rows="labelValues.rows"
                                      :hidden="labelValues.hidden" :isolated="labelValues.isolated"
                                      :current="labelUnderCursor" :file-name="labelValues.fileName"
                                      @change="setLabels" @go-to="goToLabel" />
                        <p v-else class="ng-secondary">Too many distinct values to list: set {{ TEXT.displayAs }} to
                            “{{ TEXT.kinds.image }}” if this is not a segmentation.</p>
                    </details>
                </aside>
            </div>
        </template>
        <ViewerOpenDialog ref="openDialog" @pick="picked" />
        <ItemPicker ref="imagePicker" :title="TEXT.chooseImage" :accept="VOLUME_RE" @pick="openImageFromGirder"
                    hint="Open a collection and pick a NIfTI (.nii, .nii.gz) or FreeSurfer (.mgz) item." />
        <ItemPicker ref="lutPicker" title="Choose a label table" :accept="/\.(tsv|txt|ctbl|label|lut)$/i"
                    hint="Pick a dseg.tsv, an ITK-SNAP label file or a FreeSurferColorLUT.txt." @pick="lutPicked" />
    </div>
</template>

<style src="../viewer.css"></style>
