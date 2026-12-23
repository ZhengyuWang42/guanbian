import { atlasSnapshot } from './offline';
import { engineering, modelEvolution, modelKnowledge, productHistoryEvolution, productKnowledge, type AtlasNode } from './atlas-data';
import { history } from './history-data';
import { namedReading, knowledge, knowledgePath, nodePath, readingTarget, readings, type KnowledgeArticle, type ReadingBlock } from './knowledge';
import { productPagePath, productUpdates } from './product-history';
import { series, reviewedAbbreviations } from './presentation';
import { modelRole } from './model-history';

export const searchKinds = {
    history: '历史', technology: '技术', model: '模型', product: '产品', feature: '功能',
    field: '字段观察',
};
export type SearchKind = keyof typeof searchKinds;
type Document = {
    id: string; title: string; kind: SearchKind; path: string; group: string; date?: string;
    level?: string; status: string; summary: string; names: string[]; attached?: string; body?: string;
    rank?: number; surface?: string; productId?: string;
};
type Indexed = Document & { terms: string[]; compact: string[]; context: string; text: string; searchable: string };

export function normalizeSearch(text: string) {
    return text.normalize('NFKC').toLowerCase().replace(/[‐‑–—−]/g, '-').trim();
}

const flexible = (text: string) => normalizeSearch(text).replace(/[^\p{L}\p{N}]/gu, '');
const namesByTopic: Record<string, string[]> = {
    'technology-context': ['大模型上下文管理', '上下文管理', 'Context Engineering'],
    'technology-harness': ['Harness', 'Harness Engineering'],
    'technology-agent-loop': ['Agent Loop', '执行循环'],
    'technology-attention': ['QKV', 'GQA', 'RoPE', '多头注意力'],
    'technology-inference-serving': ['KV Cache', 'KV 缓存', '推理部署'],
    'technology-skills': ['MCP Skills', 'Agent Skills'],
    'technology-mcp': ['模型上下文协议', 'MCP 协议版本'],
    'technology-rag': ['RAG', '知识库检索'],
    'technology-embeddings': ['Embedding', '词嵌入'],
    'model-history-v22-deepseek-deepseek-v2': ['DeepSeek MLA', 'DeepSeek 潜在注意力'],
    'history-period-symbolic': ['历史上的 AI 寒冬', 'AI 寒冬', 'AI Winter'],
};
const textOf = (blocks: ReadingBlock[]) => blocks.flatMap(block => {
    if ('text' in block) return block.text;
    if (block.type === 'list') return block.items;
    if (block.type === 'table') return block.rows.flat();
    if (block.type === 'links') return block.items.map(item => item.title);
    return knowledge?.diagrams?.[block.id]?.title ?? '';
}).join(' ');

function index(row: Document): Indexed {
    const terms = [row.title, ...row.names].filter(Boolean).map(normalizeSearch);
    const context = normalizeSearch([row.attached, row.group, row.summary, row.status].filter(Boolean).join(' '));
    const text = normalizeSearch(row.body ?? '');
    return { ...row, terms, compact: terms.map(flexible), context, text, searchable: [...terms, context, text].join(' ') };
}

