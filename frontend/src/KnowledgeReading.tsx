import { BibliographyLink } from './BibliographyLink';
import { useEffect, useState } from 'react';
import { GuidePicker, ReadingGuide, QuickCheck } from './ReadingGuide';
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom';
import { ExternalLink } from './AtlasDetail';
import { SourceDate } from './SourceDate';
import { ReadingDiagram } from './ReadingDiagram';
import { ReadingExperiment } from './ReadingExperiment';
import { ReadingFormula, ReadingProse } from './ReadingFormula';
import { FeatureHistory } from './FeatureHistory';
import { ReadingResearch, ResearchLink, type ReadingOrigin } from './ResearchAtlas';
import { modelEvolution, modelKnowledge, productKnowledge } from './atlas-data';
import { productPagePath } from './product-history';
import { useAtlasViewState } from './view-state';
import { knowledge, knowledgeById, knowledgeLabels, knowledgePath, nodePath, readings, relatedReadings, readingTarget, stopPath,
    levelLabels, type KnowledgeArticle, type KnowledgeKind, type ReadingBlock } from './knowledge';

function ChapterBibliography({ citations, sources }: { citations: string[]; sources: KnowledgeArticle['sources'] }) {
    const references = Array.from(new Set(citations)).flatMap(key => {
        const source = sources.find(ref => ref.key === key) ?? knowledge?.external[key];
        return source?.display_title ? [{ key, source }] : [];
    });
    if (!references.length) return null;

    return <div className="atlas-study-citations">
        <p>本节出处</p>
        <ul>{references.map(({ key, source }) => <li key={key}>
            <BibliographyLink url={source.url} accessStatus={source.access_status}>{source.display_title}</BibliographyLink>
            {source.section_locator?.trim() && <span> · {source.section_locator.trim()}</span>}
        </li>)}</ul>
    </div>;
}

const sections = ['背景与问题', '原理与变化', '应用与影响', '研究边界'];
const lineageRoots = [
    ['transformer', '注意力与模型架构'], ['pretraining', '预训练与对齐'],
    ['context', '模型使用与知识增强'], ['harness', '智能体工程'], ['embodied-intelligence', '具身智能'],
];
const learningTopics: Record<string, string[]> = {
    'AI 历史与科学基础': ['人工智能史', '机器学习与深度学习基础', '现代语言模型发展史'],
    '大模型技术': ['语言模型从研究到服务', 'Transformer 与大模型', '模型训练与对齐', '推理与部署', '多模态与生成模型'],
    'AI Engineering': ['现代 AI Engineering', 'Agent 与多智能体', '知识与上下文工程',
        '工具、协议与 Skills', '智能体评估、安全与可靠性', '代理工作流与可恢复执行'],
    '全球模型研究': ['开放权重与可复查模型', '现代模型架构', '高效推理与部署', '多模态及 Agent 能力'],
    'AI 产品研究': ['AI 产品功能研究', 'AI Coding 产品与工作环境', '多模态创作与本地 AI'],
};
const glossaryTopics: Record<string, string[]> = {
    'technology-transformer': ['QKV', 'GQA', 'RoPE', 'KV Cache'],
    'technology-attention': ['QKV', 'GQA', 'MLA', 'RoPE'],
    'technology-context': ['Context Window', 'RAG', 'Embedding', 'Harness'],
    'technology-agent-loop': ['Agent Loop', 'Harness', 'MCP', 'Skills'],
    'model-history-v22-deepseek-deepseek-v2': ['MLA', 'MoE', 'KV Cache'],
    'model-family-deepseek': ['MoE', 'MLA', 'KV Cache', 'GRPO'],
    'model-family-openai': ['RLHF', 'Context Window'],
    'model-family-minimax': ['MoE', 'KV Cache'],
    'product-product-v23-claude-code': ['Context Window', 'Harness', 'MCP', 'Skills', 'Agent Loop'],
};

