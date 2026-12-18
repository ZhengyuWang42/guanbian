/** Frozen API responses only. Never calculate historical eligibility in the browser. */
import { snapshotSourceDetail, snapshotSourcePage, type SourceIndex } from './source-search';
import { publicSourceData } from './public-data';

export type ReviewContext = { valid_at: string; knowledge_mode: string; recorded_at: string };
export type AtlasSnapshot = { history?: unknown; history_titles?: unknown; engineering?: unknown; models?: unknown; products?: unknown;
    activity?: unknown; history_preview?: unknown; product_history?: unknown; knowledge?: unknown; presentation?: unknown;
    home_nodes?: unknown; home_updates?: unknown; search_articles?: unknown };
export type ReviewSnapshot = {
    format_version: string;
    exported_at: string;
    dataset_revision: string;
    default_date: string;
    contexts: ReviewContext[];
    responses: Record<string, Record<string, any>>;
    atlas?: AtlasSnapshot;
    sources?: SourceIndex;
};
export const missingContext = '此日期未包含在离线快照中，请打开本地完整版查询。';
export const missingSource = '此资料未包含在离线快照中，请打开本地完整版查询。';
export function contextKey(p: URLSearchParams, snapshot: ReviewSnapshot) {
    return [p.get('valid_at') || snapshot.default_date, p.get('knowledge_mode') || 'as_known', p.get('recorded_at') || ''].join('|');
}
const isPrivateDocument = import.meta.env.MODE !== 'public-static' && typeof document !== 'undefined';
const embedded = isPrivateDocument ? document.getElementById('juya-review-data') : null;
export const offline: ReviewSnapshot | null = embedded ? JSON.parse(embedded.textContent!) : null;
const released = isPrivateDocument ? document.getElementById('juya-atlas-publication') : null;
export const publication: { release_id: string; mode: 'simulation' | 'online'; atlas: AtlasSnapshot } | null =
    released ? JSON.parse(released.textContent!) : null;
const reference = isPrivateDocument ? document.getElementById('juya-atlas-reference') : null;
export let atlasSnapshot = offline?.atlas ?? publication?.atlas ??
    (reference ? JSON.parse(reference.textContent!) as AtlasSnapshot : undefined);
export const onDemandAtlas = import.meta.env.MODE === 'public-static'
    || (import.meta.env.MODE === 'atlas-live' && !atlasSnapshot);
let activeAtlasVersion: string | undefined;
export function setAtlasSnapshot(snapshot: AtlasSnapshot, version: string) {
    atlasSnapshot = snapshot;
    activeAtlasVersion = version;
}

export function offlineData(url: string, snapshot: ReviewSnapshot): unknown {
    const u = new URL(url, 'http://localhost');
    const p = u.searchParams;
    const resource = u.pathname.replace('/api/v1/', '');
    if (resource === 'sources' || resource.startsWith('sources/')) {
        if (!snapshot.sources) throw Error(missingSource);
        if (resource === 'sources') return snapshotSourcePage(snapshot.sources, p);
        const detail = snapshotSourceDetail(snapshot.sources, decodeURIComponent(resource.slice('sources/'.length)));
        if (!detail) throw Error(missingSource);
        return detail;
    }
    const resources = snapshot.responses[contextKey(p, snapshot)];
    if (!resources) throw Error(missingContext);
    const key = resource === 'relations' ? `${resource}/${p.get('entity_id')}` : resource;
    const response = resources[key];
    if (!response) throw Error('此内容未包含在离线快照中，请打开本地完整版查询。');
    if (!Array.isArray(response.items) || resource === 'organization-coverage') return structuredClone(response);
    if (p.get('source_id') || p.get('qualification')) throw Error('离线版暂不支持来源与证据资格组合过滤，请打开本地完整版查询。');
    const q = (p.get('q') || '').toLowerCase();
    const rows = response.items.filter((r: any) => {
        const entity = p.get('entity_id');
        const status = p.get('status');
        const start = p.get('start_date');
        const end = p.get('end_date');
        const text = resource === 'event-catalog' ? r.title : resource === 'events' ? JSON.stringify({ title: r.title, assertions: r.assertions }) : JSON.stringify(r);
        return (!entity || (r.entity_ids || [r.model_id, r.provider_id]).includes(entity))
            && (!status || (r.statuses || [r.status]).includes(status))
            && (!p.get('kind') || r.kind === p.get('kind'))
            && (!p.get('event_type') || r.type === p.get('event_type'))
            && (!q || text.toLowerCase().includes(q))
            && (!(start || end) || r.assertions.some((a: any) => {
                const day = (a.valid_from.value || '').slice(0, 10);
                return (!start || day >= start) && (!end || day <= end);
            }));
    });
    const offset = Number(p.get('offset') || 0), limit = Number(p.get('limit') || 25);
    return structuredClone({ ...response, items: rows.slice(offset, offset + limit), total: rows.length, offset, limit });
}

export async function readData<T>(url: string, signal?: AbortSignal): Promise<T> {
    if (import.meta.env.MODE === 'public-static') return await publicSourceData(url) as T;
    if (offline) return offlineData(url, offline) as T;
    const headers = activeAtlasVersion ? { 'X-Juya-Atlas-Version': activeAtlasVersion } : undefined;
    const r = await fetch(url, { headers, signal });
    if (r.status === 409) throw Error('知识版次已更新，请刷新页面。');
    if (!r.ok) throw Error(`查询失败（${r.status}），请检查本地服务与数据完整性。`);
    return r.json() as Promise<T>;
}
