import adapter from '@sveltejs/adapter-node';
import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';

export default defineConfig({
    plugins: [
        tailwindcss(),
        sveltekit({
            compilerOptions: { runes: true },
            adapter: adapter(),
            csp: {
                mode: 'nonce',
                directives: {
                    'default-src': ['none'],
                    'script-src': ['self'],
                    'style-src': ['self'],
                    // Components position things with style attributes; these cannot load anything.
                    'style-src-attr': ['unsafe-inline'],
                    'img-src': ['self', 'data:'],
                    'font-src': ['self'],
                    // Voice messages are decoded once for the waveform and played from memory.
                    'media-src': ['self', 'blob:'],
                    'connect-src': ['self'],
                    'manifest-src': ['self'],
                    'base-uri': ['none'],
                    'form-action': ['self'],
                    'frame-ancestors': ['none'],
                    'object-src': ['none'],
                },
            },
        }),
    ],
    build: {
        // Files as files: the content security policy does not allow fonts in data URLs.
        assetsInlineLimit: 0,
        rolldownOptions: { external: [/^bun(:|$)/] },
    },
    ssr: { external: ['sharp'] },
});
