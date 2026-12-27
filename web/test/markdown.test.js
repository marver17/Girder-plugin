// DOMPurify vuole un DOM vero: il modulo gira in Chromium (quello di Playwright), senza jsdom.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { after, before, test } from 'node:test';

import { chromium } from '@playwright/test';

const FILES = {
    '/markdown.js': '../src/markdown.js',
    '/marked.js': '../node_modules/marked/lib/marked.esm.js',
    '/dompurify.js': '../node_modules/dompurify/dist/purify.es.mjs',
};
const PAGE = `<script type="importmap">{"imports":{"marked":"/marked.js","dompurify":"/dompurify.js"}}</script>
<script type="module">import { renderMarkdown } from '/markdown.js'; window.render = renderMarkdown;</script>`;

let browser;
let page;
const render = (markdown) => page.evaluate((m) => window.render(m), markdown);

before(async () => {
    browser = await chromium.launch();
    page = await browser.newPage();
    await page.route('http://md.test/**', async (route) => {
        const file = FILES[new URL(route.request().url()).pathname];
        await route.fulfill(file
            ? { contentType: 'text/javascript', body: await readFile(new URL(file, import.meta.url), 'utf8') }
            : { contentType: 'text/html', body: PAGE });
    });
    await page.goto('http://md.test/');
    await page.waitForFunction(() => window.render);
});
after(() => browser?.close());

test('XSS: nessun tag, attributo o link pericoloso sopravvive', async () => {
    const attacks = [
        '<script>window.pwned = 1</script>',
        '<img src=x onerror="window.pwned = 1">',
        '<p onclick="x()">text</p>',
        '[click](javascript:alert(1))',
        '<a href="JaVaScRiPt:alert(1)">x</a>',
        '<a href="java&#9;script:alert(1)">x</a>',
        '[data](data:text/html,<b>x</b>)',
        '<iframe src="https://evil.example"></iframe>',
        '<style>body { display: none }</style>',
        '<p style="position:fixed">x</p>',
        '<form action="https://evil.example"><input name="password"><button>Sign in</button></form>',
        '<svg><a xlink:href="javascript:alert(1)"><text>x</text></a></svg>',
        '<math><mtext><table><mglyph><style><img src=x onerror=alert(1)>',
        '<meta http-equiv="refresh" content="0;url=https://evil.example">',
        '<div id="app" class="v-overlay" data-x="1">x</div>',
    ];
    for (const attack of attacks) {
        const html = await render(attack);
        assert.doesNotMatch(html,
            /<(script|style|iframe|form|input|button|svg|math|img|meta|div)|\son\w+=|javascript:|data:|\s(style|id|class)=/i,
            `${attack} -> ${html}`);
    }
});

test('link: solo https e mailto; gli esterni si aprono a parte', async () => {
    assert.match(await render('[a](https://example.org)'),
        /<a href="https:\/\/example\.org" target="_blank" rel="noopener noreferrer">a<\/a>/);
    assert.match(await render('[m](mailto:lab@example.org)'), /<a href="mailto:lab@example\.org">m<\/a>/);
    for (const link of ['[a](http://example.org)', '[a](//example.org)', '[a](/api/v1/x)', '[a](#/users)']) {
        assert.doesNotMatch(await render(link), /href=/, link);
    }
});

test('il markdown normale resta', async () => {
    const html = await render('## How to cite\n\n- **one**\n- `two`\n\n|a|\n|-|\n|1|');
    for (const tag of ['<h2>', '<li>', '<strong>', '<code>', '<table>']) assert.ok(html.includes(tag), tag);
});
