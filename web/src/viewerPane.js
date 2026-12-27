/**
 * Un pannello del viewer: il suo NiiVue, i suoi strati (dal basso in alto, layers[0] e' la base) e le sue superfici.
 * E' il porting della parte "per pannello" di nifti_viewer/views/LayerView.js; non e' reattivo (NiiVue confronta
 * volumi e mesh per identita'): chi lo usa viene avvisato con `onChange` e ridisegna.
 */
import { NVMesh, Niivue } from '@niivue/niivue';

import { surfaceFile } from '../../nifti_viewer/girder_nifti_viewer/web_client/models/layerSources.js';
import { loadSurfaceBytes } from '../../nifti_viewer/girder_nifti_viewer/web_client/models/volumeCache.js';
import { coalesceDraws } from '../../nifti_viewer/girder_nifti_viewer/web_client/utils/drawing.js';
import {
    addVolumes, bidsEntities, isSoftwareRenderer, keyStep, relPath, round4, sharedCopy,
} from '../../nifti_viewer/girder_nifti_viewer/web_client/utils/layers.js';
import { zoomPan } from '../../nifti_viewer/girder_nifti_viewer/web_client/utils/panels.js';
import {
    applyStack, bindCanvasInput, newLayer, perLayerOutline,
} from '../../nifti_viewer/girder_nifti_viewer/web_client/utils/render.js';
import {
    assertSurfaceSize, canShowSurfaces, centerRas, hideFooterCras, isAxisAligned, readSurfaceHeader, surfaceFolderOf,
    surfacePlan, surfacesOfBase,
} from '../../nifti_viewer/girder_nifti_viewer/web_client/utils/surfaces.js';
import { sampleValues, summary, windowOf } from './histogram.js';
import { annotLayer, isAnnot, mapLayer, readAnnot, readCurv } from './surfaceOverlay.js';
import { is3dOnly, surfaceColor } from './surfaces.js';
import { ZOOM_RANGE, dragZoom, wheelAction } from './viewer.js';

let serial = 0;

export function createPane() {
    return {
        key: ++serial,
        nv: null,
        layers: [],
        dataset: null, // {root, derivatives, base} del dataset BIDS della base
        candidates: [], // volumi della sessione della base
        surfaces: [],
        surfacesChosen: false,
        surfaceErrors: new Map(),
        overlays: [], // overlay per vertice trovati (annot, thickness, curv)
        overlay: null, // quello scelto: {name, colormap, min, max}
        overlayData: new Map(), // id dell'item -> promessa del file letto
        slot: {}, // {name, sub, ses} di un pannello svuotato da P/N
        missing: [], // strati chiesti che la sessione a video non ha
        mm: null,
        outlineOk: false,
        software: false,
        loading: false,
        dead: false,
    };
}

export const baseOf = (pane) => pane.layers[0];

/** Nome, soggetto e sessione della base (per il cursore); un pannello svuotato da P/N li ricorda. */
export function identity(pane) {
    const base = baseOf(pane);
    return base ? { name: base.name, ...bidsEntities([base.name, ...base.context.chain.map((c) => c.name)]) }
        : pane.slot;
}

/**
 * Crea il NiiVue sul canvas. `on`: location(pane), pan(pane), resize(), step/dblClick della tastiera, change().
 * Lancia se il browser non da' un contesto WebGL2.
 */
