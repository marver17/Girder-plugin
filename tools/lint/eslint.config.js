// Solo regole che trovano bug (nomi non definiti, variabili inutilizzate), niente stile: #51 del piano.
import globals from "globals";
import vue from "eslint-plugin-vue";

const roots = ["bids_hive/girder_bids_hive", "nifti_viewer/girder_nifti_viewer", "bids_import/girder_bids_import"]
    .map((r) => `${r}/web_client`)
    .concat("web");

export default [
    {ignores: ["**/node_modules/**", "**/dist/**", "**/*.ts"]},
    // i commenti eslint-disable per no-alert vengono da una configurazione precedente: non sono errori
    {linterOptions: {reportUnusedDisableDirectives: "off"}},
    {
        files: roots.map((r) => `${r}/**/*.js`),
        languageOptions: {
            ecmaVersion: "latest",
            sourceType: "module",
            // girder: oggetto globale del client di Girder 5
            globals: {...globals.browser, girder: "readonly"},
        },
        rules: {
            "no-undef": "error",
            "no-unused-vars": ["error", {args: "none", caughtErrors: "none", varsIgnorePattern: "^_"}],
        },
    },
    // i .vue dell'app: solo le regole essenziali del plugin (errori di template), niente stile
    ...vue.configs["flat/essential"].map((c) => ({...c, files: ["web/src/**/*.vue"]})),
    {
        files: ["web/src/**/*.vue"],
        languageOptions: {ecmaVersion: "latest", sourceType: "module", globals: {...globals.browser}},
        rules: {"no-undef": "error", "no-unused-vars": ["error", {args: "none", caughtErrors: "none", varsIgnorePattern: "^_"}]},
    },
    {files: roots.map((r) => `${r}/test/**/*.js`), languageOptions: {globals: {...globals.node}}},
    {files: roots.map((r) => `${r}/vite.config.js`), languageOptions: {globals: {...globals.node}}},
];
