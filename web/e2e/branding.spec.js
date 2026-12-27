import { Buffer } from 'node:buffer';

import { TOKEN, expect, signedIn, test } from './girder.js';

const LOGO = 'b'.repeat(24);
const LANDING = 'a'.repeat(24);
const ADMIN = { _id: 'u1', login: 'ada', admin: true };
const SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="90" height="28"><rect width="90" height="28" fill="#1B5BC2"/></svg>';

function brandIt(girder, { logo = null } = {}) {
    girder.routes['system/public_settings'] = {
        'core.brand_name': 'Synthetic Lab', 'core.banner_color': '#663399',
        'core.contact_email_address': 'help@example.org', 'core.privacy_notice': 'https://example.org/privacy',
    };
    girder.routes.homepage = {
        'homepage.header': 'Synthetic header', 'homepage.subheader': 'Test data only', 'homepage.logo': logo,
        'homepage.welcome_text': 'Welcome **all**',
        'homepage.markdown': '[Protocol](https://example.org/p) <script>window.pwned = 1</script><img src=x onerror="window.pwned = 1">',
    };
    girder.routes[`file/${LOGO}/download`] = () => ({ contentType: 'image/svg+xml', body: SVG });
}

const asUser = (girder, user) => {
    girder.routes['user/me'] = (request) => ({ json: request.headers()['girder-token'] === TOKEN ? user : null });
};

async function signInWithPassword(page, girder) {
    girder.routes['user/authentication'] = { authToken: { token: TOKEN }, user: { _id: 'u1', login: 'ada' } };
    await page.getByLabel('Login or email').fill('ada');
    await page.getByLabel('Password').fill('synthetic');
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
}

test('anonymous visitor sees the instance name, texts, contacts and a clean Markdown', async ({ page, girder }) => {
    brandIt(girder);
    await page.goto('');
    await expect(page).toHaveTitle('Synthetic Lab');
    await expect(page.getByRole('heading', { name: 'Sign in to Synthetic Lab' })).toBeVisible();
    await expect(page.locator('.v-app-bar').getByText('Synthetic Lab')).toBeVisible();
    await expect(page.locator('.v-app-bar .ng-stripe')).toHaveCSS('background-color', 'rgb(102, 51, 153)');
    await expect(page.getByRole('link', { name: 'help@example.org' })).toHaveAttribute('href', 'mailto:help@example.org');
    await expect(page.getByRole('link', { name: 'Privacy notice' })).toHaveAttribute('href', 'https://example.org/privacy');
    await expect(page.getByRole('link', { name: 'Protocol' })).toHaveAttribute('rel', 'noopener noreferrer');
    await expect(page.getByText(/About: NeuroGirder \d/)).toBeVisible();
    await expect(page.locator('.ng-markdown img, .ng-markdown script')).toHaveCount(0);
    expect(await page.evaluate(() => window.pwned)).toBeUndefined();
    await page.screenshot({ path: 'node_modules/.e2e-shots/branding-login.png' });
});

test('upstream defaults show as NeuroGirder, with the fixed footer', async ({ page, girder }) => {
    girder.routes['system/public_settings'] = {
        'core.brand_name': 'Girder', 'core.contact_email_address': 'kitware@kitware.com',
        'core.privacy_notice': 'https://www.kitware.com/privacy',
    };
    girder.routes.homepage = { 'homepage.header': 'Girder', 'homepage.welcome_text': 'Welcome to Girder!' };
    await page.goto('');
    await expect(page).toHaveTitle('NeuroGirder');
    await expect(page.getByRole('heading', { name: 'Sign in to NeuroGirder' })).toBeVisible();
    await expect(page.getByRole('link', { name: 'Powered by Girder · Kitware' }))
        .toHaveAttribute('href', 'https://girder.readthedocs.io');
    await expect(page.getByRole('link', { name: 'Privacy notice' })).toHaveCount(0);
    await expect(page.getByText(/kitware@|Welcome to Girder/)).toHaveCount(0);
    await signInWithPassword(page, girder);
    await expect(page.getByRole('heading', { name: 'Datasets' })).toBeVisible();
    // il ringraziamento a Girder compare una volta sola, nella pagina di accesso
    await expect(page.getByRole('link', { name: 'Powered by Girder · Kitware' })).toHaveCount(0);
});

