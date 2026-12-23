/**
 * ConfigView.js – Pagina di configurazione admin DIADEMA Pipeline
 *
 * Accessibile da: Amministrazione → Plugin → DIADEMA Pipeline → Configure
 *
 * Sezioni:
 *   1. Directory – percorsi per ogni worker
 *   2. Widget – visibilità per tool e campi da mostrare
 *   3. Pannelli e lancio – comparsa per livello BIDS, utenti abilitati al lancio
 *   4. Worker – URL dove è ospitato ogni worker (rete Docker, Kubernetes, ...), tool, secret
 */

import $ from 'jquery';
import { restRequest } from '@girder/core/rest';
import events from '@girder/core/events';
import View from '@girder/core/views/View';
import PluginConfigBreadcrumbWidget from '@girder/core/views/widgets/PluginConfigBreadcrumbWidget';

import { resetUiConfig } from './panelMode';

// ── Catalogo completo dei campi disponibili ────────────────────────────────────

const MRIQC_FIELDS_ALL = [
    { key: 'snr_total',   label: 'SNR (total)' },
    { key: 'snr_wm',      label: 'SNR (white matter)' },
    { key: 'snr_gm',      label: 'SNR (gray matter)' },
    { key: 'cnr',         label: 'CNR' },
    { key: 'cjv',         label: 'CJV' },
    { key: 'fwhm_avg',    label: 'FWHM (avg)' },
    { key: 'efc',         label: 'EFC' },
    { key: 'fber',        label: 'FBER' },
    { key: 'wm2max',      label: 'WM2MAX' },
    { key: 'inu_range',   label: 'INU range' },
    { key: 'qi_1',        label: 'QI1' },
    { key: 'qi_2',        label: 'QI2' },
    { key: 'tsnr',        label: 'tSNR' },
    { key: 'fd_mean',     label: 'FD (mean)' },
    { key: 'fd_perc',     label: 'FD (%) >0.2mm' },
    { key: 'gsr_x',       label: 'GSR x' },
    { key: 'gsr_y',       label: 'GSR y' },
    { key: 'dvars_nstd',  label: 'DVARS (nstd)' },
    { key: 'aor',         label: 'AOR' },
];

const FS_FIELDS_ALL = [
    { key: 'Left-Hippocampus',                 label: 'Hippocampus (L)' },
    { key: 'Right-Hippocampus',                label: 'Hippocampus (R)' },
    { key: 'Left-Amygdala',                    label: 'Amygdala (L)' },
    { key: 'Right-Amygdala',                   label: 'Amygdala (R)' },
    { key: 'Left-Thalamus-Proper',             label: 'Thalamus (L)' },
    { key: 'Right-Thalamus-Proper',            label: 'Thalamus (R)' },
    { key: 'Left-Caudate',                     label: 'Caudate (L)' },
    { key: 'Right-Caudate',                    label: 'Caudate (R)' },
    { key: 'Left-Putamen',                     label: 'Putamen (L)' },
    { key: 'Right-Putamen',                    label: 'Putamen (R)' },
    { key: 'Left-Pallidum',                    label: 'Pallidum (L)' },
    { key: 'Right-Pallidum',                   label: 'Pallidum (R)' },
    { key: 'Left-Lateral-Ventricle',           label: 'Lateral Ventricle (L)' },
    { key: 'Right-Lateral-Ventricle',          label: 'Lateral Ventricle (R)' },
    { key: 'BrainSegVol',                      label: 'Brain Seg. Volume' },
    { key: 'EstimatedTotalIntraCranialVol',    label: 'eTIV' },
];

const PANEL_LEVELS = [
    { key: 'dataset', label: 'Dataset (root with dataset_description.json)' },
    { key: 'subject', label: 'Subject (sub-XX)' },
    { key: 'session', label: 'Session (ses-XX)' },
    { key: 'item',    label: 'Item NIfTI' },
];
const PANEL_MODES = [
    { key: 'open',      label: 'Open' },
    { key: 'collapsed', label: 'Collapsed (opens on click)' },
    { key: 'hidden',    label: 'Hidden' },
];

// ── Template HTML ──────────────────────────────────────────────────────────────

