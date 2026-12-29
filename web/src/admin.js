/**
 * Amministrazione e account: le regole pure. Qui si decide cosa dei segreti arriva allo schermo: niente.
 * Il server restituisce in chiaro le chiavi API e i secret S3: si tolgono prima di mettere i dati nello stato
 * della vista. I secret dei worker arrivano solo nella risposta che li genera.
 */

/** Il server fa json.loads delle stringhe: "123" o "null" devono restare testo. */
export const settingValue = (value) => (typeof value === 'string' ? JSON.stringify(value) : value);

// --- chiavi API e assetstore: solo i campi che si mostrano ---
export const apiKeyRow = ({ key, ...rest }) => rest; // eslint-disable-line no-unused-vars
const ASSETSTORE_TYPES = { 0: 'Filesystem', 1: 'GridFS', 2: 'S3' };
export const assetstoreRow = (a) => ({
    _id: a._id, name: a.name, type: ASSETSTORE_TYPES[a.type] ?? `Type ${a.type}`, current: !!a.current,
    where: a.root ?? a.bucket ?? a.db ?? '', readOnly: !!a.readOnly, hasFiles: a.hasFiles,
    free: a.capacity?.free ?? null, total: a.capacity?.total ?? null,
});

/** Modulo di un assetstore: mai il secret. `a` = risposta di Girder, assente per uno nuovo. */
export const assetstoreForm = (a) => ({
    type: a?.type ?? 0, name: a?.name ?? '', root: a?.root ?? '', perms: a?.perms ? a.perms.toString(8) : '',
    bucket: a?.bucket ?? '', prefix: a?.prefix ?? '', accessKeyId: a?.accessKeyId ?? '', secret: '',
    service: a?.service ?? '', region: a?.region ?? '', readOnly: !!a?.readOnly,
    inferCredentials: !!a?.inferCredentials, serverSideEncryption: !!a?.serverSideEncryption,
    allowS3AcceleratedTransfer: !!a?.allowS3AcceleratedTransfer,
});

/**
 * Parametri di POST/PUT assetstore. Il PUT di Girder riscrive tutti i campi S3, secret compreso: se non ne e' stato
 * scritto uno nuovo si rimanda `stored` (letto un attimo prima, mai tenuto nello stato ne' mostrato).
 */
export function assetstorePayload(form, current, stored = '') {
    const update = current !== undefined;
    const base = { name: form.name.trim(), ...(update ? { current } : { type: form.type }) };
    if (form.type === 0) {
        const perms = String(form.perms ?? '').trim();
        return { ...base, root: form.root.trim(), ...(perms && { perms }) };
    }
    const s3 = ['bucket', 'prefix', 'accessKeyId', 'service', 'region', 'readOnly', 'inferCredentials',
        'serverSideEncryption', 'allowS3AcceleratedTransfer'];
    return { ...base, ...Object.fromEntries(s3.map((k) => [k, form[k]])), secret: form.secret || stored };
}

// --- worker ---
let nextRow = 0;
/** Righe del modulo: un secret appena generato (nella risposta di PUT) non entra nello stato delle righe. */
export const workerRows = (workers = []) => workers.map(({ secret, ...w }) => ({ // eslint-disable-line no-unused-vars
    mode: 'push', url: '', enabled: true, ...w, tools: (w.tools ?? []).join(', '), row: ++nextRow, saved: w.name,
}));
export const newWorker = () => ({ row: ++nextRow, name: '', mode: 'push', url: '', tools: '', enabled: true,
    saved: null, regenerate: true }); // nuovo: non eredita il secret di un omonimo rimosso

/** Il valore per PUT: senza secret il server conserva quello salvato, con `regenerate` ne genera uno. */
export const workersPayload = (rows) => rows.map((w) => ({
    name: w.name.trim(), mode: w.mode, url: w.mode === 'pull' ? '' : w.url.trim(),
    tools: w.tools.split(',').map((t) => t.trim()).filter(Boolean), enabled: w.enabled,
    ...(w.regenerate && { regenerate: true }),
}));

/** I secret da mostrare: quelli appena generati e quelli gia' a video (finche' non si conferma la copia). */
export const freshSecrets = (shown, received) => received.flatMap(({ name, secret }) => {
    const value = secret ?? shown.find((s) => s.name === name)?.secret;
    return value ? [{ name, secret: value }] : [];
});

