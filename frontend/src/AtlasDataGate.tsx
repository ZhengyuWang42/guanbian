import { useLayoutEffect, useState, type ReactNode } from 'react';
import { useLocation } from 'react-router-dom';
import { useQueries, useQuery } from '@tanstack/react-query';
import { onDemandAtlas, setAtlasSnapshot, type AtlasSnapshot } from './offline';
import { refreshAtlasData } from './atlas-data';
import { refreshHistory } from './history-data';
import { refreshKnowledge, type KnowledgeArticle, type KnowledgeEdition } from './knowledge';
import { refreshKnowledgeSearch } from './knowledge-search';
import { refreshPresentation } from './presentation';
import { publicManifest, publicShard } from './public-data';

type Manifest = { version: string; editions?: Record<string, string>; state?: 'review' | 'simulation' };
type Fragment = Omit<AtlasSnapshot, 'knowledge' | 'history_preview' | 'activity'> & {
    knowledge?: Partial<KnowledgeEdition>; history_preview?: Record<string, unknown>;
    activity?: { items: unknown[]; historical?: unknown[]; tracks: Record<string, unknown> };
    article?: KnowledgeArticle | null;
};
type Envelope = { version: string; data: Fragment };
const base = '/api/v1/atlas/';

async function read<T>(url: string, signal: AbortSignal): Promise<T> {
    const response = await fetch(url, { signal });
    if (response.status === 409) throw new Error('知识版次已更新，请刷新页面。');
    if (!response.ok) throw new Error(`读取知识失败（${response.status}）。`);
    return response.json() as Promise<T>;
}

function required(pathname: string, search: string) {
    const [, route, id] = pathname.split('/');
    const params = new URLSearchParams(search);
    if (route === 'knowledge' && id) return ['research', `article/${id}`];
    if (route === 'paradigms') return ['technology', 'research'];
    if (route === 'models') return params.has('compare') ? ['models', 'model-fields'] : ['models'];
    if (route === 'products') return id ? [`product/${id}`] : ['products'];
    if (route === 'sources' && !id && params.get('q') && params.get('knowledge_type') !== 'sources' &&
        (!['kind', 'source', 'start_date', 'end_date'].some(key => params.has(key)) || params.has('knowledge_type')))
        return ['technology', 'models', 'products', 'search'];
    if (!route && params.has('research')) return ['research'];
    return [];
}

function combine(fragments: Fragment[]) {
    const merged: AtlasSnapshot = {};
    const articles = new Map<string, KnowledgeArticle>();
    const knowledge: Partial<KnowledgeEdition> = {};
    const previews: Record<string, unknown> = {};
    let activity: Fragment['activity'];
    const supplements: Record<string, unknown> = {};
    for (const fragment of fragments) {
        const { article, knowledge: addition, history_preview, activity: recent, ...other } = fragment;
        Object.assign(merged, other);
        if (addition) {
            const { articles: rows, ...properties } = addition;
            Object.assign(knowledge, properties);
            for (const item of rows ?? []) articles.set(item.id, item);
        }
        if (article) articles.set(article.id, article);
        if (history_preview) {
            Object.assign(previews, history_preview);
            Object.assign(supplements, history_preview.supplements ?? {});
        }
        if (recent) activity = activity ? { ...activity, tracks: { ...activity.tracks, ...recent.tracks },
            items: [...activity.items, ...recent.items], historical: [...activity.historical ?? [], ...recent.historical ?? []] } : recent;
    }
    return { ...merged, activity, history_preview: { ...previews, supplements },
        knowledge: { ...knowledge, articles: [...articles.values()] } };
}

function LiveAtlas({ children }: { children: ReactNode }) {
    const { pathname, search } = useLocation();
    const manifest = useQuery({ queryKey: ['atlas', 'manifest'], queryFn: async ({ signal }): Promise<Manifest> => {
        if (import.meta.env.MODE !== 'public-static') return read<Manifest>(base + 'manifest', signal);
        const release = await publicManifest(signal);
        return { version: release.content_version, state: release.state };
    },
        staleTime: Infinity, retry: false });
    const version = manifest.data?.version;
    const slices = ['start', ...required(pathname, search)];
    const payloads = useQueries({ queries: slices.map(slice => ({
        queryKey: ['atlas', version, slice], enabled: Boolean(version), staleTime: Infinity, retry: false,
        queryFn: async ({ signal }) => {
            if (import.meta.env.MODE === 'public-static') return publicShard<Fragment>(slice, signal);
            const payload = await read<Envelope>(base + version + '/' + slice, signal);
            if (payload.version !== version) throw new Error('知识数据版次与当前会话不一致，请刷新页面。');
            return payload.data;
        },
    })) });
    const identity = [version, ...slices].join('/');
    const [active, activate] = useState('');
    const loaded = version && payloads.every(query => query.isSuccess);
    useLayoutEffect(() => {
        if (!version || !loaded || active === identity) return;
        setAtlasSnapshot(combine(payloads.map(query => query.data!)), version);
        refreshKnowledge();
        refreshPresentation();
        refreshAtlasData();
        refreshHistory();
        refreshKnowledgeSearch();
        activate(identity);
    }, [version, loaded, identity, active, payloads]);
    const error = manifest.error ?? payloads.find(query => query.error)?.error;
    if (error) return <section className="atlas-section" role="alert">
        <p>{error.message}</p>
        <button type="button" onClick={() => {
            if (error.message.includes('刷新')) window.location.reload();
            else if (manifest.error) void manifest.refetch();
            else for (const query of payloads.filter(item => item.isError)) void query.refetch();
        }}>重新加载知识</button>
    </section>;
    if (!loaded || active !== identity) return <p className="notice" role="status">正在读取知识…</p>;
    const state = manifest.data?.state;
    const reviewNotice = import.meta.env.VITE_JUYA_PUBLIC_LAUNCH === '1' ? null : '公开模式本地审阅 · 内容待批准';
    const notice = state === 'simulation' ? '公开模式回滚演练 · 测试版' : state === 'review' && reviewNotice;
    return <>
        {notice && <p className="notice" data-public-review>{notice}</p>}
        {children}
    </>;
}

export function AtlasDataGate({ children }: { children: ReactNode }) {
    return onDemandAtlas ? <LiveAtlas>{children}</LiveAtlas> : <>{children}</>;
}
