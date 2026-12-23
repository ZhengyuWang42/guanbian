import engineeringSeed from '../../seeds/engineering-concepts-v1.json';
import modelSeed from '../../seeds/model-evolution-v1.json';
import productSeed from '../../seeds/product-evolution-v1.json';
import historyPreviewSeed from '../../seeds/history-preview-v295-2.json';
import productHistorySeed from '../../seeds/product-history-v294-2.json';
import type { AtlasDetailData, AtlasSource, ModelNotes } from './AtlasDetail';
import type { ModelKnowledge } from './model-history';
import { productBacklinks, withProductKnowledge, type ProductKnowledge, type ProductNotes } from './product-history';
import { decimalYear } from './history-data';
import { atlasSnapshot } from './offline';
import { addReading, knowledge } from './knowledge';
import { nodeImportance, termFor } from './presentation';

export type DatePrecision = 'day' | 'month' | 'year' | 'upper_bound' | 'unknown';
export type AtlasTime = { value: string; precision: DatePrecision; role: string };
export type AtlasKind = 'ModelFamily' | 'Model' | 'ModelServing' | 'ModelDistribution' | 'ModelComponent'
    | 'ModelResearch' | 'CatalogReference' | 'ProductMode' | 'Product' | 'Framework' | 'Protocol'
    | 'Concept' | 'EngineeringObservation' | 'CuratedMilestone' | 'LedgerEvent';
export type AtlasTrack = { id: string; label: string; organization?: string; kind?: AtlasKind; category?: string; entity_id?: string };
export type AtlasNode = {
    profile?: AtlasDetailData['profile'];
    id: string;
    title: string;
    english: string;
    label?: string;
    withinSeries?: boolean;
    searchNames?: string[];
    organization: string;
    kind: AtlasKind;
    product?: ProductNotes;
    track: string;
    time?: AtlasTime | null;
    action: string;
    status: string;
    summary: string;
    importance?: string;
    modalities?: string[];
    scenarios?: string[];
    sources: AtlasSource[];
    entity_id?: string;
    subject_id?: string;
    event_id?: string;
    concept?: string;
    report_id?: string;
    association?: string;
    material?: string;
    atlas_path?: string;
    reference_edition?: string;
    research_links?: string[];
    model?: ModelNotes;
    model_category?: string;
};
export type EngineeringRelation = {
    id: string; from: string; to: string; type: string; basis: string; observation: string;
};
export type EngineeringConcept = {
    id: string; title: string; english: string; track: string; kind: AtlasKind; status: string;
    column: number; row: number; summary: string; importance: string; sources?: AtlasSource[];
};
export type AtlasRelation = { id: string; from: string; to: string; type: string; basis: string; sources: AtlasSource[] };
export type AtlasCollection = { edition: string; tracks: AtlasTrack[]; items: AtlasNode[]; relations: AtlasRelation[] };

type ActivityGroup = 'models' | 'products' | 'engineering';
export type ModelOrganization = {
    id: string; name: string; region: string; type: string; aliases: string[];
    first_cohort: boolean; priority: boolean; homepage?: string; model_sources?: string[];
};
type HistoryPreview = {
    models: Pick<AtlasCollection, 'items' | 'tracks'> & { relations?: AtlasRelation[] };
    products: Pick<AtlasCollection, 'items' | 'tracks'> & { relations?: AtlasRelation[] };
    engineering?: { observations: AtlasNode[]; tracks?: AtlasTrack[]; timeline?: AtlasNode[] };
    supplements?: Partial<Record<'models' | 'products', Record<string, { sources: AtlasSource[]; summary?: string; model?: ModelNotes }>>>;
    model_knowledge?: ModelKnowledge;
    organizations?: Record<string, ModelOrganization>;
    daily_associations?: { model: string; report: string; issue_date?: string }[];
};
export function dailyModelLinks(id: string) {
    return (historyPreview?.daily_associations ?? []).filter(row => row.model === id).map(row => ({
        id: row.report, title: row.issue_date ? `橘鸦日报 · ${row.issue_date}` : '橘鸦日报原始报道',
        path: `/sources/${row.report}`,
    }));
}
const useBundled = import.meta.env.MODE !== 'snapshot' && import.meta.env.MODE !== 'atlas-live'
    && import.meta.env.MODE !== 'public-static';