// --- impostazioni di bids_hive (stessi campi della pagina di oggi) ---
export const MRIQC_FIELDS = ['snr_total', 'snr_wm', 'snr_gm', 'cnr', 'cjv', 'fwhm_avg', 'efc', 'fber', 'wm2max',
    'inu_range', 'qi_1', 'qi_2', 'tsnr', 'fd_mean', 'fd_perc', 'gsr_x', 'gsr_y', 'dvars_nstd', 'aor'];
export const FS_FIELDS = [...['Hippocampus', 'Amygdala', 'Thalamus-Proper', 'Caudate', 'Putamen', 'Pallidum',
    'Lateral-Ventricle'].flatMap((s) => [`Left-${s}`, `Right-${s}`]), 'BrainSegVol', 'EstimatedTotalIntraCranialVol'];
export const PANEL_LEVELS = { dataset: 'Dataset', subject: 'Subject', session: 'Session', item: 'Image' };
export const DEFAULT_MODES = { dataset: 'open', subject: 'collapsed', session: 'collapsed', item: 'hidden' };

// --- impostazioni del core (quelle di identita' e homepage stanno in Appearance) ---
const choice = (...pairs) => pairs.map(([value, label]) => ({ value, label }));
export const CORE_SETTINGS = [
    ['Accounts', [
        { key: 'core.registration_policy', label: 'Registration', options: choice(['open', 'Open'],
            ['closed', 'Closed'], ['approve', 'Admin approval required']) },
        { key: 'core.email_verification', label: 'Email verification', options: choice(['required', 'Required'],
            ['optional', 'Optional'], ['disabled', 'Disabled']) },
        { key: 'core.enable_password_login', label: 'Allow sign-in with a password', type: 'bool' },
        { key: 'core.api_keys', label: 'Allow API keys', type: 'bool' },
        { key: 'core.cookie_lifetime', label: 'Session duration (days)', type: 'number' },
        { key: 'core.add_to_group_policy', label: 'Add members to groups without an invitation', options: choice(
            ['never', 'Never'], ['noadmin', 'No, unless a group allows its administrators'],
            ['nomod', 'No, unless a group allows administrators and moderators'],
            ['yesadmin', 'Yes, by group administrators'], ['yesmod', 'Yes, by administrators and moderators']) },
        { key: 'core.user_default_folders', label: 'Folders created for new users',
            options: choice(['none', 'None'], ['public_private', '"Public" and "Private"']) },
    ]],
    ['Email', [
        { key: 'core.email_from_address', label: 'From address' },
        { key: 'core.email_host', label: 'Address of this server in emails' },
        { key: 'core.smtp_host', label: 'SMTP host' },
        { key: 'core.smtp.port', label: 'SMTP port', type: 'number' },
        { key: 'core.smtp.encryption', label: 'SMTP encryption',
            options: choice(['none', 'None'], ['starttls', 'STARTTLS'], ['ssl', 'SSL/TLS']) },
        { key: 'core.smtp.username', label: 'SMTP user name' },
        { key: 'core.smtp.password', label: 'SMTP password', type: 'secret' },
    ]],
    ['Advanced', [
        { key: 'core.server_root', label: 'Server root URL (empty: detected)' },
        { key: 'core.upload_minimum_chunk_size', label: 'Minimum upload chunk (bytes)', type: 'number' },
        { key: 'core.enable_notification_stream', label: 'Server notification stream', type: 'bool' },
        { key: 'core.cors.allow_origin', label: 'CORS: allowed origins' },
        { key: 'core.cors.allow_methods', label: 'CORS: allowed methods' },
        { key: 'core.cors.allow_headers', label: 'CORS: allowed headers' },
    ]],
];
/** Le chiavi che si leggono: mai quelle segrete. */
export const readableKeys = CORE_SETTINGS.flatMap(([, fields]) => fields).filter((f) => f.type !== 'secret')
    .map((f) => f.key);

// --- OAuth ---
const provider = (id, name, extra = []) => ({ id, name, fields: [...extra, 'client_id'] });
export const PROVIDERS = [
    provider('keycloak', 'Keycloak', ['server_url', 'provider_url', 'realm']),
    provider('google', 'Google'), provider('globus', 'Globus'), provider('github', 'GitHub'),
    provider('bitbucket', 'Bitbucket'), provider('microsoft', 'Microsoft', ['tenant_id']),
    provider('linkedin', 'LinkedIn'), provider('box', 'Box'), provider('cilogon', 'CILogon'),
];
export const FIELD_LABELS = { server_url: 'Server URL (seen by the browser)',
    provider_url: 'Internal URL (used by Girder; empty: the server URL)', realm: 'Realm', tenant_id: 'Tenant ID',
    client_id: 'Client ID' };
