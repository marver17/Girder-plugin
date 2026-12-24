/**
 * Rendering degli strati in NiiVue, condiviso dal viewer a pannello singolo (LayerView) e dalla vista affiancata
 * (PanelView). Non importa il bundle di NiiVue: lavora su oggetti volume con le stesse proprieta'.
 */
import FreeSurferColorLUT from '../constants/FreeSurferColorLUT.json';
import {
    asLabel16, buildLabelLut, fileVoxel, freesurferPreset, keyStep, round4, segmentationKind, sharedCopy, toLabel16,
    voxelValue,
} from './layers';
import { hideInLut, labelStats, maskLabels, parseLut } from './labels.js';

export const freesurferTable = new Map(FreeSurferColorLUT.map(([id, name, r, g, b]) => [id, { name, rgb: [r, g, b] }]));

/**
 * Voxel per etichetta, frame per frame, e l'unione dei valori presenti (una volta per volume). Chi la usa per la
 * legenda legge il frame corrente; la LUT copre tutti i frame, cosi' cambiare frame non lascia etichette senza colore.
 */
export function labelInfo(volume) {
    if (!volume.labelCache) {
        const { hdr } = volume;
        const dims = hdr.dims.slice(1, 4);
        const slope = hdr.scl_slope || 1;
        const inter = hdr.scl_inter || 0;
        const frames = [];
        for (let f = 0; f < (volume.nFrame4D || 1); f++) {
            frames.push(labelStats(volume.img, dims, f, slope, inter).stats);
        }
        volume.labelCache = { frames, values: [...new Set(frames.flatMap((st) => [...st.keys()]))] };
    }
    return volume.labelCache;
}

/** Strato nuovo da un item caricato (`entry`: {id, context, file, volume, tsv}) con le impostazioni salvate nell'URL. */
export function newLayer({ id, context, file, volume, tsv, tsvError }, isBase, saved) {
    const kind = tsv !== null ? 'labels' : segmentationKind(file.name);
    const parsed = tsv !== null ? parseLut(tsv) : null;
    const layer = {
        id,
        context,
        volume,
        shown: volume, // il volume che sta in NiiVue (con contorno e nascoste: una copia, vedi applyStack)
        name: context.item.name,
        path: context.chain.slice(0, 3).map((c) => c.name).reverse().join('/'),
        // una tabella vuota non deve coprire la LUT FreeSurfer; defaultTable torna se si toglie la LUT scelta
        table: parsed?.table.size ? parsed.table : null,
        defaultTable: parsed?.table.size ? parsed.table : null,
        lutNote: parsed?.errors.length ? `${parsed.errors.length} line(s) of the LUT skipped` : null,
        lutError: tsvError ?? null, // avviso: il tsv accanto al volume c'e' ma non si legge
        hidden: new Set(), // etichette nascoste: stato del viewer, non va nell'URL
        isolated: null, // {label, saved}: isolamento attivo e le nascoste da ripristinare
        kind,
        visible: true,
        opacity: isBase ? 1 : kind === 'image' ? 0.5 : 0.6,
        colormap: 'gray',
        window: volume.robust_max - volume.robust_min || 1, // volume costante
        level: (volume.robust_max + volume.robust_min) / 2,
        outline: false,
        ...freesurferPreset(file.name, isBase),
        ...saved,
    };
    layer.frame = Math.min(saved?.frame || 0, (volume.nFrame4D || 1) - 1);
    layer.window = round4(layer.window);
    layer.level = round4(layer.level);
    return layer;
}

/**
 * NiiVue ha un solo `atlasOutline`: lo si imposta strato per strato mentre lo disegna. Ritorna false se la hook
 * non si puo' agganciare (niente contorno).
 */
export function perLayerOutline(nv) {
    // shortcut: aggancia un metodo interno di niivue (verificato su 0.65); se sparisce, niente contorno
    if (typeof nv.refreshLayers !== 'function') {
        return false;
    }
    const refreshLayers = nv.refreshLayers.bind(nv);
    nv.refreshLayers = (volume, index) => {
        // il valore e' l'alpha del bordo: segue l'opacita', cosi' uno strato nascosto sparisce
        nv.opts.atlasOutline = volume.outline ? volume.opacity : 0;
        return refreshLayers(volume, index);
    };
    return true;
}