function _renderCheckboxList(items, selectedKeys, prefix) {
    return items.map(({ key, label }) => {
        const checked = selectedKeys.includes(key) ? 'checked' : '';
        return `
        <div class="checkbox">
          <label>
            <input type="checkbox" class="g-diadema-field-check"
                   data-prefix="${prefix}" value="${key}" ${checked}>
            ${label}
          </label>
        </div>`;
    }).join('');
}

function buildTemplate(settings) {
    const mriqcDir = settings['diadema.mriqc_output_dir'] || '';
    const subjectsDir = settings['diadema.subjects_dir'] || '';
    const lstaiDir = settings['diadema.lstai_output_dir'] || '';
    const widgetEnabled = settings['diadema.widget_enabled'] || {};
    const fieldsMriqc = settings['diadema.widget_fields_mriqc'] || [];
    const fieldsFs = settings['diadema.widget_fields_freesurfer'] || [];
    const panelModes = settings['diadema.panel_modes'] || {};

    const mriqcChecked = widgetEnabled.mriqc !== false ? 'checked' : '';
    const fsChecked = widgetEnabled.freesurfer !== false ? 'checked' : '';
    const lstaiChecked = widgetEnabled.lstai ? 'checked' : '';

    return `
<div class="g-config-breadcrumb-container"></div>

<div class="g-diadema-config-body">

  <h4>DIADEMA Pipeline — Configuration</h4>
  <p class="text-muted">
    These settings are global for all users of the instance.
  </p>

  <!-- ── 1. Directory worker ─────────────────────────────────────────── -->
  <div class="panel panel-default">
    <div class="panel-heading"><strong>Worker directories</strong></div>
    <div class="panel-body">
      <p class="text-muted">
        Leave empty to use the container environment variable
        (<code>DIADEMA_MRIQC_OUTPUT_DIR</code>, <code>DIADEMA_SUBJECTS_DIR</code>, etc.)
        or the default path.
      </p>

      <div class="form-group">
        <label>MRIQC output directory</label>
        <input id="g-diadema-mriqc-dir" type="text"
               class="form-control input-sm" placeholder="/data/diadema/mriqc"
               value="${_escAttr(mriqcDir)}">
        <small class="text-muted">
          Matches the <code>DIADEMA_MRIQC_OUTPUT_DIR</code> env var in the worker container.
        </small>
      </div>

      <div class="form-group">
        <label>FreeSurfer subjects directory</label>
        <input id="g-diadema-subjects-dir" type="text"
               class="form-control input-sm" placeholder="/data/diadema/subjects"
               value="${_escAttr(subjectsDir)}">
        <small class="text-muted">
          Matches the <code>DIADEMA_SUBJECTS_DIR</code> env var in the worker container.
        </small>
      </div>

      <div class="form-group">
        <label>LST-AI output directory</label>
        <input id="g-diadema-lstai-dir" type="text"
               class="form-control input-sm" placeholder="/data/diadema/lstai"
               value="${_escAttr(lstaiDir)}">
      </div>
    </div>
  </div>

  <!-- ── 2. Widget ───────────────────────────────────────────────────── -->
  <div class="panel panel-default">
    <div class="panel-heading"><strong>Results widget</strong></div>
    <div class="panel-body">

      <p class="text-muted">
        Choose which tools the NIfTI viewer widget shows
        and which parameters it displays.
      </p>

      <!-- MRI QC -->
      <div class="panel panel-default">
        <div class="panel-heading" data-toggle="collapse" data-target="#g-diadema-mriqc-section"
             style="cursor:pointer">
          <strong>
            <input type="checkbox" class="g-diadema-tool-check"
                   id="g-diadema-mriqc-enabled" data-tool="mriqc" ${mriqcChecked}>
            &nbsp;MRI QC (MRIQC)
          </strong>
          <small class="text-muted pull-right">▾ fields</small>
        </div>
        <div id="g-diadema-mriqc-section" class="collapse in panel-body">
          <p class="text-muted small">
            Select the IQM parameters to show in the widget.
          </p>
          <div class="row">
            <div class="col-sm-6">
              ${_renderCheckboxList(MRIQC_FIELDS_ALL.slice(0, Math.ceil(MRIQC_FIELDS_ALL.length / 2)), fieldsMriqc, 'mriqc')}
            </div>
            <div class="col-sm-6">
              ${_renderCheckboxList(MRIQC_FIELDS_ALL.slice(Math.ceil(MRIQC_FIELDS_ALL.length / 2)), fieldsMriqc, 'mriqc')}
            </div>
          </div>
        </div>
      </div>

      <!-- FreeSurfer -->
      <div class="panel panel-default">
        <div class="panel-heading" data-toggle="collapse" data-target="#g-diadema-fs-section"
             style="cursor:pointer">
          <strong>
            <input type="checkbox" class="g-diadema-tool-check"
                   id="g-diadema-fs-enabled" data-tool="freesurfer" ${fsChecked}>
            &nbsp;FreeSurfer (recon-all)
          </strong>
          <small class="text-muted pull-right">▾ structures</small>
        </div>
        <div id="g-diadema-fs-section" class="collapse in panel-body">
          <p class="text-muted small">
            Select the anatomical structures to show in the widget.
          </p>
          <div class="row">
            <div class="col-sm-6">
              ${_renderCheckboxList(FS_FIELDS_ALL.slice(0, Math.ceil(FS_FIELDS_ALL.length / 2)), fieldsFs, 'freesurfer')}
            </div>
            <div class="col-sm-6">
              ${_renderCheckboxList(FS_FIELDS_ALL.slice(Math.ceil(FS_FIELDS_ALL.length / 2)), fieldsFs, 'freesurfer')}
            </div>
          </div>
        </div>
      </div>

      <!-- LST-AI -->
      <div class="panel panel-default">
        <div class="panel-heading">
          <strong>
            <input type="checkbox" class="g-diadema-tool-check"
                   id="g-diadema-lstai-enabled" data-tool="lstai" ${lstaiChecked}>
            &nbsp;LST-AI
          </strong>
          <span class="label label-warning" style="margin-left:8px">Not available</span>
        </div>
      </div>

    </div>
  </div>

  <!-- ── 3. Pannelli e lancio ───────────────────────────────────────── -->
  <div class="panel panel-default">
    <div class="panel-heading"><strong>Panels and launch</strong></div>
    <div class="panel-body">
      <p class="text-muted">How the DIADEMA panel appears at each level of the BIDS dataset.</p>
      ${PANEL_LEVELS.map(({ key, label }) => `
      <div class="form-group">
        <label>${label}</label>
        <select class="form-control input-sm g-diadema-panel-mode" data-level="${key}">
          ${PANEL_MODES.map((m) => `<option value="${m.key}" ${(panelModes[key] === m.key) ? 'selected' : ''}>${m.label}</option>`).join('')}
        </select>
      </div>`).join('')}

      <label>Users allowed to run, cancel and reset the tools</label>
      <p class="text-muted small">
        Empty list: anyone with write access to the session. Administrators are always allowed.
      </p>
      <ul id="g-diadema-launch-list" class="list-unstyled"></ul>
      <div class="input-group input-group-sm" style="max-width:360px">
        <input id="g-diadema-launch-login" type="text" class="form-control" placeholder="user login">
        <span class="input-group-btn">
          <button class="btn btn-default" id="g-diadema-launch-add"><i class="icon-plus"></i> Add</button>
        </span>
      </div>
      <small id="g-diadema-launch-msg" class="text-danger"></small>
    </div>
  </div>

  <!-- ── 4. Worker ──────────────────────────────────────────────────── -->
  <div class="panel panel-default">
    <div class="panel-heading"><strong>Workers</strong></div>
    <div class="panel-body">
      <p class="text-muted small">
        Where each worker is hosted: Girder sends it the jobs at this URL (one job at a time).
        Examples: <code>http://diadema-pull-worker:8000</code> (Docker network),
        <code>http://mriqc.diadema.svc:8000</code> (Kubernetes). Plain <code>http</code> only inside
        a Docker/Kubernetes or private network; anywhere else use <code>https</code>.
        The secret is generated on save: copy it into the worker environment as <code>WORKER_SECRET</code>.
      </p>
      <table class="table table-condensed" id="g-diadema-workers">
        <thead><tr>
          <th>Name</th><th>URL</th><th>Tools (comma separated)</th><th>Enabled</th><th>Secret</th><th></th>
        </tr></thead>
        <tbody></tbody>
      </table>
      <button class="btn btn-default btn-sm" id="g-diadema-worker-add"><i class="icon-plus"></i> Add worker</button>
    </div>
  </div>

  <!-- ── Azioni ───────────────────────────────────────────────────────── -->
  <div class="g-diadema-config-actions">
    <button class="btn btn-primary" id="g-diadema-save">
      <i class="icon-ok"></i> Save configuration
    </button>
    <span id="g-diadema-save-msg" style="margin-left:12px"></span>
  </div>

</div>
`;
}