export function ReadingDirectory({ kind }: { kind: KnowledgeKind }) {
    const [params, setParams] = useSearchParams();
    const query = params.get('read-q') ?? '';
    const domain = params.get('read-domain') ?? '';
    const level = params.get('read-level') ?? '';
    const update = (name: string, value: string) => {
        const next = new URLSearchParams(params);
        if (value) next.set(name, value);
        else next.delete(name);
        setParams(next, { replace: true });
    };
    const items = readings.filter(article => article.kind === kind);
    const groups = kind === 'technology' ? knowledge?.technology_groups : undefined;
    const domains = groups ? Object.keys(groups) : [...new Set(items.map(article => article.domain))];
    const terms = query.toLocaleLowerCase().trim().split(/\s+/);
    const matching = items.filter(article => (!domain || (groups ? groups[domain]?.includes(article.target) : domain === article.domain)) &&
        (!level || level === (article.depth?.level ?? 'L1')) &&
        terms.every(term => [article.title, article.english, article.organization, article.domain,
            ...article.aliases ?? [], ...article.paragraphs, article.depth?.lead]
            .join(' ').toLocaleLowerCase().includes(term)));
    if (!items.length) return null;
    return <section className="atlas-reading-directory" data-testid={kind + '-reading-directory'}>
        <h2>{kind === 'technology' ? '技术知识目录' : '研究正文'}</h2>
        <div className="atlas-filterbar">
            <label>搜索知识<input type="search" value={query} placeholder="标题、英文术语或机构"
                onChange={event => update('read-q', event.target.value)} /></label>
            {domains.length > 1 && <label>{groups ? '知识层次' : '技术领域'}<select value={domain} onChange={event => update('read-domain', event.target.value)}>
                <option value="">全部领域</option>{domains.map(name => <option key={name}>{name}</option>)}
            </select></label>}
            {knowledge?.diagrams && <label>阅读深度<select value={level} onChange={event => update('read-level', event.target.value)}>
                <option value="">全部层次</option>{Object.entries(levelLabels).map(([key, label]) =>
                    <option value={key} key={key}>{label}</option>)}
            </select></label>}
        </div>
        {!matching.length && <p>未找到相关知识。</p>}
        <ul className="atlas-reading-grid">{matching.map(article => <li key={article.id}>
            <ResearchLink to={knowledgePath(article.id)}><strong>{article.title}</strong>
                <small>{article.english === article.title ? article.organization : article.english}</small></ResearchLink>
        </li>)}</ul>
    </section>;
}

export function HistoricalPeriods() {
    const periods = readings.filter(row => row.kind === 'history' && row.domain === '历史时期')
        .sort((a, b) => (a.period ?? '').localeCompare(b.period ?? ''));
    return periods.length ? <section className="atlas-period-overview" data-testid="history-period-guide">
        <h2>按时期阅读</h2>
        <ul className="atlas-reading-grid atlas-period-links">{periods.map(row => <li key={row.id}>
            <ResearchLink to={knowledgePath(row.id)}><small>{row.period}</small><strong>{row.title}</strong></ResearchLink>
        </li>)}</ul>
        <details className="atlas-track-controls"><summary>时期导读和代表事件</summary>
        <ul className="atlas-reading-grid atlas-period-guide">{periods.map(row => <li key={row.id}>
            <ResearchLink to={knowledgePath(row.id)}><small>{row.period}</small><strong>{row.title}</strong></ResearchLink>
            <p>{row.depth?.lead ?? row.paragraphs[0]}</p>
            {!!row.turns?.length && <div className="atlas-period-turns" aria-label="代表性转折">
                {row.turns.map(target => {
                    const article = knowledgeById.get('history-' + target);
                    return article && <Link key={target} to={nodePath('history', target)}>{article.title}</Link>;
                })}
            </div>}
        </li>)}</ul>
        </details>
    </section> : null;
}

export function KnowledgeLineage() {
    const [root, setRoot] = useState('harness');
    const article = knowledgeById.get('technology-' + root);
    if (!article) return null;
    return <section className="atlas-knowledge-lineage" data-testid="technology-lineage">
        <h3>技术谱系</h3>
        <div className="atlas-tabs" role="group" aria-label="技术谱系阅读主线">
            {lineageRoots.filter(([id]) => knowledgeById.has('technology-' + id)).map(([id, name]) => <button type="button" key={id} aria-pressed={root === id}
                onClick={() => setRoot(id)}>{name}</button>)}
        </div>
        <div className="atlas-lineage-content">
            <Link className="atlas-lineage-root" to={knowledgePath(article.id)}>
                <strong>{article.title}</strong><small>{article.english}</small>
            </Link>
            <ul className="atlas-reading-relations">{relatedReadings(article).map(({ target, label, incoming }) =>
                <li key={target.id + label + incoming}><Link to={knowledgePath(target.id)}>{target.title}</Link><span>{label}</span></li>)}</ul>
        </div>
    </section>;
}

