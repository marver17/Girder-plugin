import assert from 'node:assert/strict';
import { test } from 'node:test';

import { bulk, isolate, labelAt, toggle } from '../src/labelList.js';

const rows = [{ index: 17, name: 'Left-Hippocampus' }, { index: 53, name: 'Right-Hippocampus' },
    { index: 2, name: 'Left-Cerebral-White-Matter' }, { index: 999, name: null, unknown: true }];

test('mostra, nascondi e solo le trovate', () => {
    assert.deepEqual([...toggle(new Set([17]), 17)], []);
    assert.deepEqual([...bulk(rows, new Set(), 'hippo', 'hide')], [17, 53]);
    assert.deepEqual([...bulk(rows, new Set([17, 2]), 'hippo', 'show')], [2]);
    assert.deepEqual([...bulk(rows, new Set(), '17', 'only')], [53, 2]); // 999 sconosciuta: resta
});

test('solo questa, e di nuovo per tornare com era', () => {
    const one = isolate(rows, new Set([2]), null, 17);
    assert.deepEqual([...one.hidden], [53, 2]);
    const other = isolate(rows, one.hidden, one.isolated, 53);
    assert.deepEqual([...other.hidden], [17, 2]);
    assert.deepEqual([...isolate(rows, other.hidden, other.isolated, 53).hidden], [2]);
});

test('label sotto il cursore', () => {
    const volume = { img: Uint8Array.from([0, 5, 0, 7]),
        hdr: { dims: [3, 2, 1, 2], affine: [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]] } };
    assert.equal(labelAt({ volume }, [1, 0, 0]), 5);
    assert.equal(labelAt({ volume }, [0, 0, 0]), null);
    assert.equal(labelAt({ volume }, [9, 0, 0]), null);
});
