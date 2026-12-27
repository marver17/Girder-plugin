// fetch e localStorage finti, condivisi dai test
export function fakeStorage() {
    const data = new Map();
    Object.defineProperty(globalThis, 'localStorage', {
        configurable: true,
        value: {
            getItem: (k) => data.get(k) ?? null,
            setItem: (k, v) => data.set(k, String(v)),
            removeItem: (k) => data.delete(k),
            key: (i) => [...data.keys()][i] ?? null,
            get length() {
                return data.size;
            },
        },
    });
    return globalThis.localStorage;
}

export function fakeFetch(...replies) {
    const calls = [];
    globalThis.fetch = async (url, init) => {
        calls.push({ url, ...init });
        const reply = replies.length > 1 ? replies.shift() : replies[0];
        if (reply instanceof Error) throw reply;
        const [status, body, type = 'application/json'] = reply;
        return new Response(typeof body === 'string' && type !== 'application/json' ? body : JSON.stringify(body), {
            status, headers: { 'Content-Type': type },
        });
    };
    return calls;
}