export function KnowledgePaths({ title }: { title?: string }) {
    const [active, setActive] = useState(0);
    const [group, setGroup] = useState('');
    const paths = knowledge?.paths?.filter(path => (!title || path.title === title) &&
        (!group || learningTopics[group].includes(path.title)));
    if (!paths?.length) return null;
    const path = paths[active];
    return <section className="atlas-learning-path" data-testid="knowledge-paths">
        <h3>{title ?? '学习路径'}</h3>
        {!title && knowledge?.research && <>
            <p><Link to="/?research=historical-agents">按研究问题查找跨领域路径</Link></p>
            <label>学习领域 <select value={group} onChange={event => {
                setGroup(event.target.value); setActive(0);
            }}>
                <option value="">全部路径</option>
                {Object.keys(learningTopics).map(topic => <option key={topic}>{topic}</option>)}
            </select></label>
        </>}
        {paths.length > 1 && <div className="atlas-tabs" role="group" aria-label="学习路径">
            {paths.map((item, i) => <button type="button" key={item.title} aria-pressed={active === i}
                onClick={() => setActive(i)}>{item.title}</button>)}
        </div>}
        <p>{path.note}</p>
        <ol>{path.steps.map((step, index) => <li key={step.id}>
            {path.stages?.[index] && <strong>{path.stages[index]} · </strong>}
            <ResearchLink to={knowledgePath(step.id)}>{knowledgeById.get(step.id)?.title}</ResearchLink>
            <span>{step.note}</span>
        </li>)}</ol>
    </section>;
}

function Block({ block }: { block: ReadingBlock }) {
    switch (block.type) {
    case 'paragraph': return <ReadingProse text={block.text} />;
    case 'heading': return <h3>{block.text}</h3>;
    case 'formula': return <div className="atlas-study-scroll atlas-study-formula" tabIndex={0} aria-label="数学公式">
        <ReadingFormula source={block.text} display />
    </div>;
    case 'code': return <pre className="atlas-study-code" tabIndex={0} aria-label={block.label || '示例'}>
        <code>{block.text}</code></pre>;
    case 'figure': {
        const diagram = knowledge?.diagrams?.[block.id];
        return diagram ? <ReadingDiagram diagram={diagram} name={block.id} /> : null;
    }
    case 'list': return <ul>{block.items.map((item, i) => <li key={i}>{item}</li>)}</ul>;
    case 'links': return <details><summary>{block.items.length} 个教材章节</summary><ul>
        {block.items.map(item => <li key={item.url}><ExternalLink url={item.url}>{item.title}</ExternalLink></li>)}
    </ul></details>;
    case 'table': return <div className="atlas-study-scroll" tabIndex={0} aria-label="技术比较表"><table className="atlas-study-table">
        <thead><tr>{block.rows[0].map((cell, i) => <th key={i} scope="col">{cell}</th>)}</tr></thead>
        <tbody>{block.rows.slice(1).map((row, i) => <tr key={i}>{row.map((cell, j) =>
            j ? <td key={j}>{cell}</td> : <th key={j} scope="row">{cell}</th>)}</tr>)}</tbody>
    </table></div>;
    }
}

function graphTarget(article: KnowledgeArticle) {
    if (article.domain === '历史时期') return '/history';
    if (article.kind === 'model' && (article.target.startsWith('ecosystem-') || article.family_tracks))
        return '/models?reading=1';
    return nodePath(article.kind, article.target);
}

function focusReadingSection(id: string) {
    const section = document.getElementById(id);
    const extended = section?.closest<HTMLDetailsElement>('details[data-extended]');
    if (extended) extended.open = true;
    section?.focus({ preventScroll: true });
    section?.scrollIntoView({ block: 'start' });
}

function ProfileOverview({article}:{article:KnowledgeArticle}) {
    const product=article.kind==='product';
    const labels=product ? ['产品定位','主要功能与版本变化','使用场景','适用范围'] :
        ['模型简介','技术特点与变化','应用与影响','开放范围与限制'];
    return <div data-profile={article.kind}>
        {article.paragraphs.map((text,i)=><section key={i}>
            <h2>{article.paragraphs.length===2 && i===1 ? '发布与版本说明' : labels[i] ?? '补充资料'}</h2>
            <p>{text}</p>
        </section>)}
    </div>;
}

function ExtendedReading({layered,children,label}:{layered:boolean;children:React.ReactNode;label?:string}) {
    if (!layered) return <>{children}</>;
    return <details data-extended className="clue-depth">
        <summary>{label ?? '延伸阅读 · 背景、原理与后续发展'}</summary>
        {children}
    </details>;
}

function focusChapter(index: number) {
    focusReadingSection('knowledge-chapter-' + index);
}

