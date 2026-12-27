import assert from 'node:assert/strict';
import { test } from 'node:test';

import { duration, giveUp, isActive, jobState, sessionLink, toolOfType } from '../src/jobs.js';

test('job: stato dal glossario, pipeline, durata e sessione', () => {
    assert.deepEqual(jobState({ status: 1, progress: { message: 'Waiting for a worker' } }),
        { status: 'queued', message: 'Waiting for a worker' });
    assert.equal(jobState({ status: 824 }).status, 'cancelling');
    assert.equal(isActive({ status: 3 }), false);
    assert.deepEqual([giveUp(403, 1), giveUp(500, 2), giveUp(0, 3)], [true, false, true]);
    assert.equal(toolOfType('diadema_freesurfer').id, 'freesurfer');
    assert.equal(toolOfType('bids_hive.synth_seg').title, 'synth seg');
    const job = { status: 3, updated: '2026-12-27T10:02:05Z', timestamps: [{ status: 2, time: '2026-12-27T10:00:00Z' }] };
    assert.equal(duration(job), '2 min 5 s');
    assert.equal(duration({ status: 1 }), '');
    assert.equal(sessionLink({ meta: { session: `#folder/${'a'.repeat(24)}` } }), `/folder/${'a'.repeat(24)}`);
    assert.equal(sessionLink({ meta: { session: 'javascript:alert(1)' } }), undefined);
});
