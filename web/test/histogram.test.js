import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
    areaPath, axisOf, binCounts, dragEnd, presets, sampleValues, summary, windowOf,
} from '../src/histogram.js';

test('il campione applica la scala, il frame e scarta i non finiti', () => {
    const img = new Float32Array([0, 1, 2, NaN, 4, 5]);
    assert.deepEqual([...sampleValues(img, { slope: 2, inter: 1 })], [1, 3, 5, 9, 11]);
    assert.deepEqual([...sampleValues(img, { start: 3 })], [4, 5]);
    assert.equal(sampleValues(new Int16Array(1000), { samples: 10 }).length, 10);
});

test('i percentili ignorano lo sfondo a zero', () => {
    const img = new Int16Array(1000);
    for (let i = 0; i < 100; i++) img[i] = 100 + i;
    const s = summary(sampleValues(img));
    assert.equal(s.min, 0);
    assert.equal(s.max, 199);
    assert.ok(s.p2 >= 100 && s.p2 < 105 && s.p98 > 195);
    assert.deepEqual(presets(s).map((p) => p.label), ['Robust (2–98%)', 'Min–max']);
    assert.equal(presets(s, { window: 255, level: 127.5 })[2].level, 127.5);
});

test('asse, conteggi e area', () => {
    assert.deepEqual(axisOf({ min: 0, max: 10000, p999: 100 }, 100, 50), [0, 110.00000000000001]);
    assert.deepEqual(axisOf({ min: 0, max: 200, p999: 190 }, 100, 50), [0, 200]);
    assert.deepEqual(binCounts(Float32Array.from([0, 1, 5, 10, 11]), 0, 10, 2), [2, 2]);
    assert.equal(areaPath([1, 0], false), 'M0 100V0H1V100H2V100Z');
});

test('le maniglie non si scavalcano', () => {
    assert.deepEqual(windowOf(10, 30), { window: 20, level: 20 });
    assert.deepEqual(dragEnd('min', 0, 20, 20), { window: 30, level: 15 });
    const over = dragEnd('min', 500, 20, 20);
    assert.ok(over.window > 0 && over.level <= 30);
    assert.ok(dragEnd('max', -5, 20, 20).window > 0);
});