test('logo replaces the name and carries it as alt text', async ({ page, girder }) => {
    brandIt(girder, { logo: LOGO });
    await page.goto('');
    await expect(page.locator('.v-app-bar').getByRole('img', { name: 'Synthetic Lab' })).toBeVisible();
});

test('maintenance banner, hidden once over', async ({ page, girder }) => {
    girder.routes['bids_hive/instance'] = { banner: { text: 'Maintenance on Friday', enabled: true, until: null } };
    await page.goto('');
    await expect(page.getByText('Maintenance on Friday')).toBeVisible();
    girder.routes['bids_hive/instance'] = {
        banner: { text: 'Maintenance on Friday', enabled: true, until: '2000-01-01T00:00:00Z' },
    };
    await page.reload();
    await expect(page.getByRole('heading', { name: /Sign in/ })).toBeVisible();
    await page.waitForLoadState('networkidle');
    await expect(page.getByText('Maintenance on Friday')).toHaveCount(0);
});

test('a server without the instance route still works', async ({ page, girder }) => {
    girder.routes['bids_hive/instance'] = () => ({ status: 404, json: { message: 'No route' } });
    await page.goto('');
    await signInWithPassword(page, girder);
    await expect(page.getByRole('heading', { name: 'Datasets' })).toBeVisible();
});

test('after sign-in the landing collection opens', async ({ page, girder }) => {
    Object.assign(girder.routes, { [`collection/${LANDING}`]: { _id: LANDING, name: 'Synthetic landing' }, folder: [] });
    girder.routes['bids_hive/instance'] = { landingCollection: LANDING };
    await page.goto('');
    await signInWithPassword(page, girder);
    await expect(page).toHaveURL(new RegExp(`#/collection/${LANDING}$`));
});

test('OAuth return also lands on the landing collection', async ({ page, girder }) => {
    Object.assign(girder.routes, { [`collection/${LANDING}`]: { _id: LANDING, name: 'Synthetic landing' }, folder: [] });
    girder.routes['bids_hive/instance'] = { landingCollection: LANDING };
    girder.routes['oauth/provider'] = [{ id: 'keycloak', name: 'Keycloak', url: '/api/v1/fake-idp' }];
    girder.routes['fake-idp'] = () => ({
        contentType: 'text/html', body: `<meta http-equiv="refresh" content="0;url=/app/?girderToken=${TOKEN}">`,
    });
    await page.goto('');
    await page.getByRole('button', { name: 'Sign in with Keycloak' }).click();
    await expect(page).toHaveURL(new RegExp(`#/collection/${LANDING}$`));
});

test('a regular user gets a clear 403 on the customize page', async ({ page, girder }) => {
    await signedIn(page);
    await page.goto('#/admin/customize');
    await expect(page.getByRole('heading', { name: '403: administrators only' })).toBeVisible();
    await page.getByRole('button', { name: 'ada' }).click();
    await expect(page.getByText('Sign out')).toBeVisible();
    await expect(page.getByRole('link', { name: 'Appearance' })).toHaveCount(0);
});

