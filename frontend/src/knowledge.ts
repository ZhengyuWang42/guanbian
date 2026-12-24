import { termFor } from './presentation';
import bundled from '../../seeds/knowledge-v295-2.json';
import type { AtlasDetailData, AtlasSource } from './AtlasDetail';
import type { AtlasTime } from './atlas-data';
import { atlasSnapshot } from './offline';
import type { ExperimentId } from './ReadingExperiment';

export type KnowledgeKind = 'history' | 'technology' | 'model' | 'product';
export type KnowledgeLevel = 'L1' | 'L2' | 'L3';
export const levelLabels: Record<KnowledgeLevel, string> = { L1: '快速知识卡', L2: '系统知识条目', L3: '深度研究专题' };
export type ReadingBlock =
    { type: 'paragraph' | 'heading' | 'formula'; text: string } | { type: 'code'; label: string; text: string }
    | { type: 'figure'; id: string } | { type: 'table'; rows: string[][] } | { type: 'list'; items: string[] }
    | { type: 'links'; items: { title: string; url: string }[] };
export type ReadingChapter = {
    id?: string; title: string; old_titles?: string[]; citations: string[]; blocks: ReadingBlock[]; model_nodes?: string[];
};
export type ReadingDiagram = { title: string; caption: string } &
    ({ nodes: [number, number, string, string, string][]; edges: [number, number, string][] } |
        { participants: string[]; messages: [number, number, string][] });
type KnowledgeSource = AtlasSource & { key: string; publisher: string; kind?: string; license?: string;
    license_url?: string; homepage?: string; verification_note?: string; section_locator?: string; reading_extent?: string };
type Relation = { kind: KnowledgeKind; target: string; type: string; basis?: string; category?: string };
type StudyStop = { article: string; chapter?: string; chapter_id?: string };
export type ResearchPath = { id: string; group: string; title: string; question: string; level: KnowledgeLevel;
    steps: (StudyStop & { role: string; note: string })[] };
type Research = {
    groups: { id: string; title: string; summary: string; path: string; article: string }[];
    paths: ResearchPath[];
    terms: (StudyStop & { term: string; definition: string })[];
    revisions: { article: string; chapter: string; title: string; before: string | null; after: string;
        previous_edition: string; edition: string; reason: string; source?: string; effective_time?: string;
        recorded_at: string; source_observed_at?: string; state: string; timeline: boolean }[];
    impact: { report: string; title: string; article?: string; chapter?: string; issue_date: string; state: string; note: string;
        action: string; official?: KnowledgeSource; source_url?: string; directory_path?: string }[];
};
export type FieldObservation = { field: string; value: string; source: string; scope: string; model_node?: string;
    source_role?: string; observed_at?: string | null; unit?: string | null; date_role?: string | null;
    estimate?: boolean; disputed?: boolean; citation_status?: string;
    citations?: { url: string; kind: string; archive_url?: string }[] };
export type ProductFeature = {
    id: string; product: string; title: string; summary: string; links: string[];
    events: { node: string; time: AtlasTime; title: string; scope: string; description: string; url: string }[];
};
export type EndpointObservation = {
    id: string; title: string; provider: string; org: string; model_node?: string | null;
    observed_at: string; fields: { context?: number; output?: number };
};
export type ModelGenerationComparison = { title: string; models: [string, string]; summary: string; citations: string[] };
export type KnowledgeArticle = {
    reading_mode?: 'profile';
    challenge?: import('./ReadingGuide').Challenge;
    guide?: import('./ReadingGuide').Guide;
    id: string; kind: KnowledgeKind; target: string; title: string; english: string; domain: string;
    time: AtlasTime | null; organization: string; sources: KnowledgeSource[]; external: string[];
    relations: Relation[]; paragraphs: string[];
    reader_intro?: string;
    reader_links?: { id: string; title: string; reason: string }[];
    aliases?: string[];
    family_tracks?: string[];
    model_comparisons?: ModelGenerationComparison[];
    product_features?: string[];
    features?: ProductFeature[];
    product_history_chapter?: string;
    experiments?: ExperimentId[];
    period?: string;
    turns?: string[];
    depth?: { level: KnowledgeLevel; lead: string; chapters: ReadingChapter[]; prerequisites: string[]; main_chapters?: string[] };
    observations?: FieldObservation[];
};
export type KnowledgeUpdate = { article: string; chapter: string; title: string; report: string; issue_date: string;
    path?: string; summary?: string; related?: { title: string; path: string }[] };
