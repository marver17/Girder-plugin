<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { useRouter } from 'vue-router';

import { WARNING_TEXT } from '../../../bids_import/girder_bids_import/web_client/views/upload.js';
import { fetchValidation, validationText } from '../api/datasets.js';
import { errorText } from '../api/errors.js';
import { restRequest } from '../api/rest.js';
import { plural, size } from '../format.js';
import { check, removeStale, retryFailed, totals } from '../upload.js';
import { resume, store } from '../uploadStore.js';

const router = useRouter();
const job = computed(() => store.job);
const count = computed(() => totals(job.value));
const open = ref(true);
const error = ref('');

const STATUS = { uploading: 'Uploading', paused: 'Paused', incomplete: 'Some files were not uploaded',
    checking: 'Quick folder check', ready: 'Ready to finish', publishing: 'Finishing the upload',
    finished: 'Already finished' };

const confirming = ref(false);
const staleCount = computed(() => {
    const { files: f = [], folders: d = [] } = job.value.stale ?? {};
    return [f.length && plural(f.length, 'file'), d.length && plural(d.length, 'folder')].filter(Boolean).join(' and ');
});
function removeConfirmed() {
    confirming.value = false;
    removeStale(job.value);
}

// i falliti per primi: con migliaia di file se ne disegnano 200
const ORDER = { failed: 0, pending: 1, done: 2, skipped: 3 };
const files = computed(() => [...job.value.entries].sort((a, b) => ORDER[a.status] - ORDER[b.status]).slice(0, 200));
const outcome = (e) => ({ done: 'uploaded', skipped: 'already there', failed: e.error,
    pending: e.sent ? `${size(e.sent)} of ${size(e.size)}` : 'waiting' })[e.status];

const warnings = computed(() => {
    const groups = new Map();
    for (const w of job.value.report?.warnings ?? []) {
        groups.set(w.code, [...(groups.get(w.code) ?? []), w.path]);
    }
    return [...groups].map(([code, paths]) => ({ text: WARNING_TEXT[code] ?? code, paths }));
});

// validazione completa facoltativa: solo se il validatore e' approvato; pubblicare resta sempre possibile
const validator = ref(false);
const validation = ref(null);
let timer = null;
watch(() => job.value?.status === 'ready' && job.value.staging._id, async (id) => {
    clearTimeout(timer);
    validation.value = null;
    validator.value = false;
    if (!id) return;
    const tools = await restRequest({ url: 'bids_hive/tools', error: null }).catch(() => null);
    validator.value = !!tools?.['bids-validator'];
}, { immediate: true });
let unmounted = false;
onBeforeUnmount(() => {
    unmounted = true;
    clearTimeout(timer);
});

async function poll(id) {
    if (job.value?.staging?._id !== id) return;
    validation.value = await fetchValidation(id).catch(() => validation.value);
    if (unmounted) return;
    if (['queued', 'running', 'processing', 'uploading', 'cancelling'].includes(validation.value?.status)) {
        timer = setTimeout(poll, 3000, id);
    }
}

async function validate() {
    error.value = '';
    const id = job.value.staging._id;
    try {
        await restRequest({ url: `bids_import/dataset/${id}/validate`, method: 'POST', error: null });
        await poll(id);
    } catch (e) {
        error.value = errorText(e);
    }
}

async function publish() {
    error.value = '';
    const current = job.value;
    current.status = 'publishing';
    try {
        const result = await restRequest({
            url: `bids_import/staging/${current.staging._id}/promote`, method: 'POST', error: null });
        store.job = null;
        await router.push(`/folder/${result.folder._id}`);
    } catch (e) {
        current.status = 'ready';
        error.value = errorText(e);
    }
}

function again() {
    retryFailed(job.value);
    resume();
}

function close() {
    confirming.value = false;
    job.value.pauseRequested = true;
    error.value = '';
    store.job = null;
}
</script>

