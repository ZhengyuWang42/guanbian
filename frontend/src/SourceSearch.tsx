import { useEffect, useState, type FormEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { apiUrl, ledgerContext } from './context';
import { offline, publication, readData } from './offline';
import { sourceSortDate, dateRoles, sourceFilters, sourceKinds, type SourceDetail, type SourceEntry, type SourcePage } from './source-search';
import { linkOnly, SourceDate } from './SourceDate';
import { KnowledgeResults } from './KnowledgeResults';
import { ResearchLink } from './ResearchAtlas';
import { searchKinds, type SearchKind } from './knowledge-search';
import { hasInteractiveKnowledge } from './knowledge';
import './sources.css';

const toSource = (id: string, params: URLSearchParams) => `/sources/${encodeURIComponent(id)}${params.size ? `?${params}` : ''}`;
const storageLabels = { archived: '本地归档', saved: '已保存快照', link_only: linkOnly };

function SourceScope() {
    if (publication && !offline) return <p className="source-scope" data-source-scope>
        {publication.mode === 'simulation' ? '隔离模拟发布' : '已批准的本地发布'} · 版次 {publication.release_id.slice(0, 12)}
    </p>;
    return <p className="source-scope" data-source-scope>{offline
        ? `离线快照 · ${offline.sources?.items.length ?? 0} 条已导出资料。完整本地资料可在正式版检索。`
        : '查阅日报报道、原始公告、论文与产品文档。'}</p>;
}

function SourceIdentity({ item }: { item: SourceEntry }) {
    const publication = item.archive?.replace('JUYA 史料待审', '历史资料').replace('JUYA 策展', '历史资料');
    return <span>{[item.publisher || (item.host ? '发布者未登记' : ''), item.host, publication]
        .filter(Boolean).join(' · ') || '来源身份未登记'}</span>;
}

function Access({ item }: { item: SourceEntry }) {
    const state = item.access.state;
    return <span className={state === 'unavailable' ? 'source-unavailable' : undefined}>
        {state === 'unavailable' ? '来源不可用（上次观察）' : state === 'observed' ? '已有访问观察' : '可达性未检查'}
    </span>;
}

function SourceDates({ item, detailed = false, role }: { item: SourceEntry; detailed?: boolean; role?: string | null }) {
    const primary = item.kind === 'report' ? 'issue' : 'document';
    const secondary = item.kind === 'official' ? 'observation' : item.kind === 'reference' ? 'issue' : 'node';
    const sorted = detailed ? undefined : sourceSortDate(item, role);
    const keys = [...new Set([...(sorted ? [sorted.role] : []), primary, ...(detailed ? Object.keys(dateRoles) : [role || secondary])])];
    return <dl className="source-dates">{keys.map(role => {
        const matches = item.dates.filter(date => date.role === role).sort((a, b) => b.start.localeCompare(a.start));
        if (!matches.length && role !== primary) return null;
        return <div key={role}><dt>{dateRoles[role as keyof typeof dateRoles]}</dt>
            <dd>{matches.length ? matches.map((date, index) => <div key={index}><SourceDate date={date} /></div>) : <SourceDate />}</dd></div>;
    })}</dl>;
}

function SourceForm({ params, onSearch, onReset, unified }: {
    params: URLSearchParams; onSearch: (form: FormData) => void; onReset: () => void;
    unified: boolean;
}) {
    const [invalid, setInvalid] = useState(false);
    function submit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        const start = String(form.get('start_date') || '');
        const end = String(form.get('end_date') || '');
        setInvalid(Boolean(start && end && start > end));
        if (!start || !end || start <= end) onSearch(form);
    }
    return <form className="source-form" aria-label="资料搜索" onSubmit={submit}>
        <div className="source-keyword"><label>关键词<input type="search" name="q" defaultValue={params.get('q') || ''}
            placeholder={unified ? '知识、型号、功能、论文或正文关键词' : '标题、短摘录或主题'} maxLength={200} /></label>
            <button type="submit" className="source-submit">搜索</button></div>
        {unified && <div className="source-primary-filter"><label>结果类型<select name="knowledge_type" defaultValue={params.get('knowledge_type') || ''}>
                <option value="">全部结果</option>
                {Object.entries(searchKinds).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                <option value="sources">仅资料与日报</option>
            </select></label>
            {params.size > 0 && <button type="reset" onClick={() => { setInvalid(false); onReset(); }}>清空</button>}
        </div>}
        <details className="source-advanced" open={!!(params.get('kind') || params.get('source') || params.get('start_date') ||
            params.get('end_date') || params.get('date_role')) || undefined}>
            <summary>按出处或日期筛选</summary>
            <div className="source-filters"><label>资料类别<select name="kind" defaultValue={params.get('kind') || ''}>
                <option value="">全部类别</option>
                {Object.entries(sourceKinds).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select></label>
            <label>来源<input name="source" defaultValue={params.get('source') || ''} maxLength={200} placeholder="发布者、域名或归档站" /></label>
            <label>日期角色<select name="date_role" defaultValue={params.get('date_role') || 'document'}>
                {Object.entries(dateRoles).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select></label>
            <label>日期起<input name="start_date" type="date" defaultValue={params.get('start_date') || ''} /></label>
            <label>日期止<input name="end_date" type="date" defaultValue={params.get('end_date') || ''} /></label>
            {!unified && <button type="reset" onClick={() => { setInvalid(false); onReset(); }}>清空</button>}
            </div>
        </details>
        {invalid && <p className="error" role="alert">起始日期应早于或等于截止日期。</p>}
    </form>;
}

function SourceList() {
    const [params, setParams] = useSearchParams();
    const filters = new URLSearchParams([...params].filter(([key]) => sourceFilters.some(field => field === key)));
    const unified = hasInteractiveKnowledge;
    const query = filters.get('q') ?? '';
    const type = params.get('knowledge_type');
    const knowledgeKind = type && Object.hasOwn(searchKinds, type) ? type as SearchKind : undefined;
    const rawFilter = filters.has('kind') || filters.has('source') || filters.has('start_date') || filters.has('end_date');
    const showKnowledge = unified && !!query && type !== 'sources' && (!rawFilter || !!knowledgeKind);
    const showSources = !unified || !knowledgeKind;
    const request = new URLSearchParams(filters);
    if (unified) request.set('include_issues', 'true');
    const url = apiUrl('sources', request.toString());
    const data = useQuery({ queryKey: [url], queryFn: ({ signal }) => readData<SourcePage>(url, signal), enabled: showSources });
    const page = data.data;
    function search(form: FormData) {
        const next = ledgerContext(params);
        for (const [key, value] of form) {
            const text = String(value).trim();
            if (text && (key !== 'date_role' || text !== 'document')) next.set(key, text);
        }
        setParams(next);
    }
    function paginate(offset: number) {
        const next = new URLSearchParams(params);
        if (offset) next.set('offset', String(offset));
        else next.delete('offset');
        setParams(next);
        document.getElementById('source-results')?.scrollIntoView();
    }
    return <section className="source-search">
        <header className="atlas-page-head">
            <h1>信息源检索</h1>
            <p>查找知识、模型版本、产品更新、论文和<a href="https://daily.juya.uk/" target="_blank" rel="noopener noreferrer">橘鸦日报</a>。</p>
        </header>
        <SourceForm key={params.toString()} params={params} onSearch={search} unified={unified}
            onReset={() => setParams(ledgerContext(params))} />
        {showKnowledge && <KnowledgeResults key={query + type} query={query} kind={knowledgeKind} />}
        {showSources && <section className="source-results" id="source-results" aria-label="检索结果" aria-busy={data.isPending}>
            {unified && <h2>原始资料与日报</h2>}
            <SourceScope />
            {data.isPending && <p role="status">正在检索资料…</p>}
            {data.isError && <p role="alert" className="error">{data.error.message}</p>}
            {page && <>
                <div className="source-results-meta"><p aria-live="polite">{page.total.toLocaleString('zh-CN')} 条结果 · 按日期从新到旧</p>
                </div>
                {!page.items.length && <p className="empty">{page.total ? '该页没有资料，请返回第一页。' : '当前条件下没有匹配资料。'}
                    {offline && ' 检索范围为本次导出。'}</p>}
                {page.items.map(item => <article className="source-result" data-source-kind={item.kind} key={item.id}>
                    <div className="source-result-main"><p className="source-type">{sourceKinds[item.kind]}{item.category && ` · ${item.category}`}</p>
                        <h2><Link to={toSource(item.id, params)}>{item.title}</Link></h2>
                        <p className="source-identity"><SourceIdentity item={item} /></p>
                        {item.excerpt && <p className="source-excerpt">{item.excerpt}</p>}</div>
                    <div className="source-result-meta"><SourceDates item={item} role={filters.get('date_role')} />
                        <p>{storageLabels[item.storage]} · <Access item={item} /></p><small>{item.version}</small></div>
                </article>)}
                {(page.total > page.limit || page.offset > 0) && <div className="source-paging" aria-label="资料分页">
                    <button type="button" disabled={!page.offset} onClick={() => paginate(Math.max(0, page.offset - page.limit))}>上一页</button>
                    {page.items.length > 0 && <span>{page.offset + 1}–{page.offset + page.items.length} / {page.total}</span>}
                    {page.offset >= page.total && <button type="button" onClick={() => paginate(0)}>第一页</button>}
                    <button type="button" disabled={page.offset + page.limit >= page.total} onClick={() => paginate(page.offset + page.limit)}>下一页</button>
                </div>}
            </>}
        </section>}
    </section>;
}

function SourceRecord({ detail, params }: { detail: SourceDetail; params: URLSearchParams }) {
    const { item, related } = detail;
    const historical = ledgerContext(params);
    const events = [...new Map((item.event_links ?? []).map(link => [link.event_id, link])).values()];
    return <>
        <header className="atlas-page-head"><p className="source-type">{sourceKinds[item.kind]}{item.category && ` · ${item.category}`}</p>
            <h1>{item.title}</h1><p className="source-identity"><SourceIdentity item={item} /></p><SourceScope /></header>
        <div className="source-record-panel">
            <SourceDates item={item} detailed />
            {item.date_quote && <p>文档日期标记 {item.date_quote}</p>}
            <p>{storageLabels[item.storage]} · <Access item={item} />{item.access.note && ` · ${item.access.note}`}</p>
            {item.access.state === 'unavailable' && item.access.last_success && <p>最近成功观察 <time>{item.access.last_success}</time></p>}
            <p>版次 {item.version}{item.title_basis && ` · ${item.title_basis}`}</p>
            {item.archive_source === 'legacy-github' && <p>历史分叉归档 · 与上游全文的等同关系未核实</p>}
            <p>{item.license ? `许可登记 ${item.license}` : '许可未登记'}</p>
            {item.url && <p><a href={item.url} rel="noopener noreferrer" target="_blank"
                aria-label={`打开原始链接 · ${item.title}`}>{item.title} ↗</a></p>}
            {item.resolved_url && item.resolved_url !== item.url && <p><a href={item.resolved_url} rel="noopener noreferrer" target="_blank">打开访问时记录的跳转目标 ↗</a></p>}
            {item.excerpt && <blockquote>{item.excerpt}</blockquote>}
            {(item.archive_sha || item.sha256 || item.occurrences?.length) && <details>
                <summary>版本与出处标识</summary>
                {(item.archive_sha || item.sha256) && <p>SHA-256 <code>{item.archive_sha || item.sha256}</code></p>}
                {item.archive_commit && <p>归档提交 <code>{item.archive_commit}</code></p>}
                {item.issue_id && <p>共同上游期号 <code>{item.issue_id}</code></p>}
                {!!item.occurrences?.length && <p>同一解析版的引用位置 {item.occurrences.length}</p>}
            </details>}
        </div>
        {!!related.length && <section className="source-related"><h2>关联资料</h2>
            <ul>{related.map(record => <li key={record.id}><Link to={toSource(record.id, params)}>{sourceKinds[record.kind]} · {record.title}</Link>
                <small>{record.version}</small></li>)}</ul></section>}
        {!!item.atlas_links?.length && <section className="source-related"><h2>相关图谱</h2>
            <ul>{item.atlas_links.map((target, index) => <li key={`${target.path}-${index}`}><ResearchLink to={target.path}>{target.group} · {target.title}</ResearchLink>
                {target.revision && <small>节点修订 {target.revision}</small>}</li>)}</ul></section>}
        {!!events.length && <section className="source-related"><h2>事件与证据</h2>
            <ul>{events.map(link => {
                const context = new URLSearchParams(historical);
                context.set('evidence', link.evidence_id);
                return <li key={link.event_id}><Link to={`/events/${link.event_id}?${context}`}>查看关联事件与证据</Link>
                    <small>{link.event_id.slice(0, 8)} · {link.evidence_id.slice(0, 8)}</small></li>;
            })}</ul></section>}
    </>;
}

function SourceEntryPage({ id }: { id: string }) {
    const [params] = useSearchParams();
    const url = apiUrl(`sources/${encodeURIComponent(id)}`, '');
    const data = useQuery({ queryKey: [url], queryFn: ({ signal }) => readData<SourceDetail>(url, signal) });
    useEffect(() => { window.scrollTo(0, 0); }, [id]);
    return <section className="source-search">
        <Link className="source-return" to={`/sources${params.size ? `?${params}` : ''}`}>← 返回检索结果</Link>
        {data.isPending && <p role="status">正在读取资料…</p>}
        {data.isError && <p role="alert" className="error">{data.error.message}</p>}
        {data.data && <SourceRecord detail={data.data} params={params} />}
    </section>;
}

export function SourceSearch() {
    const { id } = useParams();
    return id ? <SourceEntryPage id={id} /> : <SourceList />;
}
