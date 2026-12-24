/** Selettore di soggetto/sessione: ricerca, precedente/successivo (tasti P e N) nell'ordine delle cartelle. */
import $ from 'jquery';
import View from '@girder/core/views/View';

import { neighbourSubject, sessionNames, subjectFolder, subjectSearch } from '../models/layerSources';
import { shortcutKey } from '../utils/layers';
import SubjectPickerTemplate from '../templates/subjectPicker.pug';

const MAX_MATCHES = 50;

const SubjectPicker = View.extend({
    events: {
        // il testo selezionato si sostituisce digitando: l'elenco non resta filtrato sul soggetto attuale
        'focus .g-subject': function (e) {
            e.currentTarget.select();
        },
        // si cambia soggetto solo con Invio o scegliendo dall'elenco, mai uscendo dal campo
        'input .g-subject': function (e) {
            const { value } = e.currentTarget;
            const type = e.originalEvent?.inputType;
            const picked = (!type || type === 'insertReplacementText')
                && this.$('datalist option').toArray().some((o) => o.value === value);
            if (picked) {
                this._choose(value);
            } else {
                this._suggest(value);
            }
        },
        'submit .g-subject-form': function (e) {
            e.preventDefault();
            this._choose(this.$('.g-subject').val().trim());
        },
        'change .g-session': function (e) {
            this._run(async () => ({ sub: this.current.sub, ses: e.currentTarget.value }));
        },
        'click .g-prev': function () {
            this._step(-1);
        },
        'click .g-next': function () {
            this._step(1);
        },
    },

    // keys: P/N per il soggetto precedente/successivo; i pannelli della vista affiancata ne hanno piu' d'uno, senza
    initialize: function ({ root, current, onSelect, keys = true }) {
        this.root = root;
        this.current = current;
        this.onSelect = onSelect;
        this.search = subjectSearch(root);
        this.sessions = [];
        this._keys = keys ? (e) => {
            const delta = { p: -1, n: 1 }[shortcutKey(e)];
            if (delta && !$('.modal.in').length) {
                this._step(delta);
            }
        } : null;
        if (this._keys) {
            // in cattura: sul canvas il viewer ferma la propagazione dei tasti
            document.addEventListener('keydown', this._keys, true);
        }
        this.render();
    },

    render: function () {
        this.$el.html(SubjectPickerTemplate({ sub: this.current.sub }));
        this._loaded = this._loadSessions();
        return this;
    },

    _loadSessions: async function () {
        try {
            this.folder = await subjectFolder(this.root, this.current.sub);
            this.sessions = this.folder ? await sessionNames(this.folder) : [];
        } catch (e) {
            this.folder = null;
        }
        if (this._destroyed) {
            return;
        }
        const $select = this.$('.g-session').empty().toggle(this.sessions.length > 0);
        for (const ses of this.sessions) {
            $('<option>').val(ses).text(ses).appendTo($select);
        }
        $select.val(this.current.ses);
    },

    _suggest: async function (text) {
        const request = this._request = (this._request || 0) + 1;
        const stale = () => this._destroyed || request !== this._request;
        try {
            const names = await this.search(text, MAX_MATCHES, stale);
            if (stale()) {
                return;
            }
            this.$('datalist').empty().append(names.map((n) => $('<option>').val(n)));
            this._message(names.length ? '' : 'No matching subject.');
        } catch (e) {
            if (!stale()) {
                this._message('Could not list the subjects.');
            }
        }
    },

    /** Cambia soggetto solo se il testo e' un'etichetta esistente, mantenendo la sessione se c'e'. */
    _choose: function (sub) {
        if (!sub || sub === this.current.sub) {
            return;
        }
        if (!/^sub-[A-Za-z0-9]+$/.test(sub)) {
            this._request = (this._request || 0) + 1; // i suggerimenti ancora in volo non coprono il messaggio
            this._message('No such subject.');
            return;
        }
        this._run(async () => {
            const folder = await subjectFolder(this.root, sub);
            if (!folder) {
                return null;
            }
            const sessions = await sessionNames(folder);
            return { sub, ses: sessions.includes(this.current.ses) ? this.current.ses : sessions[0] || null };
        });
    },

    /** Sequenza: le sessioni del soggetto, poi il soggetto vicino (prima o ultima sessione). */
    _step: function (delta) {
        this._run(async () => {
            await this._loaded;
            if (!this.folder) {
                return 'This subject has no folder in the raw data.';
            }
            const index = this.sessions.indexOf(this.current.ses);
            const ses = index >= 0 && this.sessions[index + delta];
            if (ses) {
                return { sub: this.current.sub, ses };
            }
            const folder = await neighbourSubject(this.root, this.folder, delta);
            if (!folder) {
                return delta < 0 ? 'First subject' : 'Last subject';
            }
            const sessions = await sessionNames(folder);
            return { sub: folder.name, ses: sessions[delta > 0 ? 0 : sessions.length - 1] || null };
        });
    },

    /** Un cambio alla volta. */
    _run: async function (findTarget) {
        if (this._busy) {
            return;
        }
        this._busy = true;
        this._message('Loading…');
        try {
            const target = await findTarget();
            if (this._destroyed) {
                return;
            }
            if (target && typeof target === 'object') { // una stringa e' il messaggio (e ha un metodo `sub`)
                this._message('');
                await this.onSelect(target);
            } else {
                this._message(target || 'No such subject.');
            }
        } catch (e) {
            if (!this._destroyed) {
                this._message('Could not change subject.');
            }
        } finally {
            this._busy = false;
        }
    },

    _message: function (text) {
        if (!this._destroyed) {
            this.$('.g-subject-status').text(text);
        }
    },

    destroy: function () {
        this._destroyed = true;
        if (this._keys) {
            document.removeEventListener('keydown', this._keys, true);
        }
        View.prototype.destroy.apply(this, arguments);
    },
});

export default SubjectPicker;