test('anonymous visitor of the customize page is sent to sign in', async ({ page, girder }) => {
    await page.goto('#/admin/customize');
    await expect(page).toHaveURL(/#\/login$/);
});

test('admin edits with a live preview, sees server errors per field, restores defaults', async ({ page, girder }) => {
    brandIt(girder, { logo: LOGO });
    asUser(girder, ADMIN);
    const writes = [];
    girder.routes['system/setting'] = (request) => {
        if (request.method() === 'GET') {
            return { json: { ...girder.routes['system/public_settings'], ...girder.routes.homepage, 'diadema.instance': null } };
        }
        if (request.method() === 'DELETE') {
            writes.push(['DELETE', new URL(request.url()).searchParams.get('key')]);
            return { json: true };
        }
        const [{ key, value }] = JSON.parse(new URLSearchParams(request.postData()).get('list'));
        writes.push([key, value]);
        if (key === 'core.contact_email_address') {
            return { status: 400, json: { message: 'Contact email address must be a valid email address.' } };
        }
        return { json: true };
    };
    await signedIn(page);
    await page.goto('#/admin/customize');
    const preview = page.getByRole('region', { name: 'Preview' });

    await page.getByLabel('Brand name').fill('New name');
    await expect(preview.getByText('Sign in to New name')).toBeVisible();
    await page.getByLabel('Contact email').fill('nobody');
    await page.getByLabel('Show a maintenance banner').check();
    await page.getByLabel('Banner text').fill('Back soon');
    await expect(preview.getByText('Back soon')).toBeVisible();
    await page.getByLabel('Collection opened after sign-in').selectOption('c1');
    await page.getByRole('button', { name: 'Save' }).click();

    await expect(page.getByText('Contact email address must be a valid email address.')).toBeVisible();
    await expect(page.getByText('1 setting(s) not saved.')).toBeVisible();
    expect(writes).toEqual([
        ['core.brand_name', '"New name"'],
        ['core.contact_email_address', '"nobody"'],
        ['diadema.instance', { banner: { text: 'Back soon', enabled: true, until: null }, landingCollection: 'c1' }],
    ]);
    await page.screenshot({ path: 'node_modules/.e2e-shots/customize-desktop.png', fullPage: true });

    writes.length = 0;
    await page.getByRole('button', { name: 'Restore default' }).click();
    await page.getByRole('button', { name: 'Restore', exact: true }).click();
    await expect(page.getByText('Defaults restored.')).toBeVisible();
    expect(writes.map(([method]) => method)).toEqual(Array(9).fill('DELETE'));

    await page.setViewportSize({ width: 390, height: 844 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth))
        .toBeLessThanOrEqual(0);
});

test('admin uploads, previews and removes the logo', async ({ page, girder }) => {
    const [OLD, NEW] = ['c'.repeat(24), 'd'.repeat(24)];
    const png = Buffer.from(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64');
    asUser(girder, ADMIN);
    girder.routes.homepage = { 'homepage.logo': OLD };
    const calls = [];
    const record = (reply) => (request) => {
        calls.push(`${request.method()} ${new URL(request.url()).pathname.replace('/api/v1/', '')}`);
        return typeof reply === 'function' ? reply(request) : { json: reply };
    };
    const image = () => ({ contentType: 'image/png', body: png });
    let refuse = true;
    girder.routes['system/setting'] = record((request) => {
        if (request.method() === 'GET') return { json: {} };
        const [{ value }] = JSON.parse(new URLSearchParams(request.postData()).get('list'));
        if (refuse) return { status: 400, json: { message: 'Logo must be publicly readable' } };
        girder.routes.homepage = { 'homepage.logo': value && JSON.parse(value) };
        return { json: true };
    });
    girder.routes['homepage/assets'] = record({ 'homepage.logo': 'logofolder' });
    girder.routes.file = record({ _id: 'upload1' });
    girder.routes['file/chunk'] = record({ _id: NEW, itemId: 'item2' });
    girder.routes['item/item2'] = record({ folderId: 'logofolder' });
    girder.routes[`file/${OLD}/download`] = image;
    girder.routes[`file/${NEW}/download`] = image;
    girder.routes[`file/${NEW}`] = record({ itemId: 'item2' });
    girder.routes[`file/${OLD}`] = record({ itemId: 'item1' });
    girder.routes['item/item1'] = record({ folderId: 'logofolder' });
    await signedIn(page);
    await page.goto('#/admin/customize');
    const input = page.getByLabel('New logo');
    const preview = page.getByRole('region', { name: 'Preview' });

    await input.setInputFiles({ name: 'a.svg', mimeType: 'image/svg+xml', buffer: Buffer.from(SVG) });
    await expect(page.getByText('Choose a PNG or JPEG image.')).toBeVisible();
    await input.setInputFiles({ name: 'big.png', mimeType: 'image/png', buffer: Buffer.concat([png, Buffer.alloc(200 * 1024)]) });
    await expect(page.getByText('larger than 200 KB')).toBeVisible();

    await input.setInputFiles({ name: 'mine.png', mimeType: 'image/png', buffer: png });
    await expect(preview.getByRole('img')).toHaveAttribute('src', /^blob:/);
    await page.getByRole('button', { name: 'Save logo' }).click();
    await expect(page.getByText('Logo must be publicly readable')).toBeVisible();
    expect(calls).toContain('DELETE item/item2'); // il file rifiutato non resta

    refuse = false;
    calls.length = 0;
    await page.getByRole('button', { name: 'Save logo' }).click();
    await expect(page.getByText('Logo saved.')).toBeVisible();
    await expect(preview.getByRole('img')).toHaveAttribute('src', `/api/v1/file/${NEW}/download`);
    expect(calls).toContain('DELETE item/item1');

    await page.getByRole('button', { name: 'Remove logo' }).click();
    await expect(page.getByText('Logo removed.')).toBeVisible();
    await expect(preview.getByRole('img')).toHaveCount(0);
});

test('sign-in page: decorative section on a wide screen, none on a phone', async ({ page, girder }) => {
    brandIt(girder);
    await page.goto('');
    const brain = page.locator('.ng-brain');
    await expect(brain).toBeVisible();
    await expect(brain).toHaveAttribute('aria-hidden', 'true');
    await expect(page.getByText('© McConnell Brain Imaging Centre')).toBeVisible();
    await expect(brain).toHaveCSS('background-image', /brain-axial.*\.svg/);
    await expect(page.locator('.ng-card')).toHaveCSS('background-color', 'rgb(255, 255, 255)');
    await page.screenshot({ path: 'node_modules/.e2e-shots/login-desktop.png', animations: 'disabled' });
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(brain).toBeHidden();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth))
        .toBeLessThanOrEqual(0);
    await page.screenshot({ path: 'node_modules/.e2e-shots/login-390.png', animations: 'disabled' });
});

