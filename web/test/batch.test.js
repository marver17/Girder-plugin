import assert from 'node:assert/strict';
import { test } from 'node:test';

import { batchParams, pickTargets, progressOf, runCount, shownColumns } from '../src/batch.js';
import { poller } from '../src/poll.js';

test('batch: niente participantLabel, attive fuori, riepilogo col glossario', () => {
    const names = batchParams({ params: [{ name: 'participantLabel' }, { name: 'threads' }] }).map((p) => p.name);
    assert.ok(names.includes('threads') && names.includes('variant') && !names.includes('participantLabel'));
    const targets = [{ folder_id: 'a', status: null }, { folder_id: 'b', status: 'running' }, { folder_id: 'c' }];
    const picked = pickTargets(targets, ['a', 'b', 'x']);
    assert.deepEqual([picked.free.map((t) => t.folder_id), picked.active, picked.missing], [['a'], 1, 1]);
    assert.equal(runCount({ wouldQueue: 2, targets: [{ code: 'results_exist' }, {}] }), 3);
    assert.deepEqual(progressOf({ completed: 1, processing: 1, running: 1, error: 1, skipped: 1, total: 5 }),
        { finished: 3, total: 5, text: '1 Completed · 2 Running · 1 Failed · 1 Skipped' });
});

test('coorte: colonne primarie, id nascosti, entita solo se presenti', () => {
    const columns = ['sub', 'rootId', 'itemId', 'run', 'acq', 'status_mriqc', 'mriqc_cnr'];
    assert.deepEqual(shownColumns(columns, [{ run: '01' }], 'sub', false), ['sub', 'run', 'status_mriqc']);
    assert.deepEqual(shownColumns(columns, [], 'mriqc_cnr', false), ['sub', 'status_mriqc', 'mriqc_cnr']);
    assert.equal(shownColumns(columns, [], 'sub', true).length, 5);
});

test('poller: load() puo chiedere di aspettare di piu (backoff)', async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    let calls = 0;
    const poll = poller(async () => (calls++ ? false : 30000), 6000, null);
    await poll.run();
    t.mock.timers.tick(29999);
    assert.equal(calls, 1);
    t.mock.timers.tick(1);
    assert.equal(calls, 2);
    poll.stop();
});
