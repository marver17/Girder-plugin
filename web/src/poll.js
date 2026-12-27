/**
 * Rilettura periodica: `load()` risponde true se serve un altro giro. A scheda nascosta aspetta di tornare visibile;
 * con risposte lente si dirada (5 volte la durata, al massimo un minuto). Se `load()` risponde un numero, e' l'attesa
 * minima del prossimo giro (backoff dopo un errore).
 */
import { onBeforeUnmount, onMounted } from 'vue';

export const delayFor = (duration, ms) => Math.min(60000, Math.max(ms, 5 * duration));

export function poller(load, ms = 8000, doc = globalThis.document) {
    let timer = null;
    let alive = true;
    let waiting = false;
    let last = 0;
    async function run() {
        clearTimeout(timer);
        if (!alive) return;
        const start = Date.now();
        const again = await load();
        last = Date.now() - start;
        if (again) later(typeof again === 'number' ? again : 0);
    }
    function later(min = 0) {
        clearTimeout(timer);
        if (alive) {
            timer = setTimeout(() => {
                if (doc?.hidden) waiting = true;
                else run();
            }, Math.max(min, delayFor(last, ms)));
        }
    }
    const visible = () => {
        if (doc.hidden || !waiting) return;
        waiting = false;
        run();
    };
    doc?.addEventListener('visibilitychange', visible);
    function stop() {
        alive = false;
        clearTimeout(timer);
        doc?.removeEventListener('visibilitychange', visible);
    }
    return { run, later, stop };
}

export function usePoll(load, ms) {
    const poll = poller(load, ms);
    onMounted(poll.run);
    onBeforeUnmount(poll.stop);
    return poll.run;
}
