<script>
// bozze di casi ricaricati dopo un conflitto (file cambiati): nota e motivi non si perdono. Solo in memoria
const keptDrafts = new Map();
</script>

<script setup>
/**
 * Pannello esiti della rassegna QC (porting di nifti_viewer/views/ReviewView.js): coda dei casi, esito, motivi,
 * nota. La logica e' in utils/review.js; i casi e gli esiti vengono dalle route bids_hive/qc, i permessi li decide
 * il server. La nota non va mai in log. Le immagini le carica il viewer (`show`, `flicker`).
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef } from 'vue';
import { useRouter } from 'vue-router';

import { shortcutKey } from '../../../nifti_viewer/girder_nifti_viewer/web_client/utils/layers.js';
import {
    DEFAULT_REASONS, NOTE_MAX, bottomUpLayers, canResave, caseLabel, caseNeighbour, errorMessage, firstToReview,
    isDirty, isRevisionConflict, judgeBlock, layerStatuses, reviewAction, reviewRoute, validateOutcome,
} from '../../../nifti_viewer/girder_nifti_viewer/web_client/utils/review.js';
import { restRequest } from '../api/rest.js';

const props = defineProps({
    setId: { type: String, required: true },
    caseId: { type: String, required: true },
    show: { type: Function, required: true }, // (strati, revision) -> {loadedIds, errors}
    flicker: { type: Function, required: true }, // (spenti)
});
const emit = defineEmits(['reload']);
const router = useRouter();

const ROLES = { base: 'Base', overlay: 'Overlay', labels: 'Labels' };
const OUTCOMES = [['pass', '1 Pass'], ['fail', '2 Fail'], ['review', '3 Review']];
const NAMES = { pass: 'Pass', fail: 'Fail', review: 'Review' };

const queue = shallowRef([]);
const data = shallowRef(null);
const saved = shallowRef(null);
const statuses = shallowRef([]);
const key = `${props.setId}/${props.caseId}`;
const kept = keptDrafts.get(key);
keptDrafts.delete(key);
const draft = reactive(kept ?? { reasons: [], note: '' });
const saving = ref(false);
const conflict = ref(false);
const error = ref('');
const flickerOff = ref(false);
let dead = false;

const reasons = computed(() => (data.value?.reasons?.length ? data.value.reasons : DEFAULT_REASONS));
const block = computed(() => judgeBlock({ caseLoaded: !!data.value, setStatus: data.value?.setStatus,
    statuses: statuses.value }));
const ids = computed(() => {
    const d = data.value;
    if (!d) return '';
    return [[d.sub, d.ses].filter(Boolean).join(' '), d.unit && `Unit: ${d.unit}`].filter(Boolean).join(' · ');
});
const savedText = computed(() => {
    if (saving.value) return 'Saving…';
    if (isDirty(draft, saved.value)) {
        return saved.value && !saved.value.stale
            ? 'Not saved: reasons or note changed. Press Save (Ctrl+Enter), or 1, 2 or 3.'
            : 'Not saved: press 1, 2 or 3 to record an outcome with this note.';
    }
    if (!saved.value) return 'No outcome yet.';
    const n = saved.value.reasons?.length ? ` · ${saved.value.reasons.length} reason(s)` : '';
    const stale = saved.value.stale ? ' · Stale: the files changed after this outcome, review again.' : '';
    return `Saved: ${NAMES[saved.value.outcome]}${n}${stale}`;
});

const get = (url) => restRequest({ url, error: null });
const base = `bids_hive/qc/${encodeURIComponent(props.setId)}`;
const caseUrl = () => `${base}/case/${encodeURIComponent(props.caseId)}`;

async function load() {
    if (!props.setId) {
        error.value = 'No case selected: open a case from a QC set.';
        return;
    }
    try {
        if (!props.caseId) {
            // link col solo insieme: si apre il primo caso da fare
            const first = firstToReview(await get(`${base}/cases`));
            if (dead) return;
            if (first) await router.replace(`/${reviewRoute(props.setId, first.id)}`);
            else error.value = 'This QC set has no case you can read.';
            return;
        }
        const [cases, found] = await Promise.all([get(`${base}/cases`), get(caseUrl())]);
        if (dead) return;
        queue.value = cases;
        data.value = found;
        saved.value = found.myOutcome ?? null;
        if (!kept) Object.assign(draft, { reasons: [...(saved.value?.reasons ?? [])], note: saved.value?.note ?? '' });
        const layers = bottomUpLayers(found.layers);
        if (!layers) {
            error.value = 'This case has no base image.';
            return;
        }
        const { loadedIds, errors } = await props.show(layers, found.revision);
        if (!dead) statuses.value = layerStatuses(layers, loadedIds, errors);
    } catch (e) {
        if (!dead) error.value = errorMessage(e);
    }
}

/** Esito con 1/2/3 o clic: si valida la bozza e si salva, senza passare al caso successivo. */
async function judge(outcome) {
    if (saving.value) return;
    if (block.value) {
        error.value = block.value;
        return;
    }
    const check = validateOutcome({ outcome, reasons: draft.reasons, note: draft.note,
        revision: data.value.revision }, reasons.value);
    if (check.error) {
        error.value = check.error;
        return;
    }
    saving.value = true;
    error.value = '';
    try {
        const answer = await restRequest({ url: `${caseUrl()}/outcome`, method: 'POST',
            contentType: 'application/json', data: JSON.stringify(check.body), error: null });
        if (dead) return;
        saved.value = answer ?? { ...check.body, stale: false };
        Object.assign(draft, { reasons: [...check.body.reasons], note: check.body.note });
    } catch (e) {
        if (!dead) {
            error.value = errorMessage(e);
            conflict.value = isRevisionConflict(e);
        }
    } finally {
        saving.value = false;
    }
}