export type KnowledgeEdition = { edition: string; articles: KnowledgeArticle[]; external: Record<string, KnowledgeSource>;
    diagrams?: Record<string, ReadingDiagram>; paths?: { title: string; note: string; stages?: string[];
        steps: { id: string; note: string }[] }[];
    product_log_notes?: Record<string, { summary: string; change: string }>;
    source_endpoints?: EndpointObservation[]; research?: Research; technology_groups?: Record<string, string[]>;
    home_nodes?: Record<string, unknown>; updates?: KnowledgeUpdate[] };
const bundledKnowledge = import.meta.env.MODE === 'atlas-live' || import.meta.env.MODE === 'snapshot'
    || import.meta.env.MODE === 'public-static' ? undefined : bundled;
export let knowledge = (atlasSnapshot ? atlasSnapshot.knowledge : bundledKnowledge) as KnowledgeEdition | undefined;
export let hasInteractiveKnowledge = knowledge?.source_endpoints !== undefined;
export function namedReading(article: KnowledgeArticle): KnowledgeArticle {
    if (article.kind !== 'history' && article.kind !== 'technology') return article;
    const term = termFor(article.target);
    if (!term) return article;
    return { ...article, title: term.title,
        aliases: [...new Set([...(article.aliases ?? []), article.title, term.english, ...term.aliases])] };
}
export let readings = (knowledge?.articles ?? []).map(namedReading);
export let knowledgeById = new Map(readings.map(article => [article.id, article]));
export let familyReadings = readings.filter(article => article.family_tracks?.length);
export const knowledgeLabels: Record<KnowledgeKind, string> = {
    history: '历史里程碑', technology: '技术范式', model: '模型演化', product: '产品演化',
};
export const knowledgePath = (id: string) => '/knowledge/' + encodeURIComponent(id);
export const readingTarget = (id: string, key: 'chapter' | 'feature' | 'field' | 'diagram', value: string) =>
    knowledgePath(id) + '?' + new URLSearchParams({ [key]: value });
export const stopPath = (stop: StudyStop) => stop.chapter
    ? readingTarget(stop.article, 'chapter', stop.chapter_id ?? stop.chapter)
    : knowledgePath(stop.article);
const routes: Record<KnowledgeKind, string> = {
    history: '/history?milestone=', technology: '/paradigms?concept=', model: '/models?node=', product: '/products?node=',
};
export const nodePath = (kind: KnowledgeKind, target: string) => routes[kind] + encodeURIComponent(target);

export function addReading(detail: AtlasDetailData, kind: KnowledgeKind, target: string) {
    const article = knowledgeById.get(kind + '-' + target);
    if (article) {
        detail.reading = article.id;
        detail.readingLevel = article.depth?.level ?? (knowledge?.diagrams ? 'L1' : undefined);
    }
    return detail;
}

type ReadingRelation = { target: KnowledgeArticle; label: string; basis?: string; incoming: boolean };
let linksByArticle: Map<string, ReadingRelation[]> | undefined;

export function refreshKnowledge() {
    knowledge = atlasSnapshot?.knowledge as KnowledgeEdition | undefined;
    hasInteractiveKnowledge = knowledge?.source_endpoints !== undefined;
    readings = (knowledge?.articles ?? []).map(namedReading);
    knowledgeById = new Map(readings.map(article => [article.id, article]));
    familyReadings = readings.filter(article => article.family_tracks?.length);
    linksByArticle = undefined;
}

function buildReadingRelations() {
    const byArticle = new Map(readings.map(article => [article.id, [] as ReadingRelation[]]));
    for (const article of readings) for (const relation of article.relations) {
        const target = knowledgeById.get(relation.kind + '-' + relation.target);
        if (!target) continue;
        byArticle.get(article.id)?.push({ target, label: relation.type, basis: relation.basis, incoming: false });
        byArticle.get(target.id)?.push({ target: article, label: relation.type, basis: relation.basis, incoming: true });
    }
    for (const links of byArticle.values()) {
        links.sort((a, b) => Number(!!b.basis) - Number(!!a.basis) || Number(a.incoming) - Number(b.incoming));
    }
    return byArticle;
}

export function relatedReadings(article: KnowledgeArticle) {
    linksByArticle ??= buildReadingRelations();
    return linksByArticle.get(article.id) ?? [];
}