export function attachPane(pane, canvas, { view, orientation, crosshair, smooth }, on) {
    const nv = new Niivue({
        backColor: [0, 0, 0, 1],
        isRadiologicalConvention: true,
        crosshairWidth: crosshair ? 1 : 0,
        // lettere di orientamento nell'angolo, non a meta' dei bordi sopra l'anatomia
        isCornerOrientationText: true,
        isOrientationTextVisible: orientation,
        fontColor: [1, 0.9, 0.2, 1],
        fontMinPx: 16,
        // centrale = pan; destro (zoom) e rotella (fette) sono gestiti in bindWheel e bindInput
        dragMode: 0,
        mouseEventConfig: { rightButton: 0, centerButton: 3 },
        logging: false,
        loadingText: '',
        sliceType: view,
        multiplanarLayout: 2,
        multiplanarShowRender: 1,
        onLocationChange: ({ mm }) => {
            if (pane.dead || !pane.layers.length) return;
            pane.mm = [mm[0], mm[1], mm[2]];
            on.location(pane);
        },
    });
    nv.attachToCanvas(canvas);
    pane.nv = nv;
    pane.stopDraws = coalesceDraws(nv); // rotazione del 3D fluida (#77), anche con tutte le superfici
    nv.setInterpolation(!smooth);
    pane.outlineOk = perLayerOutline(nv);
    const info = nv.gl.getExtension('WEBGL_debug_renderer_info');
    pane.software = isSoftwareRenderer(nv.gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : nv.gl.RENDERER));
    surfaceShaders(pane);
    bindInput(pane, canvas, on);
    pane.resize = new ResizeObserver(on.resize);
    pane.resize.observe(canvas.parentElement);
}

export function destroyPane(pane) {
    pane.dead = true;
    if (!pane.nv) return;
    cancelAnimationFrame(pane.frame);
    cancelAnimationFrame(pane.panFrame);
    cancelAnimationFrame(pane.wheelFrame);
    pane.stopDrag?.();
    pane.stopZoom?.();
    pane.stopDraws?.();
    pane.resize?.disconnect();
    clearSurfaces(pane);
    pane.nv.cleanup();
    pane.nv.gl?.getExtension('WEBGL_lose_context')?.loseContext();
}

/**
 * Rotella sul canvas, prima di NiiVue: fette; pinch e trascinamento col destro ingrandiscono sul punto sotto il
 * puntatore. Sul riquadro 3D resta NiiVue. Fuori dal canvas la pagina scorre come sempre.
 */
function bindWheel(pane, stage, on) {
    const { nv } = pane;
    let factor = 1;
    let at = [0, 0];
    const apply = () => {
        pane.wheelFrame = 0;
        const by = factor;
        factor = 1;
        if (pane.dead || !pane.layers.length) return;
        const pan = nv.scene.pan2Dxyzmm;
        const zoom = Math.min(ZOOM_RANGE[1], Math.max(ZOOM_RANGE[0], pan[3] * by));
        const frac = nv.canvasPos2frac(at);
        // fuori dalle fette si ingrandisce attorno al mirino
        const mm = frac[0] >= 0 ? nv.frac2mm(frac) : nv.frac2mm(nv.scene.crosshairPos);
        on.pan(pane, zoomPan(pan, zoom / pan[3], mm));
    };
    // trascinamento col destro: zoom attorno al punto premuto
    stage.addEventListener('contextmenu', (e) => e.preventDefault());
    stage.addEventListener('mousedown', (e) => {
        const dpr = nv.uiData.dpr;
        const point = [e.offsetX * dpr, e.offsetY * dpr];
        if (e.button === 1) e.preventDefault(); // niente autoscroll del browser: il centrale e' il pan di NiiVue
        if (e.button !== 2 || !pane.layers.length || nv.inRenderTile(...point) >= 0) return;
        e.preventDefault();
        e.stopPropagation();
        let last = e.clientY;
        const move = (m) => {
            factor *= dragZoom(m.clientY - last);
            last = m.clientY;
            at = point;
            pane.wheelFrame = pane.wheelFrame || requestAnimationFrame(apply);
        };
        pane.stopZoom = () => {
            window.removeEventListener('mousemove', move);
            window.removeEventListener('mouseup', pane.stopZoom);
            pane.stopZoom = null;
        };
        window.addEventListener('mousemove', move);
        window.addEventListener('mouseup', pane.stopZoom);
    }, true);
    stage.addEventListener('wheel', (e) => {
        const dpr = nv.uiData.dpr;
        const point = [e.offsetX * dpr, e.offsetY * dpr];
        e.preventDefault(); // niente scorrimento ne' zoom della pagina sopra l'immagine
        if (nv.inRenderTile(...point) >= 0) return;
        e.stopPropagation();
        const action = wheelAction(e);
        if (!action || !pane.layers.length) return;
        if (action.zoom) {
            factor *= action.zoom;
            at = point;
            pane.wheelFrame = pane.wheelFrame || requestAnimationFrame(apply);
            return;
        }
        const plane = nv.opts.sliceType < 3 ? nv.opts.sliceType : nv.screenSlices[nv.tileIndex(...point)]?.axCorSag;
        const step = plane >= 0 && plane < 3 ? keyStep(action.slice > 0 ? 'PageUp' : 'PageDown', plane) : null;
        if (step) {
            nv.moveCrosshairInVox(...step);
            nv.drawScene();
        }
    }, { capture: true, passive: false });
}

