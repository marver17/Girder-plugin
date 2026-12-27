/**
 * DiademaPanel.js – Pannello principale BIDS Hive
 *
 * Sulla pagina di una cartella sessione BIDS (ses-XX):
 *   - Radio list verticale con i 3 tool (MRI QC / FreeSurfer / LST-AI)
 *   - Bottoni condivisi "Run", "Cancel", "Force reset" e "Advanced ⚙"
 *   - Sezione accordion collassabile con il form parametri del tool selezionato
 *   - Badge di stato inline per ogni tool con risultati
 *   - Polling automatico dopo il submit
 * Sulla pagina di un item NIfTI il pannello è di sola lettura: badge di stato
 * e polling di item/:id, senza lancio, cancel né reset.
 */

import $ from 'jquery';
import { restRequest } from '@girder/core/rest';
import events from '@girder/core/events';

import { TOOLS } from './tools/index';

import { esc, sessionFileRowHtml, roleOptionsHtml, statusFallbackBadgeHtml,
    participantPreviewHtml } from './html';
import { renderParamForm, buildParamFieldHTML, applyParamValues } from './paramForm';
import { fieldValue, launchParams, confirmText, variantFormValues } from './manifest';
import { STATUS_CLASSES, ACTIVE_STATUSES, isPending } from './status';
import { makeCollapsible, refreshSummary } from './panelMode';
import { mountLogs } from './logs';


// ─────────────────────────────────────────────────────────────────────────────

