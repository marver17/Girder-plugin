// Test (node --test) della scelta delle lettere di orientamento salvata fra una visita e l'altra.
import test from 'node:test';
import assert from 'node:assert/strict';
import { ORIENTATION_KEY, orientationLabelsSaved, saveOrientationLabels } from '../utils/orientation.js';
import { addNotice, removeNotice } from '../utils/notice.js';
import { isCompareFragment } from '../utils/layers.js';

// storage in memoria con la stessa forma di localStorage (solo stringhe)
function memoryStorage(initial = {}) {
    const data = { ...initial };
    return {
        getItem: (k) => (k in data ? data[k] : null),
        setItem: (k, v) => { data[k] = String(v); },
        data,
    };
}

test('senza scelta salvata le lettere sono visibili', () => {
    assert.equal(orientationLabelsSaved(memoryStorage()), true);
});

test('la scelta salvata torna alla lettura, come booleano', () => {
    const storage = memoryStorage();
    saveOrientationLabels(false, storage);
    assert.equal(storage.data[ORIENTATION_KEY], 'false');
    assert.equal(orientationLabelsSaved(storage), false);
    saveOrientationLabels(true, storage);
    assert.equal(storage.data[ORIENTATION_KEY], 'true');
    assert.equal(orientationLabelsSaved(storage), true);
});

test('valori sconosciuti o storage disabilitato: si mostrano le lettere', () => {
    assert.equal(orientationLabelsSaved(memoryStorage({ [ORIENTATION_KEY]: 'boh' })), true);
    const broken = { getItem: () => { throw new Error('denied'); }, setItem: () => { throw new Error('denied'); } };
    assert.equal(orientationLabelsSaved(broken), true);
    assert.doesNotThrow(() => saveOrientationLabels(false, broken));
});

test('gli avvisi si accodano senza duplicati e si tolgono uno per uno', () => {
    let list = addNotice([], 'Not available for sub-01: T1w.nii.gz');
    list = addNotice(list, 'Showing the axial plane with 3 or more panels');
    list = addNotice(list, 'Showing the axial plane with 3 or more panels');
    assert.deepEqual(list, [
        'Not available for sub-01: T1w.nii.gz',
        'Showing the axial plane with 3 or more panels',
    ]);
    assert.deepEqual(removeNotice(list, 'Showing the axial plane with 3 or more panels'), [
        'Not available for sub-01: T1w.nii.gz',
    ]);
    assert.deepEqual(removeNotice(list, 'altro'), list);
});

test('la voce Viewer e\' attiva sulla route del confronto, anche con la query', () => {
    assert.equal(isCompareFragment('nifti/compare'), true);
    assert.equal(isCompareFragment('nifti/compare?items=abc&panels=x'), true);
    assert.equal(isCompareFragment('collections'), false);
    assert.equal(isCompareFragment('nifti/review?set=a'), false);
    assert.equal(isCompareFragment(null), false);
});