function buildDocuments() {
    const rows: Document[] = [];
    const productsByAnchor = new Map(Object.values(productKnowledge?.products ?? {}).map(row => [row.anchor, row.id]));
    const articles = new Set(readings.map(article => article.kind + '/' + article.target));
    for (const raw of (atlasSnapshot?.search_articles as KnowledgeArticle[] | undefined) ?? readings) {
        const article = namedReading(raw);
        const sourceNames = article.sources.flatMap(source => [source.publisher, source.display_title]);
        const primarySeries = series.find(item => article.family_tracks?.includes(item.tracks[0]));
        const names = [article.english, ...article.aliases ?? [], ...namesByTopic[article.id] ?? [],
            ...primarySeries ? [primarySeries.title] : []];
        const linked = article.relations.map(relation => relation.target).join(' ');
        const meta = { group: article.organization || article.domain, date: article.time?.value,
            level: article.depth?.level ?? 'L1', status: '策展待审', productId: productsByAnchor.get(article.target) };
        rows.push({ ...meta, id: article.id, title: article.title, kind: article.kind,
            path: knowledgePath(article.id), names, attached: linked, rank: primarySeries ? 36 : 10, summary: article.depth?.lead ?? article.paragraphs[0],
            surface: primarySeries ? '家族知识' : '知识正文',
            body: [...article.paragraphs, article.depth?.lead, ...sourceNames].join(' ') });
        for (const chapter of article.depth?.chapters ?? []) {
            const body = textOf(chapter.blocks);
            rows.push({ ...meta, id: article.id + '/' + chapter.title, title: chapter.title, kind: article.kind, names: chapter.old_titles ?? [],
                path: readingTarget(article.id, 'chapter', chapter.title), attached: names.join(' ') + ' ' + article.title,
                surface: '文章章节',
                group: article.title, summary: body.slice(0, 145), body });
            for (const figure of chapter.blocks.filter(block => block.type === 'figure')) {
                const diagram = knowledge?.diagrams?.[figure.id];
                if (diagram) rows.push({ ...meta, id: article.id + '/figure/' + figure.id, title: diagram.title,
                    kind: article.kind, names: [figure.id], path: readingTarget(article.id, 'diagram', figure.id),
                    attached: article.title, group: article.title, summary: diagram.caption });
            }
        }
        for (const feature of article.features ?? []) {
            rows.push({ ...meta, id: article.id + '/' + feature.id, title: feature.title, kind: 'feature',
                group: article.title, names: [feature.id], path: readingTarget(article.id, 'feature', feature.id), surface: '功能主题',
                date: feature.events[0]?.time.value, summary: feature.summary, rank: 8,
                body: feature.events.map(event => event.title + ' ' + event.description).join(' ') });
        }
        for (const [i, observation] of (article.observations ?? []).entries()) {
            const title = [observation.field, observation.scope.split(' · ')[0]].join(' · ');
            const model = modelById().get(observation.model_node ?? article.target);
            rows.push({ id: article.id + '/field/' + i, title, kind: 'field', group: article.title,
                date: observation.observed_at?.slice(0, 10), status: observation.citation_status ?? '来源口径待核',
                path: readingTarget(article.id, 'field', observation.field + ' ' + observation.scope),
                names: [observation.source, model?.title ?? ''],
                attached: [model?.english, model?.id, ...model?.model?.aliases ?? [], article.title].join(' '),
                summary: observation.value + ' · ' + observation.scope });
        }
    }
    for (const row of history.items) {
        if (articles.has('history/' + row.milestone_id)) continue;
        rows.push({ id: row.milestone_id, title: row.title, kind: 'history', names: [row.short_label], group: row.category,
            status: row.fact_status, date: row.time.value, path: nodePath('history', row.milestone_id), summary: row.fact,
            surface: '历史节点' });
    }
    for (const item of engineering.concepts) {
        if (articles.has('technology/' + item.id)) continue;
        rows.push({ id: item.id, title: item.title, kind: 'technology', group: item.track, names: [item.english],
            path: nodePath('technology', item.id), summary: item.summary, status: item.status });
    }
    const observations = new Set(engineering.observations);
    for (const item of engineering.timeline) {
        if (!item.searchNames && !observations.has(item)) continue;
        rows.push({ id: item.id, title: item.title, kind: 'technology', group: item.organization, names: [item.english, ...item.searchNames ?? []],
            path: '/paradigms?' + new URLSearchParams({ observation: item.id }), summary: item.summary, status: item.status,
            date: item.time?.value, rank: -12 });
    }
    const trackNames = new Map(modelEvolution.tracks.map(track => [track.id, track.label]));
    for (const track of modelEvolution.tracks) {
        rows.push({ id: 'family/' + track.id, title: track.label, kind: 'model', group: track.organization ?? '',
            names: [track.id, ...modelKnowledge?.families?.[track.id]?.aliases ?? []],
            path: '/models?' + new URLSearchParams({ family: track.id }), status: '模型家族', surface: '模型目录',
            summary: modelKnowledge?.families?.[track.id]?.summary ?? '查看家族目录与代际。' });
    }
    for (const item of modelEvolution.items) {
        if (item.model?.role === 'duplicate' || articles.has('model/' + item.id)) continue;
        const generation = modelKnowledge?.generations[item.model?.generation ?? ''];
        const role = modelRole(item);
        const material = !['model', 'variant', 'generation'].includes(role);
        rows.push({ id: item.id, title: item.title, kind: 'model', names: [item.english, item.id, ...item.model?.aliases ?? []],
            path: nodePath('model', item.id), group: [item.organization, trackNames.get(item.track)].filter(Boolean).join(' · '),
            date: item.time?.value, status: item.status, attached: generation?.title, surface: '模型目录',
            summary: item.summary || generation?.summary || item.model?.variant_note || '',
            rank: material ? -39 : generation?.anchor === item.id ? 8 : 0 });
    }
    const nodesByProduct = new Map<string, AtlasNode[]>();
    for (const node of productHistoryEvolution.items) {
        const id = node.product?.product_id;
        if (!id) continue;
        const nodes = nodesByProduct.get(id) ?? [];
        nodes.push(node);
        nodesByProduct.set(id, nodes);
    }
    for (const product of Object.values(productKnowledge?.products ?? {})) {
        rows.push({ id: 'product/' + product.id, title: product.name, kind: 'product',
            names: product.aliases, path: productPagePath(product.id), group: product.organization,
            summary: product.summary, status: product.state ?? '', date: product.time?.value,
            surface: '产品主页', productId: product.id, rank: 22 });
        for (const update of productUpdates(product, nodesByProduct.get(product.id) ?? [], () => false)) {
            rows.push({ id: 'update/' + update.node.id, title: update.title, kind: 'feature',
                names: [], productId: product.id, group: product.name, date: update.node.time?.value,
                path: productPagePath(product.id, { tab: 'updates', update: update.node.id, scope: 'all' }),
                status: update.type, summary: update.node.summary, surface: '产品更新',
                attached: update.node.product?.topic, rank: -10 });
        }
    }
    for (const item of productHistoryEvolution.items) {
        if (item.report_id || item.product?.role === 'log' || articles.has('product/' + item.id)) continue;
        const identity = productKnowledge?.products[item.product?.product_id ?? ''];
        if (identity && item.product?.role === 'product') continue;
        rows.push({ id: item.id, title: item.title, kind: 'product',
            names: [item.id, ...(item.product?.role === 'product' ? identity?.aliases ?? [] : [])],
            path: nodePath('product', item.id), productId: identity?.id, group: identity?.name ?? item.organization,
            date: item.time?.value, status: item.status, summary: item.summary,
            surface: item.product?.role === 'product' ? '产品目录' : '产品功能阶段',
            attached: [item.english, item.product?.topic, ...item.product?.refs?.map(ref => ref.title) ?? []].join(' ') });
    }
    for (const item of knowledge?.source_endpoints ?? []) {
        rows.push({ id: item.provider + '/' + item.id, title: item.title, kind: 'field',
            group: item.provider, date: item.observed_at.slice(0, 10), names: [item.id],
            summary: [item.id, item.fields.context && `上下文 ${item.fields.context} 词元`,
                item.fields.output && `输出上限 ${item.fields.output} 词元`].filter(Boolean).join(' · '),
            status: 'Models.dev 服务目录观测',
            path: '/models?' + new URLSearchParams({ compare: 'fields', endpoint: item.provider + '/' + item.id }) });
    }
    return [...new Map(rows.map(row => [row.path, row])).values()].map(index);
}