/** Tastiera sulle fette, pan col centrale e window/level con Shift+trascina, intercettati prima di NiiVue. */
function bindInput(pane, canvas, on) {
    const { nv } = pane;
    const stage = canvas.parentElement;
    bindCanvasInput(nv, stage, {
        step: (move) => {
            nv.moveCrosshairInVox(...move);
            nv.drawScene();
        },
        dblClick: on.dblClick,
    });
    bindWheel(pane, stage, on);
    for (const type of ['mousemove', 'mouseup']) {
        stage.addEventListener(type, (e) => {
            if ((e.buttons & 4 || (type === 'mouseup' && e.button === 1)) && !pane.panFrame) {
                pane.panFrame = requestAnimationFrame(() => {
                    pane.panFrame = 0;
                    if (!pane.dead) on.pan(pane);
                });
            }
        });
    }
    stage.addEventListener('mousedown', (e) => {
        canvas.focus({ preventScroll: true });
        const base = baseOf(pane);
        if (!base || base.kind !== 'image' || !(e.button === 0 && e.shiftKey)) return;
        e.preventDefault();
        e.stopPropagation();
        // proporzionale alla finestra iniziale: la modalita' windowing di NiiVue va a passi di 1 unita'
        const start = { x: e.clientX, y: e.clientY, window: base.window, level: base.level };
        const move = (m) => {
            base.window = round4(start.window * Math.exp((m.clientX - start.x) / 200));
            base.level = round4(start.level + (start.window * (m.clientY - start.y)) / 300);
            on.change(pane);
        };
        pane.stopDrag = () => {
            window.removeEventListener('mousemove', move);
            window.removeEventListener('mouseup', pane.stopDrag);
            pane.stopDrag = null;
        };
        window.addEventListener('mousemove', move);
        window.addEventListener('mouseup', pane.stopDrag);
    }, true);
}

/** Riporta gli strati su NiiVue subito. */
export function applyPane(pane) {
    cancelAnimationFrame(pane.frame);
    pane.frame = 0;
    if (pane.dead || !pane.layers.length) return;
    applyStack(pane.nv, pane.layers, pane.outlineOk);
    pane.nv.createOnLocationChange();
}

/** Come applyPane, ma una volta per fotogramma (cursori e maniglie). */
export function refreshPane(pane) {
    pane.frame = pane.frame || requestAnimationFrame(() => applyPane(pane));
}

const statsCache = new WeakMap(); // strato -> {frame, stats}
/** Riassunto delle intensita' del fotogramma a video di uno strato. */
export function statsOf(layer) {
    let hit = statsCache.get(layer);
    if (hit?.frame !== layer.frame) {
        const { img, hdr } = layer.volume;
        const size = hdr.dims[1] * hdr.dims[2] * hdr.dims[3];
        hit = { frame: layer.frame, stats: summary(sampleValues(img,
            { slope: hdr.scl_slope, inter: hdr.scl_inter, start: size * layer.frame, length: size })) };
        statsCache.set(layer, hit);
    }
    return hit.stats;
}