const resave = () => {
    if (canResave(draft, saved.value, saving.value)) judge(saved.value.outcome);
};

/** Caso precedente (-1) o successivo (+1); con una bozza non salvata si resta. */
function go(delta) {
    if (saving.value || !queue.value.length) return;
    if (isDirty(draft, saved.value)) {
        error.value = 'Reasons or note not saved: press Save (Ctrl+Enter), or 1, 2 or 3, first.';
        return;
    }
    const target = caseNeighbour(queue.value, props.caseId, delta);
    if (target) router.push(`/${reviewRoute(props.setId, target.id)}`);
    else error.value = delta > 0 ? 'This is the last case of the set.' : 'This is the first case of the set.';
}

function reload() {
    keptDrafts.set(key, { reasons: [...draft.reasons], note: draft.note });
    emit('reload');
}

function toggleFlicker() {
    if (!statuses.value.length) return;
    flickerOff.value = !flickerOff.value;
    props.flicker(flickerOff.value);
}

function shortcut(event) {
    const pressed = shortcutKey(event); // null in un campo, con modificatori o a tasto ripetuto
    const action = pressed === null ? null : reviewAction(pressed);
    // lo spazio su una casella o un pulsante e' di quel controllo
    if (!action || (action === 'next' && ['INPUT', 'BUTTON', 'SUMMARY', 'A', 'SELECT'].includes(event.target.tagName))) return;
    event.preventDefault();
    if (action === 'next' || action === 'prev') go(action === 'next' ? 1 : -1);
    else if (action === 'flicker') toggleFlicker();
    else judge(action);
}

onMounted(() => {
    // in cattura: sul canvas il gestore di NiiVue ferma la propagazione
    document.addEventListener('keydown', shortcut, true);
    load();
});
onBeforeUnmount(() => {
    dead = true;
    document.removeEventListener('keydown', shortcut, true);
});
</script>

