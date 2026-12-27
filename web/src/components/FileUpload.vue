<script setup>
/** File qualunque in una cartella: uno alla volta, a blocchi; un errore si riprende dal byte ricevuto. */
import { computed, onBeforeUnmount, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';

import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import { size } from '../format.js';
import { sendBlocks } from '../upload.js';

const props = defineProps({ folderId: { type: String, required: true } });
const emit = defineEmits(['uploaded']);

const entries = reactive([]);
const busy = ref(false);
let stopped = false;
const STOP = Symbol('stop');
const call = (opts) => {
    if (stopped) throw STOP;
    return restRequest({ error: null, ...opts });
};
const total = computed(() => entries.reduce((n, e) => n + e.size, 0));
const sent = computed(() => entries.reduce((n, e) => n + (e.status === 'done' ? e.size : e.sent), 0));
const failed = computed(() => entries.filter((e) => e.status === 'failed'));

async function send() {
    if (busy.value) return;
    busy.value = true;
    stopped = false;
    for (let entry; !stopped && (entry = entries.find((e) => e.status === 'pending'));) {
        try {
            await sendBlocks(call, entry, props.folderId, entry.file.name);
            emit('uploaded');
        } catch (e) {
            if (e !== STOP) Object.assign(entry, { status: 'failed', error: errorText(e) });
        }
    }
    busy.value = false;
}
function choose(event) {
    for (const file of event.target.files) {
        entries.push({ file, size: file.size, sent: 0, uploadId: null, status: 'pending', error: '' });
    }
    event.target.value = '';
    send();
}
function retry() {
    failed.value.forEach((e) => Object.assign(e, { status: 'pending', error: '' }));
    send();
}
// cambiare pagina fermerebbe l'upload: prima si chiede (il rientro al login non si trattiene)
const router = useRouter();
const leaving = ref('');
const removeGuard = router.beforeEach((to, from) => {
    if (!busy.value || to.name === 'login' || to.path === from.path) return true;
    leaving.value = to.fullPath;
    return false;
});
function leave() {
    stopped = true;
    busy.value = false;
    router.push(leaving.value);
}
const warn = (event) => busy.value && event.preventDefault(); // chiusura o ricarica della scheda
window.addEventListener('beforeunload', warn);
onBeforeUnmount(() => {
    stopped = true;
    removeGuard();
    window.removeEventListener('beforeunload', warn);
});
</script>

<template>
    <div class="ng-surface pa-3 mb-3">
        <div v-if="leaving && busy" class="ng-buttons mb-2" role="alert">
            <span>Leaving this page stops the upload.</span>
            <v-btn size="small" color="primary" @click="leaving = ''">Stay</v-btn>
            <v-btn size="small" variant="text" @click="leave">Leave and stop</v-btn>
        </div>
        <label class="ng-row">Upload files <input type="file" multiple @change="choose"></label>
        <p v-if="!entries.length" class="ng-secondary">
            Files go into this folder. A file with a name already in use is kept under a new name.
        </p>
        <template v-else>
            <progress :value="sent" :max="total || 1" aria-label="Upload progress" />
            <p role="status">
                {{ entries.filter((e) => e.status === 'done').length }} of {{ entries.length }} files,
                {{ size(sent) }} of {{ size(total) }}<template v-if="busy">. Keep this page open.</template>
            </p>
            <ul v-if="failed.length" class="ng-warnings" role="alert">
                <li v-for="(e, i) in failed" :key="i" class="ng-bad">{{ e.file.name }}: {{ e.error }}</li>
            </ul>
            <v-btn v-if="failed.length && !busy" size="small" @click="retry">Retry</v-btn>
        </template>
    </div>
</template>