/**
 * Strato nuovo: per un'immagine il contrasto iniziale e' il robusto 2-98% (anche per i .mgz di FreeSurfer, che non
 * sempre arrivano a 255), a meno che il link non lo fissi. La brainmask sopra un'altra immagine tiene il suo preset
 * "heat", che rende trasparente lo sfondo.
 */
function styledLayer(data, isBase, saved) {
    const layer = newLayer(data, isBase, saved);
    if (layer.kind === 'image' && saved?.window === undefined && (isBase || layer.colormap === 'gray')) {
        const { p2, p98 } = statsOf(layer);
        const { window, level } = windowOf(p2, p98);
        Object.assign(layer, { window: round4(window), level: round4(level) });
    }
    return layer;
}

/** Aggiunge [[dati di loadLayer, impostazioni del link]] in cima. Ritorna quanti ne ha aggiunti. */
export function insertLayers(pane, entries, onError) {
    // copia: il volume in cache e' condiviso fra pannelli e aperture, lo stile no
    const added = addVolumes(pane.nv, entries,
        ([data, saved]) => styledLayer({ ...data, volume: sharedCopy(data.volume) }, !pane.nv.volumes.length, saved),
        (entry, e) => onError(e));
    pane.layers = [...pane.layers, ...added];
    if (added.length) {
        applyPane(pane);
        applySurfaces(pane); // la base puo' essere cambiata
    }
    return added.length;
}

export function removeLayer(pane, layer) {
    pane.nv.removeVolume(layer.shown);
    pane.layers = pane.layers.filter((l) => l !== layer);
    applyPane(pane);
    applySurfaces(pane);
}

// --- superfici FreeSurfer ---

const baseFolder = (pane) => {
    const base = baseOf(pane);
    return base && pane.dataset ? relPath(base.context.chain, pane.dataset) : null;
};

/** Superfici della ricostruzione della base: le sole che possono stare senza `cras` o accendersi da sole. */
function ownSurfaces(pane) {
    const base = baseOf(pane);
    const usable = !!base && canShowSurfaces(base.name, base.volume.hdr.affine) && surfaceFolderOf(baseFolder(pane)) !== null;
    return new Set(usable ? surfacesOfBase(pane.surfaces, baseFolder(pane)).map((s) => s.id) : []);
}

const baseAligned = (pane) => !!baseOf(pane) && isAxisAligned(baseOf(pane).volume.hdr.affine);

/** Elenco delle superfici della sessione. Accese se il link le elenca (`listed`). */
export function setSurfaces(pane, found, listed, onChange) {
    clearSurfaces(pane);
    pane.onSurfaces = onChange;
    pane.surfacesChosen = !!listed;
    pane.surfaceErrors = new Map();
    pane.overlays = [];
    pane.overlay = null;
    pane.overlayData = new Map();
    pane.surfaces = found.map((s) => ({
        ...s, visible: !!listed?.includes(s.id), color: surfaceColor(s.name), opacity: 1,
        mesh: null, baseId: null, loading: false,
    }));
    applySurfaces(pane);
}

/** Accende, spegne e carica. Senza `cras` il mesh dipende dalla base (c_ras): si ricarica. */
export function applySurfaces(pane) {
    const base = baseOf(pane);
    if (pane.dead || !base) return;
    const own = ownSurfaces(pane);
    for (const s of pane.surfaces) {
        if (!pane.surfacesChosen) {
            // con la GPU si accendono white e pial della ricostruzione della base; non quelle fallite (ciclo)
            s.visible = !pane.software && own.has(s.id) && /\.(white|pial)$/.test(s.name)
                && !pane.surfaceErrors.has(s.id);
        }
        const plan = surfacePlan(s, own.has(s.id), base.id);
        if (plan.load) loadSurface(pane, s, base, own.has(s.id));
        if (s.mesh) {
            s.mesh.visible = plan.visible;
            if (plan.visible) paint(pane, s);
        }
    }
    const world = !baseAligned(pane) && pane.surfaces.some((s) => s.visible);
    if (world !== pane.nv.opts.isSliceMM) pane.nv.setSliceMM(world);
    if (pane.surfaces.length) pane.nv.drawScene();
    pane.onSurfaces?.(pane);
}

