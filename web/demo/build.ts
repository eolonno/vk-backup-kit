import { createHash } from 'node:crypto';
import { cpSync, existsSync, mkdirSync, mkdtempSync, rmSync, symlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { Database } from 'bun:sqlite';
import { rolldown } from 'rolldown';
import { createApp } from '../src/lib/server/app.ts';
import { parseConfig } from '../src/lib/server/config/index.ts';

/**
 * Builds the demo into `dist/`: plain files for any host and any path. `--keep-data` uses the data
 * of the last build again.
 */
const HERE = import.meta.dirname;
const WEB = join(HERE, '..');
const DATA = join(HERE, 'data.local');
const DIST = join(HERE, 'dist');
const PUBLIC = join(DIST, 'demo-data');
/** The sizes that the pages ask for. */
const THUMBS = [320, 640] as const;
/** GitHub Pages allows 1 GB. The demo should stay far below, also for its visitors. */
const MAX_BYTES = 200 * 2 ** 20;

async function buildData(): Promise<void> {
    if (process.argv.includes('--keep-data') && existsSync(join(DATA, 'catalog.sqlite'))) return;
    rmSync(DATA, { recursive: true, force: true });
    const { buildDemo } = await import('./data/build.ts');
    await buildDemo(DATA);
    const app = await createApp(
        parseConfig({
            VKBACKUP_CATALOG: join(DATA, 'catalog.sqlite'),
            VKBACKUP_LOCAL_ROOT: join(DATA, 'backup'),
            VKBACKUP_CACHE_DIR: join(DATA, 'cache'),
            LOG_LEVEL: 'warn',
        }),
    );
    const pictures = app.catalog.db
        .query<{ sha256: string }, []>(
            `SELECT f.sha256 FROM files f JOIN stored s ON s.sha256 = f.sha256
             WHERE f.media_type LIKE 'image/%' ORDER BY f.sha256`,
        )
        .all();
    for (const { sha256 } of pictures)
        await Promise.all(THUMBS.map((size) => app.media.thumbnail(sha256, size)));
    app.catalog.close();
    // One file without a write-ahead log. The cache still has its own open, so this is a copy.
    const dimensions = new Database(join(DATA, 'cache/dimensions.sqlite'));
    dimensions.run('VACUUM INTO ?', [join(DATA, 'dimensions.sqlite')]);
    dimensions.close();
}

/** Builds the web app in a copy, with the components in `app/` instead of its own. */
async function buildApp(copy: string): Promise<void> {
    for (const name of ['src', 'static', 'package.json', 'tsconfig.json', 'vite.config.ts'])
        cpSync(join(WEB, name), join(copy, name), { recursive: true });
    symlinkSync(join(WEB, 'node_modules'), join(copy, 'node_modules'));
    const upload = 'src/lib/components/backup/UploadArchive.svelte';
    if (!existsSync(join(copy, upload))) throw new Error(`${upload} has moved`);
    cpSync(join(HERE, 'app/UploadArchive.svelte'), join(copy, upload));
    await Bun.$`bun run build`.cwd(copy).quiet();
}

function filesIn(folder: string): string[] {
    return [...new Bun.Glob('**/*').scanSync({ cwd: folder, dot: true })].sort();
}

async function pack(from: string, name: string): Promise<void> {
    const data = Bun.gzipSync(await Bun.file(from).bytes(), { level: 9 });
    await Bun.write(join(PUBLIC, `${name}.gz`), data);
}

async function publishData(): Promise<void> {
    await pack(join(DATA, 'catalog.sqlite'), 'catalog.sqlite');
    await pack(join(DATA, 'dimensions.sqlite'), 'dimensions.sqlite');
    const wasm = join(HERE, 'node_modules/@sqlite.org/sqlite-wasm/dist/sqlite3.wasm');
    await pack(wasm, 'sqlite3.wasm');
    const sizes: Record<string, number> = {
        'cache/dimensions.sqlite': Bun.file(join(DATA, 'dimensions.sqlite')).size,
    };
    for (const folder of ['backup', 'cache/thumbs']) {
        cpSync(join(DATA, folder), join(PUBLIC, folder), { recursive: true });
        for (const file of filesIn(join(PUBLIC, folder)))
            sizes[`${folder}/${file}`] = Bun.file(join(PUBLIC, folder, file)).size;
    }
    await Bun.write(join(PUBLIC, 'files.json'), JSON.stringify(sizes));
}

async function startPage(): Promise<string> {
    const part = (name: string) => Bun.file(join(HERE, 'pages', name)).text();
    const [html, css, script] = await Promise.all(
        ['start.html', 'start.css', 'start.js'].map(part),
    );
    return html!.replace('/* start.css */', () => css!).replace('/* start.js */', () => script!);
}

async function buildWorker(server: string): Promise<void> {
    const app = filesIn(join(DIST, '_app'))
        .filter((file) => file !== 'version.json')
        .map((file) => `_app/${file}`);
    const kept = [
        ...app,
        ...['sqlite3.wasm.gz', 'catalog.sqlite.gz', 'dimensions.sqlite.gz', 'files.json'].map(
            (name) => `demo-data/${name}`,
        ),
    ];
    const hash = createHash('sha256');
    for (const file of kept) hash.update(file).update(await Bun.file(join(DIST, file)).bytes());

    const runtime = (name: string) => join(HERE, 'runtime', name);
    const bundle = await rolldown({
        input: runtime('sw.ts'),
        platform: 'browser',
        plugins: [
            {
                name: 'async-hooks',
                // SvelteKit and Svelte load it only if it is there, and do without it.
                resolveId(source, _importer, { kind }) {
                    if (source !== 'node:async_hooks') return null;
                    return kind === 'import-statement'
                        ? runtime('async-hooks.ts')
                        : { id: source, external: true };
                },
            },
        ],
        resolve: {
            modules: [join(HERE, 'node_modules'), join(WEB, 'node_modules')],
            alias: {
                '#server': server,
                'bun:sqlite': runtime('sqlite.ts'),
                'node:fs/promises': runtime('fs.ts'),
                'node:fs': runtime('fs.ts'),
                'node:path': runtime('node.ts'),
                'node:url': runtime('node.ts'),
                'node:os': runtime('node.ts'),
                'node:crypto': runtime('node.ts'),
                'node:net': runtime('node.ts'),
                sharp: runtime('sharp.ts'),
            },
        },
        transform: {
            define: {
                VERSION: JSON.stringify(hash.digest('hex').slice(0, 16)),
                KEPT: JSON.stringify(kept),
                'import.meta.url': 'self.location.href',
                'import.meta.dirname': '""',
            },
        },
        // A module that is missing here would only show up in the browser.
        onLog(level, log, handle) {
            if (['UNRESOLVED_IMPORT', 'MISSING_GLOBAL_NAME'].includes(log.code ?? ''))
                throw new Error(log.message);
            handle(level, log);
        },
    });
    await bundle.write({
        file: join(DIST, 'sw.js'),
        format: 'iife',
        codeSplitting: false,
        minify: true,
    });
}

const copy = mkdtempSync(join(tmpdir(), 'vkbackup-demo-'));
try {
    await buildData();
    await buildApp(copy);
    rmSync(DIST, { recursive: true, force: true });
    mkdirSync(PUBLIC, { recursive: true });
    const output = join(copy, '.svelte-kit/output');
    cpSync(join(output, 'client'), DIST, { recursive: true });
    rmSync(join(DIST, '.vite'), { recursive: true, force: true });
    await publishData();
    const start = await startPage();
    await Bun.write(join(DIST, 'index.html'), start);
    await Bun.write(join(DIST, '404.html'), start);
    await Bun.write(join(DIST, 'demo.css'), Bun.file(join(HERE, 'pages/demo.css')));
    await Bun.write(join(DIST, 'demo.json'), JSON.stringify({ demo: 'vk-backup-kit' }));
    await Bun.write(join(DIST, '.nojekyll'), ''); // or GitHub Pages would leave out `_app`
    await buildWorker(join(output, 'server'));
} finally {
    rmSync(copy, { recursive: true, force: true });
}
const all = filesIn(DIST);
const bytes = all.reduce((sum, file) => sum + Bun.file(join(DIST, file)).size, 0);
console.log(`${all.length} files, ${(bytes / 2 ** 20).toFixed(1)} MB in ${DIST}`);
if (bytes > MAX_BYTES) throw new Error('the demo is too large');
