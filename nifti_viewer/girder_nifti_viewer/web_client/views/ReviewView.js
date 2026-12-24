import $ from 'jquery';
import events from '@girder/core/events';
import router from '@girder/core/router';

import LayerView from './LayerView';
import { loadLayer } from '../models/layerSources';
import { loadFailedText, shortcutKey } from '../utils/layers';
import {
    DEFAULT_REASONS, NOTE_MAX, canResave, firstToReview, bottomUpLayers, caseLabel, caseNeighbour, errorMessage, isDirty, isRevisionConflict,
    judgeBlock, layerStatuses, reviewAction, reviewRoute, validateOutcome,
} from '../utils/review';
import ReviewPanelTemplate from '../templates/reviewPanel.pug';
import '../stylesheets/review.styl';

const ROLE_LABELS = { base: 'Base', overlay: 'Overlay', labels: 'Labels' };
const OUTCOME_LABELS = { pass: 'Pass', fail: 'Fail', review: 'Review' };

// bozze di casi ricaricati dopo un conflitto (file cambiati): la nota e i motivi non si perdono. Solo in memoria.
const keptDrafts = new Map();
const caseKey = (setId, caseId) => `${setId}/${caseId}`;

/**
 * Sorgente dei casi registrata da bids_hive su NiftiWidgetRegistry (vedi main.js). Il viewer non fa REST verso
 * bids_hive: senza sorgente la vista lo dice.
 */
function reviewSource() {
    return window.GirderPlugins?.NiftiWidgetRegistry?.getReviewSource() ?? null;
}

/** Strato dal caso: contorno e opacita' sono le impostazioni del caso; i campi assenti restano i default. */
function savedState(layer) {
    const saved = {};
    if (typeof layer.contour === 'boolean') {
        saved.outline = layer.contour;
    }
    if (Number.isFinite(layer.opacity)) {
        saved.opacity = layer.opacity;
    }
    return saved;
}

/**
 * Revisione di un caso QC: il viewer a strati con il pannello esiti. Stesso viewer di LayerView, ma i caricamenti
 * vengono dal caso, niente URL, selettore soggetti, apertura di altre immagini o vista affiancata.
 */
