/** Public files are paired for the lifetime of a page and verified before use. */
import { snapshotSourceDetail, snapshotSourcePage, type SourceIndex } from './source-search';

type Asset = { sha256: string; bytes: number };
export type PublicManifest = {
    contract: 'juya-public-static-v1';
    release_id: string;
    content_version: string;
    source_index_version: string;
    generated_at: string;
    site_version?: string;
    knowledge_edition?: string;
    state: 'review' | 'simulation';
    shards: Record<string, string>;
    files: Record<string, Asset>;
};

const digest = /^[a-f0-9]{64}$/;
let pinned: PublicManifest | undefined;
let sourceIndex: Promise<SourceIndex> | undefined;
const root = () => new URL(import.meta.env.BASE_URL, document.baseURI);
const inconsistent = () => new Error('公开资料版次或文件摘要不一致，请刷新页面。');

export async function publicManifest(signal?: AbortSignal): Promise<PublicManifest> {
    if (pinned) return pinned;
    const response = await fetch(new URL('manifest.json', root()), { signal, cache: 'no-store', redirect: 'error' });
    if (!response.ok) throw new Error('无法读取公开版次。');
    const value = await response.json() as PublicManifest;
    if (value.contract !== 'juya-public-static-v1' || !digest.test(value.release_id)
        || !digest.test(value.content_version) || !digest.test(value.source_index_version)
        || !['review', 'simulation'].includes(value.state) || !value.shards?.start || !value.files) throw inconsistent();
    pinned = value;
    return value;
}

export async function publicShard<T>(key: string, signal?: AbortSignal): Promise<T> {
    const manifest = await publicManifest(signal);
    const path = Object.hasOwn(manifest.shards, key) ? manifest.shards[key] : undefined;
    if (!path) throw new Error('此内容未收录于当前公开审阅版。');
    if (path !== 'data/' + manifest.content_version + '/' + key + '.json'
        || !/^[a-z0-9-]+(?:\/[a-zA-Z0-9_.-]+)?$/.test(key) || key.split('/').includes('..')) throw inconsistent();
    const payload = JSON.parse(await verifiedText(manifest, path, signal));
    if (payload.version !== manifest.content_version || payload.source_version !== manifest.source_index_version
        || payload.key !== key || !Object.hasOwn(payload, 'data')) throw inconsistent();
    return payload.data as T;
}

async function verifiedText(manifest: PublicManifest, path: string, signal?: AbortSignal): Promise<string> {
    const asset = Object.hasOwn(manifest.files, path) ? manifest.files[path] : undefined;
    if (!asset || !digest.test(asset.sha256)) throw inconsistent();
    const response = await fetch(new URL(path, root()), { signal, redirect: 'error' });
    if (!response.ok) throw new Error('无法读取公开资料。');
    const bytes = await response.arrayBuffer();
    if (!globalThis.crypto?.subtle || bytes.byteLength !== asset.bytes) throw inconsistent();
    const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
        byte => byte.toString(16).padStart(2, '0')).join('');
    if (hash !== asset.sha256) throw inconsistent();
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
}

export async function publicNotices(signal: AbortSignal) {
    const manifest = await publicManifest(signal);
    const names = ['CONTENT-ATTRIBUTIONS.txt', 'NOTICE-ECHARTS.txt', 'LICENSES.txt'];
    const [credits, notice, licenses] = await Promise.all(names.map(name => verifiedText(manifest, name, signal)));
    return { credits, notice, licenses };
}

export async function publicSourceData(url: string): Promise<unknown> {
    const target = new URL(url, 'https://localhost');
    const path = target.pathname;
    if (path !== '/api/v1/sources' && !path.startsWith('/api/v1/sources/')) {
        throw new Error('此查询仅在内部研究环境提供。');
    }
    // Source list and detail use the same verified index, including all backlinks.
    sourceIndex ??= publicShard<SourceIndex>('sources').catch(error => { sourceIndex = undefined; throw error; });
    const index = await sourceIndex;
    if (index.index_revision !== (await publicManifest()).source_index_version) throw inconsistent();
    if (path === '/api/v1/sources') return snapshotSourcePage(index, target.searchParams);
    const detail = snapshotSourceDetail(index, decodeURIComponent(path.slice('/api/v1/sources/'.length)));
    if (!detail) throw new Error('此来源未收录于当前公开审阅版。');
    return detail;
}
