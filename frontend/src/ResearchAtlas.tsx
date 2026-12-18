import { useState, type ReactNode } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { ExternalLink } from './AtlasDetail';
import { knowledge, knowledgeById, knowledgePath, readingTarget, stopPath } from './knowledge';

export type ReadingOrigin = { atlasReturn?: string; atlasScroll?: number; restoreScroll?: number };

export function ResearchLink({ to, children, className }: { to: string; children: ReactNode; className?: string }) {
    const location = useLocation();
    const state: ReadingOrigin = { atlasReturn: location.pathname + location.search, atlasScroll: 0 };
    return <Link to={to} className={className} state={state} onClick={() => { state.atlasScroll = window.scrollY; }}>{children}</Link>;
}

export function ResearchAtlas() {
    const research = knowledge?.research;
    const [query, setQuery] = useSearchParams();
    if (!research) return null;
    const path = research.paths.find(row => row.id === query.get('research')) ?? research.paths[0];
    const group = research.groups.find(row => row.id === path.group);
    const choose = (id: string) => {
        const next = new URLSearchParams(query);
        next.set('research', id);
        setQuery(next, { preventScrollReset: true });
    };
    return <section className="atlas-section atlas-research-atlas" data-testid="integrated-research">
        <h2>全局知识体系</h2>
        <ul className="atlas-research-domains">
            {research.groups.map(row => <li key={row.id}>
                <Link to={row.path}><strong>{row.title}</strong></Link><p>{row.summary}</p>
                <ResearchLink to={knowledgePath(row.article)}>{knowledgeById.get(row.article)?.title}</ResearchLink>
            </li>)}
        </ul>
        <div className="atlas-research-path" data-testid="cross-domain-path">
            <label>跨领域研究路径<select value={path.id} onChange={event => choose(event.target.value)}>
                {research.groups.map(category => {
                    const paths = research.paths.filter(row => row.group === category.id);
                    return paths.length > 0 && <optgroup key={category.id} label={category.title}>
                        {paths.map(row => <option key={row.id} value={row.id}>{row.title}</option>)}
                    </optgroup>;
                })}
            </select></label>
            <h3>{path.question}</h3>
            <p className="atlas-reading-meta">{group?.title} · {path.level} · 按顺序阅读，章节内可查原始出处</p>
            <ol>{path.steps.map((step, index) => <li key={step.article + index}>
                <span className="atlas-depth-label">{step.role}</span>
                <ResearchLink to={stopPath(step)}>{knowledgeById.get(step.article)?.title}
                    {step.chapter && ' · ' + step.chapter}</ResearchLink>
                <p>{step.note}</p>
            </li>)}</ol>
        </div>
        {path.id === 'evidence' && <KnowledgeImpact />}
    </section>;
}

function KnowledgeImpact() {
    const [state, setState] = useState('edit');
    const impact = knowledge?.research?.impact ?? [];
    const selected = impact.filter(row => row.state === state);
    return <section className="atlas-research-path" data-testid="knowledge-impact">
        <h3>日报知识处置</h3>
        <label>查看处置结果<select value={state} onChange={event => setState(event.target.value)}>
            <option value="edit">本地知识增量</option>
            <option value="existing">链接已有知识</option>
            <option value="pending">待审线索</option>
            <option value="excluded">保留报道</option>
        </select></label>
        <ul>{selected.map(row => {
            const source = row.official?.url ?? row.source_url;
            return <li key={row.report}>
            <ResearchLink to={'/sources/' + row.report}>{row.title}</ResearchLink>
            <p>{row.issue_date} · {row.action} · {row.note}</p>
            {row.article && <ResearchLink to={row.chapter ? readingTarget(row.article, 'chapter', row.chapter) : knowledgePath(row.article)}>涉及知识</ResearchLink>}
            {row.directory_path && <> · <ResearchLink to={row.directory_path}>目录记录</ResearchLink></>}
            {source && <> · <ExternalLink url={source}>原始出处</ExternalLink></>}
        </li>; })}</ul>
    </section>;
}

export function ReadingResearch({ articleId }: { articleId: string }) {
    const research = knowledge?.research;
    if (!research) return null;
    const paths = research.paths.filter(path => path.steps.some(step => step.article === articleId));
    const changes = research.revisions.filter(row => row.article === articleId);
    const reports = research.impact.filter(row => row.article === articleId && row.state === 'edit');
    if (!(paths.length || changes.length || reports.length)) return null;
    return <section className="atlas-reading-research" data-testid="reading-research">
        <h2>继续研究</h2>
        {!!paths.length && <ul>{paths.map(path => <li key={path.id}>
            <ResearchLink to={'/?' + new URLSearchParams({ research: path.id })}>{path.title}</ResearchLink>
        </li>)}</ul>}
        {!!reports.length && <section data-testid="reading-daily-links"><h3>日报与官方出处</h3>
            <ul>{reports.map(row => <li key={row.report}>
                <ResearchLink to={'/sources/' + row.report}>{row.title}</ResearchLink>
                {row.official && <> · <ExternalLink url={row.official.url}>{row.official.display_title}</ExternalLink></>}
            </li>)}</ul>
        </section>}
        {!!changes.length && <details data-testid="knowledge-revisions"><summary>知识修订记录</summary>
            <ul>{changes.map(row => <li key={`${row.edition}/${row.chapter}`}>
                <ResearchLink to={stopPath({ article: row.article, chapter: row.title, chapter_id: row.chapter })}>
                    {row.title}
                </ResearchLink>
                <p>{row.previous_edition} → {row.edition} · {row.state} · 记录 {row.recorded_at.slice(0, 10)}</p>
                <p>{row.reason}{row.effective_time && ' · 官方日期 ' + row.effective_time}
                    {row.source_observed_at && ' · 来源观察 ' + row.source_observed_at.slice(0, 10)}</p>
                {row.before && <p>原文 · {row.before}</p>}
                <p>{row.after}</p>
                {row.source && <ExternalLink url={row.source}>官方出处</ExternalLink>}
            </li>)}</ul>
        </details>}
    </section>;
}
