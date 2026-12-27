/** Un'azione alla volta, con l'errore del server e l'esito a parole. */
import { reactive } from 'vue';

import { errorText } from './errors.js';
import { restRequest } from './rest.js';

export const call = (url, data, method = 'GET') => restRequest({ url, data, method, error: null });

export function useTask() {
    const task = reactive({ busy: false, error: '', done: '' });
    task.run = async (action, done = '') => {
        Object.assign(task, { busy: true, error: '', done: '' });
        try {
            await action();
            task.done ||= done; // un esito scritto dall'azione resta
            return true;
        } catch (e) {
            task.error = errorText(e);
            return false;
        } finally {
            task.busy = false;
        }
    };
    return task;
}