const DiademaPanel = {

    /**
     * Restituisce true se l'item contiene (o è) un file NIfTI.
     * Controllo sincrono su nome + diadema; se ambiguo risolve async via files API.
     * @returns {boolean|Promise<boolean>}
     */
    _isNiftiItem(item) {
        const name = (item.get('name') || '').toLowerCase();
        if (name.endsWith('.nii') || name.endsWith('.nii.gz')) return true;

        // Già processato da DIADEMA → mostra comunque
        const diadema = item.get('diadema') || {};
        if (Object.keys(diadema).length > 0) return true;

        // Controllo asincrono sulle files dell'item
        return restRequest({
            method: 'GET',
            url: `item/${item.id}/files`,
            data: { limit: 20 },
            error: null,
        }).then((files) => {
            return (files || []).some(f => {
                const n = (f.name || '').toLowerCase();
                return n.endsWith('.nii') || n.endsWith('.nii.gz');
            });
        }).catch(() => false);
    },

    /**
     * Entry point: chiamato da main.js dopo il render della ItemView.
     * @param {ItemView} itemView - Istanza della Girder ItemView
     */
    addPanel(itemView, mode = 'open') {
        const item = itemView.model;
        if (!item) return;

        // Evita double-mount su re-render
        if (itemView.$('.g-diadema-panel').length) {
            DiademaPanel._refreshBadges(itemView);
            return;
        }

        const result = DiademaPanel._isNiftiItem(item);
        if (result && typeof result === 'object' && typeof result.then === 'function') {
            // Risposta asincrona (controllo files)
            result.then(isNifti => {
                if (isNifti) DiademaPanel._mountPanel(itemView, mode);
            });
        } else if (result) {
            DiademaPanel._mountPanel(itemView, mode);
        }
    },

    _mountPanel(itemView, mode = 'open') {
        if (itemView.$('.g-diadema-panel').length) {
            DiademaPanel._refreshBadges(itemView);
            return;
        }

        const $panel = DiademaPanel._buildPanel(itemView);
        $panel.data('diadema-mode', 'item');
        $panel.data('diadema-id', itemView.model.id);
        // Lancio, cancel e reset solo a livello di sessione: l'item mostra solo lo stato.
        $panel.find('.g-diadema-actions, .g-diadema-advanced-panel').remove();
        $panel.find('.g-diadema-header small').text('Processing status for this item');
        // Elenco tool non interattivo: restano solo badge di stato e risultati.
        $panel.find('input[name="diadema-tool"]').remove();
        $panel.find('.g-diadema-tool-item, .g-diadema-tool-item label').css('cursor', 'default');

        const $anchor = itemView.$('.g-item-info');
        if ($anchor.length) {
            $anchor.after($panel);
        } else {
            itemView.$el.find('.g-item-header, .panel-body').first().append($panel);
        }

        DiademaPanel._refreshBadges(itemView);
        mountLogs($panel, 'item', itemView.model.id);
        if (mode === 'collapsed') makeCollapsible($panel);
        DiademaPanel._resumeActiveJobs(itemView, $panel);
    },

    // ── Riprende il polling per i job attivi al (ri)caricamento della pagina ──

    _resumeActiveJobs(view, $panel) {
        const mode  = $panel.data('diadema-mode') || 'item';
        const id    = $panel.data('diadema-id') || DiademaPanel._getViewModel(view)?.id;
        const model = DiademaPanel._getViewModel(view);
        TOOLS.forEach(tool => {
            const { status } = DiademaPanel._getToolMetaFromModel(model, tool, mode);
            if (isPending(status)) {
                DiademaPanel._pollForResults(view, $panel, id, tool.id, 8000, mode);
            }
        });
        DiademaPanel._updateRunButtonState(view, $panel);
    },

    // ── Aggiorna il bottone Run in base allo stato del tool selezionato ───────

    _updateRunButtonState(view, $panel) {
        const mode  = $panel.data('diadema-mode') || 'item';
        const model = DiademaPanel._getViewModel(view);
        const ACTIVE = ACTIVE_STATUSES;
        const CANCELLABLE = ['running', 'queued', 'processing', 'uploading'];
        const tool = DiademaPanel._getSelectedTool($panel);
        const { status } = DiademaPanel._getToolMetaFromModel(model, tool, mode);
        const $btn = $panel.find('.g-diadema-run-btn');
        const $cancelBtn = $panel.find('.g-diadema-cancel-btn');
        const $resetBtn = $panel.find('.g-diadema-reset-btn');
        // motivo dell'attesa (#80), solo finche' il job del tool selezionato e' in coda
        if (status !== 'queued') {
            $panel.removeData(`queue-note-${tool.id}`); // al rilancio non si rivede il motivo del job di prima
        }
        $panel.find('.g-diadema-queue-note')
            .html(status === 'queued' ? esc($panel.data(`queue-note-${tool.id}`) || '') : '');
        if (tool.unavailable && !ACTIVE.includes(status)) {  // resta solo lo stato di run precedenti
            $btn.prop('disabled', true).html('<i class="icon-play"></i> Run');
            $cancelBtn.hide();
            $resetBtn.hide();
        } else if (ACTIVE.includes(status)) {
            $btn.prop('disabled', true).html(
                `<i class="icon-spin3 animate-spin"></i> ${status === 'queued' ? 'Queued…' : 'Running…'}`);
            if (status === 'cancelling') {
                $cancelBtn.hide();
                $resetBtn.show().prop('disabled', false);
            } else {
                $cancelBtn.show().prop('disabled', CANCELLABLE.includes(status) ? false : true)
                    .html('<i class="icon-cancel"></i> Cancel');
                $resetBtn.hide();
            }
        } else {
            $btn.prop('disabled', false).html('<i class="icon-play"></i> Run');
            $cancelBtn.hide();
            $resetBtn.hide();
        }
    },

    // ── Costruisce il DOM del pannello ────────────────────────────────────────

    _buildPanel(itemView) {
        const $panel = $(`
            <div class="g-diadema-panel" style="margin: 15px 0; border: 1px solid #e0e0e0; border-radius: 4px; padding: 14px; background: #fafafa;">
                <div class="g-diadema-header" style="margin-bottom: 12px;">
                    <h4 style="margin: 0 0 4px 0; font-size: 14px; font-weight: 600; color: #333;">
                        <i class="icon-sitemap" style="margin-right: 6px; color: #5b9bd5;"></i>
                        BIDS Hive
                    </h4>
                    <small class="text-muted">Select a tool and press Run</small>
                </div>

                <div class="g-diadema-tool-list" style="margin-bottom: 12px;">
                    ${TOOLS.map((tool, i) => DiademaPanel._buildToolRadioHTML(tool, i === 0)).join('')}
                </div>

                <div class="g-diadema-actions" style="display: flex; gap: 8px; align-items: center;">
                    <button class="btn btn-sm btn-primary g-diadema-run-btn" style="min-width: 80px;">
                        <i class="icon-play"></i> Run
                    </button>
                    <button class="btn btn-sm btn-danger g-diadema-cancel-btn" style="min-width: 80px; display: none;">
                        <i class="icon-cancel"></i> Cancel
                    </button>
                    <button class="btn btn-sm btn-warning g-diadema-reset-btn" style="min-width: 80px; display: none;" title="Force reset (unblocks a job stuck in cancelling)">
                        <i class="icon-cw"></i> Force reset
                    </button>
                    <button class="btn btn-sm btn-default g-diadema-advanced-btn" title="Show/hide advanced parameters">
                        <i class="icon-cog"></i> Advanced <span class="g-diadema-chevron">▾</span>
                    </button>
                </div>

                <div class="g-diadema-queue-note text-muted small" role="status" style="margin-top: 6px;"></div>

                <div class="g-diadema-advanced-panel" style="display: none; margin-top: 12px; padding: 12px; background: #fff; border: 1px solid #ddd; border-radius: 4px;">
                    <div class="g-diadema-params-form"></div>
                </div>
            </div>
        `);

        return $panel;
    },

    _buildToolRadioHTML(tool, checked) {
        return `
            <div class="g-diadema-tool-item" style="${tool.unavailable ? 'display: none; ' : ''}margin-bottom: 6px; padding: 8px; border-radius: 4px; cursor: pointer; transition: background 0.15s;"
                 data-tool-id="${tool.id}">
                <label style="display: flex; align-items: flex-start; gap: 10px; cursor: pointer; margin: 0; font-weight: normal;">
                    <input type="radio" name="diadema-tool" value="${tool.id}"
                           ${checked ? 'checked' : ''}
                           style="margin-top: 3px; flex-shrink: 0;">
                    <span style="font-size: 16px; color: #5b9bd5; flex-shrink: 0;">
                        <i class="${tool.icon}"></i>
                    </span>
                    <span style="flex: 1; min-width: 0;">
                        <span class="g-diadema-tool-label" style="font-weight: 600; display: block; color: #333;">${esc(tool.label)}</span>
                        <small class="text-muted">${esc(tool.description)}</small>
                    </span>
                    <span class="g-diadema-tool-badge" data-tool="${tool.id}"
                          style="flex-shrink: 0; align-self: center;"></span>
                </label>
            </div>
        `;
    },

    // ── Binding eventi ────────────────────────────────────────────────────────

    _bindEvents(itemView, $panel) {

        // Evidenzia la riga selezionata
        $panel.on('change', 'input[name="diadema-tool"]', function () {
            $panel.find('.g-diadema-tool-item').css('background', '');
            $panel.find(`.g-diadema-tool-item[data-tool-id="${this.value}"]`).css('background', '#eef4fb');

            // Se il pannello Advanced è aperto, aggiorna il form
            if ($panel.find('.g-diadema-advanced-panel').is(':visible')) {
                DiademaPanel._renderParamForm(itemView, $panel, DiademaPanel._getSelectedTool($panel));
            }

            // Aggiorna lo stato del bottone Run per il tool appena selezionato
            DiademaPanel._updateRunButtonState(itemView, $panel);
        });

        // Highlight iniziale del primo radio
        $panel.find('.g-diadema-tool-item[data-tool-id="mriqc"]').css('background', '#eef4fb');

        // Clic sulla riga intera → seleziona il radio
        $panel.on('click', '.g-diadema-tool-item', function (e) {
            if (!$(e.target).is('input')) {
                $(this).find('input[type="radio"]').prop('checked', true).trigger('change');
            }
        });

        // Toggle Advanced
        $panel.find('.g-diadema-advanced-btn').on('click', () => {
            const $adv = $panel.find('.g-diadema-advanced-panel');
            const isOpen = $adv.is(':visible');
            if (isOpen) {
                $adv.slideUp(150);
                $panel.find('.g-diadema-chevron').text('▾');
            } else {
                const tool = DiademaPanel._getSelectedTool($panel);
                DiademaPanel._renderParamForm(itemView, $panel, tool);
                $adv.slideDown(200);
                $panel.find('.g-diadema-chevron').text('▴');
            }
        });

        // Nome di una variante esistente: il form mostra i suoi parametri
        $panel.on('change', '[data-param="variant"]', (e) => {
            const $input = $(e.currentTarget);
            const variant = $input.val();
            $input.removeData('prefilled');
            if (!variant) return;
            const tool = DiademaPanel._getSelectedTool($panel);
            const id = $panel.data('diadema-id') || DiademaPanel._getViewModel(itemView)?.id;
            restRequest({
                method: 'POST', url: `bids_hive/session/${id}/run/${tool.id}`,
                data: { variant, dryRun: true }, error: null,
            }).done((plan) => {
                if (plan.code === 'ambiguous') {
                    events.trigger('g:alert', {
                        icon: 'attention', type: 'warning', timeout: 12000,
                        text: `The variant parameters were not filled in. ${plan.message}`,
                    });
                    return;
                }
                if (!plan.variantExists || $input.val() !== variant) return;
                applyParamValues($panel.find('.g-diadema-advanced-panel'), variantFormValues(tool, plan.parameters));
                $input.data('prefilled', variant);
            });
        });

        // Run
        $panel.find('.g-diadema-run-btn').on('click', () => {
            DiademaPanel._onRun(itemView, $panel);
        });

        // Cancel
        $panel.find('.g-diadema-cancel-btn').on('click', () => {
            DiademaPanel._onCancel(itemView, $panel);
        });

        // Force reset (stuck cancelling)
        $panel.find('.g-diadema-reset-btn').on('click', () => {
            DiademaPanel._onForceReset(itemView, $panel);
        });
    },

    // ── Selezione tool corrente ────────────────────────────────────────────────

    _getSelectedTool($panel) {
        const toolId = $panel.find('input[name="diadema-tool"]:checked').val() || 'mriqc';
        return TOOLS.find(t => t.id === toolId) || TOOLS[0];
    },

    // ── Rendering form parametri (accordion) ──────────────────────────────────

    _renderParamForm(itemView, $panel, tool) {
        const $form = $panel.find('.g-diadema-params-form');

        const fields = renderParamForm(tool);

        // Banner preview percorso derivatives (solo MRIQC)
        const derivativesPreview = (tool.id === 'mriqc') ? `
            <div class="g-diadema-derivatives-preview" style="
                margin-top: 12px; padding: 8px 10px; border-radius: 4px;
                background: #f0f4fa; border: 1px solid #c5d6ee; font-size: 11px;">
                <div style="font-weight: 600; color: #3a6ea5; margin-bottom: 4px;">
                    <i class="icon-folder"></i> Output derivatives BIDS
                </div>
                <div class="g-deriv-path-text" style="color: #555; word-break: break-all;">
                    <i class="icon-spin3 animate-spin"></i> Computing path…
                </div>
                <div class="g-deriv-warning" style="color: #a05000; margin-top: 4px; display: none;">
                    <i class="icon-warning"></i> <span></span>
                </div>
            </div>` : '';

        // Banner preview participant label (tutti i tool che hanno il campo)
        const hasParticipantLabel = tool.params.some(p => p.name === 'participantLabel');
        const participantPreview = hasParticipantLabel ? `
            <div class="g-diadema-participant-preview" style="
                margin-top: 8px; padding: 8px 10px; border-radius: 4px;
                background: #f4faf0; border: 1px solid #b8dea8; font-size: 11px;">
                <div style="font-weight: 600; color: #3a7a2a; margin-bottom: 4px;">
                    <i class="icon-user"></i> Detected participant label
                </div>
                <div class="g-participant-label-text" style="color: #555;">
                    <i class="icon-spin3 animate-spin"></i> Computing…
                </div>
            </div>` : '';

        // Il form Advanced esiste solo nel pannello di sessione.
        const sessionFilesSection = `
            <div class="g-diadema-session-files" style="
                margin-top: 12px; padding: 8px 10px; border-radius: 4px;
                background: #fdf8f0; border: 1px solid #e8d5a0; font-size: 12px;">
                <div style="font-weight: 600; color: #7a5a00; margin-bottom: 6px;">
                    <i class="icon-docs"></i> Files to process
                </div>
                <div class="g-session-files-content">
                    <i class="icon-spin3 animate-spin"></i> Loading files…
                </div>
            </div>`;

        $form.html(`
            <div style="padding-bottom: 4px; margin-bottom: 10px; border-bottom: 1px solid #eee;">
                <strong style="font-size: 13px; color: #555;">
                    <i class="${tool.icon}"></i> ${esc(tool.label)} – Parameters
                </strong>
                ${tool.workerNote ? `<br><small class="text-muted" style="font-size: 11px;">🐳 ${tool.workerNote}</small>` : ''}
            </div>
            ${sessionFilesSection}
            <div class="form-horizontal" style="font-size: 13px;">
                ${fields}
            </div>
            ${derivativesPreview}
            ${participantPreview}
        `);

        DiademaPanel._loadSessionFiles($panel.data('diadema-id'), tool, $form);

        // Preview iniziale e aggiornamento live su modifica del campo
        if (tool.id === 'mriqc') {
            DiademaPanel._refreshDerivativesPreview(itemView, $form);
        }

        if (hasParticipantLabel) {
            DiademaPanel._refreshParticipantLabelPreview(itemView, $form, '');
            $form.on('input change', '[data-param="participantLabel"]', function () {
                DiademaPanel._refreshParticipantLabelPreview(itemView, $form, $(this).val().trim());
            });
        }
    },

    // ── File selector per modalità sessione ───────────────────────────────────

    _loadSessionFiles(folderId, tool, $form) {
        const $content = $form.find('.g-session-files-content');
        restRequest({ method: 'GET', url: `bids_hive/session/${folderId}/files`, error: null })
            .then(data => {
                const files = data.files || [];
                if (!files.length) {
                    $content.html('<span class="text-muted">No NIfTI file found.</span>');
                    return;
                }
                $content.html(DiademaPanel._buildSessionFilesHTML(tool.id, files));
            })
            .catch(() => {
                $content.html('<span class="text-danger">Failed to load the files.</span>');
            });
    },

    _buildSessionFilesHTML(toolId, files) {
        if (toolId === 'mriqc') {
            // Checkbox per ogni file NIfTI
            const rows = files.map(sessionFileRowHtml).join('');
            return `<div style="max-height:140px;overflow-y:auto;">${rows}</div>
                    <small class="text-muted">Uncheck the files you do not want to process.</small>`;
        }

        // FreeSurfer / LST-AI: select per ogni modalità richiesta/opzionale
        const modalities = toolId === 'freesurfer'
            // recon-all accetta piu' T1w; il FLAIR non si preseleziona (il server non lo sceglie, ed esclude il T2w)
            ? [{ key: 't1wFileId', label: 'T1w', required: true, multiple: true },
                { key: 't2wFileId', label: 'T2w', required: false },
                { key: 'flairFileId', label: 'FLAIR', required: false, auto: false }]
            : [{ key: 't1wFileId', label: 'T1w', required: true }, { key: 'flairFileId', label: 'FLAIR', required: true }];

        return modalities.map(({ key, label, required, multiple, auto = true }) => {
            return `
                <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">
                    <span style="width:54px;font-weight:600;color:${required ? '#c0392b' : '#555'};">
                        ${label}${required ? ' *' : ''}
                    </span>
                    <select class="form-control" data-session-file="${key}" aria-label="${label}"${multiple ? ' multiple size="3" title="Ctrl/Cmd-click to select several"' : ''} style="flex:1;${multiple ? '' : 'height:28px;'}padding:2px 6px;font-size:12px;">
                        ${roleOptionsHtml(files, auto ? label : '', required)}
                    </select>
                </div>`;
        }).join('');
    },

    _collectSessionFileOverrides($panel) {
        const $adv = $panel.find('.g-diadema-advanced-panel');
        const overrides = {};

        // MRIQC: checkbox
        const checked = [];
        $adv.find('.g-session-file-check:checked').each(function () {
            const fid = $(this).data('file-id');
            if (fid) checked.push(fid);
        });
        if (checked.length) overrides.selectedFileIds = checked.join(',');

        // FreeSurfer / LST-AI: select
        $adv.find('[data-session-file]').each(function () {
            const key = $(this).data('session-file');
            const val = [].concat($(this).val() || []).filter(Boolean).join(',');  // multiple: lista
            if (val) overrides[key] = val;
        });

        return overrides;
    },

    _refreshParticipantLabelPreview(view, $form, hint) {
        const $panel = view.$('.g-diadema-panel');
        const itemId = ($panel.length && $panel.data('diadema-id')) || DiademaPanel._getViewModel(view)?.id;
        const $text = $form.find('.g-participant-label-text');
        if (!$text.length) return;

        $text.html('<i class="icon-spin3 animate-spin"></i> Computing…');

        const data = {};
        if (hint) data.hint = hint;

        restRequest({
            method: 'GET',
            url: `bids_hive/session/${itemId}/participant_label`,
            data,
            error: null,
        }).then((resp) => {
            // Al caricamento iniziale si pre-compila il campo con l'etichetta della cartella sub-XX
            const $input = $form.find('[data-param="participantLabel"]');
            if (!hint && resp.label) {
                $input.val(resp.label);
            }

            if (!hint) $form.data('folderLabel', resp.label);
            $text.html(participantPreviewHtml(resp.label, hint, $form.data('folderLabel')));
        }).catch(() => {
            $text.html('<span style="color:#999;">Preview not available</span>');
        });
    },

    _refreshDerivativesPreview(view, $form) {
        // In sessione il derivatives_root si risolve lato server dalla session label.
        $form.find('.g-deriv-path-text')
            .html('<span class="text-muted">Auto-detected from the BIDS folders</span>');
    },

    // Delega al generatore condiviso (views/paramForm.js), usato anche dalla
    // modale di lancio batch. Mantenuto come metodo per non rompere i chiamanti.
    _buildParamFieldHTML(param, currentValue) {
        return buildParamFieldHTML(param, currentValue);
    },

    // ── Raccoglie i valori dal form (o defaults se chiuso) ────────────────────

    _collectParams(tool, $panel) {
        const $adv = $panel.find('.g-diadema-advanced-panel');
        const params = {};

        if ($adv.is(':visible')) {
            $adv.find('[data-param]').each(function () {
                params[$(this).data('param')] = fieldValue($(this));
            });
            Object.assign(params, DiademaPanel._collectSessionFileOverrides($panel));
        } else {
            // Default dello schema: participantLabel '' lo risolve il server dalla
            // gerarchia sub-XX (mai dedurlo lato client).
            tool.params.forEach(p => {
                params[p.name] = p.default;
            });
        }

        return params;
    },

    _onForceReset(view, $panel) {
        const id   = $panel.data('diadema-id') || DiademaPanel._getViewModel(view)?.id;
        const tool = DiademaPanel._getSelectedTool($panel);

        // eslint-disable-next-line no-alert
        if (!window.confirm(`Force a reset of ${tool.label}? The job will be marked as cancelled.`)) return;

        const $resetBtn = $panel.find('.g-diadema-reset-btn');
        $resetBtn.prop('disabled', true).html('<i class="icon-spin3 animate-spin"></i>…');

        restRequest({ method: 'POST', url: `bids_hive/session/${id}/reset/${tool.id}` }).done(() => {
            events.trigger('g:alert', {
                icon: 'ok',
                text: `${tool.label}: job reset.`,
                type: 'success',
                timeout: 4000,
            });
            const curDiadema = Object.assign({}, DiademaPanel._getViewModel(view).get('diadema') || {});
            curDiadema[tool.id] = Object.assign({}, curDiadema[tool.id] || {}, { status: 'cancelled' });
            DiademaPanel._getViewModel(view).set('diadema', curDiadema);
            DiademaPanel._setBadge($panel, tool.id, 'cancelled');
            DiademaPanel._updateRunButtonState(view, $panel);
        }).fail(err => {
            const msg = err.responseJSON?.message || 'Unknown error';
            events.trigger('g:alert', {
                icon: 'cancel',
                text: `${tool.label} reset failed: ${msg}`,
                type: 'danger',
                timeout: 5000,
            });
            $resetBtn.prop('disabled', false).html('<i class="icon-cw"></i> Force reset');
        });
    },

    // ── Handler bottone Cancel ────────────────────────────────────────────────

    _onCancel(view, $panel) {
        const id   = $panel.data('diadema-id') || DiademaPanel._getViewModel(view)?.id;
        const tool = DiademaPanel._getSelectedTool($panel);
        const $cancelBtn = $panel.find('.g-diadema-cancel-btn');

        // eslint-disable-next-line no-alert
        if (!window.confirm(`Cancel the running ${tool.label} job?`)) return;

        $cancelBtn.prop('disabled', true).html('<i class="icon-spin3 animate-spin"></i> Cancelling…');

        restRequest({ method: 'POST', url: `bids_hive/session/${id}/cancel/${tool.id}` }).done(() => {
            events.trigger('g:alert', {
                icon: 'attention',
                text: `${tool.label}: cancellation requested. The job will stop shortly.`,
                type: 'warning',
                timeout: 5000,
            });
            const curDiadema = Object.assign({}, DiademaPanel._getViewModel(view).get('diadema') || {});
            curDiadema[tool.id] = Object.assign({}, curDiadema[tool.id] || {}, { status: 'cancelling' });
            DiademaPanel._getViewModel(view).set('diadema', curDiadema);
            DiademaPanel._setBadge($panel, tool.id, 'cancelling');
            DiademaPanel._updateRunButtonState(view, $panel);
        }).fail(err => {
            const msg = err.responseJSON?.message || 'Unknown error';
            events.trigger('g:alert', {
                icon: 'cancel',
                text: `${tool.label} cancellation failed: ${msg}`,
                type: 'danger',
                timeout: 5000,
            });
            $cancelBtn.prop('disabled', false).html('<i class="icon-cancel"></i> Cancel');
        });
    },

    // ── Helper mode (item vs sessione BIDS) ──────────────────────────────────

    /**
     * Restituisce il modello Backbone corretto per la view.
     * FolderView usa this.folder (non this.model come ItemView).
     */
    _getViewModel(view) {
        return view.folder || view.model;
    },

    /** Controlla se una stringa nome corrisponde a una sessione BIDS (es. ses-01). */
    _isSessionFolderName(name) {
        return /^ses-[a-zA-Z0-9]+$/i.test((name || '').trim());
    },

    /** Controlla se un FolderModel corrisponde a una sessione BIDS. */
    _isSessionFolder(folderModel) {
        return DiademaPanel._isSessionFolderName((folderModel && folderModel.get('name')) || '');
    },

    /**
     * Verifica che una cartella (per id) contenga almeno un item NIfTI.
     * Il nome 'ses-XX' da solo non garantisce che la sessione abbia dati:
     * usa lo stesso endpoint già impiegato per il selettore file "Advanced".
     * @returns {Promise<boolean>}
     */
    _folderHasNiftiItems(folderId) {
        return restRequest({
            method: 'GET',
            url: `bids_hive/session/${folderId}/files`,
            error: null,
        }).then(data => (data && data.files || []).length > 0)
            .catch(() => false);
    },

    /**
     * Monta il pannello DIADEMA conoscendo solo id e nome della cartella
     * (usato da g:hierarchy.route dove non abbiamo il FolderModel completo).
     */
    /**
     * Crea un modello sessione stateful che persiste get/set per diadema.
     * Necessario per il corretto funzionamento di Cancel, polling e badge.
     */
    _makeSessionModel(folderId, folderName, initialDiadema) {
        let _diadema = initialDiadema || {};
        return {
            id: folderId,
            get(key) {
                if (key === 'name') return folderName;
                if (key === 'diadema') return _diadema;
                if (key === '_id') return folderId;
                return undefined;
            },
            set(key, val) {
                if (key === 'diadema') { _diadema = val || {}; }
                else if (typeof key === 'object' && key !== null && 'diadema' in key) {
                    _diadema = key.diadema || {};
                }
            },
            toJSON() { return { _id: folderId, name: folderName, diadema: _diadema }; },
        };
    },

    mountPanelByIdAndName(folderId, folderName) {
        const $panel = DiademaPanel._buildPanel({});
        $panel.data('diadema-mode', 'session');
        $panel.data('diadema-id', folderId);
        $panel.find('small.text-muted').first()
            .text(`BIDS ${/^sub-/i.test(folderName) ? 'subject' : 'session'} (${folderName}) — select a tool and press Run`);

        const $anchor = $('.g-hierarchy-breadcrumb-bar').first();
        if ($anchor.length) {
            $anchor.before($panel);
        } else {
            $('#g-app-body-container').prepend($panel);
        }

        // Modello stateful: get/set reali per diadema — necessario per Cancel e polling
        const sessionModel = DiademaPanel._makeSessionModel(folderId, folderName, {});
        const proxy = {
            folder: sessionModel,
            model: sessionModel,
            $: (sel) => $panel.parent().find(sel),
            $el: $panel.parent(),
        };

        DiademaPanel._bindEvents(proxy, $panel);
        mountLogs($panel, 'folder', folderId);

        // Carica lo stato corrente dal server (job in corso al ricaricamento pagina)
        restRequest({ method: 'GET', url: `bids_hive/session/${folderId}/results`, error: null })
            .then(data => {
                if (data && data.diadema) {
                    sessionModel.set('diadema', data.diadema);
                    DiademaPanel._refreshBadges(proxy);
                    DiademaPanel._resumeActiveJobs(proxy, $panel);
                    DiademaPanel._updateRunButtonState(proxy, $panel);
                }
            })
            .catch(() => {});
        return $panel;
    },

    /** Legge diadema.{toolId} dal modello (item o folder in base al data-diadema-mode). */
    _getToolMetaFromModel(model, tool, mode) {
        if (!model) return { status: null, results: null };
        let diadema;
        if (mode === 'session') {
            diadema = model.get('diadema') || {};
        } else {
            const item = model.toJSON ? model.toJSON() : model;
            diadema = item.diadema || {};
        }
        const toolData = diadema[tool.id] || {};
        return { status: toolData.status || null, results: toolData.results || null };
    },

    /** URL REST per il polling dei risultati. */
    _pollUrl(mode, id) {
        return mode === 'session'
            ? `bids_hive/session/${id}/results`
            : `item/${id}`;
    },

    /** Estrae diadema dal payload di risposta del polling. */
    _extractDiadema(response, mode) {
        return mode === 'session' ? (response.diadema || {}) : (response.diadema || {});
    },

    // ── Entry point FolderView ────────────────────────────────────────────────

    /**
     * Entry point chiamato da g:navigateTo (via main.js).
     * Lavora direttamente sul DOM e sul FolderModel — nessun riferimento
     * all'istanza FolderView (non disponibile come global in Girder 5).
     */
    mountPanelForFolder(folder) {
        if (!folder) return;
        const folderId   = folder.id || folder.get('_id');
        const folderName = folder.get('name') || '';

        const existing = $('.g-diadema-panel[data-diadema-mode="session"]');
        if (existing.data('diadema-id') === folderId) return;
        existing.remove();

        DiademaPanel.mountPanelByIdAndName(folderId, folderName);

        // Badge iniziali dal modello se già presenti
        const diadema = folder.get('diadema') || {};
        const $panel = $(`.g-diadema-panel[data-diadema-id="${folderId}"]`);
        TOOLS.forEach(tool => {
            DiademaPanel._setBadge($panel, tool.id, (diadema[tool.id] || {}).status || null);
        });
    },

    // Alias per backward-compat (chiamato da _resumeActiveJobs via proxy)
    addPanelToFolder(folderView) {
        const folder = DiademaPanel._getViewModel(folderView);
        if (!folder) return;
        if (!DiademaPanel._isSessionFolder(folder)) return;
        const folderId = folder.id || folder.get('_id');
        DiademaPanel._folderHasNiftiItems(folderId).then(hasNifti => {
            if (hasNifti) DiademaPanel.mountPanelForFolder(folder);
        });
    },

    // ── Handler bottone Run ───────────────────────────────────────────────────

    _onRun(view, $panel) {
        const mode = $panel.data('diadema-mode');
        const id   = $panel.data('diadema-id') || DiademaPanel._getViewModel(view)?.id;
        const tool = DiademaPanel._getSelectedTool($panel);
        const $runBtn = $panel.find('.g-diadema-run-btn');

        const { status } = DiademaPanel._getToolMetaFromModel(DiademaPanel._getViewModel(view), tool, mode);

        if (isPending(status)) {
            events.trigger('g:alert', {
                icon: 'info-circled',
                text: `${tool.label} is already running (status: ${status}). Wait for it to finish.`,
                type: 'info',
                timeout: 5000,
            });
            return;
        }

        const params = launchParams(tool, DiademaPanel._collectParams(tool, $panel),
            $panel.find('[data-param="variant"]').data('prefilled'));
        const url = `bids_hive/session/${id}/run/${tool.id}`;
        const idle = () => $runBtn.prop('disabled', false).html('<i class="icon-play"></i> Run');
        const failed = (err) => {
            events.trigger('g:alert', {
                icon: 'cancel',
                text: `${tool.label} failed to start: ${err.responseJSON?.message || 'Unknown error'}`,
                type: 'danger',
                timeout: 12000,
            });
            idle();
        };

        $runBtn.prop('disabled', true).html('<i class="icon-spin3 animate-spin"></i> Queued…');

        const launch = () => restRequest({ method: 'POST', url, data: params, error: null }).done(response => {
            events.trigger('g:alert', {
                icon: 'ok',
                text: `${tool.label} started (Job ID: ${response.job_id}), results in ${response.folder}`,
                type: 'success',
                timeout: 5000,
            });
            const curDiadema = Object.assign({}, DiademaPanel._getViewModel(view).get('diadema') || {});
            curDiadema[tool.id] = Object.assign({}, curDiadema[tool.id] || {}, { status: 'queued' });
            DiademaPanel._getViewModel(view).set('diadema', curDiadema);

            DiademaPanel._setBadge($panel, tool.id, 'queued');
            DiademaPanel._updateRunButtonState(view, $panel);  // mostra Cancel subito, non al prossimo reload
            DiademaPanel._pollForResults(view, $panel, id, tool.id, 15000, mode);

        }).fail(failed);

        // prima il dry-run: dice dove vanno i risultati e cosa verrebbe sovrascritto
        restRequest({ method: 'POST', url, data: { ...params, dryRun: true }, error: null }).done(plan => {
            if (plan.code === 'ambiguous') {
                failed({ responseJSON: plan });
                return;
            }
            // eslint-disable-next-line no-alert
            if (!window.confirm(confirmText(plan, [plan], params.variant))) {
                idle();
                return;
            }
            if (plan.existing || plan.legacy) params.replace = true;
            launch();
        }).fail(failed);
    },

    // ── Polling risultati ─────────────────────────────────────────────────────

    _pollForResults(view, $panel, id, toolId, intervalMs, mode) {
        const _mode = mode || $panel.data('diadema-mode') || 'item';
        const tool = TOOLS.find(t => t.id === toolId);

        let pollCount = 0;
        const maxPolls = 120;  // ~30 min a 15 s/poll

        const check = () => {
            pollCount++;

            restRequest({ method: 'GET', url: DiademaPanel._pollUrl(_mode, id) }).done(response => {
                const diadema = DiademaPanel._extractDiadema(response, _mode);
                const toolData = diadema[toolId] || {};
                const status  = toolData.status;
                const results = toolData.results;

                if (status) DiademaPanel._setBadge($panel, toolId, status);

                if (status === 'completed') {
                    const curDia = Object.assign({}, DiademaPanel._getViewModel(view).get('diadema') || {});
                    curDia[toolId] = Object.assign({}, curDia[toolId] || {}, { status, results });
                    DiademaPanel._getViewModel(view).set('diadema', curDia);
                    events.trigger('g:alert', {
                        icon: 'ok',
                        text: `${tool.label} completed!`,
                        type: 'success',
                        timeout: 4000,
                    });
                    DiademaPanel._updateRunButtonState(view, $panel);

                } else if (status === 'cancelled') {
                    events.trigger('g:alert', {
                        icon: 'attention',
                        text: `${tool.label} cancelled.`,
                        type: 'warning',
                        timeout: 4000,
                    });
                    const curDia = Object.assign({}, DiademaPanel._getViewModel(view).get('diadema') || {});
                    curDia[toolId] = Object.assign({}, curDia[toolId] || {}, { status: 'cancelled' });
                    DiademaPanel._getViewModel(view).set('diadema', curDia);
                    DiademaPanel._updateRunButtonState(view, $panel);

                } else if (status === 'error') {
                    const errMsg = toolData.error?.message || '';
                    events.trigger('g:alert', {
                        icon: 'cancel',
                        text: `${tool.label} failed${errMsg ? ': ' + errMsg : ''}`,
                        type: 'danger',
                        timeout: 6000,
                    });
                    const curDia = Object.assign({}, DiademaPanel._getViewModel(view).get('diadema') || {});
                    curDia[toolId] = Object.assign({}, curDia[toolId] || {}, { status: 'error' });
                    DiademaPanel._getViewModel(view).set('diadema', curDia);
                    DiademaPanel._updateRunButtonState(view, $panel);

                } else if (pollCount < maxPolls) {
                    // queued -> running: il pulsante segue lo stato
                    const curDia = Object.assign({}, DiademaPanel._getViewModel(view).get('diadema') || {});
                    if (status && curDia[toolId]?.status !== status) {
                        curDia[toolId] = Object.assign({}, curDia[toolId] || {}, { status });
                        DiademaPanel._getViewModel(view).set('diadema', curDia);
                        DiademaPanel._updateRunButtonState(view, $panel);
                    }
                    if (status === 'queued' && toolData.job_id) {
                        // il motivo sta nel job: lo legge solo chi l'ha lanciato o un admin, per gli altri niente
                        restRequest({ method: 'GET', url: `job/${toolData.job_id}`, error: null }).done((job) => {
                            $panel.data(`queue-note-${toolId}`, job.progress?.message || '');
                            DiademaPanel._updateRunButtonState(view, $panel);
                        });
                    }
                    setTimeout(check, intervalMs);

                } else {
                    events.trigger('g:alert', {
                        icon: 'attention',
                        text: `${tool.label}: polling timed out. Check the Jobs panel.`,
                        type: 'warning',
                        timeout: 8000,
                    });
                    DiademaPanel._updateRunButtonState(view, $panel);
                }
            });
        };

        setTimeout(check, intervalMs);
    },

    // ── Badge di stato per ogni tool ──────────────────────────────────────────

    _refreshBadges(view) {
        const $panel = view.$('.g-diadema-panel');
        if (!$panel.length) return;
        const mode  = $panel.data('diadema-mode') || 'item';
        const model = DiademaPanel._getViewModel(view);
        TOOLS.forEach(tool => {
            const { status } = DiademaPanel._getToolMetaFromModel(model, tool, mode);
            DiademaPanel._setBadge($panel, tool.id, status || null);
        });
    },

    _setBadge($panel, toolId, status) {
        const tool = TOOLS.find(t => t.id === toolId);
        $panel.find(`.g-diadema-tool-item[data-tool-id="${toolId}"]`).toggle(!(tool && tool.unavailable) || !!status);
        const $badge = $panel.find(`.g-diadema-tool-badge[data-tool="${toolId}"]`);
        if (!status) {
            $badge.html('');
            refreshSummary($panel);
            return;
        }
        const info = STATUS_CLASSES[status];
        if (info) {
            $badge.html(`<span class="label label-${info.cls}" style="font-size: 11px;">${info.text}</span>`);
        } else {
            $badge.html(statusFallbackBadgeHtml(status));
        }
        refreshSummary($panel);
    },
};

export default DiademaPanel;
