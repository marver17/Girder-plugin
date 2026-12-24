/**
 * Selettore di soggetto/sessione: ricerca, precedente/successivo (tasti P e N) nell'ordine delle cartelle.
 * `onSelect(target, {skipped})` ritorna false se il bersaglio non va bene (es. senza i volumi mostrati): P/N allora
 * passa al successivo e conta quelli saltati; scelto a mano, il selettore lo dice.
 */
import $ from 'jquery';
import View from '@girder/core/views/View';

import { neighbourSubject, sessionNames, subjectFolder, subjectSearch } from '../models/layerSources';
import { firstAccepted, shortcutKey } from '../utils/layers';
import SubjectPickerTemplate from '../templates/subjectPicker.pug';

const MAX_MATCHES = 50;
// shortcut: ogni candidato costa una scansione della sessione; oltre questo numero P/N si ferma con un messaggio
const MAX_SKIP = 50;

const noneMessage = (target) => `${[target.sub, target.ses].filter(Boolean).join(' ')} has none of the displayed volumes.`;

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
            const target = { sub: this.current.sub, ses: e.currentTarget.value };
            this._scan = null;
            this._run(async () => this._taken(target, await this.onSelect(target, { skipped: 0 })));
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

    /** Il selettore segue un soggetto e una sessione scelti altrove (dal dialogo): campo e sessioni si ricaricano. */
    setCurrent: function (target) {
        this.current = target;
        this._scan = null;
        this.$('.g-subject').val(target.sub);
        this._loaded = this._loadSessions();
    },

    _loadSessions: async function () {
        const load = this._load = (this._load || 0) + 1;
        let folder = null;
        let sessions = [];
        try {
            folder = await subjectFolder(this.root, this.current.sub);
            sessions = folder ? await sessionNames(folder) : [];
        } catch (e) {
            folder = null;
            sessions = [];
        }
        // una richiesta piu' vecchia (il soggetto e' gia' cambiato) non sovrascrive le sessioni
        if (this._destroyed || load !== this._load) {
            return;
        }
        this.folder = folder;
        this.sessions = sessions;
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
        this._scan = null;
        this._run(async () => {
            const folder = await subjectFolder(this.root, sub);
            if (!folder) {
                return 'No such subject.';
            }
            const sessions = await sessionNames(folder);
            const target = { sub, ses: sessions.includes(this.current.ses) ? this.current.ses : sessions[0] || null };
            return this._taken(target, await this.onSelect(target, { skipped: 0 }));
        });
    },

    /** Messaggio se il bersaglio e' stato rifiutato (false), altrimenti nessuno. */
    _taken: function (target, result) {
        return result === false ? noneMessage(target) : null;
    },

    /** Candidati in ordine: le altre sessioni del soggetto, poi i soggetti vicini (prima o ultima sessione). */
    async *_targets(delta) {
        const index = this.sessions.indexOf(this.current.ses);
        if (index >= 0) {
            for (let i = index + delta; i >= 0 && i < this.sessions.length; i += delta) {
                yield { sub: this.current.sub, ses: this.sessions[i] };
            }
        }
        let folder = this.folder;
        for (;;) {
            folder = await neighbourSubject(this.root, folder, delta);
            if (!folder) {
                return;
            }
            const sessions = await sessionNames(folder);
            yield { sub: folder.name, ses: sessions[delta > 0 ? 0 : sessions.length - 1] || null };
        }
    },

    /**
     * Il primo candidato che il viewer accetta. La scansione riprende dall'ultimo candidato guardato (dopo il limite
     * si preme ancora); un secondo tasto mentre si cerca la annulla.
     */
    _step: function (delta) {
        if (this._scanning) {
            this._scanning.cancelled = true;
            return;
        }
        this._run(async () => {
            await this._loaded;
            if (!this.folder) {
                return 'This subject has no folder in the raw data.';
            }
            if (!this._scan || this._scan.delta !== delta) {
                this._scan = { delta, count: 0, targets: this._targets(delta) };
            }
            const scan = this._scan;
            const progress = { skipped: 0, cancelled: false };
            this._scanning = progress;
            let found;
            try {
                found = await firstAccepted(scan.targets, (t, skipped) => {
                    scan.count += 1;
                    if (skipped) {
                        this._message(`Checked ${skipped} subjects or sessions without the displayed volumes… (press P or N again to cancel)`);
                    }
                    return this.onSelect(t, { skipped });
                }, MAX_SKIP, progress);
            } finally {
                this._scanning = null;
            }
            if (this._destroyed || found.cancelled) {
                this._scan = null;
                return this._destroyed ? null : 'Search cancelled.';
            }
            if (found.target) {
                this._scan = null;
                return null;
            }
            if (found.capped) {
                return `Stopped after ${MAX_SKIP} subjects or sessions with none of the displayed volumes: press P or N to continue.`;
            }
            this._scan = null;
            if (!scan.count) {
                return delta < 0 ? 'First subject' : 'Last subject';
            }
            return 'No other subject or session has the displayed volumes.';
        });
    },

    /** Un cambio alla volta. `task` ritorna il messaggio da mostrare (o null). */
    _run: async function (task) {
        if (this._busy) {
            return;
        }
        this._busy = true;
        this._message('Loading…');
        try {
            const message = await task();
            if (!this._destroyed) {
                this._message(message || '');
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
        if (this._scanning) {
            this._scanning.cancelled = true;
        }
        if (this._keys) {
            document.removeEventListener('keydown', this._keys, true);
        }
        View.prototype.destroy.apply(this, arguments);
    },
});

export default SubjectPicker;
