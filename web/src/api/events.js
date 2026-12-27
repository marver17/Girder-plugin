// Sostituisce `@girder/core/events` per i moduli condivisi e per l'app: solo on, off e trigger.
const handlers = new Map();

export default {
    on(name, fn) {
        if (!handlers.has(name)) handlers.set(name, new Set());
        handlers.get(name).add(fn);
    },
    off(name, fn) {
        handlers.get(name)?.delete(fn);
    },
    trigger(name, ...args) {
        handlers.get(name)?.forEach((fn) => fn(...args));
    },
};