let models: Map<string, AtlasNode> | undefined;
function modelById() {
    return models ??= new Map(modelEvolution.items.map(item => [item.id, item]));
}
let documents: Indexed[] | undefined;
let shortTerms = reviewedAbbreviations();
export function refreshKnowledgeSearch() {
    shortTerms = reviewedAbbreviations();
    models = undefined;
    documents = undefined;
}

function matchSearch(query: string, reduced: string, words: string[], item: Indexed) {
    if (item.terms[0] === query) return [120, '名称'] as const;
    if (item.terms.includes(query) || (reduced.length > 2 && item.compact.includes(reduced))) return [100, '名称或别名'] as const;
    if (shortTerms.has(query) && !item.searchable.split(/[^a-z0-9]+/).includes(query)) return [0, ''] as const;
    if (item.terms.some(term => term.startsWith(query))) return [80, '名称前缀'] as const;
    if (item.terms.some(term => term.includes(query))) return [62, '标题'] as const;
    if (item.context.includes(query)) return [45, '摘要或关联'] as const;
    if (item.text.includes(query)) return [30, '正文或出处'] as const;
    if (words.length > 1 && words.every(word => item.searchable.includes(word))) {
        if (words.some(word => item.terms.some(term => term.includes(word)))) return [38, '标题与关键词'] as const;
        return [18, '多个关键词'] as const;
    }
    return [0, ''] as const;
}

export function searchKnowledge(raw: string, kind?: SearchKind) {
    const query = normalizeSearch(raw);
    if (!query) return [];
    documents ??= buildDocuments();
    const reduced = flexible(query);
    const words = query.split(/\s+/);
    return documents.flatMap(item => {
        if (kind && item.kind !== kind) return [];
        const [score, reason] = matchSearch(query, reduced, words, item);
        return score ? [{ ...item, reason, score: score + (item.rank ?? 0) }] : [];
    }).sort((a, b) => b.score - a.score || a.id.localeCompare(b.id, 'en'));
}
