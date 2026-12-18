import { useMemo, useState } from 'react';
import { ResearchLink } from './ResearchAtlas';
import { searchKinds, searchKnowledge, type SearchKind } from './knowledge-search';
import { displayLabel, publicStatus } from './display-label';
import { productPagePath } from './product-history';

export function KnowledgeResults({ query, kind }: { query: string; kind?: SearchKind }) {
    const results = useMemo(() => searchKnowledge(query, kind), [query, kind]);
    const [limits, setLimits] = useState<Partial<Record<SearchKind, number>>>({});
    const groups = (Object.entries(searchKinds) as [SearchKind, string][]).map(([key, label]) =>
        ({ key, label, group: results.filter(row => row.kind === key) })).filter(row => row.group.length)
        .sort((a, b) => b.group[0].score - a.group[0].score);
    return <section className="source-results knowledge-results" aria-label="知识结果" data-testid="knowledge-results" data-query={query}>
        <h2>知识结果 <small aria-live="polite">{results.length} 条</small></h2>
        {!results.length && <p>没有匹配的知识条目。{query && '可尝试更短的关键词，或核对型号中的空格和连字符。'}</p>}
        {groups.map(({ key, label, group }) => {
            const limit = limits[key] ?? 3;
            return !!group.length && <section key={key} aria-label={label}>
                <h3>{label} <small>{group.length}</small></h3>
                {group.slice(0, limit).map(row => <article className="source-result" key={row.id} data-result-kind={row.kind}>
                    <div className="source-result-main">
                        <h4><ResearchLink to={row.path}>{row.title}</ResearchLink></h4>
                        {row.productId && row.path !== productPagePath(row.productId) &&
                            <ResearchLink to={productPagePath(row.productId)}>产品主页</ResearchLink>}
                        {row.summary && row.summary !== row.title && <p>{row.summary}</p>}
                    </div>
                    <div className="source-result-meta"><p>{displayLabel(row.group, row.surface)}</p>
                        <small>{displayLabel(row.date, publicStatus(row.status))}</small></div>
                </article>)}
                {group.length > limit && <button type="button" onClick={() => setLimits(prev => ({ ...prev, [key]: limit + 12 }))}>
                    显示更多{label}结果</button>}
                {limit > 3 && <button type="button" onClick={() => setLimits(prev => ({ ...prev, [key]: 3 }))}>收起{label}结果</button>}
            </section>;
        })}
    </section>;
}