export function styleSurface(pane, s) {
    if (s.mesh) {
        s.mesh.opacity = s.opacity;
        s.mesh.rgba255 = meshColor(s);
        s.mesh.updateMesh(pane.nv.gl);
        pane.nv.drawScene();
    }
}

async function loadSurface(pane, s, base, own) {
    s.loading = true;
    try {
        const file = await surfaceFile(s.id, s.name);
        if (!file) throw new Error('no file in the item');
        assertSurfaceSize(file.size); // prima del download
        const original = await loadSurfaceBytes(file);
        const { hasCras } = readSurfaceHeader(original); // lancia se il file non e' una superficie
        s.hasCras = hasCras;
        if (!hasCras && !own) throw new Error('no scanner position (cras) in the file: open its recon volume as base');
        // NiiVue applica il cras del footer: se non vale lo si nasconde e si usa quello della base
        const buffer = hasCras ? original : hideFooterCras(original);
        if (pane.dead) return;
        const mesh = await NVMesh.readMesh(buffer, s.name, pane.nv.gl, s.opacity, new Uint8Array([...s.color, 255]));
        if (pane.dead || !pane.surfaces.includes(s)) return;
        if (!hasCras) {
            const c = centerRas(base.volume.hdr.affine, base.volume.hdr.dims);
            for (let i = 0; i < mesh.pts.length; i++) mesh.pts[i] += c[i % 3];
            mesh.updateMesh(pane.nv.gl);
        }
        removeMesh(pane, s);
        pane.nv.addMesh(mesh);
        pane.nv.setMeshThicknessOn2D(0.5); // fetta di 0,5 mm attorno al piano
        Object.assign(s, { mesh, baseId: base.id, painted: '' });
        pane.surfaceErrors.delete(s.id);
    } catch (e) {
        if (!pane.dead) {
            s.visible = false;
            pane.surfaceErrors.set(s.id, `Could not show ${s.name} (${e.message || 'request failed'}).`);
        }
    } finally {
        s.loading = false;
    }
    if (!pane.dead) applySurfaces(pane);
}

// con un overlay il fondo e' grigio neutro, come freeview: il colore della superficie si confonderebbe
const meshColor = (s) => new Uint8Array([...(s.mesh?.layers?.length ? [150, 150, 150] : s.color), 255]);

function overlayData(pane, o, vertices) {
    if (!pane.overlayData.has(o.id)) {
        const read = surfaceFile(o.id, o.file).then(async (file) => {
            if (!file) throw new Error('no file in the item');
            assertSurfaceSize(file.size);
            const bytes = await loadSurfaceBytes(file);
            return isAnnot(o.file) ? readAnnot(bytes, vertices) : readCurv(bytes, vertices);
        });
        pane.overlayData.set(o.id, read);
        read.catch(() => pane.overlayData.delete(o.id));
    }
    return pane.overlayData.get(o.id);
}