/** Stile di uno strato sul volume che NiiVue mostra (`shown`): colormap e finestra, o LUT per le etichette. */
function styleLayer(layer, shown, outlineOk) {
    if (layer.kind === 'image') {
        shown.colormapLabel = null;
        shown.hdr.intent_code = 0;
        shown._colormap = layer.colormap; // il setter ricalcolerebbe window/level
        shown.cal_min = layer.level - layer.window / 2;
        shown.cal_max = layer.level + layer.window / 2;
    } else {
        const table = layer.table || (layer.kind === 'freesurfer' ? freesurferTable : null);
        layer.lut = hideInLut(buildLabelLut(labelInfo(layer.volume).values, table), layer.hidden);
        if (layer.outline && outlineOk) {
            layer.lut.A.fill(0); // niivue disegna comunque il bordo: resta il solo contorno
        }
        shown.setColormapLabel(layer.lut);
        shown.hdr.intent_code = 1002; // NIFTI_INTENT_LABEL: abilita il contorno
        shown.outline = layer.outline;
    }
}

/**
 * Volume da mostrare per lo strato. Le etichette nascoste restano disegnate con alpha 0 in due casi: col contorno
 * (NiiVue disegna il bordo) e come base (verificato su NiiVue 0.65). Allora serve una copia con quei voxel a 0,
 * rifatta solo quando cambia l'insieme nascosto. La copia serve anche quando la scala resta dopo asLabel16 (valori
 * non interi): arrotondati come nella legenda, o NiiVue colorerebbe i valori grezzi; il volume in cache non si tocca.
 */
function shownVolume(layer, outlineOk, isBase) {
    const { volume } = layer;
    const scaled = (volume.hdr.scl_slope || 1) !== 1 || !!volume.hdr.scl_inter;
    const needsCopy = scaled || (((layer.outline && outlineOk) || isBase) && layer.hidden.size);
    if (layer.kind === 'image' || !needsCopy) {
        layer.masked = null; // niente copia in memoria quando non serve
        return volume;
    }
    const key = [...layer.hidden].sort((a, b) => a - b).join();
    if (layer.masked?.key !== key) {
        const copy = sharedCopy(volume);
        const { scl_slope: slope, scl_inter: inter } = volume.hdr;
        copy.img = maskLabels(volume.img, layer.hidden, slope, inter);
        // la copia e' nella scala dei valori (vedi maskLabels): niente seconda scala in NiiVue
        copy.hdr.scl_slope = 1;
        copy.hdr.scl_inter = 0;
        if (copy.img instanceof Float64Array) {
            // il tipo dell'header deve seguire l'array (NiiVue sceglie la texture da datatypeCode); a 16 bit interi
            // restano gli shader Atlas, cioe' il contorno: float solo se i valori scalati non sono interi
            const small = toLabel16(copy.img);
            copy.img = small || Float32Array.from(copy.img);
            Object.assign(copy.hdr, small
                ? { datatypeCode: small instanceof Int16Array ? 4 : 512, numBitsPerVoxel: 16 }
                : { datatypeCode: 16, numBitsPerVoxel: 32 });
        }
        layer.masked = { key, copy };
    }
    return layer.masked.copy;
}

/**
 * Strati (dal basso in alto, la base per prima) riportati sui volumi di NiiVue: stile, opacita' e ordine.
 * `outlineOk` false se il contorno per strato non e' disponibile.
 */
export function applyStack(nv, bottomUp, outlineOk) {
    bottomUp.forEach((layer, index) => {
        const { volume } = layer;
        volume.frame4D = layer.frame; // il volume in cache e' condiviso fra le viste
        if (layer.kind !== 'image') {
            asLabel16(volume);
        }
        const shown = shownVolume(layer, outlineOk, index === 0);
        if (layer.shown !== shown) {
            // la copia prende il posto del volume nella lista di NiiVue, senza spostarlo
            nv.volumes[nv.volumes.indexOf(layer.shown)] = shown;
            layer.shown = shown;
        }
        shown.frame4D = layer.frame;
        styleLayer(layer, shown, outlineOk);
        shown.opacity = layer.visible ? layer.opacity : 0;
        if (nv.volumes[index] !== shown) {
            nv.volumes.splice(nv.volumes.indexOf(shown), 1);
            nv.volumes.splice(index, 0, shown);
        }
    });
    nv.back = nv.volumes[0];
    nv.overlays = nv.volumes.slice(1);
    nv.updateGLVolume();
}

