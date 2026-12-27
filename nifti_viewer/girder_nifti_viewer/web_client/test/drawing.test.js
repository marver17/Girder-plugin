import { test } from 'node:test';
import assert from 'node:assert/strict';
import { coalesceDraws } from '../utils/drawing.js';

test('durante il trascinamento un solo disegno per fotogramma, fuori subito', () => {
    let draws = 0;
    const queued = [];
    const nv = { uiData: { mousedown: false }, drawScene() { draws += 1; } };
    const cancel = coalesceDraws(nv, (fn) => queued.push(fn), () => {});
    nv.drawScene();
    assert.equal(draws, 1);
    nv.uiData.mousedown = true;
    nv.drawScene(); nv.drawScene(); nv.drawScene(); nv.drawScene();
    assert.equal(draws, 1);
    assert.equal(queued.length, 1);
    queued.shift()();
    assert.equal(draws, 2);
    nv.drawScene();
    assert.equal(queued.length, 1); // fotogramma nuovo dopo quello eseguito
    cancel();
});

test('chiudere il pannello annulla il fotogramma in attesa', () => {
    const cancelled = [];
    const nv = { uiData: { mousedown: true }, drawScene() {} };
    const cancel = coalesceDraws(nv, () => 7, (id) => cancelled.push(id));
    nv.drawScene();
    cancel();
    assert.deepEqual(cancelled, [7]);
});