type Activity = {
    edition: string; items: (AtlasNode & { collection: ActivityGroup })[];
    historical?: (AtlasNode & { collection: 'models' | 'products' })[];
    tracks: Record<'models' | 'products', AtlasTrack[]>;
    start_date: string; end_date: string;
};
let historyPreview: HistoryPreview | undefined;
export let modelKnowledge: ModelKnowledge | undefined;
export let modelOrganizations: Record<string, ModelOrganization> | undefined;
export let productKnowledge: ProductKnowledge | undefined;
export let activity: Activity | undefined;
export let modelEvolution: AtlasCollection;
export let productEvolution: AtlasCollection;
export let productHistoryEvolution: AtlasCollection;
export let organizations: string[];
export let engineering: {
    edition: string; tracks: AtlasTrack[]; concepts: EngineeringConcept[];
    observations: AtlasNode[]; relations: EngineeringRelation[]; timeline: AtlasNode[];
};

export function refreshAtlasData() {
    historyPreview = (atlasSnapshot ? atlasSnapshot.history_preview : useBundled ? historyPreviewSeed : undefined) as HistoryPreview | undefined;
    modelKnowledge = historyPreview?.model_knowledge;
    modelOrganizations = historyPreview?.organizations;
    productKnowledge = (atlasSnapshot ? atlasSnapshot.product_history : useBundled ? productHistorySeed : undefined) as ProductKnowledge | undefined;
    activity = atlasSnapshot?.activity as Activity | undefined;
    modelEvolution = withActivity((atlasSnapshot?.models ?? modelSeed) as AtlasCollection, 'models');
    productEvolution = withActivity((atlasSnapshot?.products ?? productSeed) as AtlasCollection, 'products');
    const productCollection = productKnowledge ? withProductKnowledge(productEvolution, productKnowledge) : productEvolution;
    productHistoryEvolution = {
        ...productCollection,
        items: productCollection.items.map(node => {
            const note = knowledge?.product_log_notes?.[node.id];
            return note && node.product ? { ...node, summary: note.summary, product: { ...node.product, change: note.change } } : node;
        }),
    };
    organizations = [...new Set(modelEvolution.tracks.flatMap(track => track.organization ?? []))];
    const base = (atlasSnapshot?.engineering ?? engineeringSeed) as Omit<typeof engineering, 'timeline'>;
    const named = (node: AtlasNode): AtlasNode => {
        const term = termFor(node.id);
        if (!term) return node;
        return { ...node, label: term.title, title: term.title, english: term.english,
            searchNames: [node.title, node.english, ...term.aliases] };
    };
    const observations = [...base.observations,
        ...(activity?.items ?? []).filter(node => node.collection === 'engineering'), ...historyPreview?.engineering?.observations ?? []].map(named);
    engineering = {
        ...base,
        tracks: [...base.tracks, ...historyPreview?.engineering?.tracks ?? []],
        observations,
        timeline: [...observations, ...(historyPreview?.engineering?.timeline ?? []).map(named)],
    };
}

refreshAtlasData();

function withActivity(collection: AtlasCollection, group: 'models' | 'products'): AtlasCollection {
    const preview = historyPreview?.[group];
    const supplements = historyPreview?.supplements?.[group];
    const tracks = new Map([...collection.tracks, ...activity?.tracks[group] ?? [], ...preview?.tracks ?? []]
        .map(track => [track.id, track]));
    const originals = collection.items.map(node => {
        const addition = supplements?.[node.id];
        return addition ? { ...node, summary: addition.summary ?? node.summary, model: addition.model ?? node.model,
            sources: [...new Map([...addition.sources, ...node.sources].map(source => [source.url, source])).values()] } : node;
    });
    const items = [...originals, ...(activity?.items ?? []).filter(node => node.collection === group),
        ...(activity?.historical ?? []).filter(node => node.collection === group), ...preview?.items ?? []];
    const links = group === 'models' ? modelKnowledge?.linked_nodes : undefined;
    return { ...collection, tracks: [...tracks.values()], relations: [...collection.relations, ...preview?.relations ?? []],
        items: links ? items.map((node): AtlasNode => {
            const link = links[node.id];
            const role = node.report_id ? 'observation' : undefined;
            return link || role ? { ...node, model: { ...node.model, role, ...link } } : node;
        }) : items };
}