<template>
    <section class="ng-review" aria-label="Review">
        <div class="ng-review-head">
            <h2 aria-live="polite">{{ caseLabel(queue, caseId) }}</h2>
            <button type="button" class="ng-chip" title="Previous case (Z)" :disabled="!caseNeighbour(queue, caseId, -1)"
                    @click="go(-1)">Previous (Z)</button>
            <button type="button" class="ng-chip" title="Next case (Space)" :disabled="!caseNeighbour(queue, caseId, 1)"
                    @click="go(1)">Next (Space)</button>
        </div>
        <p v-if="ids" class="ng-secondary ng-id">{{ ids }}</p>
        <p v-if="data?.layers.some((l) => l.role === 'surface')" class="ng-secondary">
            Surfaces are not shown in review yet.</p>
        <p v-if="data && block" class="ng-v-msg ng-v-warn" role="status">{{ block }}</p>
        <fieldset>
            <legend>Outcome</legend>
            <button v-for="[value, label] in OUTCOMES" :key="value" type="button" class="ng-chip"
                    :aria-pressed="saved?.outcome === value" :disabled="!!block || saving"
                    @click="judge(value)">{{ label }}</button>
        </fieldset>
        <fieldset>
            <legend>Reasons (at least one for a fail)</legend>
            <label v-for="r in reasons" :key="r.id">
                <input v-model="draft.reasons" type="checkbox" :value="r.id" :disabled="!data || saving">
                {{ r.label }}</label>
        </fieldset>
        <label class="ng-review-note">Note (optional)
            <textarea v-model="draft.note" rows="2" aria-label="Note for this case" :maxlength="NOTE_MAX"
                      :disabled="!data" :readonly="saving" @keydown.ctrl.enter.prevent="resave"
                      @keydown.meta.enter.prevent="resave" /></label>
        <v-btn size="small" color="primary" :disabled="!!block || !canResave(draft, saved, saving)"
               :title="saved ? 'Save the note and reasons with the current outcome' : 'Press 1, 2 or 3 first'"
               @click="resave">Save (Ctrl+Enter)</v-btn>
        <p class="ng-secondary" role="status">{{ savedText }}</p>
        <p v-if="error" class="ng-v-msg ng-v-error" role="alert">{{ error }}</p>
        <button v-if="conflict" type="button" class="ng-chip" @click="reload">Reload case (keeps your note)</button>
        <template v-if="statuses.length">
            <h3>Layers (file names)</h3>
            <ul class="ng-review-layers">
                <li v-for="s in statuses" :key="s.name">
                    <strong>{{ ROLES[s.role] || s.role }}</strong> <span class="ng-id">{{ s.name }}</span>
                    · {{ s.loaded ? 'loaded' : s.optional ? 'not loaded (optional)' : `NOT LOADED: ${s.error}` }}
                </li>
            </ul>
            <button type="button" class="ng-chip" :aria-pressed="flickerOff"
                    title="Hide the overlays, then show them again (F)" @click="toggleFlicker">
                Flicker overlays (F)</button>
        </template>
        <ul v-if="data?.outcomes?.length" class="ng-review-layers" aria-label="Outcomes of other raters, read only">
            <li v-for="(o, i) in data.outcomes" :key="i">
                Rater {{ i + 1 }}: {{ NAMES[o.outcome] || o.outcome }}{{
                    o.reasons?.length ? ` · ${o.reasons.length} reason(s)` : '' }}{{ o.stale ? ' · stale' : '' }}</li>
        </ul>
        <p class="ng-secondary">Radiological convention: the patient's right is on the left of the image.</p>
    </section>
</template>

<style>
.ng-review {
    display: flex;
    flex-direction: column;
    gap: 6px;
    align-items: flex-start;
}

.ng-review h2,
.ng-review h3 {
    margin: 0;
    font-size: 14px;
}

.ng-review-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
}

.ng-review fieldset {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 10px;
    border: 0;
    padding: 0;
}

.ng-review legend {
    margin-bottom: 4px;
    font-size: 13px;
}

.ng-review-note {
    width: 100%;
    font-size: 13px;
}

.ng-review-note textarea {
    display: block;
    width: 100%;
    border: 1px solid rgb(var(--v-theme-secondary));
    border-radius: var(--ng-control);
    padding: 4px 8px;
}

.ng-review-layers {
    padding: 0;
    list-style: none;
    font-size: 13px;
    overflow-wrap: anywhere;
}
</style>