/** Mette (o toglie) sulla superficie l'overlay scelto, quello della sua ricostruzione e del suo emisfero. */
async function paint(pane, s) {
    const choice = pane.overlay;
    const o = choice && pane.overlays.find((x) => x.name === choice.name && x.path === s.path
        && x.hemi === s.name.slice(0, 2));
    const key = o ? `${o.id} ${choice.colormap} ${choice.min} ${choice.max}` : '';
    const { mesh } = s;
    if ((s.painted || '') === key) return;
    s.painted = key;
    try {
        const data = o && await overlayData(pane, o, mesh.pts.length / 3);
        // intanto la scelta puo' essere cambiata, o la superficie ricaricata
        if (pane.dead || s.mesh !== mesh || s.painted !== key) return;
        mesh.layers = o ? [isAnnot(o.file) ? annotLayer(data) : mapLayer(data, choice)] : [];
        mesh.rgba255 = meshColor(s);
        mesh.updateMesh(pane.nv.gl);
        pane.nv.drawScene();
    } catch (e) {
        if (pane.dead || s.mesh !== mesh || s.painted !== key) return;
        // via l'overlay di prima: resterebbe a video sotto il nome di quello nuovo
        mesh.layers = [];
        mesh.rgba255 = meshColor(s);
        mesh.updateMesh(pane.nv.gl);
        pane.nv.drawScene();
        pane.surfaceErrors.set(s.id, `Could not show ${o.file} (${e.responseJSON?.message || e.message || 'request failed'}).`);
        pane.onSurfaces?.(pane);
    }
}

/** Overlay scelto per tutte le superfici del pannello (null = nessuno). */
export function setOverlay(pane, choice) {
    pane.overlay = choice;
    pane.surfaceErrors.clear();
    applySurfaces(pane);
}

/** Perche' le superfici si vedono cosi' (o no): le stesse note del viewer di oggi. */
export function surfaceNotes(pane) {
    const notes = [...pane.surfaceErrors.values()];
    const own = ownSurfaces(pane);
    const on = pane.surfaces.filter((s) => s.visible);
    if (on.some((s) => !own.has(s.id) && s.hasCras !== false)) {
        notes.unshift('Positioned in scanner coordinates from the surface file, as in freeview: correct if the base is '
            + 'the recon-all input or registered to it.');
    }
    if (on.length && !baseAligned(pane)) {
        notes.unshift('Oblique base: slices are drawn in scanner space while surfaces are shown.');
    }
    if (on.some((s) => is3dOnly(s.name))) notes.push('Inflated surfaces are drawn in the 3D view only.');
    if (pane.overlay && !on.length) notes.push('Turn on a surface to see the overlay.');
    if (pane.overlay && on.length) notes.push('With an overlay, outlines on the slices take its colors.');
    return notes;
}

/**
 * Crosscut disegna l'intersezione con la fetta (2D), Phong la superficie piena (3D): lo shader si sceglie a ogni
 * disegno dal flag is2D (sesto argomento). In 3D le superfici stanno dentro il volume: meshXRay le fa vedere.
 */
function surfaceShaders(pane) {
    const { nv } = pane;
    const crosscut = nv.meshShaderNameToNumber('Crosscut');
    const phong = nv.meshShaderNameToNumber('Phong');
    const draw = nv.drawMesh3D.bind(nv);
    nv.drawMesh3D = (...args) => {
        // col picking di profondita' (clic nel 3D) il passaggio x-ray coprirebbe i colori di profondita'
        nv.opts.meshXRay = nv.uiData.mouseDepthPicker ? 0 : 0.4;
        const flat = !!args[5];
        const hidden = [];
        for (const s of pane.surfaces) {
            if (!s.mesh) continue;
            s.mesh.meshShaderIndex = flat ? crosscut : phong;
            // una superficie gonfiata non sta nell'anatomia: sulle fette sarebbe falsa
            if (flat && s.mesh.visible && is3dOnly(s.name)) {
                s.mesh.visible = false;
                hidden.push(s.mesh);
            }
        }
        const out = draw(...args);
        hidden.forEach((mesh) => {
            mesh.visible = true;
        });
        return out;
    };
}

function removeMesh(pane, s) {
    if (s.mesh) {
        pane.nv.removeMesh(s.mesh);
        Object.assign(s, { mesh: null, baseId: null });
    }
}

export function clearSurfaces(pane) {
    for (const s of pane.surfaces) removeMesh(pane, s);
}
