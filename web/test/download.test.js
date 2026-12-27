import assert from 'node:assert/strict';
import { test } from 'node:test';

import { folderZip, resourceZip } from '../src/api/download.js';

test('download: id nella query, mai il token; troppe voci = nessun link', () => {
    assert.equal(folderZip('f'), '/api/v1/folder/f/download');
    const url = resourceZip({ folder: ['a'], item: [] });
    assert.equal(decodeURIComponent(url), '/api/v1/resource/download?resources={"folder":["a"]}');
    assert.equal(resourceZip({ folder: Array(400).fill('a'.repeat(24)) }), null);
});
