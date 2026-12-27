import { COLLECTIONS, TOKEN, expect, signedIn, storedToken, test } from './girder.js';

const signInHeading = (page) => page.getByRole('heading', { name: 'Sign in' });
const overflow = (page) => page.evaluate(() => {
    const root = document.documentElement;
    return root.scrollWidth - root.clientWidth;
});

test('anonymous user lands on the login page without console errors', async ({ page, girder }) => {
    await page.goto('');
    await expect(signInHeading(page)).toBeVisible();
    await expect(page.getByLabel('Login or email')).toBeVisible();
    await expect(page).toHaveURL(/#\/login$/);
    await page.waitForLoadState('networkidle');
    expect(girder.consoleErrors).toEqual([]);
});

test('token from an OAuth round trip is stripped and the saved route reopens', async ({ page, girder }) => {
    girder.routes['oauth/provider'] = [{ id: 'keycloak', name: 'Keycloak', url: '/api/v1/fake-idp' }];
    // il finto provider rimanda all'app col token, come fa il plugin oauth
    girder.routes['fake-idp'] = () => ({
        contentType: 'text/html',
        body: `<meta http-equiv="refresh" content="0;url=/app/?girderToken=${TOKEN}">`,
    });

    girder.routes.user = [];
    await page.goto('#/users');
    await page.getByRole('button', { name: 'Sign in with Keycloak' }).click();

    await expect(page.getByRole('heading', { name: 'Users' })).toBeVisible();
    await expect(page).toHaveURL(/\/app\/#\/users$/);
    expect(await storedToken(page)).toBe(TOKEN);
});

test('token in a link without an OAuth round trip is ignored', async ({ page, girder }) => {
    await page.goto(`?girderToken=${TOKEN}`);
    await expect(signInHeading(page)).toBeVisible();
    await expect(page).not.toHaveURL(/girderToken/);
    expect(await storedToken(page)).toBeNull();
    expect(girder.sentTokens).toEqual([]);
});

test('a 401 sends the user back to the login page', async ({ page, girder }) => {
    girder.routes.collection = () => ({ status: 401, json: { message: 'You must be logged in.' } });
    await signedIn(page);
    await page.goto('#/collections');
    await expect(signInHeading(page)).toBeVisible();
    await expect(page.getByText('Your session has expired.')).toBeVisible();
    expect(await storedToken(page)).toBeNull();
});

test('user/me answering null with a stored token means the session expired', async ({ page, girder }) => {
    girder.routes['user/me'] = () => ({ json: null });
    await signedIn(page);
    await page.goto('');
    await expect(signInHeading(page)).toBeVisible();
    await expect(page.getByText('Your session has expired.')).toBeVisible();
    expect(await storedToken(page)).toBeNull();
});

test('collections are listed', async ({ page, girder }) => {
    await signedIn(page);
    await page.goto('#/collections');
    await expect(page.getByRole('heading', { name: 'Collections' })).toBeVisible();
    for (const { name } of COLLECTIONS) {
        await expect(page.getByRole('cell', { name, exact: true })).toBeVisible();
    }
    Object.assign(girder.routes, { 'collection/c1': COLLECTIONS[0], folder: [] });
    await page.getByRole('link', { name: COLLECTIONS[0].name }).click();
    await expect(page.getByText('Empty collection.')).toBeVisible();
    await expect(page.getByText(/classic/i)).toHaveCount(0);
    expect(girder.consoleErrors).toEqual([]);
});

test.describe('390px wide screen', () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test('login page does not scroll sideways', async ({ page, girder }) => {
        await page.goto('');
        await expect(signInHeading(page)).toBeVisible();
        expect(await overflow(page)).toBeLessThanOrEqual(0);
    });

    test('collections page does not scroll sideways', async ({ page, girder }) => {
        await signedIn(page);
        await page.goto('#/collections');
        await expect(page.getByRole('cell', { name: COLLECTIONS[0].name })).toBeVisible();
        expect(await overflow(page)).toBeLessThanOrEqual(0);
        await expect(page.getByRole('link', { name: COLLECTIONS[0].name })).toBeInViewport({ ratio: 1 });
        await page.screenshot({ path: 'node_modules/.e2e-shots/collections-390.png' });
    });
});

test('no CSP Report-Only violation on login, collections and menus', async ({ page, girder }) => {
    const response = await page.goto('');
    // senza l'header il test non proverebbe nulla
    expect(response.headers()['content-security-policy-report-only']).toContain("default-src 'self'");
    await page.getByLabel('Login or email').fill('ada');
    girder.routes['user/authentication'] = { authToken: { token: TOKEN }, user: { _id: 'u1', login: 'ada' } };
    await page.getByLabel('Password').fill('synthetic');
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Datasets' })).toBeVisible();
    await page.getByRole('button', { name: 'ada' }).click();
    await expect(page.getByText('Sign out')).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: 'node_modules/.e2e-shots/collections-desktop.png', animations: 'disabled' });
});
