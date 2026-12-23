import raw from '../../seeds/history-milestones-v1.json';
import sourceTitles from '../../seeds/history-source-titles-v2.json';
import type { AtlasDetailData } from './AtlasDetail';
import { precisionLabels } from './SourceDate';
import { atlasSnapshot } from './offline';
import { addReading, knowledgePath, readings, relatedReadings } from './knowledge';
import { importanceFor, termFor } from './presentation';
export type Milestone = typeof raw.items[number];
type HistoryDirections = { order: string[]; assignments: Record<string, string>; legacy_ids: string[] };
const legacyDirection = '智能体及机器人';
const baseCategories = ['理论与算法','计算与基础设施','深度学习和模型架构','基础模型及生成式 AI','产品与应用',legacyDirection];
function buildHistory() {
    const original = (atlasSnapshot?.history ?? raw) as typeof raw & { directions?: HistoryDirections };
    const additions = readings.flatMap(article => article.kind === 'history' && article.time &&
        !original.items.some(milestone => milestone.milestone_id === article.target)
        ? [{ ...article, time: article.time }] : []);
    const phaseFor = (year: number) => original.phases.find(phase => year <= phase.end)?.id ?? 'agents';
    const earliest = Math.min(original.range.start, ...additions.map(article => Number(article.time.value.slice(0, 4))));
    return {
        ...original,
        range: { ...original.range, start: earliest },
        phases: original.phases.map((phase, index) => earliest !== original.range.start && !index
            ? { ...phase, start: earliest, range: earliest + '—' + phase.end } : phase),
        items: [...original.items, ...additions.map((article): Milestone => ({
            milestone_id: article.target, title: article.title, short_label: article.title.split('与')[0],
            time: { value: article.time.value, precision: article.time.precision, basis: article.time.role },
            phase: phaseFor(Number(article.time.value.slice(0, 4))), category: article.domain, regions: ['全球'],
            participants: article.organization.split('、').map(name => ({ name, role: '相关研究者或机构' })),
            fact: article.paragraphs[0], significance: article.paragraphs[2] ?? '',
            limitations: article.paragraphs[3] ?? '', sources: [], fact_status: 'research_pending',
            editorial_status: 'research_pending', curation: { level: 'featured', reason: '', impact: '' },
            related: [], juya_event_id: null, content_version: 1, reviews: [],
        }))].map(row => {
            const term = termFor(row.milestone_id);
            return term ? { ...row, title: term.title, short_label: term.title } : row;
        }).sort((a, b) => a.time.value.localeCompare(b.time.value)),
    };
}
export let history = buildHistory();
export function refreshHistory() { history = buildHistory(); }
export const historyCategories = () => history.directions?.order ?? baseCategories;
export const historyCategoryLabel = (name: string) => name.replace('深度学习和模型架构','深度学习 / 架构')
    .replace('基础模型及生成式 AI','基础模型 / 生成式');
function matchesDirection(milestone: Milestone, category: string) {
    return !category || milestone.category === category || (category === legacyDirection &&
        !!history.directions && (['智能体', '具身智能'].includes(milestone.category) ||
            history.directions.legacy_ids.includes(milestone.milestone_id)));
}
export function decimalYear(value: string) {
    const [year, month, day] = value.split('-').map(Number);
    if (!month) return year + .5;
    const start = Date.UTC(year, 0, 1), end = Date.UTC(year + 1, 0, 1);
    const point = day ? Date.UTC(year, month - 1, day) : (Date.UTC(year, month - 1, 1) + Date.UTC(year, month, 1)) / 2;
    return year + (point - start) / (end - start);
}
export function filterMilestones(items: Milestone[], phase = '', organization = '', category = '', region = '', all = false) {
    return items.filter(m => ['source_checked', 'research_pending'].includes(m.fact_status) && (!phase || m.phase === phase) && (!organization || m.participants.some(p => p.name === organization)) && matchesDirection(m, category) && (!region || m.regions.includes(region)) && (all || !!phase || !!organization || !!category || !!region || m.curation.level === 'featured'));
}
export function phaseRange(id: string): [number, number] {
    const p = history.phases.find(p => p.id === id);
    return p ? [p.start, p.end + 1] : [history.range.start, history.range.end + 1];
}
export const precisionLabel = (m: Milestone) => precisionLabels[m.time.precision] || m.time.precision;

export function historyDetail(milestone: Milestone): AtlasDetailData {
    const titles = (atlasSnapshot?.history_titles ?? sourceTitles) as Record<string, string>;
    const article = readings.find(item => item.kind === 'history' && item.target === milestone.milestone_id);
    const chatgpt = milestone.milestone_id === 'chatgpt-2022';
    const readingTime = article?.time;
    const role = readingTime?.value === milestone.time.value && readingTime.role !== '史料日期'
        ? readingTime.role : milestone.sources.length ? undefined : milestone.time.basis;
    return addReading({
        title: chatgpt ? 'ChatGPT 发布：生成式 AI 走向大众' : milestone.title,
        time: { ...milestone.time, role },
        organization: milestone.participants.map(participant => participant.name).join(' / '),
        status: milestone.fact_status === 'research_pending' ? '研究史料 · 待审' : '历史策展',
        summary: chatgpt ? '2022 年 11 月 30 日，OpenAI 发布 ChatGPT 研究预览。用户可直接在网页上与基于 GPT-3.5 系列微调的模型对话。' : milestone.fact,
        importance: importanceFor('history', milestone.milestone_id),
        context: chatgpt ? '在 2020 年 GPT-3 API 试用和 2021 年取消候补名单之后，ChatGPT 把多轮对话带给普通用户。2023 年 3 月 1 日，GPT-3.5 Turbo 才有了面向开发者的独立 API 入口。' :
            importanceFor('history', milestone.milestone_id) ? undefined : milestone.significance,
        tags: [historyCategoryLabel(milestone.category)],
        sources: [...milestone.sources.map(source => ({
            display_title: titles[source.url] ?? milestone.title,
            kind: source.quality,
            url: source.url,
        })), ...article?.sources ?? []],
        related: [...article ? relatedReadings(article)
            .filter(row => row.target.domain === '历史时期' || row.target.kind === 'technology').map(row => ({
                id: row.target.id, title: row.target.title, path: knowledgePath(row.target.id), group: row.label,
            })) : [], ...(chatgpt ? [
            { id: 'chatgpt', title: 'ChatGPT 产品与历次更新', path: '/products/chatgpt?tab=updates&update=product-v23-chatgpt' },
            { id: 'gpt35', title: 'GPT-3.5 模型代际', path: '/models?node=history-v22-openai-gpt-3-5' },
            { id: 'openai-api', title: 'OpenAI API 开放历程', path: '/products/openai-api?tab=updates' },
        ] : []), ...milestone.related.flatMap(relation => {
            const target = history.items.find(item => item.milestone_id === relation.milestone_id);
            return target ? [{ id: target.milestone_id, title: target.title }] : [];
        })],
        event_id: milestone.juya_event_id ?? undefined,
    }, 'history', milestone.milestone_id);
}
