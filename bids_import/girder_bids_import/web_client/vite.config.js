import { resolve, dirname } from 'path';
import { fileURLToPath } from 'url';
import { defineConfig } from 'vite';

const __dirname = dirname(fileURLToPath(import.meta.url));

export default defineConfig({
    build: {
        sourcemap: !process.env.SKIP_SOURCE_MAPS,
        lib: {
            entry: resolve(__dirname, 'main.js'),
            name: 'GirderBidsImport',
            fileName: 'bids-import',
        },
        rollupOptions: {
            // come negli altri plugin: core, jQuery e Backbone sono quelli globali di Girder
            external: [/^@girder\/.*/, 'jquery'],
            output: {
                globals: (id) => {
                    if (id.startsWith('@girder/core/')) {
                        return `girder.${id.replace('@girder/core/', '').replace(/\//g, '.')}`;
                    }
                    return { '@girder/core': 'girder', jquery: 'girder.$' }[id] || id;
                },
            },
        },
    },
});
