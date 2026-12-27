<script setup>
/**
 * Istogramma dello strato attivo con le maniglie di window/level. Le maniglie sono cursori (role="slider"):
 * si trascinano o si muovono con le frecce; la fascia fra le due sposta il livello.
 */
import { computed, ref } from 'vue';

import { areaPath, axisOf, binCounts, dragEnd, presets } from '../histogram.js';

const props = defineProps({
    stats: { type: Object, required: true }, // da histogram.summary
    window: { type: Number, required: true },
    level: { type: Number, required: true },
    freesurfer: { type: Object, default: null },
    name: { type: String, required: true },
});
const emit = defineEmits(['change']);

const BINS = 96;
const log = ref(true);
const plot = ref(null);
// durante il trascinamento l'asse resta fermo, o le maniglie scapperebbero dal puntatore
const frozen = ref(null);
const axis = computed(() => frozen.value ?? axisOf(props.stats, props.window, props.level));
const path = computed(() => areaPath(binCounts(props.stats.sorted, ...axis.value, BINS), log.value));
const ends = computed(() => ({ min: props.level - props.window / 2, max: props.level + props.window / 2 }));
const percent = (value) => Math.min(100, Math.max(0, 100 * (value - axis.value[0]) / (axis.value[1] - axis.value[0])));
const round = (v) => Number(v.toPrecision(4));
// sei cifre in memoria: a quattro, ogni modifica sposterebbe anche l'altro estremo
const exact = (v) => Number(v.toPrecision(6));
const send = (next) => emit('change', { window: exact(next.window), level: exact(next.level) });

const valueAt = (event) => {
    const box = plot.value.getBoundingClientRect();
    return axis.value[0] + (event.clientX - box.left) / box.width * (axis.value[1] - axis.value[0]);
};

function drag(end, event) {
    event.preventDefault();
    event.target.focus?.();
    frozen.value = axis.value;
    const start = { value: valueAt(event), level: props.level, window: props.window };
    const move = (m) => send(end === 'band'
        ? { window: start.window, level: start.level + valueAt(m) - start.value }
        : dragEnd(end, valueAt(m), props.window, props.level));
    const up = () => {
        frozen.value = null;
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
}

function nudge(end, event) {
    const step = (axis.value[1] - axis.value[0]) / 100;
    const delta = { ArrowLeft: -step, ArrowDown: -step, ArrowRight: step, ArrowUp: step,
        PageDown: -10 * step, PageUp: 10 * step }[event.key];
    if (!delta) return;
    event.preventDefault();
    send(dragEnd(end, ends.value[end] + delta, props.window, props.level));
}

function typed(field, event) {
    const value = Number(event.target.value);
    if (event.target.value === '' || !Number.isFinite(value)) return;
    if (field === 'window' && value > 0) send({ window: value, level: props.level });
    else if (field === 'level') send({ window: props.window, level: value });
    else if (field === 'min' || field === 'max') send(dragEnd(field, value, props.window, props.level));
}
</script>

<template>
    <div class="ng-hist">
        <div ref="plot" class="ng-hist-plot">
            <svg :viewBox="`0 0 ${BINS} 100`" preserveAspectRatio="none" role="img"
                 :aria-label="`Intensity histogram of ${name}, ${log ? 'logarithmic' : 'linear'} scale`">
                <path :d="path" />
            </svg>
            <div class="ng-hist-band" title="Drag to move the level"
                 :style="{ left: `${percent(ends.min)}%`, right: `${100 - percent(ends.max)}%` }"
                 @pointerdown="drag('band', $event)" />
            <button v-for="end in ['min', 'max']" :key="end" type="button" role="slider" class="ng-hist-handle"
                    :aria-label="end === 'min' ? 'Window minimum' : 'Window maximum'"
                    :aria-valuemin="round(axis[0])" :aria-valuemax="round(axis[1])" :aria-valuenow="round(ends[end])"
                    :style="{ left: `${percent(ends[end])}%` }" @pointerdown="drag(end, $event)"
                    @keydown="nudge(end, $event)" />
        </div>
        <div class="ng-hist-axis">
            <span>{{ round(axis[0]) }}</span>
            <label><input v-model="log" type="checkbox"> Log</label>
            <span :title="axis[1] < stats.max ? `Axis cut before the maximum, ${round(stats.max)}` : null">
                {{ round(axis[1]) }}{{ axis[1] < stats.max ? '+' : '' }}</span>
        </div>
        <div class="ng-hist-values">
            <label>Min<input type="number" step="any" :value="round(ends.min)" @change="typed('min', $event)"></label>
            <label>Max<input type="number" step="any" :value="round(ends.max)" @change="typed('max', $event)"></label>
            <label>Window<input type="number" min="0" step="any" :value="window" @change="typed('window', $event)"></label>
            <label>Level<input type="number" step="any" :value="level" @change="typed('level', $event)"></label>
        </div>
        <div class="ng-hist-presets" role="group" aria-label="Window presets">
            <button v-for="p in presets(stats, freesurfer)" :key="p.label" type="button" class="ng-chip"
                    @click="send(p)">{{ p.label }}</button>
        </div>
    </div>
</template>