const familyIntroductions: Record<string, string> = {
    'model-family-openai': 'GPT 从生成式预训练和上下文示范发展到指令微调。GPT-4o 扩展多模态交互，o1 探索增加推理时计算，后续 GPT 系列将不同推理预算和工具使用接入产品与 API。',
    'model-family-anthropic': 'Claude 从行为约束研究和早期对话模型，发展到 Opus、Sonnet 与 Haiku 三类定位。Claude 3.7 引入可选的扩展思考，后续系列继续发展混合推理、工具使用和代码工作环境。',
    'model-family-deepseek': 'DeepSeek 早期分别研究通用语言、代码和稀疏模型。V2 与 V3 推进通用模型，R 系列研究怎样用后训练改善推理，Janus 探索视觉理解与生成。下方主线按这些问题进入不同章节。',
    'model-family-minimax': 'MiniMax 从 abab 对话模型发展到公开的 MiniMax-01 文本和视觉分支。M1 研究长推理，M2 面向编程任务，M3 推进原生多模态。M4 的技术报告、应用入口和权重获取各有公开状态。',
};

function FamilyGenerations({ article }: { article: KnowledgeArticle }) {
    const nodes = new Map(modelEvolution.items.map(item => [item.id, item]));
    const generations = Object.values(modelKnowledge?.generations ?? {})
        .filter(item => item.organization === article.organization && article.family_tracks?.includes(item.track));
    if (!generations.length) return null;
    return <section id="reading-generations" tabIndex={-1} data-testid="family-generations">
        <h2>代际与技术分支</h2>
        {article.family_tracks?.map(track => {
            const rows = generations.filter(item => item.track === track).sort((left, right) =>
                (nodes.get(left.anchor)?.time?.value ?? '9999').localeCompare(nodes.get(right.anchor)?.time?.value ?? '9999'));
            const label = modelEvolution.tracks.find(item => item.id === track)?.label ?? track;
            return !!rows.length && <details key={track} open={track === article.family_tracks?.[0]}>
                <summary>{label} · {rows.length} 个代际</summary>
                <ul className="atlas-reading-relations">{rows.map(item => {
                    const node = nodes.get(item.anchor);
                    const reading = knowledgeById.get('model-' + item.anchor);
                    return <li key={item.anchor}>
                        <ResearchLink to={nodePath('model', item.anchor)}>{item.title}</ResearchLink>
                        {node?.time && <span><SourceDate date={node.time} /></span>}
                        {reading && <ResearchLink to={knowledgePath(reading.id)}>型号研究</ResearchLink>}
                        <p>{item.summary}</p>
                        {item.comparison && item.comparison !== item.summary && <p>{item.comparison}</p>}
                    </li>;
                })}</ul>
            </details>;
        })}
    </section>;
}

function FamilyComparisons({ article }: { article: KnowledgeArticle }) {
    return <section id="reading-comparisons" tabIndex={-1} data-testid="family-comparisons">
        <h2>代际比较</h2>
        <ul className="atlas-reading-relations">{article.model_comparisons?.map(comparison => {
            const query = new URLSearchParams({ compare: 'generations' });
            comparison.models.forEach(model => query.append('model', model));
            return <li key={comparison.title}>
                <Link to={'/models?' + query} state={{ from: knowledgePath(article.id) }}>{comparison.title}</Link>
                <p>{comparison.summary}</p>
                {article.sources.filter(ref => comparison.citations.includes(ref.key)).map(ref =>
                    <small key={ref.key}><BibliographyLink url={ref.url} accessStatus={ref.access_status}>
                        {ref.display_title}
                    </BibliographyLink>{' '}</small>)}
            </li>;
        })}</ul>
    </section>;
}
function FieldObservations({ article, initialQuery }: { article: KnowledgeArticle; initialQuery: string }) {
    const [query, setQuery] = useState(initialQuery);
    const [page, setPage] = useState(0);
    const all = article.observations ?? [];
    const limit = 16;
    const filtered = all.filter(item => `${item.field} ${item.scope} ${item.value}`.toLowerCase().includes(query.trim().toLowerCase()));
    return <section id="knowledge-fields" tabIndex={-1} data-testid="field-observations">
        <h2>字段来源与观测</h2>
        {(all.length > limit || !!initialQuery) && <div className="atlas-filterbar">
            <label>查找字段观测<input type="search" value={query} placeholder="型号、服务或来源口径" onChange={e => {
                setQuery(e.target.value); setPage(0);
            }} /></label>
            <p aria-live="polite">{filtered.length} 条记录</p>
        </div>}
        <dl className="atlas-reading-observations">{filtered.slice(page * limit, (page + 1) * limit).map((obs, index) => {
            const source = knowledge?.external[obs.source];
            return <div key={index}><dt>{obs.field}</dt><dd>{obs.value}{obs.unit && ' · ' + obs.unit}
                <small>{[obs.scope, obs.observed_at?.slice(0, 10), obs.date_role, obs.citation_status].filter(Boolean).join(' · ')}</small>
                {source && <BibliographyLink url={source.url} accessStatus={source.access_status}>{source.publisher}</BibliographyLink>}
                {obs.model_node && <> · <Link to={nodePath('model', obs.model_node)}>对应目录节点</Link></>}
                {obs.citations?.map((citation, i) => <span key={i}>
                    {' · '}<ExternalLink url={citation.url}>{citation.kind || '上游出处 ' + (i + 1)}</ExternalLink>
                    {citation.archive_url && <> · <ExternalLink url={citation.archive_url}>上游快照</ExternalLink></>}
                </span>)}
            </dd></div>;
        })}</dl>
        {filtered.length > limit && <div className="atlas-catalog-pagination">
            <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>上一页</button>
            <span>{page + 1} / {Math.ceil(filtered.length / limit)}</span>
            <button type="button" disabled={(page + 1) * limit >= filtered.length} onClick={() => setPage(page + 1)}>下一页</button>
        </div>}
    </section>;
}

