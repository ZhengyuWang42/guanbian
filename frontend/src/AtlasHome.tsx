import { Link, useSearchParams } from 'react-router-dom';
import { HistoryHome } from './HistoryHome';
import { ResearchAtlas, ResearchLink } from './ResearchAtlas';
import { history } from './history-data';
import { modelEvolution, productHistoryEvolution, type AtlasNode } from './atlas-data';
import { atlasSnapshot } from './offline';
import { knowledge, readingTarget, type KnowledgeUpdate } from './knowledge';
import { productPagePath } from './product-history';
import { importanceFor } from './presentation';
import { SourceDate } from './SourceDate';
import { brand } from './brand';

const entries = [
    ['/history', '历史里程碑', '从早期研究走到大众使用的生成式 AI。'],
    ['/paradigms', '技术范式', '沿真实年份了解关键方法和代表成果。'],
    ['/models', '模型演化', '追踪主流模型系列、代际与公开版本。'],
    ['/products', '产品演化', '打开一个产品，连续查看它的变化。'],
];

export function AtlasHome() {
    const [params] = useSearchParams();
    if (params.has('research')) return <><Link to="/">← 返回演化总览</Link><ResearchAtlas /></>;
    if (params.has('milestone') || params.has('phase')) return <HistoryHome compact />;
    const primaryTurns = ['turing-computability-1936', 'dartmouth-1956', 'backprop-1986', 'hmm-1989',
        'alexnet-2012', 'transformer-2017', 'chatgpt-2022'];
    const highlights = primaryTurns.flatMap(id => history.items.find(item => item.milestone_id === id) ?? []);
    const otherTurns = history.items.filter(item => !primaryTurns.includes(item.milestone_id) &&
        importanceFor('history', item.milestone_id)).sort((a, b) => a.time.value.localeCompare(b.time.value));
    const home = atlasSnapshot?.home_nodes as Record<string, AtlasNode> | undefined;
    const newest = (a: AtlasNode, b: AtlasNode) => (b.time?.value || '').localeCompare(a.time?.value || '');
    const recent = (nodes: AtlasNode[]) => nodes.filter(node => node.time?.precision === 'day' && node.sources?.length)
        .reverse().sort(newest).slice(0, 2);
    const changes = (home ? Object.values(home) :
        [...recent(modelEvolution.items), ...recent(productHistoryEvolution.items)]).sort(newest);
    const updates: KnowledgeUpdate[] = (atlasSnapshot?.home_updates as { items: KnowledgeUpdate[] } | undefined)?.items ??
        knowledge?.updates ?? knowledge?.research?.impact.flatMap(row =>
        row.article && row.chapter && row.state === 'edit' ? [{ ...row, article: row.article, chapter: row.chapter }] : []).slice(-3) ?? [];
    return <div className="atlas-overview simple-overview" data-testid="simple-overview">
        <header className="atlas-hero-v2">
            <div>
                <p className="atlas-home-brand">{brand.title}</p>
                <h1>AI 演化总览</h1>
                <p>{brand.tagline}</p>
            </div>
            <Link className="atlas-home-search" to="/sources">搜索知识与资料</Link>
        </header>
        <section className="atlas-section">
            <h2>改变 AI 的几个时刻</h2>
            <ol className="atlas-overview-turns">{highlights.map(item =>
                <li key={item.milestone_id}><time>{item.time.value.slice(0, 4)}</time>
                    <Link className="atlas-node-label" data-important={!!importanceFor('history', item.milestone_id) || undefined}
                        to={'/history?milestone=' + item.milestone_id}>{item.short_label || item.title}</Link></li>)}</ol>
            <div className="atlas-reading-jumps"><Link to="/history">按时期阅读历史</Link>
                <Link to="/history?focus=important">查看重点节点时间轴</Link></div>
            {!!otherTurns.length && <details className="atlas-track-controls"><summary>更多历史转折</summary>
                <ol className="atlas-overview-turns">{otherTurns.map(item => <li key={item.milestone_id}>
                    <time>{item.time.value.slice(0, 4)}</time><Link className="atlas-node-label" data-important="true"
                        to={'/history?milestone=' + item.milestone_id}>{item.short_label || item.title}</Link>
                </li>)}</ol>
            </details>}
        </section>
        {!!changes.length && <section className="atlas-section">
            <h2>近期重点变化</h2>
            <ul className="atlas-overview-news">{changes.map(node => {
                const product = node.product;
                const path = product ? productPagePath(product.product_id,
                    product.role === 'product' || product.role === 'observation' ? undefined :
                        { tab: 'updates', update: node.id }) : '/models?node=' + node.id;
                return <li key={node.id}><SourceDate date={node.time} />
                    <Link to={path}>{node.title}</Link>
                    <p>{node.summary}</p></li>;
            })}</ul>
        </section>}
        {!!updates.length && <section className="atlas-section" data-testid="recent-knowledge-edits">
            <h2>近期知识修订</h2>
            <ul className="atlas-overview-news">{updates.map(row => <li key={row.report} data-revision-report={row.report}>
                <ResearchLink className="revision-title" to={row.path ?? readingTarget(row.article, 'chapter', row.chapter)}>
                    {row.title}</ResearchLink>
                {row.summary && <p>{row.summary}</p>}
                <div className="atlas-reading-jumps revision-links">
                    {row.related?.map(item => <ResearchLink key={item.path} to={item.path}>{item.title}</ResearchLink>)}
                    <Link to={'/sources/' + row.report}>{row.issue_date} 日报</Link>
                </div>
            </li>)}</ul>
        </section>}
        <nav className="atlas-overview-entries" aria-label="浏览演化">
            {entries.map(([path, title, description]) => <Link key={path} to={path}>
                <strong>{title}</strong><span>{description}</span>
            </Link>)}
        </nav>
    </div>;
}