<template>
    <section v-if="job" class="ng-uploads" aria-label="Upload">
        <header>
            <b class="ng-id">{{ job.name }}</b>
            <span role="status">{{ job.status === 'incomplete' && !count.failed ? 'The quick folder check failed'
                : STATUS[job.status] }}</span>
            <v-btn size="small" variant="text" class="ml-auto" :aria-expanded="open" @click="open = !open">
                {{ open ? 'Minimize' : 'Show' }}
            </v-btn>
        </header>
        <progress :value="count.sent" :max="count.bytes || 1" aria-label="Upload progress" />
        <p>
            {{ count.done + count.skipped }} of {{ plural(job.entries.length, 'file') }},
            {{ size(count.sent) }} of {{ size(count.bytes) }}<template v-if="count.skipped">,
                {{ count.skipped }} already there</template><template v-if="count.failed">,
                <b class="ng-bad">{{ count.failed }} failed</b></template>
        </p>
        <p v-if="job.reason" class="ng-note" role="alert">{{ job.reason }}</p>
        <p v-if="error" class="ng-note" role="alert">{{ error }}</p>
        <div v-show="open">
            <template v-if="job.status === 'ready'">
                <div v-if="job.stale?.files.length || job.stale?.folders.length">
                    <p class="ng-note">
                        The upload has {{ plural(job.stale.files.length, 'file') }}<template
                            v-if="job.stale.folders.length"> and {{ plural(job.stale.folders.length, 'folder') }}</template>
                        not found in the folder you selected. Finishing the upload keeps them.
                    </p>
                    <ul class="ng-upload-files ng-stale" tabindex="0" aria-label="Files not in your folder">
                        <li v-for="f in job.stale.files" :key="f.id" class="ng-id">{{ f.path }}</li>
                        <li v-for="f in job.stale.folders" :key="f.id" class="ng-id">{{ f.path }}/</li>
                    </ul>
                    <v-btn v-if="!confirming" size="small" variant="outlined" color="primary" @click="confirming = true">
                        Remove them from the upload
                    </v-btn>
                    <div v-else class="ng-buttons" role="alert">
                        <span>Delete {{ staleCount }} from the upload? Your local folder is not touched.</span>
                        <v-btn size="small" color="primary" @click="removeConfirmed">Delete {{ staleCount }}</v-btn>
                        <v-btn size="small" variant="text" @click="confirming = false">Keep them</v-btn>
                    </div>
                </div>
                <p v-if="!warnings.length">Quick folder check: no problems found.</p>
                <template v-else>
                    <p>Quick folder check: warnings. You can still finish the upload, or fix the files and upload again.</p>
                    <ul class="ng-warnings">
                        <li v-for="w in warnings" :key="w.text">
                            <b>{{ w.text }}</b> ({{ w.paths.length }})
                            <div v-for="p in w.paths.slice(0, 5)" :key="p" class="ng-id">{{ p }}</div>
                        </li>
                    </ul>
                </template>
                <p v-if="validation?.status">BIDS Validator{{ validation.status === 'error' ? '' : ':' }}
                    {{ validationText(validation) }}</p>
            </template>
            <details>
                <summary>Files</summary>
                <ul class="ng-upload-files">
                    <li v-for="e in files" :key="e.path">
                        <span class="ng-id">{{ e.path }}</span>
                        <span :class="{ 'ng-bad': e.status === 'failed' }">{{ outcome(e) }}</span>
                    </li>
                    <li v-if="job.entries.length > files.length">
                        {{ job.entries.length - files.length }} more files are not listed.
                    </li>
                </ul>
            </details>
        </div>
        <div class="ng-buttons">
            <v-btn v-if="job.status === 'uploading'" size="small" variant="outlined" :disabled="job.pauseRequested"
                   @click="job.pauseRequested = true">
                {{ job.pauseRequested ? 'Pausing…' : 'Pause' }}
            </v-btn>
            <v-btn v-if="job.status === 'paused'" size="small" color="primary" @click="resume">Resume</v-btn>
            <template v-if="job.status === 'incomplete'">
                <v-btn v-if="count.failed" size="small" color="primary" @click="again">Retry failed files</v-btn>
                <v-btn size="small" variant="outlined" @click="check(job)">
                    {{ count.failed ? 'Continue without them' : 'Check again' }}
                </v-btn>
            </template>
            <template v-if="job.status === 'ready' || job.status === 'publishing'">
                <v-btn size="small" color="primary" :disabled="job.status === 'publishing'" @click="publish">
                    Finish upload
                </v-btn>
                <v-btn v-if="validator" size="small" variant="outlined" @click="validate">
                    {{ validation?.status ? 'Run BIDS Validator again' : 'Run BIDS Validator' }}
                </v-btn>
            </template>
            <v-btn v-if="job.status !== 'uploading' && job.status !== 'publishing'" size="small" variant="text"
                   @click="close">Close</v-btn>
        </div>
        <p v-if="job.status === 'ready'" class="ng-secondary">Visibility follows the destination.</p>
        <p v-if="job.status !== 'uploading' && job.status !== 'finished'" class="ng-secondary">
            Your unfinished uploads are kept in the private folder 'BIDS staging'. Choose the same folder again to
            continue.
        </p>
    </section>
</template>
