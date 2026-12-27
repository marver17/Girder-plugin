import test from 'node:test';
import assert from 'node:assert/strict';
import { summaryText } from '../views/status.js';

test('riepilogo del dataset: i job in coda non contano come running', () => {
    const targets = ['completed', 'queued', 'queued', 'running', 'error', undefined].map((status) => ({ status }));
    assert.equal(summaryText(targets), '1 completed · 1 running · 2 queued · 1 to do · 1 failed');
    assert.equal(summaryText([{ status: 'completed' }]), '1 completed · 0 running · 0 to do');
});
