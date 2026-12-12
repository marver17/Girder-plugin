// Test (node --test) contro `utils/slices.js`, da creare estraendo il calcolo di
// NiftiSliceImageWidget._loadVolume. Firma: computeMaxSlices(vol) -> {axial, coronal, sagittal}
// con vol = { dims, dimsRAS } (come niivue). Gli assi vanno letti da dimsRAS.
import test from 'node:test';
import assert from 'node:assert/strict';
import { computeMaxSlices } from '../utils/slices.js';

test('volume gia RAS: dims e dimsRAS coincidono', () => {
    const d = [3, 10, 20, 30];
    assert.deepEqual(computeMaxSlices({ dims: d, dimsRAS: d }), { sagittal: 10, coronal: 20, axial: 30 });
});

test('acquisizione non assiale: usa dimsRAS, non dims grezze', () => {
    // dims grezze permutate rispetto a RAS (es. sagittale)
    const vol = { dims: [3, 64, 128, 32], dimsRAS: [3, 128, 32, 64] };
    assert.deepEqual(computeMaxSlices(vol), { sagittal: 128, coronal: 32, axial: 64 });
});

test('dimensioni mancanti: minimo 1', () => {
    assert.deepEqual(computeMaxSlices({ dims: [3, 0, 0, 0], dimsRAS: [3, 0, 0, 0] }), { sagittal: 1, coronal: 1, axial: 1 });
});
