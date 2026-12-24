import js from '@eslint/js';
import prettier from 'eslint-config-prettier';
import svelte from 'eslint-plugin-svelte';
import globals from 'globals';
import ts from 'typescript-eslint';

export default ts.config(
    { ignores: ['.svelte-kit/', 'build/', 'test-results/', 'playwright-report/'] },
    js.configs.recommended,
    ts.configs.strict,
    svelte.configs.recommended,
    prettier,
    svelte.configs.prettier,
    {
        languageOptions: { globals: { ...globals.browser, ...globals.node, Bun: 'readonly' } },
        rules: {
            'no-undef': 'off', // TypeScript does this better
            // Used after a check that TypeScript cannot follow, mostly array access.
            '@typescript-eslint/no-non-null-assertion': 'off',
            '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_' }],
            // User content must never become HTML.
            'svelte/no-at-html-tags': 'error',
            // The app always lives at the root of its host, so plain paths are fine.
            'svelte/no-navigation-without-resolve': 'off',
        },
    },
    {
        files: ['**/*.svelte', '**/*.svelte.ts'],
        languageOptions: { parserOptions: { parser: ts.parser } },
    },
);