const ReviewView = LayerView.extend({
    events: {
        ...LayerView.prototype.events,
        'click .g-review-outcome': function (e) {
            this._judge(e.currentTarget.dataset.outcome);
        },
        'click .g-review-prev': function () {
            this._go(-1);
        },
        'click .g-review-next': function () {
            this._go(1);
        },
        'click .g-review-flip': function () {
            this._flicker();
        },
        'change .g-review-reason': function (e) {
            const { value, checked } = e.currentTarget;
            const reasons = new Set(this.draft.reasons);
            if (checked) {
                reasons.add(value);
            } else {
                reasons.delete(value);
            }
            this.draft.reasons = [...reasons];
            this._renderReview();
        },
        'click .g-review-save': function () {
            this._resave();
        },
        'keydown .g-review-note': function (e) {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                e.preventDefault();
                this._resave();
            }
        },
        'input .g-review-note': function (e) {
            this.draft.note = e.currentTarget.value;
            this._renderReview();
        },
    },

    initialize: function (settings) {
        this.setId = settings.setId || '';
        this.caseId = settings.caseId || '';
        this.queue = []; // casi leggibili, con l'esito dell'utente: la navigazione va per id
        this.caseData = null;
        this.reasonList = DEFAULT_REASONS;
        this.saved = null; // ultimo esito salvato di questo caso ({outcome, reasons, note, stale?})
        // motivi e nota come sono nel pannello; dopo un ricaricamento riprendono quelli di prima
        const key = caseKey(this.setId, this.caseId);
        this.draft = keptDrafts.get(key) ?? { reasons: [], note: '' };
        this.draftKept = keptDrafts.has(key);
        keptDrafts.delete(key);
        this.conflict = false; // i file del caso sono cambiati dopo l'apertura: si offre di ricaricarlo
        this.statuses = []; // strati del caso: {name, role, optional, loaded, error}
        this.saving = false;
        this.error = '';
        this._flickerOff = false;
        // LayerView fa il render (e quindi _open) dal suo initialize: nessun item, nessuna vista da ripristinare
        LayerView.prototype.initialize.call(this, {
            itemIds: [],
            viewState: { view: null, at: null, layers: [], surfaces: undefined },
        });
    },

    render: function () {
        LayerView.prototype.render.call(this);
        // trascinare un file sul canvas non deve sostituire l'immagine del caso
        this.nv.opts.dragAndDropEnabled = false;
        this.$('.g-nifti-layers').addClass('g-review-mode');
        this.$('.g-nifti-layers-panel').prepend(ReviewPanelTemplate());
        this.$('.g-review-note').attr('maxlength', NOTE_MAX).val(this.draft.note);
        this.$('.g-review-reload').on('click', () => this._reloadCase());
        this._renderCase();
        this._renderReview();
        return this;
    },

    /** Carica coda, caso e strati; l'esito si sblocca solo quando tutti gli obbligatori ci sono. */
    _open: async function () {
        if (!this.setId) {
            this._fail('No case selected: open a case from a QC set.');
            return;
        }
        const source = reviewSource();
        if (!source) {
            this._fail('No review source is registered on this page: open the review from a BIDS Hive QC set.');
            return;
        }
        if (!this.caseId) {
            // link col solo insieme: si apre il primo caso da fare
            let first;
            try {
                first = firstToReview(await source.cases(this.setId));
            } catch (e) {
                if (!this._destroyed) {
                    this._fail(errorMessage(e));
                }
                return;
            }
            if (!this._destroyed) {
                if (first) {
                    router.navigate(reviewRoute(this.setId, first.id), { trigger: true, replace: true });
                } else {
                    this._fail('This QC set has no case you can read.');
                }
            }
            return;
        }
        this._status('Loading…');
        this._setCanvasText('Loading…');
        let queue;
        let data;
        try {
            [queue, data] = await Promise.all([source.cases(this.setId), source.case(this.setId, this.caseId)]);
        } catch (e) {
            if (!this._destroyed) {
                this._fail(errorMessage(e));
            }
            return;
        }
        if (this._destroyed) {
            return;
        }
        this.queue = queue;
        this.caseData = data;
        this.reasonList = Array.isArray(data.reasons) && data.reasons.length ? data.reasons : DEFAULT_REASONS;
        this.saved = data.myOutcome ?? null;
        if (!this.draftKept) {
            this.draft = { reasons: [...(this.saved?.reasons ?? [])], note: this.saved?.note ?? '' };
        }
        this.$('.g-review-note').val(this.draft.note);
        this._renderCase();

        const bottomUp = bottomUpLayers(data.layers);
        if (!bottomUp) {
            this._fail('This case has no base image.');
            return;
        }
        // scaricati in parallelo; un errore resta nell'elenco, non blocca gli altri strati. La revisione entra nella
        // chiave della cache: un file riscritto non torna vecchio dopo il ricaricamento
        const results = await Promise.all(bottomUp.map((layer) => loadLayer(layer.itemId, data.revision).then(
            (entry) => ({ layer, entry, error: null }),
            (error) => ({ layer, entry: null, error }),
        )));
        if (this._destroyed) {
            return;
        }
        const errors = new Map(results.filter((r) => r.error).map((r) => [r.layer.itemId, loadFailedText(r.error)]));
        // la base entra per prima, da sola: se NiiVue non la accetta, gli overlay non si caricano sopra una griglia sbagliata
        const [base] = results;
        if (base.entry && this._insert([[base.entry, savedState(base.layer)]]) === 1) {
            const rest = results.slice(1).filter((r) => r.entry).map((r) => [r.entry, savedState(r.layer)]);
            this._insert(rest);
        }
        const loadedIds = new Set(this.layers.map((l) => l.id)); // quelli entrati davvero, non quelli scaricati
        this.statuses = layerStatuses(bottomUp, loadedIds, errors);
        if (!loadedIds.has(base.layer.itemId)) {
            this._setCanvasText(errors.get(base.layer.itemId) ?? 'The base image could not be shown.');
        }
        if (this._block() === null) {
            this.error = '';
        }
        const missing = this.statuses.filter((s) => !s.loaded).map((s) => s.name);
        const surfaces = data.layers.some((l) => l.role === 'surface') ? ' Surfaces are not shown in review yet.' : '';
        this._status(missing.length ? `Not loaded: ${missing.join(', ')}.${surfaces}` : surfaces.trim());
        this._renderReview();
    },

    /** Ferma il caricamento e dice perche' (niente caso, sorgente assente, errore del server). */
    _fail: function (text) {
        this.statuses = [];
        this._status(text);
        this._setCanvasText(text);
        this._renderReview();
    },

    /** Dati del caso nel pannello: sub/ses solo se il server li dà (leggibili), motivi del caso. */
    _renderCase: function () {
        const data = this.caseData;
        const ids = data ? [data.sub, data.ses].filter(Boolean).join(' ') : '';
        const unit = data?.unit ? `${ids ? ' · ' : ''}Unit: ${data.unit}` : '';
        this.$('.g-review-ids').text(ids + unit).toggle(!!(ids || unit));
        // esiti degli altri valutatori: solo lettura, il server li manda al creatore o a insieme chiuso
        const others = Array.isArray(data?.outcomes) ? data.outcomes : [];
        const $others = this.$('.g-review-others').empty().toggle(others.length > 0);
        others.forEach((o, i) => {
            const reasons = o.reasons?.length ? ` · ${o.reasons.length} reason(s)` : '';
            const stale = o.stale ? ' · stale' : '';
            $('<li>').text(`Rater ${i + 1}: ${OUTCOME_LABELS[o.outcome] || o.outcome}${reasons}${stale}`).appendTo($others);
        });
        const $reasons = this.$('.g-review-reason-list').empty();
        for (const reason of this.reasonList) {
            $('<label class="checkbox-inline">')
                .append($('<input class="g-review-reason" type="checkbox">').val(reason.id))
                .append($('<span>').text(reason.label))
                .appendTo($reasons);
        }
    },

    /** Motivo per cui l'esito e' bloccato adesso (caricamenti, insieme chiuso, obbligatori mancanti), o null. */
    _block: function () {
        return judgeBlock({ caseLoaded: !!this.caseData, setStatus: this.caseData?.setStatus, statuses: this.statuses });
    },

    _canJudge: function () {
        return this._block() === null;
    },

    /** Stato del pannello (posizione, strati, esito, motivi, messaggi): da qui ogni modifica. */
    _renderReview: function () {
        const block = this._block();
        const saved = this.saved;
        this.$('.g-review-position').text(caseLabel(this.queue, this.caseId));
        this.$('.g-review-prev').prop('disabled', !caseNeighbour(this.queue, this.caseId, -1));
        this.$('.g-review-next').prop('disabled', !caseNeighbour(this.queue, this.caseId, 1));

        const $layers = this.$('.g-review-layers').empty();
        for (const s of this.statuses) {
            let state = 'loaded';
            if (!s.loaded) {
                state = s.optional ? 'not loaded (optional)' : `NOT LOADED: ${s.error}`;
            }
            $('<li>')
                .append($('<span class="g-review-role">').text(ROLE_LABELS[s.role] || s.role))
                .append($('<span>').text(s.name))
                .append($('<span class="g-review-state">').text(`· ${state}`))
                .appendTo($layers);
        }

        const flip = this.$('.g-review-flip');
        flip.attr('aria-pressed', String(this._flickerOff));
        this.$('.g-review-lock').text(block ?? '').toggle(!!this.caseData && block !== null);

        this.$('.g-review-outcome').each((_, el) => {
            const outcome = el.dataset.outcome;
            const pressed = saved?.outcome === outcome;
            $(el).prop('disabled', block !== null || this.saving)
                .toggleClass('active', pressed)
                .attr('aria-pressed', String(pressed));
        });
        // S2: mentre si salva, nota e motivi sono fermi: il testo scritto non puo' sparire con la risposta
        this.$('.g-review-reason').each((_, el) => {
            $(el).prop('checked', this.draft.reasons.includes(el.value)).prop('disabled', !this.caseData || this.saving);
        });
        // readonly e non disabled: disabled toglie il fuoco e i tasti scritti dopo Ctrl+Invio finirebbero alle scorciatoie
        this.$('.g-review-note').prop('disabled', !this.caseData).prop('readonly', this.saving);
        this.$('.g-review-save').prop('disabled', block !== null || !canResave(this.draft, this.saved, this.saving))
            .attr('title', this.saved ? 'Save the note and reasons with the current outcome' : 'Press 1, 2 or 3 first');

        this.$('.g-review-saved').text(this._savedText());
        this.$('.g-review-error-text').text(this.error);
        this.$('.g-review-error').toggle(!!this.error);
        this.$('.g-review-reload').toggle(this.conflict);
    },

    _savedText: function () {
        if (this.saving) {
            return 'Saving…';
        }
        if (isDirty(this.draft, this.saved)) {
            return this.saved && !this.saved.stale
                ? 'Not saved: reasons or note changed. Press Save (Ctrl+Enter), or 1, 2 or 3.'
                : 'Not saved: press 1, 2 or 3 to record an outcome with this note.';
        }
        if (!this.saved) {
            return 'No outcome yet.';
        }
        const reasons = this.saved.reasons?.length ? ` · ${this.saved.reasons.length} reason(s)` : '';
        const stale = this.saved.stale ? ' · Stale: the files changed after this outcome, review again.' : '';
        return `Saved: ${OUTCOME_LABELS[this.saved.outcome]}${reasons}${stale}`;
    },

    _setError: function (text) {
        this.error = text;
        this._renderReview();
    },

    /** Save: lo stesso esito di prima, con nota e motivi aggiornati (un nuovo esito nello storico). */
    _resave: function () {
        if (canResave(this.draft, this.saved, this.saving)) {
            this._judge(this.saved.outcome);
        }
    },

    /** Esito con 1/2/3 o clic: valida la bozza, salva, e aggiorna il pannello. Nessun salto automatico di caso. */
    _judge: async function (outcome) {
        if (this._destroyed || this.saving) {
            return;
        }
        if (!this._canJudge()) {
            this._setError(this._block());
            return;
        }
        const check = validateOutcome({
            outcome, reasons: this.draft.reasons, note: this.draft.note, revision: this.caseData.revision,
        }, this.reasonList);
        if (check.error) {
            this._setError(check.error);
            return;
        }
        this.saving = true;
        this.error = '';
        this._renderReview();
        try {
            // il server risponde con l'esito salvato (myOutcome)
            const saved = await reviewSource().save(this.setId, this.caseId, check.body);
            if (this._destroyed) {
                return;
            }
            this.saved = saved ?? { ...check.body, stale: false };
            this.draft = { reasons: [...check.body.reasons], note: check.body.note };
        } catch (e) {
            if (!this._destroyed) {
                this.error = errorMessage(e);
                this.conflict = isRevisionConflict(e);
            }
        } finally {
            if (!this._destroyed) {
                this.saving = false;
                this._renderReview();
            }
        }
    },

    /** Ricarica il caso (file cambiati): la vista nuova riprende motivi e nota dalla bozza conservata. */
    _reloadCase: function () {
        if (this._destroyed) {
            return;
        }
        keptDrafts.set(caseKey(this.setId, this.caseId), this.draft);
        // router.navigate non riattiva la rotta sullo stesso URL: si crea la vista direttamente
        events.trigger('g:navigateTo', ReviewView, { setId: this.setId, caseId: this.caseId });
    },

    /** Caso precedente (-1) o successivo (+1): nuova vista sul caso. Con una bozza non salvata si resta. */
    _go: function (delta) {
        if (this._destroyed || this.saving || !this.queue.length) {
            return;
        }
        if (isDirty(this.draft, this.saved)) {
            this._setError('Reasons or note not saved: press Save (Ctrl+Enter), or 1, 2 or 3, first.');
            return;
        }
        const target = caseNeighbour(this.queue, this.caseId, delta);
        if (!target) {
            this._setError(delta > 0 ? 'This is the last case of the set.' : 'This is the first case of the set.');
            return;
        }
        router.navigate(reviewRoute(this.setId, target.id), { trigger: true });
    },

    /** Alterna gli overlay (tutti gli strati tranne la base): visibilita' di prima ripristinata al secondo F. */
    _flicker: function () {
        if (!this.layers.length) {
            return;
        }
        const base = this.layers[this.layers.length - 1];
        this._flickerOff = !this._flickerOff;
        for (const layer of this.layers) {
            if (layer === base) {
                continue;
            }
            if (this._flickerOff) {
                layer.flickerSaved = layer.visible;
                layer.visible = false;
            } else {
                layer.visible = layer.flickerSaved ?? true;
            }
        }
        this._renderList();
        this._refresh();
        this._renderReview();
    },

    /** Tasti della revisione; il resto (c, i, v, frecce...) resta a LayerView. Nei campi di testo non si fa nulla. */
    _shortcut: function (e) {
        const key = shortcutKey(e); // null in un campo, con modificatori o a tasto ripetuto
        if (key === null || $('.modal.in').length) {
            return;
        }
        const action = reviewAction(key);
        if (!action) {
            LayerView.prototype._shortcut.call(this, e);
            return;
        }
        // S3: lo spazio su una casella o un pulsante e' di quel controllo, non un cambio di caso
        if (action === 'next' && ['INPUT', 'BUTTON'].includes(e.target.tagName)) {
            return;
        }
        e.preventDefault();
        if (action === 'next' || action === 'prev') {
            this._go(action === 'next' ? 1 : -1);
        } else if (action === 'flicker') {
            this._flicker();
        } else {
            this._judge(action);
        }
    },

    /** Il pannello resta quello della revisione: niente URL, niente vista affiancata, niente altre immagini. */
    _writeUrl: function () {},
    _addPicker: function () {},
    _switchTo: function () {
        return false;
    },
    _openSideBySide: function () {},
    _openImage: function () {},
    _chooseLut: function () {}, // S6: la LUT non si cambia in revisione (il tasto e' nascosto dal CSS)

    /** Il richiamo "research results, not a diagnosis" resta sempre visibile, anche con sole immagini. */
    _apply: function () {
        LayerView.prototype._apply.call(this);
        this.$('.g-nifti-layers-disclaimer').show();
    },
});

export default ReviewView;