function _escAttr(str) {
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/"/g, '&quot;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
}

// ── ConfigView ─────────────────────────────────────────────────────────────────

var ConfigView = View.extend({

    events: {
        'click #g-diadema-save': '_onSave',
        // Impedisce che il click sulla checkbox propaghi alla heading Bootstrap
        // (che ha data-toggle="collapse" e collasserebbe il panel)
        'click .g-diadema-tool-check': function (e) { e.stopPropagation(); },
        'click #g-diadema-launch-add': '_onAddLaunchUser',
        'click #g-diadema-worker-add': function () {
            this._syncWorkers();
            this._workers.push({ name: '', url: '', tools: [], enabled: true });
            this._renderWorkers();
        },
        'click .g-diadema-worker-remove': function (e) {
            this._syncWorkers();
            this._workers.splice($(e.currentTarget).closest('tr').data('index'), 1);
            this._renderWorkers();
        },
        'click .g-diadema-worker-test': '_onTestWorker',
        'click .g-diadema-manifest-approve': '_onApproveManifest',
        'focus .g-dw-secret': function (e) { e.currentTarget.select(); },
        'click .g-diadema-launch-remove': function (e) {
            const id = $(e.currentTarget).data('id');
            this._launchUsers = this._launchUsers.filter((u) => u.id !== id);
            this._renderLaunchUsers();
        },
    },

    initialize: function (settings) {
        this._settings = {};
        this._launchUsers = [];  // [{id, login}]: si salvano solo gli id
        this._workers = [];  // [{name, url, tools, enabled, secret}]
        this._loadSettings();
    },

    _loadSettings: function () {
        restRequest({
            method: 'GET',
            url: 'diadema_pipeline/settings',
        }).done((resp) => {
            this._settings = resp;
            // lista subito completa (login = id finché non arriva il nome): un Salva anticipato
            // non deve mai mandare una lista vuota e togliere la restrizione
            this._launchUsers = (resp['diadema.launch_users'] || []).map((id) => ({ id, login: id }));
            this._workers = resp['diadema.workers'] || [];
            this.render();
            this._renderLaunchUsers();
            this._renderWorkers();
            this._launchUsers.forEach((entry) => {
                restRequest({ url: `user/${entry.id}`, error: null }).done((u) => {
                    entry.login = u.login;
                    this._renderLaunchUsers();
                }).fail(() => {
                    entry.login = `${entry.id} (deleted user)`;
                    this._renderLaunchUsers();
                });
            });
        }).fail((err) => {
            events.trigger('g:alert', {
                icon: 'cancel',
                text: 'Could not load the DIADEMA settings: ' +
                      (err.responseJSON?.message || err.statusText),
                type: 'danger',
                timeout: 6000,
            });
        });
    },

    render: function () {
        this.$el.html(buildTemplate(this._settings));

        new PluginConfigBreadcrumbWidget({
            pluginName: 'DIADEMA Pipeline',
            el: this.$('.g-config-breadcrumb-container'),
            parentView: this,
        }).render();

        return this;
    },

    _renderLaunchUsers: function () {
        this.$('#g-diadema-launch-list').html(this._launchUsers.length
            ? this._launchUsers.map((u) => `
                <li><i class="icon-user"></i> ${_escAttr(u.login)}
                  <a class="g-diadema-launch-remove" data-id="${_escAttr(u.id)}" style="cursor:pointer">
                    <i class="icon-cancel"></i></a></li>`).join('')
            : '<li class="text-muted">No restriction</li>');
    },

    _renderWorkers: function () {
        const rows = this._workers.map((w, i) => `
            <tr data-index="${i}">
              <td><input class="form-control input-sm g-dw-name" value="${_escAttr(w.name)}" placeholder="mriqc-1"></td>
              <td><input class="form-control input-sm g-dw-url" value="${_escAttr(w.url)}" placeholder="http://host:8000"></td>
              <td><input class="form-control input-sm g-dw-tools" value="${_escAttr((w.tools || []).join(', '))}" placeholder="mriqc"></td>
              <td><input type="checkbox" class="g-dw-enabled" ${w.enabled !== false ? 'checked' : ''}></td>
              <td>${w.secret
                ? `<input class="form-control input-sm g-dw-secret" readonly value="${_escAttr(w.secret)}"
                          style="font-family:monospace;min-width:200px">`
                : '<span class="text-muted small">generated on save</span>'}</td>
              <td style="white-space:nowrap">
                <button class="btn btn-default btn-xs g-diadema-worker-test" ${w.secret ? '' : 'disabled'}
                        title="Save first, then test the connection">Test</button>
                <a class="g-diadema-worker-remove" style="cursor:pointer" title="Remove"><i class="icon-cancel"></i></a>
                <div class="small g-dw-result"></div>
              </td>
            </tr>`).join('');
        this.$('#g-diadema-workers tbody').html(rows ||
            '<tr><td colspan="6" class="text-muted">No workers: jobs stay queued</td></tr>');
    },

    _syncWorkers: function () {
        // i campi modificati nella tabella tornano nello stato prima di ogni re-render/salvataggio
        const self = this;
        this.$('#g-diadema-workers tbody tr[data-index]').each(function () {
            const w = self._workers[$(this).data('index')];
            w.name = $(this).find('.g-dw-name').val().trim();
            w.url = $(this).find('.g-dw-url').val().trim();
            w.tools = $(this).find('.g-dw-tools').val().split(',').map((t) => t.trim()).filter(Boolean);
            w.enabled = $(this).find('.g-dw-enabled').is(':checked');
        });
    },

    _onTestWorker: function (e) {
        const $row = $(e.currentTarget).closest('tr');
        const name = this._workers[$row.data('index')].name;
        const $res = $row.find('.g-dw-result').html('<span class="text-muted">Testing...</span>');
        restRequest({ method: 'POST', url: 'diadema_pipeline/workers/test', data: { name }, error: null })
            .done((r) => {
                const detail = r.ok ? `${r.status}, tools: ${(r.tools || []).join(', ')}` : r.message;
                // manifest offerti (F1.h): uno nuovo o cambiato vale solo dopo Approve
                const manifests = Object.entries(r.manifests || {}).map(([tool, m]) => {
                    // `current`: il contenuto coincide con quello approvato (impronta), non solo la versione
                    const current = m.current;
                    const state = current ? `manifest v${m.version} approved`
                        : m.approved ? `manifest v${m.version} changed since the approved v${m.approved}: `
                            + `${tool} jobs are not sent to this worker until it is approved`
                            : `manifest v${m.version} not approved (the worker runs its built-in task)`;
                    const details = `<details style="display:inline-block"><summary>details</summary>`
                        + `<code>${_escAttr((m.command || []).join(' '))}</code><br>`
                        + `<small>digest ${_escAttr(String(m.digest || '').slice(0, 12))}</small></details>`;
                    const approve = current ? '' : ` <button class="btn btn-warning btn-xs g-diadema-manifest-approve" `
                        + `data-tool="${_escAttr(tool)}" data-digest="${_escAttr(m.digest || '')}">Approve</button>`;
                    return `<br><small>${_escAttr(tool)}: ${_escAttr(state)}${approve} ${details}</small>`;
                }).join('');
                const manifestError = r.manifestError
                    ? `<br><small class="text-warning">Manifests not available: ${_escAttr(r.manifestError)}</small>` : '';
                $res.html(`<span class="${r.ok ? 'text-success' : 'text-danger'}">${_escAttr(detail)}</span>${manifests}${manifestError}`);
            })
            .fail((err) => $res.html(`<span class="text-danger">${_escAttr(err.responseJSON?.message || 'Test failed')}</span>`));
    },

    _onApproveManifest: function (e) {
        const $btn = $(e.currentTarget).prop('disabled', true);
        const $row = $btn.closest('tr');
        const name = this._workers[$row.data('index')].name;
        restRequest({ method: 'POST', url: 'diadema_pipeline/workers/manifest/approve',
            data: { name, tool: $btn.data('tool'), digest: String($btn.data('digest')) }, error: null })
            .done(() => $row.find('.g-diadema-worker-test').trigger('click'))
            .fail((err) => {
                $btn.prop('disabled', false);
                $btn.parent().append(` <span class="text-danger">${_escAttr(err.responseJSON?.message || 'Approval failed')}</span>`);
            });
    },

    _onAddLaunchUser: function () {
        const login = this.$('#g-diadema-launch-login').val().trim();
        const $msg = this.$('#g-diadema-launch-msg').text('');
        if (!login) return;
        restRequest({ url: 'user', data: { text: login, limit: 50 }, error: null }).done((users) => {
            const u = (users || []).find((x) => x.login === login);
            if (!u) { $msg.text(`User "${login}" not found`); return; }
            if (!this._launchUsers.some((x) => x.id === u._id)) {
                this._launchUsers.push({ id: u._id, login: u.login });
            }
            this.$('#g-diadema-launch-login').val('');
            this._renderLaunchUsers();
        }).fail(() => $msg.text('User search failed'));
    },

    _collectSettings: function () {
        const widgetEnabled = {
            mriqc:      this.$('#g-diadema-mriqc-enabled').is(':checked'),
            freesurfer: this.$('#g-diadema-fs-enabled').is(':checked'),
            lstai:      this.$('#g-diadema-lstai-enabled').is(':checked'),
        };

        const panelModes = {};
        this.$('.g-diadema-panel-mode').each(function () {
            panelModes[$(this).data('level')] = $(this).val();
        });

        const fieldsMriqc = [];
        const fieldsFs = [];
        this.$('.g-diadema-field-check').each(function () {
            if ($(this).is(':checked')) {
                const prefix = $(this).data('prefix');
                if (prefix === 'mriqc') fieldsMriqc.push($(this).val());
                else if (prefix === 'freesurfer') fieldsFs.push($(this).val());
            }
        });

        return {
            'diadema.mriqc_output_dir':        this.$('#g-diadema-mriqc-dir').val().trim(),
            'diadema.subjects_dir':            this.$('#g-diadema-subjects-dir').val().trim(),
            'diadema.lstai_output_dir':        this.$('#g-diadema-lstai-dir').val().trim(),
            'diadema.widget_enabled':          widgetEnabled,
            'diadema.widget_fields_mriqc':     fieldsMriqc,
            'diadema.widget_fields_freesurfer': fieldsFs,
            'diadema.panel_modes':             panelModes,
            'diadema.launch_users':            this._launchUsers.map((u) => u.id),
            'diadema.workers':                 this._workers,
        };
    },

    _onSave: function () {
        const $btn = this.$('#g-diadema-save');
        const $msg = this.$('#g-diadema-save-msg');
        $btn.prop('disabled', true);
        $msg.html('<span class="text-muted">Saving...</span>');

        this._syncWorkers();
        const payload = this._collectSettings();

        restRequest({
            method: 'PUT',
            url: 'diadema_pipeline/settings',
            contentType: 'application/json',
            data: JSON.stringify(payload),
        }).done((resp) => {
            $btn.prop('disabled', false);
            // secret generati dal server: si mostrano subito per copiarli nel worker
            this._workers = resp.updated['diadema.workers'] || [];
            this._renderWorkers();
            $msg.html(
                '<span class="text-success"><i class="icon-ok"></i> Saved successfully</span>'
            );
            events.trigger('g:alert', {
                icon: 'ok',
                text: 'DIADEMA configuration saved.',
                type: 'success',
                timeout: 3000,
            });
            this._settings = { ...payload, 'diadema.workers': this._workers };
            resetUiConfig();
            setTimeout(() => $msg.html(''), 4000);
        }).fail((err) => {
            $btn.prop('disabled', false);
            const msg = err.responseJSON?.message || err.statusText || 'Unknown error';
            $msg.html(`<span class="text-danger"><i class="icon-cancel"></i> ${_escAttr(msg)}</span>`);
        });
    },
});

export default ConfigView;
