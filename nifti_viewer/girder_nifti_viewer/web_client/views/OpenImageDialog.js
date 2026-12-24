/**
 * Dialogo "Open image": soggetto e sessione (il selettore del viewer), filtro e l'elenco delle immagini con il loro
 * tipo. Due azioni: "New panel" e "Overlay". Il dialogo non cambia nulla: passa l'item scelto a
 * `onOpen(azione, itemId)` ("new" | "overlay") e si chiude. Usa il contenitore modale del core (#g-dialog-container).
 */
import $ from 'jquery';
import View from '@girder/core/views/View';

import { sessionCandidates } from '../models/layerSources';
import { KINDS, segmentationKind } from '../utils/layers';
import SubjectPicker from './SubjectPicker';
import OpenImageTemplate from '../templates/openImage.pug';

const OpenImageDialog = View.extend({
    events: {
        'click .g-open-new': function () {
            this._pick('new');
        },
        'click .g-open-overlay': function () {
            this._pick('overlay');
        },
        'change .g-open-list': function () {
            this._update();
        },
        // Invio sull'elenco: l'azione predefinita, cioe' "New panel" se e' possibile
        'keydown .g-open-list': function (e) {
            if (e.key === 'Enter') {
                e.preventDefault();
                this._pick(this._newReason() ? 'overlay' : 'new');
            }
        },
        'input .g-open-search': function () {
            this._renderList();
            this._update();
        },
    },

    /**
     * `dataset` (come da findCandidates: root e derivatives) serve a cambiare soggetto; senza, si mostrano solo
     * `candidates`. `loaded` sono gli id gia' aperti (non si ripropongono). `overlayBlocked` e `newBlocked` sono
     * il motivo per cui l'azione non si puo' fare, o null. `newImagesOnly`: la vista affiancata mostra solo immagini.
     */
    initialize: function ({
        dataset, current, candidates, loaded, overlayLabel, overlayBlocked, newBlocked, newImagesOnly = false, onOpen,
    }) {
        this.dataset = dataset || null;
        this.current = current;
        this._list = candidates || [];
        this.loaded = new Set(loaded);
        this.overlayLabel = overlayLabel;
        this.overlayBlocked = overlayBlocked;
        this.newBlocked = newBlocked;
        this.newImagesOnly = newImagesOnly;
        this.onOpen = onOpen;
    },

    render: function () {
        this.$el.html(OpenImageTemplate({ overlayLabel: this.overlayLabel })).girderModal(this);
        // il contenitore e' il modale del core: alla chiusura si svuota (View.destroy) e si scollegano gli eventi
        this.$el.one('hidden.bs.modal', () => this.destroy());
        if (this.dataset && this.current.sub) {
            this.picker = new SubjectPicker({
                el: this.$('.g-open-picker'),
                root: this.dataset.root,
                current: this.current,
                keys: false, // P/N restano nel viewer: qui il soggetto si sceglie e basta
                parentView: this,
                onSelect: (target) => this._show(target),
            });
        } else {
            this.$('.g-open-picker').append($('<p class="text-muted">').text('Subject and session are shown only for BIDS datasets.'));
        }
        this._renderList();
        this._update();
        return this;
    },

    /**
     * Soggetto o sessione cambiati nel selettore: il selettore segue, l'elenco si svuota subito e si ricarica.
     * Una risposta piu' vecchia (un altro cambio e' gia' partito) non sovrascrive nulla.
     */
    _show: async function (target) {
        this.current = target;
        this.picker?.setCurrent(target);
        const request = this._request = (this._request || 0) + 1;
        this._list = [];
        this._renderList();
        this.$('.g-open-count').text('Loading…');
        this._update();
        try {
            const { candidates } = await sessionCandidates(this.dataset, target.sub, target.ses);
            if (this._destroyed || request !== this._request) {
                return;
            }
            this._list = candidates;
        } catch {
            if (this._destroyed || request !== this._request) {
                return;
            }
            this._list = [];
            this.$('.g-open-count').text('Could not list the images of this session.');
            this._update();
            return;
        }
        this._renderList();
        this._update();
    },

    /** Elenco raggruppato per cartella, con il tipo di ogni immagine; la selezione resta se c'e' ancora. */
    _renderList: function () {
        const $select = this.$('.g-open-list');
        const previous = $select.val();
        const query = this.$('.g-open-search').val().trim().toLowerCase();
        const shown = this._list.filter((c) => !this.loaded.has(c.id)
            && (!query || `${c.path}/${c.name}`.toLowerCase().includes(query)));
        $select.empty();
        const groups = new Map();
        for (const c of shown) {
            if (!groups.has(c.path)) {
                groups.set(c.path, $('<optgroup>').attr('label', c.path).appendTo($select));
            }
            $('<option>').val(c.id).text(`${c.name} — ${KINDS[segmentationKind(c.name)]}`).appendTo(groups.get(c.path));
        }
        if (previous && shown.some((c) => c.id === previous)) {
            $select.val(previous);
        }
        let count = `${shown.length} ${shown.length === 1 ? 'image' : 'images'}`;
        if (!shown.length) {
            count = query ? 'No image matches the filter.' : 'No other image in this session.';
        }
        this.$('.g-open-count').text(count);
    },

    /** L'immagine scelta nell'elenco (o null). */
    _picked: function () {
        const id = this.$('.g-open-list').val();
        return this._list.find((c) => c.id === id) || null;
    },

    /** Perche' "New panel" non si puo' fare con la scelta attuale, o null. */
    _newReason: function () {
        if (this.newBlocked) {
            return this.newBlocked;
        }
        const picked = this._picked();
        if (this.newImagesOnly && picked && segmentationKind(picked.name) !== 'image') {
            return 'Side by side shows images only: choose an image, or overlay it.';
        }
        return null;
    },

    /** Pulsanti attivi solo con un'immagine scelta e l'azione possibile; il motivo, se c'e', in chiaro. */
    _update: function () {
        const picked = !!this.$('.g-open-list').val();
        const newReason = this._newReason();
        this.$('.g-open-overlay').prop('disabled', !picked || !!this.overlayBlocked);
        this.$('.g-open-new').prop('disabled', !picked || !!newReason);
        const reasons = [
            newReason && `New panel: ${newReason}`,
            this.overlayBlocked && `Overlay: ${this.overlayBlocked}`,
        ].filter(Boolean);
        this.$('.g-open-status').text(reasons.join(' '));
    },

    /** Chiude il dialogo e passa l'immagine scelta a chi ha aperto. */
    _pick: function (action) {
        const itemId = this.$('.g-open-list').val();
        const button = action === 'new' ? '.g-open-new' : '.g-open-overlay';
        if (!itemId || this.$(button).prop('disabled')) {
            return;
        }
        this.$el.modal('hide');
        this.onOpen(action, itemId);
    },

    destroy: function () {
        if (this._destroyed) {
            return;
        }
        this._destroyed = true;
        View.prototype.destroy.apply(this, arguments);
    },
});

export default OpenImageDialog;
