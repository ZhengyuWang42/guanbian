import type { AtlasNode, AtlasTrack, AtlasCollection, ModelOrganization } from './atlas-data';
import type { AtlasSource, AtlasDetailData } from './AtlasDetail';
import { displayLabel, updateTitle } from './display-label';

export type ProductReference = { kind: 'model' | 'technology' | 'product'; id: string; title: string; label: string };
export type ProductNotes = {
    product_id: string; role: string; primary: boolean; scope?: string; change?: string;
    refs?: ProductReference[]; report_category?: string; canonical_stage?: string; topic?: string;
    daily?: { title: string; path: string };
};
export type ProductEntry = {
    profile?: AtlasDetailData['profile'];
    id: string; anchor: string; name: string; kind: 'Product' | 'Framework' | 'Platform' | 'Runtime'; family: string;
    organization: string; category: string; time: AtlasNode['time']; summary: string; scope: string;
    state?: string; aliases: string[]; track: string; sources: AtlasSource[];
};
export type ProductKnowledge = {
    edition: string; products: Record<string, ProductEntry>; families: Record<string, { id: string; title: string; organization: string }>;
    tracks: AtlasTrack[]; items: AtlasNode[]; roles: Record<string, string>;
    linked_nodes: Record<string, { product_id: string; track: string }>; legacy_tracks: Record<string, string>;
    report_coverage: { start: string; end: string };
    organizations?: Record<string, ModelOrganization>;
    official_links?: Record<string, Partial<Record<keyof typeof officialLinkLabels, string>>>;
};
export const officialLinkLabels = { website: '官方网站', changelog: '官方更新日志', docs: '官方文档',
    releases: '官方 Releases', news: '官方公告' };
export type ProductLevel = 'evolution' | 'features' | 'materials';
export const productPagePath = (id: string, query?: Record<string, string>) =>
    '/products/' + encodeURIComponent(id) + (query ? '?' + new URLSearchParams(query).toString() : '');

export const updateTypes: Record<string, string> = {
    product: '首次公开', launch: '版本发布', preview: '版本发布', release: '版本发布',
    feature: '新增功能', log: '功能改进', model: '模型接入',
    service: '服务与渠道', channel: '服务与渠道', plan: '服务与渠道', operator: '服务与渠道',
    rename: '更名与迁移', migration: '更名与迁移', retirement: '停止服务', research: '研究发布',
};
export type ProductUpdate = { node: AtlasNode; aliases: string[]; title: string; type: string; important: boolean; sources: AtlasSource[] };

export function productUpdates(product: ProductEntry, nodes: AtlasNode[], isImportant: (id: string) => boolean) {
    const eligible = nodes.filter(node => {
        const role = node.product?.role ?? '';
        return node.product?.product_id === product.id && !node.report_id && !!node.time?.value &&
            node.time.precision !== 'upper_bound' && node.time.precision !== 'unknown' &&
            !!updateTypes[role] && node.sources.some(source => source.url);
    });
    const byId = new Map(eligible.map(node => [node.id, node]));
    const rows = new Map<string, ProductUpdate[]>();
    for (const node of [...eligible].sort((a, b) => Number(!!b.product?.primary) - Number(!!a.product?.primary))) {
        const target = byId.get(node.product?.canonical_stage ?? '') ?? node;
        const title = target.id === product.anchor && displayLabel(product.name, target.title) === product.name
            ? product.name + '：' + (target.time?.role ?? '首次公开') : updateTitle(product.name, target.title);
        const signature = target.time?.value + '\0' + title.normalize('NFKC').trim().toLocaleLowerCase();
        const group = rows.get(signature) ?? [];
        const existing = group.find(row => row.node.id === target.id || (
            row.node.product?.role === target.product?.role &&
            row.sources.some(source => target.sources.some(ref => source.url === ref.url))));
        const row = existing ?? {
            node: target, title, aliases: [target.id], type: updateTypes[target.product?.role ?? ''],
            sources: [], important: isImportant(target.id) || isImportant(node.id),
        };
        if (!row.aliases.includes(node.id)) row.aliases.push(node.id);
        for (const source of [...target.sources, ...node.sources]) {
            if (!row.sources.some(ref => ref.url === source.url)) row.sources.push(source);
        }
        if (!existing) group.push(row);
        rows.set(signature, group);
    }
    return [...rows.values()].flat().sort((a, b) =>
        (b.node.time?.value ?? '').localeCompare(a.node.time?.value ?? '') || a.node.id.localeCompare(b.node.id));
}

export function inProductLevel(node: AtlasNode, level: ProductLevel) {
    const role = node.product?.role;
    if (level === 'materials') return true;
    if (level === 'features') return !!role && !node.product?.canonical_stage && !['report', 'observation', 'legacy'].includes(role);
    return node.product?.primary === true;
}

export function withProductKnowledge(legacy: AtlasCollection, knowledge: ProductKnowledge): AtlasCollection {
    const byTrack = new Map(Object.values(knowledge.products).map(product => [product.track, product]));
    const mapped = legacy.items.map(node => {
        const link = knowledge.linked_nodes[node.id];
        const track = link?.track ?? knowledge.legacy_tracks[node.track];
        const product = byTrack.get(track);
        return product ? {
            ...node, track, product: { product_id: product.id, role: node.report_id ? 'report' : 'legacy', primary: false },
        } : node;
    });
    return {
        ...legacy,
        items: [...knowledge.items, ...mapped],
        tracks: [...knowledge.tracks, ...legacy.tracks.filter(track => !knowledge.legacy_tracks[track.id])],
    };
}

export function productBacklinks(knowledge: ProductKnowledge | undefined, kind: ProductReference['kind'], id: string) {
    const links: NonNullable<AtlasDetailData['related']> = [];
    for (const node of knowledge?.items ?? []) {
        if (node.product?.refs?.some(ref => ref.kind === kind && ref.id === id)) {
            links.push({ id: node.id, title: displayLabel(node.english, updateTitle(node.english, node.title)), group: '关联产品阶段',
                path: productPagePath(node.product.product_id,
                    node.time && !['upper_bound', 'unknown'].includes(node.time.precision)
                        && updateTypes[node.product.role] ? { tab: 'updates', update: node.id } : undefined) });
        }
    }
    return links;
}

export function productReferenceLink(ref: ProductReference, knowledge?: ProductKnowledge) {
    if (ref.kind === 'product') {
        const entry = Object.values(knowledge?.products ?? {}).find(row => row.id === ref.id || row.anchor === ref.id);
        if (entry) return productPagePath(entry.id);
    }
    const base = ref.kind === 'model' ? '/models?node=' : ref.kind === 'technology' ? '/paradigms?concept=' : '/products?node=';
    return base + encodeURIComponent(ref.id);
}