/** Piano su cui agiscono i tasti: la vista singola, o il riquadro sotto il puntatore (`pointer` = [x, y]). */
function planeUnder(nv, pointer) {
    const type = nv.opts.sliceType;
    if (type < 3) {
        return type;
    }
    const [x, y] = pointer;
    const tile = nv.tileIndex(x * nv.uiData.dpr, y * nv.uiData.dpr);
    const plane = nv.screenSlices[tile]?.axCorSag;
    return plane >= 0 && plane < 3 ? plane : 0;
}

/**
 * Input del canvas che NiiVue gestirebbe da solo, intercettato in cattura sul contenitore: le frecce cambierebbero il
 * frame 4D senza aggiornare lo strato, M il trascinamento e V la vista di un solo riquadro, il doppio clic azzera il
 * contrasto. `on.step(move)` muove il mirino (frecce, PageUp/PageDown); `on.key(code)` riceve gli altri tasti (senza,
 * vengono inghiottiti); `on.dblClick(piano)` il piano sotto il doppio clic (3 con la vista singola).
 */
export function bindCanvasInput(nv, stage, on) {
    let pointer = [-1, -1];
    const capture = (type, handler) => stage.addEventListener(type, handler, true);
    // la rotella scorre le fette: NiiVue blocca lo scorrimento della pagina solo se l'evento e' nei bordi della scena
    // (esce prima in miniatura, mosaico o fuori bordo), qui sempre
    stage.addEventListener('wheel', (e) => e.preventDefault(), { passive: false });
    capture('mousemove', (e) => {
        pointer = [e.offsetX, e.offsetY];
    });
    capture('keydown', (e) => {
        if (e.key === 'Tab' || e.ctrlKey || e.metaKey || e.altKey) {
            return;
        }
        e.stopPropagation();
        const step = keyStep(e.code, planeUnder(nv, pointer));
        if (step) {
            e.preventDefault();
            on.step(step);
        } else {
            on.key?.(e.code);
        }
    });
    capture('keyup', (e) => e.stopPropagation());
    // come freeview: un clic senza trascinare nel riquadro 3D porta il mirino sul punto (superficie o volume);
    // NiiVue 0.65 lo fa solo col doppio tocco, e il doppio clic qui ingrandisce il riquadro. Trascinare ruota.
    let down = null;
    capture('mousedown', (e) => {
        down = e.button === 0 && !e.shiftKey ? [e.clientX, e.clientY] : null;
    });
    capture('mouseup', (e) => {
        const click = down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 4;
        down = null;
        if (click && nv.inRenderTile(e.offsetX * nv.uiData.dpr, e.offsetY * nv.uiData.dpr) >= 0) {
            nv.uiData.mouseDepthPicker = true;
            nv.drawScene(); // il primo disegno legge il colore di profondita' e sposta il mirino, il secondo lo mostra
            nv.drawScene();
        }
    });
    capture('dblclick', (e) => {
        e.preventDefault();
        e.stopPropagation();
        const tile = nv.tileIndex(e.offsetX * nv.uiData.dpr, e.offsetY * nv.uiData.dpr);
        on.dblClick(nv.opts.sliceType === 3 ? nv.screenSlices[tile]?.axCorSag : 3);
    });
}

/** Coordinate in mm e, per ogni strato visibile, il valore al cursore (`layers[last]` e' la base). */
export function cursorText(layers, mm) {
    const base = layers[layers.length - 1];
    const voxelOf = (layer) => fileVoxel(layer.volume.hdr.affine, mm);
    const lines = [`mm (RAS) ${mm.map((v) => v.toFixed(1)).join(', ')}   base voxel ${voxelOf(base).join(', ')}`];
    for (const layer of layers.filter((l) => l.visible)) {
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
    return lines.join('\n');
}
