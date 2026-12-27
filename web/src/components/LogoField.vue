<script setup>
import { onUnmounted, ref } from 'vue';

import { errorText } from '../api/errors.js';
import { checkLogo, removeLogo, uploadLogo } from '../api/logo.js';

defineProps({ brand: { type: Object, required: true } });
// `preview`: indirizzo locale del file scelto e non ancora salvato; `changed`: il logo sul server e' cambiato
const emit = defineEmits(['preview', 'changed']);

const input = ref(null);
const file = ref(null);
const url = ref('');
const busy = ref(false);
const error = ref('');
const done = ref('');

function clear() {
    if (url.value) URL.revokeObjectURL(url.value);
    url.value = '';
    file.value = null;
    if (input.value) input.value.value = '';
    emit('preview', '');
}

async function choose(event) {
    const chosen = event.target.files[0];
    done.value = '';
    error.value = chosen ? await checkLogo(chosen) : '';
    if (!chosen || error.value) {
        clear();
        return;
    }
    if (url.value) URL.revokeObjectURL(url.value);
    file.value = chosen;
    url.value = URL.createObjectURL(chosen);
    emit('preview', url.value);
}

async function run(action, message) {
    busy.value = true;
    error.value = '';
    done.value = '';
    try {
        const warning = await action();
        clear();
        done.value = [message, warning].filter(Boolean).join(' ');
        emit('changed');
    } catch (e) {
        error.value = errorText(e);
    } finally {
        busy.value = false;
    }
}

onUnmounted(clear);
</script>

<template>
    <fieldset class="ng-logo-field">
        <legend>Logo</legend>
        <p v-if="brand.logo">Current: <img :src="brand.logo" alt="Current logo"></p>
        <p v-else>No logo: the brand name is shown as text.</p>
        <label>
            New logo (PNG or JPEG, up to 200 KB)
            <input ref="input" type="file" accept="image/png,image/jpeg" @change="choose">
        </label>
        <p v-if="url">Selected: <img :src="url" alt="Selected logo"></p>
        <div class="ng-buttons">
            <template v-if="file">
                <v-btn color="primary" :disabled="busy" @click="run(() => uploadLogo(file), 'Logo saved.')">
                    Save logo
                </v-btn>
                <v-btn variant="text" :disabled="busy" @click="clear">Cancel</v-btn>
            </template>
            <v-btn v-else-if="brand.logo" variant="text" :disabled="busy" @click="run(removeLogo, 'Logo removed.')">
                Remove logo
            </v-btn>
        </div>
        <v-alert v-if="error" type="error" class="mb-2" role="alert">{{ error }}</v-alert>
        <p role="status">{{ done }}</p>
    </fieldset>
</template>

<style scoped>
.ng-logo-field {
    border: 0;
    margin-bottom: 16px;
}

img {
    height: 28px;
    max-width: 180px;
    object-fit: contain;
    vertical-align: middle;
}

label {
    display: grid;
    gap: 4px;
    margin: 8px 0;
}

.ng-buttons {
    display: flex;
    gap: 8px;
    margin-bottom: 8px;
}
</style>