export const modalities = ['LLM / 文本', '推理', '多模态', '图像', '音频与语音', '视频', '向量与检索', '视觉动作与机器人'];
export const scenarios = ['编程', '办公', '研究与搜索', '创作', '智能体', '自动化', '企业应用', '机器人与物理 AI', '其他'];
export const productCategories = ['编程开发', '办公与生产力', '搜索与研究', '图像与视频创作', '浏览器与计算机操作',
    '企业工作流与自动化', '智能体与 Agent 平台', '机器人与物理 AI'];

type EvolutionFilters = {
    organizations?: string[]; track?: string; modality?: string; scene?: string; category?: string; kind?: string;
    modelCategory?: string;
};

export function filterEvolution(collection: AtlasCollection, filters: EvolutionFilters) {
    const tracks = new Map(collection.tracks.map(track => [track.id, track]));
    return collection.items.filter(node =>
        (!filters.organizations?.length || filters.organizations.includes(node.organization))
        && (!filters.track || node.track === filters.track)
        && (!filters.modality || node.modalities?.includes(filters.modality))
        && (!filters.scene || node.scenarios?.includes(filters.scene))
        && (!filters.category || tracks.get(node.track)?.category === filters.category)
        && (!filters.modelCategory || node.model_category === filters.modelCategory)
        && (!filters.kind || node.kind === filters.kind));
}

export const kindLabels: Record<AtlasKind, string> = {
    ModelFamily: '模型家族', Model: '模型', ModelServing: '模型服务', Product: '应用产品',
    ModelDistribution: '权重分发', ModelComponent: '配套组件', ModelResearch: '技术研究',
    CatalogReference: '目录资料', ProductMode: '产品模式',
    Framework: '工程框架', Protocol: '工程协议', Concept: '技术概念',
    EngineeringObservation: '技术资料', CuratedMilestone: '历史资料', LedgerEvent: '历史事件',
};

export function positionedTime(time?: AtlasTime | null) {
    if (!time) return undefined;
    const pattern = { day: /^\d{4}-\d{2}-\d{2}$/, month: /^\d{4}-\d{2}$/, year: /^\d{4}$/ };
    if (time.precision === 'upper_bound' || time.precision === 'unknown' || !pattern[time.precision].test(time.value)) return undefined;
    const year = decimalYear(time.value);
    return Number.isFinite(year) ? year : undefined;
}

export function timelineYears(nodes: AtlasNode[], fallback: [number, number]): [number, number] {
    const years = nodes.flatMap(node => {
        const value = positionedTime(node.time);
        return value === undefined ? [] : [Math.floor(value)];
    });
    return years.length ? [Math.min(...years), Math.max(...years)] : fallback;
}

export function detailFor(node: AtlasNode, related: AtlasDetailData['related'] = []): AtlasDetailData {
    return {
        title: node.title,
        profile: node.profile,
        english: node.english,
        time: node.time ? { ...node.time, label: node.time.role } : null,
        organization: node.organization,
        status: node.status,
        summary: node.summary,
        importance: nodeImportance(node) ?? node.importance,
        model: node.model,
        tags: [...new Set([kindLabels[node.kind], ...node.modalities ?? [], ...node.scenarios ?? [],
            ...[node.association, node.material, node.report_id || node.reference_edition ? node.action : undefined]
                .filter((tag): tag is string => !!tag)])],
        sources: node.sources,
        event_id: node.event_id,
        report_id: node.report_id,
        related,
    };
}

export function conceptDetail(concept: EngineeringConcept): AtlasDetailData {
    const observations = engineering.observations.filter(node => node.concept === concept.id);
    const incident = engineering.relations.filter(edge => edge.from === concept.id || edge.to === concept.id);
    const otherSources = incident.flatMap(edge => engineering.observations.find(node => node.id === edge.observation)?.sources ?? []);
    const sources = [...new Map([...concept.sources ?? [], ...observations.flatMap(node => node.sources), ...otherSources]
        .map(source => [source.url, source])).values()];
    return addReading({
        title: concept.title,
        english: concept.english,
        status: concept.status,
        organization: [...new Set(observations.map(node => node.organization))].join(' / '),
        summary: concept.summary,
        importance: concept.importance,
        sources,
        related: [...incident.flatMap(edge => {
            const other = engineering.concepts.find(c => c.id === (edge.from === concept.id ? edge.to : edge.from));
            return other ? [{ id: other.id, title: `${other.title} · ${edge.type}` }] : [];
        }), ...productBacklinks(productKnowledge, 'technology', concept.id)],
    }, 'technology', concept.id);
}