export const oauthKey = (id, field) => `oauth.${id}_${field}`;
export const OAUTH_KEYS = ['oauth.ignore_registration_policy',
    ...PROVIDERS.flatMap((p) => p.fields.map((f) => oauthKey(p.id, f)))]; // nessun client_secret

/**
 * Il salvataggio di un provider: i suoi campi e l'elenco degli attivi (chi ha un client ID; Keycloak anche server
 * e realm). `before` = ultima copia salvata: gli altri provider contano per come stanno sul server, non per cio' che
 * e' scritto nel modulo. Il secret parte solo se scritto ora, o per cancellarlo quando si toglie il client ID.
 */
export const removesClient = (id, values, before) => !!String(before[oauthKey(id, 'client_id')] ?? '').trim()
    && !String(values[oauthKey(id, 'client_id')] ?? '').trim();
export function oauthPayload(id, values, secret, before = {}) {
    const get = (p, f) => String((p === id ? values : before)[oauthKey(p, f)] ?? '').trim();
    const list = PROVIDERS.find((p) => p.id === id).fields.map((f) => ({ key: oauthKey(id, f), value: get(id, f) }));
    if (secret.trim() || removesClient(id, values, before)) {
        list.push({ key: oauthKey(id, 'client_secret'), value: secret.trim() });
    }
    const enabled = PROVIDERS.filter((p) => get(p.id, 'client_id')
        && (p.id !== 'keycloak' || (get(p.id, 'server_url') && get(p.id, 'realm')))).map((p) => p.id);
    return [...list.map((s) => ({ ...s, value: settingValue(s.value) })),
        { key: 'oauth.providers_enabled', value: enabled }];
}

/** Cio' che l'admin legge prima di approvare un manifest: [[voce, [righe]]], dalla forma validata dal server. */
export function manifestFacts(offer) {
    const inputs = offer.inputs ?? {};
    const roles = Object.entries(inputs.roles ?? {}).map(([role, r]) => `${role}: ${r.modalities.join(', ')}, ${
        r.min} to ${r.max} file(s), ${r.auto} chosen automatically, flag ${r.flag}${r.after ? `, then ${r.after}` : ''}`);
    if (inputs.modalities) roles.push(`every ${inputs.modalities.join(', ')} image of the session`);
    if (inputs.mode === 'dataset') roles.push('the whole dataset folder');
    if (inputs.resume) {
        roles.push(`resume with ${inputs.resume.flags.join(' ')}: ${
            inputs.resume.skip_roles.join(', ') || 'no role'} skipped`);
    }
    const params = Object.entries(offer.params ?? {}).map(([name, p]) => {
        const flag = p.flag ?? (p.as_flag ? 'the value is the flag' : p.type === 'flags' ? 'flags' : 'in the command');
        const values = p.values ?? p.allowed ?? (p.min === undefined ? null : [`${p.min} to ${p.max}`]);
        const fallback = [p.default ?? 'none'].flat().join(' ') || 'none';
        return `${name} (${flag}): ${p.type}${values ? `, allowed ${values.join(' ')}` : ''}, default ${fallback}`;
    });
    const results = offer.results ?? {};
    const outputs = [
        ...(results.files?.outputs ?? []).map((o) => `${o.path} saved as ${o.name}`),
        ...(results.tree ? [`the subject folder, up to ${results.tree.max_mb} MB${
            results.tree.exclude.length ? `, without ${results.tree.exclude.join(' ')}` : ''}`] : []),
        ...(results.per_input?.derivatives ?? []),
        ...(results.per_input?.metrics ? [`metrics: ${results.per_input.metrics}`] : []),
        ...(results.dataset ? [`report: ${results.dataset.report}`] : []),
    ];
    const res = offer.resources ?? {};
    return [
        ['Command', [(offer.command ?? []).join(' ')]],
        ['Version command', [(offer.version_command ?? []).join(' ')]],
        ['Inputs', roles],
        ['Parameters and flags', params],
        ['Outputs', outputs],
        ['Resources', [res.cpu && `${res.cpu} CPU`, res.memory_gb && `${res.memory_gb} GB memory`, res.gpu && 'GPU']
            .filter(Boolean)],
        ['Digest', [String(offer.digest ?? '').slice(0, 12)]],
    ].filter(([, lines]) => lines.some(Boolean));
}

/**
 * I manifest offerti che aspettano l'approvazione (nuovi, cambiati, o da aggiornare: `refresh` = stessa impronta,
 * contenuto diverso) e che il server accetterebbe.
 */
export const toApprove = (manifests) => Object.entries(manifests ?? {})
    .filter(([, m]) => (!m.current || m.refresh) && !m.error);
