import { defineConfig, type Plugin } from 'vite';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import react from '@vitejs/plugin-react';
import tailwind from '@tailwindcss/vite';
import { brand } from './src/brand';

function publicBuild(): Plugin {
    const collection = { tracks: [], items: [], relations: [] };
    const presentation = { products: [], series: [], stars: { history: {}, technology: {}, model: {}, product: {} } };
    const defaults: Record<string, object> = {
        'engineering-concepts-v1.json': { tracks: [], concepts: [], observations: [], relations: [] },
        'model-evolution-v1.json': collection,
        'product-evolution-v1.json': collection,
        'history-preview-v295-2.json': {},
        'product-history-v294-2.json': {},
        'history-milestones-v1.json': { phases: [], range: { start: 1950, end: 2026 }, items: [] },
        'history-source-titles-v2.json': {},
        'knowledge-v295-2.json': {},
        'presentation-v295-1.json': presentation,
        'presentation-v29-2.json': presentation,
    };
    const prefix = '\0public-types:';
    return {
        name: 'public-static-boundary',
        enforce: 'pre',
        resolveId(source) {
            if (!/(^|\/)seeds\//.test(source.replaceAll('\\', '/'))) return;
            const name = source.split('/').at(-1)!;
            if (!Object.hasOwn(defaults, name)) this.error('Unclassified seed import in public build');
            return prefix + name + '.js';
        },
        load(id) {
            if (id.startsWith(prefix)) return 'export default ' + JSON.stringify(defaults[id.slice(prefix.length, -3)]);
        },
        generateBundle(_options, bundle) {
            for (const output of Object.values(bundle)) {
                if (output.type === 'chunk' && Object.keys(output.modules).some(id => /[/\\]seeds[/\\]/.test(id))) {
                    this.error('Public build contains a private seed module');
                }
            }
            const echarts = dirname(createRequire(import.meta.url).resolve('echarts/package.json'));
            this.emitFile({ type: 'asset', fileName: 'NOTICE-ECHARTS.txt', source: readFileSync(join(echarts, 'NOTICE')) });
        },
        transformIndexHtml: {
            order: 'pre',
            handler: () => [{ tag: 'meta', injectTo: 'head-prepend', attrs: {
                'http-equiv': 'Content-Security-Policy',
                content: "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                    + "connect-src 'self'; img-src 'self' data:; font-src 'self' data:; base-uri 'none'; form-action 'none'",
            } }],
        },
    };
}

export default defineConfig(({ mode }) => ({
    ...(mode === 'public-static' ? { base: './', publicDir: false,
        build: { sourcemap: false, license: { fileName: 'LICENSES.txt' } } } : {}),
    ...(mode === 'test' ? { test: { env: { MODE: 'public-static' } } } : {}),
    plugins: [{
        name: 'atlas-brand',
        transformIndexHtml: {
            order: 'pre',
            handler: html => html
                .replace('%ATLAS_TITLE%', brand.title)
                .replace('%ATLAS_DESCRIPTION%', brand.description),
        },
    }, react(), tailwind(), ...(mode === 'public-static' || mode === 'test' ? [publicBuild()] : [])],
    server: { host: '127.0.0.1', proxy: { '/api': 'http://127.0.0.1:8765' } },
}));