test('account links open our pages with the instance contact', async ({ page, girder }) => {
    brandIt(girder);
    await page.goto('');
    for (const [name, button] of [['Create an account', 'Create account'],
        ['Forgot your password?', 'Send reset link']]) {
        await page.getByRole('link', { name }).click();
        await expect(page.getByRole('heading', { name })).toBeVisible();
        await expect(page.getByRole('button', { name: button })).toBeVisible();
        await expect(page.getByRole('link', { name: 'help@example.org' })).toHaveAttribute('href', 'mailto:help@example.org');
        await page.getByRole('link', { name: 'Back to sign in' }).click();
    }
});

test('account links follow the registration and password settings', async ({ page, girder }) => {
    girder.routes['system/public_settings'] = {
        'core.registration_policy': 'closed', 'core.contact_email_address': 'kitware@kitware.com',
    };
    await page.goto('');
    await expect(page.getByRole('link', { name: 'Forgot your password?' })).toBeVisible();
    await expect(page.getByRole('link', { name: 'Create an account' })).toHaveCount(0);
    await page.goto('#/reset-password');
    await expect(page.getByRole('button', { name: 'Send reset link' })).toBeVisible();
    await expect(page.getByText(/kitware@/)).toHaveCount(0);

    girder.routes['system/public_settings'] = { 'core.enable_password_login': false };
    await page.goto('#/login');
    await page.reload();
    await page.waitForLoadState('networkidle');
    await expect(page.getByRole('link', { name: /Create an account|Forgot your password/ })).toHaveCount(0);
});
