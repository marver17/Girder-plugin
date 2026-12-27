import assert from 'node:assert/strict';
import { test } from 'node:test';

import { delayFor, poller } from '../src/poll.js';

test('intervallo: almeno 8 s, 5 volte la durata, al massimo un minuto', () => {
    assert.deepEqual([delayFor(0, 8000), delayFor(3000, 8000), delayFor(30000, 8000)], [8000, 15000, 60000]);
});

test('a scheda nascosta non si rilegge; si riprende quando torna visibile', async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    let visible;
    const doc = { hidden: false, addEventListener: (_, f) => { visible = f; }, removeEventListener() {} };
    let loads = 0;
    const poll = poller(async () => ++loads < 10, 8000, doc);
    await poll.run();
    doc.hidden = true;
    t.mock.timers.tick(8000);
    t.mock.timers.tick(60000);
    assert.equal(loads, 1);
    doc.hidden = false;
    visible();
    await Promise.resolve();
    assert.equal(loads, 2);
    poll.stop();
});
