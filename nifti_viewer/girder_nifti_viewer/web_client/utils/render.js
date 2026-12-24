/**
 * Rendering degli strati in NiiVue, condiviso dal viewer a pannello singolo (LayerView) e dalla vista affiancata
 * (PanelView). Non importa il bundle di NiiVue: lavora su oggetti volume con le stesse proprieta'.
 */
import FreeSurferColorLUT from '../constants/FreeSurferColorLUT.json';
import {
    asLabel16, buildLabelLut, fileVoxel, freesurferPreset, keyStep, parseDsegTsv, round4, segmentationKind, voxelValue,
} from './layers';

export const freesurferTable = new Map(FreeSurferColorLUT.map(([id, name, r, g, b]) => [id, { name, rgb: [r, g, b] }]));

/** Valori interi presenti in un volume di etichette (calcolati una volta per volume). */
export function presentLabels(volume) {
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

/** Strato nuovo da un item caricato (`entry`: {id, context, file, volume, tsv}) con le impostazioni salvate nell'URL. */
export function newLayer({ id, context, file, volume, tsv }, isBase, saved) {
    const kind = tsv !== null ? 'labels' : segmentationKind(file.name);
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

/** Stile di uno strato sul suo volume: colormap e finestra per le immagini, LUT per le etichette. */
function styleLayer(layer, outlineOk) {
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
        if (layer.outline && outlineOk) {
            layer.lut.A.fill(0); // niivue disegna comunque il bordo: resta il solo contorno
        }
        volume.setColormapLabel(layer.lut);
        volume.hdr.intent_code = 1002; // NIFTI_INTENT_LABEL: abilita il contorno
        volume.outline = layer.outline;
    }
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
        styleLayer(layer, outlineOk);
        volume.opacity = layer.visible ? layer.opacity : 0;
        if (nv.volumes[index] !== volume) {
            nv.volumes.splice(nv.volumes.indexOf(volume), 1);
            nv.volumes.splice(index, 0, volume);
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
