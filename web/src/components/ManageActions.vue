<script setup>
/**
 * Rinomina e cancella una cartella, un item o una collezione. La conferma e' nella pagina (<dialog>) e dice che
 * cosa e quante cose spariscono. `level` = accesso dell'utente (1 modifica, 2 gestione): il permesso vero e' del server.
 */
import { mdiDeleteOutline, mdiPencilOutline } from '@mdi/js';
import { computed, nextTick, ref } from 'vue';

import { errorText } from '../api/errors.js';
import { countContent, remove, rename } from '../api/manage.js';
import { plural } from '../format.js';

const props = defineProps({
    type: { type: String, required: true }, // folder | item | collection
    doc: { type: Object, required: true },
    level: { type: Number, default: 0 },
    icons: { type: Boolean, default: false }, // nelle righe di una tabella
});
const emit = defineEmits(['renamed', 'deleted']);

const canDelete = computed(() => props.level >= (props.type === 'item' ? 1 : 2));
const dialog = ref(null);
const mode = ref(''); // rename | delete
const name = ref('');
const content = ref(null);
const busy = ref(false);
const note = ref('');
const error = ref('');

async function open(next) {
    name.value = props.doc.name;
    mode.value = next;
    content.value = null;
    error.value = '';
    note.value = '';
    await nextTick();
    dialog.value.showModal();
    if (next !== 'delete') return;
    try {
        content.value = await countContent(props.type, props.doc._id);
    } catch (e) {
        error.value = errorText(e);
    }
}
const close = () => dialog.value.close();
const what = computed(() => {
    const c = content.value;
    if (!c) return '';
    if (props.type === 'item') return `The item and its ${plural(c.files, 'file')} will be deleted.`;
    const least = c.atLeast ? 'at least ' : '';
    return `The ${props.type}, ${least}${plural(c.folders, 'folder')} inside it and ${least}${
        plural(c.items, 'item')} will be deleted.`;
});

async function submit() {
    busy.value = true;
    error.value = '';
    try {
        if (mode.value === 'rename') {
            const out = await rename(props.type, props.doc._id, name.value.trim());
            close();
            emit('renamed', out.name);
            return;
        }
        note.value = 'Deleting…';
        if (await remove(props.type, props.doc._id)) {
            close();
            emit('deleted');
        } else {
            note.value = `Girder is still deleting this ${props.type}. It disappears when the job ends: see the `
                + 'system jobs in Jobs.';
        }
    } catch (e) {
        note.value = '';
        error.value = errorText(e);
    } finally {
        busy.value = false;
    }
}
</script>

<template>
    <span v-if="level >= 1" class="ng-manage">
        <template v-if="icons">
            <v-btn :icon="mdiPencilOutline" size="x-small" variant="text" :aria-label="`Rename ${doc.name}`"
                   @click="open('rename')" />
            <v-btn v-if="canDelete" :icon="mdiDeleteOutline" size="x-small" variant="text"
                   :aria-label="`Delete ${doc.name}`" @click="open('delete')" />
        </template>
        <template v-else>
            <v-btn size="small" variant="text" :aria-label="`Rename this ${type}`" @click="open('rename')">
                Rename…</v-btn>
            <v-btn v-if="canDelete" size="small" variant="text" :aria-label="`Delete this ${type}`"
                   @click="open('delete')">Delete…</v-btn>
        </template>
    </span>
    <dialog v-if="mode" ref="dialog" class="ng-dialog" :aria-label="`${mode === 'rename' ? 'Rename' : 'Delete'} ${type}`"
            @keydown.esc.stop @cancel="busy && $event.preventDefault()" @close="mode = ''">
        <form class="ng-form" @submit.prevent="submit">
            <label v-if="mode === 'rename'" class="ng-field">New name of {{ doc.name }}
                <input v-model="name" class="ng-input" required>
            </label>
            <template v-else>
                <p><b>Delete {{ type }} "{{ doc.name }}"?</b></p>
                <p v-if="!content && !error" role="status">Counting what will be deleted…</p>
                <p v-else-if="content">{{ what }} This cannot be undone.</p>
                <p>The count includes only what you can see. Content you cannot see is deleted too.</p>
            </template>
            <p v-if="note" role="status">{{ note }}</p>
            <v-alert v-if="error" type="error" role="alert">{{ error }}</v-alert>
            <div class="ng-buttons">
                <v-btn size="small" color="primary" type="submit"
                       :disabled="busy || (mode === 'delete' && !content) || (mode === 'rename' && !name.trim())">
                    {{ mode === 'rename' ? 'Rename' : `Delete ${type}` }}</v-btn>
                <v-btn size="small" variant="text" :disabled="busy" @click="close">Cancel</v-btn>
            </div>
        </form>
    </dialog>
</template>