export function KnowledgeReading() {
    const { id } = useParams();
    const location = useLocation();
    const article = id && knowledgeById.get(id);
    const params = new URLSearchParams(location.search);
    const chapterTitle = params.get('chapter');
    const featureId = params.get('feature');
    const diagramId = params.get('diagram');
    const field = params.get('field');
    const origin = location.state as ReadingOrigin | null;
    const chapters = article ? article.depth?.chapters : undefined;
    const selected = chapters?.findIndex(item => item.title === chapterTitle || item.id === chapterTitle ||
        (chapterTitle !== null && item.old_titles?.includes(chapterTitle))) ?? -1;
    const chapterRows = chapters?.map((chapter, index) => ({ chapter, index })) ?? [];
    const mainIds = article ? article.depth?.main_chapters : undefined;
    const gptReasoning = 'ch-4d6a39bda2768aeb';
    const gptFive = 'ch-097613b4153f6219';
    const readingOrder = article && article.id === 'model-family-openai' && mainIds?.includes(gptReasoning) && mainIds.includes(gptFive)
        ? mainIds.filter(key => key !== gptReasoning).flatMap(key => key === gptFive ? [gptReasoning, key] : [key])
        : mainIds;
    const mainRows = readingOrder ? readingOrder.flatMap(key => chapterRows.find(row => row.chapter.id === key) ?? []) : chapterRows;
    const earlierRows = mainIds ? chapterRows.filter(({ chapter }) => !chapter.id || !mainIds.includes(chapter.id)) : [];
    const shownRows = [...mainRows, ...earlierRows.filter(({ index }) => index === selected)];
    const [visibleChapter, setVisibleChapter] = useState(0);
    const [relationsOpen, setRelationsOpen] = useAtlasViewState('reading-relations:' + (id ?? ''), false);
    useEffect(() => {
        if (!article) return;
        if (origin?.restoreScroll !== undefined) window.scrollTo(0, origin.restoreScroll);
        else if (selected >= 0) {
            setVisibleChapter(selected);
            focusChapter(selected);
        }
        else if (featureId) focusReadingSection('feature-' + featureId);
        else if (diagramId) document.querySelectorAll('[data-diagram], [data-experiment]').forEach(item => {
            if ([item.getAttribute('data-diagram'), item.getAttribute('data-experiment')].includes(diagramId)) {
                const extended = item.closest<HTMLDetailsElement>('details[data-extended]');
                if (extended) extended.open = true;
                item.scrollIntoView({ block: 'start' });
            }
        });
        else if (field) document.getElementById('knowledge-fields')?.scrollIntoView({ block: 'start' });
        else window.scrollTo(0, 0);
    }, [article, selected, diagramId, featureId, field, origin?.restoreScroll]);
    useEffect(() => {
        const headings = [...document.querySelectorAll<HTMLElement>('.atlas-study-chapter')];
        if (!headings.length) return;
        let frame = 0;
        const update = () => {
            frame = 0;
            const current = headings.find(heading => heading.id === document.activeElement?.id) ?? [...headings].reverse().find(heading => heading.getBoundingClientRect().top <= 100) ?? headings[0];
            setVisibleChapter(Number(current.id.replace('knowledge-chapter-', '')));
        };
        const onScroll = () => { if (!frame) frame = requestAnimationFrame(update); };
        update();
        window.addEventListener('scroll', onScroll, { passive: true });
        return () => {
            window.removeEventListener('scroll', onScroll);
            if (frame) cancelAnimationFrame(frame);
        };
    }, [chapters, selected]);
    if (!article) return <section className="atlas-section"><h1>本版未收录该知识条目</h1><Link to="/">返回演化总览</Link></section>;
    const isProfile = article.reading_mode==='profile';
    const recommendations = article.reader_links?.filter(link => knowledgeById.has(link.id)) ?? [];
    const related = relatedReadings(article);
    const groups = new Map<string, typeof related>();
    for (const edge of related) {
        const rows = groups.get(edge.target.id) ?? [];
        rows.push(edge);
        groups.set(edge.target.id, rows);
    }
    const profile = article.kind === 'product' && Object.values(productKnowledge?.products ?? {})
        .find(product => product.anchor === article.target);
    const returnTo = origin?.atlasReturn;
    const back = returnTo?.startsWith('/') && !returnTo.startsWith('//') ? returnTo : graphTarget(article);
    const chapterOrigin: ReadingOrigin = { atlasReturn: returnTo, atlasScroll: origin?.atlasScroll };
    const chapterIndex = shownRows.some(({ index }) => index === visibleChapter) ? visibleChapter : shownRows[0]?.index;
    const positionedChapter = chapterIndex === undefined ? undefined : chapters?.[chapterIndex];
    const glossaryText = [article.title, ...shownRows.map(({ chapter }) => chapter.title),
        ...(positionedChapter?.blocks ?? []).flatMap(block => block.type === 'paragraph' ? [block.text] : [])]
        .join(' ').toLocaleLowerCase();
    const suggestedTerms = glossaryTopics[article.id] ?? [];
    const terms = knowledge?.research?.terms
        .filter(term => suggestedTerms.includes(term.term) || glossaryText.includes(term.term.toLocaleLowerCase()))
        .sort((a, b) => Number(suggestedTerms.includes(b.term)) - Number(suggestedTerms.includes(a.term))).slice(0, 6) ?? [];
    return <article id="reading-top" className="atlas-reading" data-testid="knowledge-reading">
        <header>
            <nav className="rg-navigation" aria-label="知识卡导航">
                <Link to={back} state={{ restoreScroll: origin?.atlasScroll }}>{returnTo?.startsWith('/sources/')
                    ? '返回资料' : returnTo?.startsWith('/sources') ? '返回检索结果'
                    : returnTo ? '返回研究入口' : '返回' + knowledgeLabels[article.kind]}</Link>
                {(isProfile || article.challenge) && <GuidePicker key={article.id} articles={readings}
                    labels={knowledgeLabels} current={article.id}/>}
            </nav>
            <h1>{article.title}</h1>
            {article.reader_intro && <p className="atlas-study-lead" data-testid="reading-intro">{article.reader_intro}</p>}
            {article.english !== article.title && <p lang="en" className="atlas-detail-en">{article.english}</p>}
            <p className="atlas-reading-meta">
                {article.domain}{article.organization && ' · ' + article.organization}{article.period && ' · ' + article.period}
                {article.time && <> · <SourceDate date={article.time} /></>}
            </p>
            {profile && <div className="atlas-research-links">
                <ResearchLink to={productPagePath(profile.id)}>产品主页</ResearchLink>
                <ResearchLink to={productPagePath(profile.id, { tab: 'updates' })}>产品更新</ResearchLink>
            </div>}
            {!article.reader_intro && !isProfile && (article.guide || article.depth) && <p className="atlas-study-lead">
                {article.guide?.comparison?.question ?? article.guide?.question ?? familyIntroductions[article.id] ?? article.depth?.lead}
            </p>}
            {!!article.depth?.prerequisites.length && <p className="atlas-study-prerequisites">前置阅读
                {article.depth.prerequisites.map(key => <ResearchLink key={key} to={knowledgePath(key)}>{knowledgeById.get(key)?.title}</ResearchLink>)}
            </p>}
            {article.kind === 'technology' && related.some(row => !row.incoming && row.target.kind === 'technology') &&
                <nav className="atlas-research-links" aria-label="相关技术">
                    {related.filter(row => !row.incoming && row.target.kind === 'technology').slice(0, 3).map(row =>
                        <ResearchLink key={row.target.id + row.label} to={knowledgePath(row.target.id)}>{row.target.title}</ResearchLink>)}
                </nav>}
        </header>
        {article.family_tracks && !!mainIds?.length && <section className="atlas-family-overview" data-testid="family-overview">
            <h2>家族发展主线</h2>
            <ol>{mainRows.map(({ chapter }) => <li key={chapter.id}>
                <Link to={readingTarget(article.id, 'chapter', chapter.id ?? chapter.title)} state={chapterOrigin}>{chapter.title}</Link>
            </li>)}</ol>
            <div className="atlas-reading-jumps">
                <button type="button" className="text-button" onClick={() => focusReadingSection('reading-generations')}>查看代际与分支</button>
                {!!article.model_comparisons?.length && <button type="button" className="text-button"
                    onClick={() => focusReadingSection('reading-comparisons')}>比较相邻代际</button>}
            </div>
        </section>}
        <div className={chapters?.length ? 'atlas-study-layout' : undefined}>
        {!!chapters?.length && <aside className="atlas-study-navigation">
            <details open={window.matchMedia('(min-width: 900px)').matches || undefined} className="atlas-study-toc" data-testid="reading-toc">
                <summary>章节目录 <small>{positionedChapter?.title}</small></summary>
                <nav aria-label="章节目录"><ol>{mainRows.map(({ chapter, index: i }) => <li key={chapter.id ?? chapter.title}>
                    <Link to={readingTarget(article.id, 'chapter', chapter.id ?? chapter.title)} state={chapterOrigin}
                        aria-current={i === chapterIndex ? 'location' : undefined}
                        onClick={() => { if (i === selected) focusChapter(i); }}>{chapter.title}</Link>
                </li>)}</ol></nav>
            </details>
            {!!earlierRows.length && <details open={earlierRows.some(({ index }) => index === selected) || undefined}
                className="atlas-study-summary" data-testid="earlier-chapters">
                <summary>历次修订章节</summary>
                <ul>{earlierRows.map(({ chapter }) => <li key={chapter.id ?? chapter.title}>
                    <Link to={readingTarget(article.id, 'chapter', chapter.id ?? chapter.title)} state={chapterOrigin}>{chapter.title}</Link>
                </li>)}</ul>
            </details>}
        </aside>}
        <div className="atlas-study-body">
        {isProfile && <ProfileOverview article={article}/>}
        {!isProfile && article.guide && <ReadingGuide guide={article.guide} article={article}/>}
        {!isProfile && article.challenge && <QuickCheck key={article.id} challenge={article.challenge}/>}
        {article.depth && <ExtendedReading key={article.id}
            label={isProfile ? (article.kind==='model' ? '模型沿革与技术资料' : '功能与版本沿革') : undefined}
            layered={isProfile || !!article.guide?.comparison || (article.id==='history-transformer-2017' && !!article.guide)}>
            {!isProfile && <details className="atlas-study-summary"><summary>要点与阅读提示</summary>
                {(article.guide || familyIntroductions[article.id]) && <p>{article.depth.lead}</p>}
                {article.paragraphs.map((text, i) => article.guide && (text === article.depth?.lead ||
                    (article.kind === 'model' && article.paragraphs.length === 1)) ? null : <p key={i}>{text}</p>)}
            </details>}
            {isProfile && article.depth.lead && !article.paragraphs.includes(article.depth.lead) && <p>{article.depth.lead}</p>}
            {!!article.product_features?.length && <nav aria-label="产品功能" className="atlas-research-links">
                {article.depth.chapters.map((chapter, index) => article.product_features?.includes(chapter.title) &&
                    <button key={chapter.title} type="button" className="text-button" onClick={() => focusChapter(index)}>
                        {chapter.title}
                    </button>)}
            </nav>}
            {!!article.features?.length && <FeatureHistory features={article.features} articleId={article.id} />}
            {!!terms.length && <details className="atlas-study-summary" data-testid="reading-terms"><summary>本文术语</summary>
                <dl>{terms.map(term => <div key={term.term}><dt><ResearchLink to={stopPath(term)}>{term.term}</ResearchLink></dt>
                    <dd>{term.definition}</dd></div>)}</dl>
            </details>}
            {shownRows.map(({ chapter, index: i }) => <section id={'knowledge-chapter-' + i} key={chapter.id ?? i}
                tabIndex={-1} className="atlas-study-chapter">
                <h2>{chapter.title}</h2>
                {chapter.blocks.map((block, j) => <Block block={block} key={j} />)}
                <ChapterBibliography citations={chapter.citations} sources={article.sources} />
                {!!chapter.model_nodes?.length && <div className="atlas-research-links" aria-label="本节型号">
                    {chapter.model_nodes.map(id => {
                        const node = modelEvolution.items.find(item => item.id === id);
                        return node && <ResearchLink to={nodePath('model', id)} key={id}>{node.title}</ResearchLink>;
                    })}
                </div>}
                <nav className="atlas-chapter-links" aria-label={chapter.title + '章节导航'}>
                    <button type="button" className="text-button" onClick={() => {
                        const toc = document.querySelector<HTMLDetailsElement>('.atlas-study-toc');
                        if (toc) {
                            toc.open = true;
                            toc.querySelector('summary')?.focus({ preventScroll: true });
                            toc.scrollIntoView({ block: 'start' });
                        }
                    }}>返回目录</button>
                    {([-1, 1] as const).map(offset => {
                        const group = mainRows.some(({ index }) => i === index) ? mainRows : earlierRows;
                        const next = group[group.findIndex(({ index }) => i === index) + offset]?.chapter;
                        const label = offset === -1 ? '上一章节' : '下一章节';
                        return next && <Link key={label} state={chapterOrigin}
                            to={readingTarget(article.id, 'chapter', next.id ?? next.title)}>{label} · {next.title}</Link>;
                    })}
                </nav>
            </section>)}
        </ExtendedReading>}
        {!isProfile && article.experiments?.map(experiment => <ReadingExperiment key={experiment} id={experiment} />)}
        {import.meta.env.MODE === 'public-static' && !article.guide && !article.depth && !article.paragraphs.length &&
            <p className="notice">{article.sources.length ? '本版仅收录条目信息与来源链接，未收录正文。' :
                '本版仅收录条目信息，未收录正文或来源链接。'}</p>}
        {!isProfile && !article.depth && !(article.guide && article.kind === 'model' && article.paragraphs.length === 1) &&
            article.paragraphs.map((paragraph, index) => <section key={sections[index]}>
            <h2>{sections[index]}</h2><p>{paragraph}</p>
        </section>)}
        {!!article.model_comparisons?.length && <FamilyComparisons article={article} />}
        {article.family_tracks && <FamilyGenerations article={article} />}
        {!!article.observations?.length && <FieldObservations key={article.id + (field ?? '')} article={article} initialQuery={field ?? ''} />}
        {!!recommendations.length && <section data-testid="reading-recommendations">
            <h2>推荐阅读</h2>
            <ul className="atlas-reading-relations">{recommendations.map(link => <li key={link.id}>
                <ResearchLink to={knowledgePath(link.id)}>{link.title}</ResearchLink>
                <p>{link.reason}</p>
            </li>)}</ul>
        </section>}
        {!!related.length && <section data-testid="knowledge-relations">
            <h2>知识关系</h2><ul className="atlas-reading-relations">{[...groups.values()].slice(0, relationsOpen ? undefined : 8)
                .map(rows => {
                    const { target } = rows[0];
                    return <li key={target.id}>
                        <ResearchLink to={knowledgePath(target.id)}>{target.title}</ResearchLink>
                        <span>{knowledgeLabels[target.kind]}</span>
                        {rows.map(({ label, basis, incoming }, index) => <div className="reading-edge" key={index}>
                            <span>{incoming ? '指向本条' : '由本条指向'} · {label}</span>
                            {basis && <p>{basis}</p>}
                        </div>)}
                    </li>;
                })}</ul>
            {groups.size > 8 && <button type="button" aria-expanded={relationsOpen} onClick={() => setRelationsOpen(!relationsOpen)}>
                {relationsOpen ? '收起关系' : '展开全部 ' + groups.size + ' 个关联条目'}</button>}
        </section>}
        <ReadingResearch articleId={article.id} />
        {!!article.sources.length && <section>
            <h2>{article.sources.some(s=>s.key==='turing-computable') ? '原始出处' : '原始论文和资料'}</h2><ul>{article.sources.map(source => {
                const note = source.verification_note?.trim();
                const locator = source.section_locator?.trim();
                return <li key={source.key}>
                    <BibliographyLink url={source.url} accessStatus={source.access_status}>{source.display_title}</BibliographyLink>
                    {!source.display_title.startsWith('[') && <small> · {source.publisher} · {source.kind}</small>}
                    {note && <small> · {note}</small>}
                    {!note && source.access_status && source.access_status !== 'accessed' && <small> · 待取得原件或核对访问状态</small>}
                    {locator && !note?.includes(locator) && <small> · {locator}</small>}
                    {source.reading_extent && <small> · {source.reading_extent}</small>}
                </li>;
            })}</ul>
        </section>}
        {!!article.external.length && <section>
            <h2>外部对账与署名</h2><ul>{article.external.map(key => {
                const source = knowledge?.external[key];
                return source && <li key={key}>
                    <BibliographyLink url={source.url} accessStatus={source.access_status}>{source.display_title}</BibliographyLink>
                    <small> · {source.homepage ? <ExternalLink url={source.homepage}>{source.publisher}</ExternalLink> : source.publisher}
                        {' · '}{source.license_url ? <ExternalLink url={source.license_url}>{source.license}</ExternalLink> : source.license}</small></li>;
            })}</ul>
            <p className="atlas-reading-meta">正文依据原始资料编写，字段观测保留上游身份。</p>
        </section>}
        </div>
        </div>
    </article>;
}
