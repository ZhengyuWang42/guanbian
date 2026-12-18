import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { HashRouter, Link, Navigate, NavLink as RouterNavLink, Route, Routes, useParams, useSearchParams, useLocation, useNavigationType } from 'react-router-dom';
import { About } from './About';
import { KnowledgeReading } from './KnowledgeReading';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import './style.css';
import { HistoryHome } from './HistoryHome';
import { AtlasHome } from './AtlasHome';
import { Paradigms } from './Paradigms';
import { Evolution } from './Evolution';
import { SourceSearch } from './SourceSearch';
import { ProductPage } from './ProductPage';
import { organizations as atlasOrganizations } from './atlas-data';
import './atlas.css';
import { apiUrl, ledgerContext } from './context';
import { offline, publication, readData, contextKey, missingContext } from './offline';
import type { ReadingOrigin } from './ResearchAtlas';
import { AtlasDataGate } from './AtlasDataGate';
import { brand, pageTitle } from './brand';
type Assertion = {
    id?: string;
    status: string;
    value: string;
    scope: string;
    valid_from: Time;
    known_from: Time;
    reason: string;
    evidence_ids: string[];
};
type Time = {
    value?: string;
    precision: string;
    basis: string;
};
type Event = {
    id: string;
    title: string;
    type: string;
    revision: number;
    statuses: string[];
    assertions: Assertion[];
    recorded_at: string;
};
type Entity = {
    id: string;
    name: string;
    kind: string;
    key: string;
    identity_basis: string;
};
type Page<T> = {
    items: T[];
    total: number;
    view: string;
};
type Candidate = {
    id: string;
    title: string;
    organization_key: string;
    status: string;
    reason: string;
    news_id: string;
};
type Evidence = {
    id: string;
    news_title: string;
    news_excerpt: string;
    news_url: string | null;
    source_url: string | null;
    quote: string;
    qualification: string;
    artifact_sha: string;
    version_id: number;
    start_byte: number;
    end_byte: number;
    reviewer: string;
    reason: string;
    official_document: {
        url: string;
        observed_at: string;
        sha256: string;
    } | null;
};
type Detail = {
    id: string;
    projection: Event[];
    audit_history: (Event & {
        reason: string;
        reviewer: string;
    })[];
    evidence: Evidence[];
};
type Meta = {
    counts: Record<string, number>;
    current_assertion_statuses: Record<string, number>;
    last_successful_sync: string;
    last_review: string;
    catalog_gaps: string[];
    limitations: string[];
};
const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
function useData<T>(resource: string, extra: Record<string, string> = {}) {
    const [p] = useSearchParams();
    const url = apiUrl(resource, p.toString(), extra);
    return useQuery<T>({ queryKey: [url], queryFn: () => readData<T>(url) });
}
function NavLink({ to, children }: {
    to: string;
    children: React.ReactNode;
}) { const [p] = useSearchParams(); return <Link to={`${to}?${p}`}>{children}</Link>; }
function Status({ value }: {
    value: string;
}) { return <span className={`badge ${value}`}>{value}</span>; }
function Load({ loading, error }: {
    loading: boolean;
    error: Error | null;
}) { return loading ? <p role="status">正在读取账本…</p> : error ? <p role="alert" className="error">{error.message}</p> : null; }
function Empty() { return <p className="empty">此条件下没有合格结果。可能缺少历史公开时间证据，不代表当时没有该模型或能力。</p>; }
function TimeText({ time }: {
    time: Time;
}) { return <span title={time.basis}>{time.value || '未知'} <small>· {time.precision}</small></span>; }
function OfflineNotice() {
    const [p, set] = useSearchParams();
    if (!offline) return null;
    return <section className="notice" data-review-banner><p>离线只读快照 · {offline.exported_at} · 数据版本 {offline.dataset_revision.slice(0, 12)}</p><label>已导出的历史上下文 <select value={offline.responses[contextKey(p, offline)] ? contextKey(p, offline) : ''} onChange={e => {
        const [valid_at, knowledge_mode, recorded_at] = e.target.value.split('|');
        const next = new URLSearchParams({ valid_at, knowledge_mode });
        if (recorded_at) next.set('recorded_at', recorded_at);
        set(next);
    }}><option value="" disabled>选择已导出的上下文</option>{offline.contexts.map(c => {
        const key = [c.valid_at, c.knowledge_mode, c.recorded_at].join('|');
        return <option key={key} value={key}>{c.valid_at} · {c.knowledge_mode} · {c.recorded_at || '导出时记录'}</option>;
    })}</select></label><p>非实时数据。仅含短摘录；外部来源链接需联网。来源与证据资格组合过滤请使用本地完整版。</p><button onClick={() => window.history.back()}>返回</button></section>;
}
function SnapshotBoundary({ children }: { children: React.ReactNode }) {
    const [p] = useSearchParams();
    return offline && !offline.responses[contextKey(p, offline)] ? <p role="alert" className="notice">{missingContext}</p> : <>{children}</>;
}
function HistoryBar() {
    const [p, set] = useSearchParams();
    function update(k: string, v: string) { const n = new URLSearchParams(p); v ? n.set(k, v) : n.delete(k); set(n); }
    return <section className="history" aria-label="历史查询上下文"><label>有效日期<input type="date" value={p.get('valid_at') || ''} onChange={e => update('valid_at', e.target.value)}/></label><label>知识模式<select value={p.get('knowledge_mode') || 'as_known'} onChange={e => update('knowledge_mode', e.target.value)}><option value="as_known">当时已知 · as_known</option><option value="retrospective">今日回看 · retrospective</option></select></label><label>系统记录截止（可选）<input type="date" value={p.get('recorded_at') || ''} onChange={e => update('recorded_at', e.target.value)}/></label><p>日终：Asia/Shanghai。当前目录与审计记录单独标注。</p></section>;
}
function EventList({ entityId, catalog = false }: {
    entityId?: string;
    catalog?: boolean;
}) {
    const [eventParams] = useSearchParams();
    const [status, setStatus] = useState(eventParams.get('status') || '');
    const [q, setQ] = useState('');
    const [offset, setOffset] = useState(0);
    const [eventType, setEventType] = useState('');
    const [chosenEntity, setChosenEntity] = useState('');
    const [start, setStart] = useState('');
    const [end, setEnd] = useState('');
    const [qualification, setQualification] = useState('');
    const [sourceId, setSourceId] = useState('');
    const directory = useData<Page<Entity>>('entities', { limit: '100' });
    const data = useData<Page<Event>>(catalog ? 'event-catalog' : 'events', { entity_id: entityId || chosenEntity, status, q, event_type: eventType, start_date: start, end_date: end, qualification, source_id: sourceId, limit: '20', offset: String(offset) });
    return <><div className="filters"><label>标题或主张<input value={q} onChange={e => { setQ(e.target.value); setOffset(0); }} placeholder="搜索当前允许的文本"/></label><label>事实状态<select value={status} onChange={e => { setStatus(e.target.value); setOffset(0); }}><option value="">全部</option>{['verified', 'reported', 'disputed', 'retracted'].map(s => <option key={s}>{s}</option>)}</select></label></div><div className="filters"><label>事件类型<select value={eventType} onChange={e => { setEventType(e.target.value); setOffset(0); }}><option value="">全部</option>{['model_released', 'model_updated', 'product_launched', 'feature_added', 'capability_announced', 'api_changed', 'availability_changed', 'product_renamed', 'price_changed'].map(t => <option key={t}>{t}</option>)}</select></label>{!entityId && <label>关联实体（当前目录名称）<select value={chosenEntity} onChange={e => { setChosenEntity(e.target.value); setOffset(0); }}><option value="">全部</option>{directory.data?.items.map(e => <option value={e.id} key={e.id}>{e.kind} · {e.name}</option>)}</select></label>}{!catalog && <><label>有效日期起<input type="date" value={start} onChange={e => { setStart(e.target.value); setOffset(0); }}/></label><label>有效日期止<input type="date" value={end} onChange={e => { setEnd(e.target.value); setOffset(0); }}/></label><label>报道归档来源<select disabled={!!offline} title={offline ? "请使用本地完整版" : undefined} value={sourceId} onChange={e => { setSourceId(e.target.value); setOffset(0); }}><option value="">全部</option><option value="official">橘鸦日报官网</option><option value="legacy-github">历史 GitHub 归档</option></select></label><label>证据资格<select disabled={!!offline} title={offline ? "请使用本地完整版" : undefined} value={qualification} onChange={e => { setQualification(e.target.value); setOffset(0); }}><option value="">全部</option><option value="official_statement">官方声明</option><option value="juya_report">橘鸦日报报道</option><option value="rumor">传闻</option></select></label></>}</div><Load loading={data.isPending} error={data.error}/>{data.data && <><p className="subtle">共 {data.data.total} 个事件 · {catalog ? '当前事件目录（不参与历史投影）' : '历史投影'}</p>{!data.data.total && <Empty />}{data.data.items.map(e => <article key={e.id}><div className="row">{e.statuses.map(s => <Status key={s} value={s}/>)}<small>{e.type} · 修订 {e.revision}</small></div><h3><NavLink to={`/events/${e.id}`}>{e.title}</NavLink></h3>{e.assertions.map((a, i) => <p key={i}><TimeText time={a.valid_from}/> · {a.scope}</p>)}<small>系统记录：{e.recorded_at}</small></article>)}<div className="row"><button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 20))}>上一页</button><button disabled={offset + 20 >= data.data.total} onClick={() => setOffset(offset + 20)}>下一页</button></div></>}</>;
}
function Coverage() { const d = useData<{
    items: {
        organization: string;
        entity_id: string;
        verified: number;
        reported: number;
        needs_evidence: number;
        coverage: string;
    }[];
}>('organization-coverage'); return <div className="table-wrap"><table><thead><tr><th>机构</th><th>verified 事件</th><th>reported</th><th>待补证据</th><th>覆盖说明</th></tr></thead><tbody>{d.data?.items.map(r => <tr key={r.organization}><td><NavLink to={`/entities/${r.entity_id}`}>{r.organization}</NavLink></td><td>{r.verified}</td><td>{r.reported}</td><td>{r.needs_evidence}</td><td>{r.coverage}</td></tr>)}</tbody></table></div>; }
function ServingList({ entityId }: {
    entityId?: string;
}) { const d = useData<Page<{
    id: string;
    model_id: string;
    provider_id: string;
    channel: string;
    api_identifier: string;
    scope: string;
    status: string;
    support: {
        quote: string;
    };
    valid_from: Time;
    known_from: Time;
}>>('servings', { entity_id: entityId || '' }); return <><Load loading={d.isPending} error={d.error}/>{!d.data?.total && <Empty />}{d.data?.items.map(s => <article key={s.id}><Status value={s.status}/><h3>{s.api_identifier} · {s.channel}</h3><p>范围：{s.scope}</p><p>基础模型 <NavLink to={`/entities/${s.model_id}`}>{s.model_id}</NavLink></p><p>提供主体 <NavLink to={`/entities/${s.provider_id}`}>{s.provider_id}</NavLink></p><p>有效：<TimeText time={s.valid_from}/>；知识：<TimeText time={s.known_from}/></p><blockquote>{s.support.quote}</blockquote></article>)}</>; }
function Overview() { const m = useData<Meta>('meta'); return <><header><p className="eyebrow">RESEARCH WORKSPACE</p><h1>产业演化总览</h1><p>以证据查阅变化，以时间回放判断。</p></header><Load loading={m.isPending} error={m.error}/>{m.data && <><p className="subtle">当前档案统计 · 不代表所选历史日期的产业状态</p><div className="metrics">{[['已归档日报', m.data.counts.issues], ['结构化新闻', m.data.counts.news_items], ['verified 主张', m.data.current_assertion_statuses.verified], ['reported 主张', m.data.current_assertion_statuses.reported], ['候选队列', m.data.counts.event_candidates]].map(([k, v]) => <section key={k}><span>{k}</span><strong>{v}</strong></section>)}</div><p>最近成功同步：{m.data.last_successful_sync}</p><p>最近审核：{m.data.last_review}</p><h2>七组研究机构</h2><Coverage /><Entities organizations/><h2>档案缺口</h2><p>{m.data.catalog_gaps.join('、')}</p><p className="notice">日报历史按已归档期次展示。新闻数量与核验数量仅用于说明档案覆盖。</p><h2>已确认历史变化</h2><EventList /></>}</>; }
function Entities({ organizations = false }: {
    organizations?: boolean;
}) { const d = useData<Page<Entity>>('entities', { limit: '100', kind: organizations ? 'Organization' : '' }); return <><p className="subtle">当前身份目录。名称不作为所选历史时点的名称证明。</p><Load loading={d.isPending} error={d.error}/><div className="entity-grid">{d.data?.items.map(e => <article key={e.id}><small>{e.kind}</small><h3><NavLink to={`/entities/${e.id}`}>{e.name}</NavLink></h3><p>{e.identity_basis}</p></article>)}</div></>; }
function EntityDetail() { const { id } = useParams(); const d = useData<Page<Entity>>('entities', { limit: '100' }); const entity = d.data?.items.find(e => e.id === id); const r = useData<{
    relations: Record<string, unknown>[];
}>('relations', { entity_id: id || '' }); return <><h1>{entity?.name || '实体'}</h1>{entity?.kind === 'Organization' && atlasOrganizations.includes(entity.name) && <><Evolution mode="model" organization={entity.name} /><Evolution mode="product" organization={entity.name} /></>}<p className="subtle">当前目录标签 · {entity?.kind}</p><p>{entity?.identity_basis}</p><p className="notice">空白表示事实核验不足，不表示没有 AI 能力。下方事件按历史上下文筛选，不推断拥有、继承或蒸馏。</p><h2>历史事件</h2><EventList entityId={id}/><h2>证据支持的历史关系</h2><Load loading={r.isPending} error={r.error}/>{r.data?.relations.length ? r.data.relations.map((x, i) => <pre key={i}>{JSON.stringify(x, null, 2)}</pre>) : <Empty />}<h2>模型服务 · ModelServing</h2><ServingList entityId={id}/><h2>reported 与当前审核线索</h2><p className="subtle">当前事件目录，不是历史状态。</p><EventList entityId={id} catalog/></>; }
function EventDetail() {
    const { id } = useParams();
    const [params] = useSearchParams();
    const evidence = params.get('evidence');
    const d = useData<Detail>(`events/${id}`);
    useEffect(() => {
        if (evidence && d.data) document.getElementById(`evidence-${evidence}`)?.scrollIntoView();
    }, [d.data, evidence]);
    return <><h1>事件与证据</h1><code>{id}</code><Load loading={d.isPending} error={d.error}/>{d.data && <><h2>所选时间的状态</h2>{d.data.projection.length ? d.data.projection.map(e => <article key={e.id}><h3>{e.title}</h3>{e.assertions.map((a, i) => <div key={i}><Status value={a.status}/><p>{a.value}</p><p>范围：{a.scope}</p><p>有效时间：<TimeText time={a.valid_from}/></p><p>知识时间：<TimeText time={a.known_from}/></p></div>)}</article>) : <Empty />}<h2>完整修订审计</h2><p className="notice">以下为当前审计档案，包含所选日期之后的记录；不属于上方历史结论。</p>{d.data.audit_history.map((e, i) => <details key={i} open><summary>修订 {e.revision} · {e.type} · {e.title}</summary><p>系统记录：{e.recorded_at}</p><p>审核者：{e.reviewer}；依据：{e.reason}</p>{e.assertions.map((a, j) => <div className="assertion" key={j}><Status value={a.status}/><p>{a.value}</p><p>有效时间：<TimeText time={a.valid_from}/></p><p>知识时间：<TimeText time={a.known_from}/></p><p>{a.reason}</p>{a.evidence_ids.map(eid => <a key={eid} href={`#evidence-${eid}`} onClick={event => { event.preventDefault(); document.getElementById(`evidence-${eid}`)?.scrollIntoView(); }}>证据 {eid.slice(0, 8)} </a>)}</div>)}</details>)}<h2>证据档案</h2>{d.data.evidence.map(e => <article id={`evidence-${e.id}`} key={e.id}><h3>Evidence {e.id}</h3><Status value={e.qualification}/><h3>橘鸦日报报道 · {e.news_title}</h3><blockquote>{e.news_excerpt}</blockquote>{e.news_url && <p><a href={e.news_url} target="_blank" rel="noreferrer">已登记日报原始链接</a></p>}<h3>官方支持摘录</h3><blockquote>{e.quote || '仅有报道定位，未获得官方支持摘录。'}</blockquote><p>橘鸦日报报道：{e.source_url ? <a href={e.source_url} target="_blank" rel="noreferrer">报道引用的原链接</a> : '无安全外部链接'}</p>{e.official_document && <p>官方快照：<a href={e.official_document.url} target="_blank" rel="noreferrer">官方来源</a> · 观察于 {e.official_document.observed_at}</p>}<p>审核者：{e.reviewer} · {e.reason}</p><p>原件 SHA：<code>{e.artifact_sha}</code></p><p>版本 {e.version_id} · UTF-8 [{e.start_byte}, {e.end_byte})</p></article>)}</>}</>;
}
function CandidateDetail() { const { id } = useParams(); const d = useData<{
    id: string;
    title: string;
    news_id: string;
    history: {
        id: string;
        decision: string;
        actor: string;
        reason: string;
        recorded_at: string;
    }[];
    sources: {
        id: string;
        publisher: string;
        http_status: number | null;
        observed_at: string;
        outcome: string;
        limitations: string;
    }[];
    event_links: {
        event_id: string;
        revision_id: string;
    }[];
    evidence_ids: string[];
}>(`candidates/${id}`); return <><h1>候选审核详情</h1><p className="notice">当前审核档案，不是所选时间的确认状态。accepted 不等于 verified。</p><Load loading={d.isPending} error={d.error}/>{d.data && <><h2>{d.data.title}</h2><p>Candidate {id} · 原新闻 {d.data.news_id}</p><h2>决定历史</h2>{d.data.history.map(r => <article key={r.id}><Status value={r.decision}/><p>{r.actor} · {r.recorded_at}</p><p>{r.reason}</p></article>)}<h2>来源访问及资格</h2>{d.data.sources.length ? d.data.sources.map(r => <article key={r.id}><h3>{r.publisher} · HTTP {r.http_status ?? '未取得响应'}</h3><p>{r.observed_at} · {r.outcome}</p><p>{r.limitations}</p></article>) : <p>尚无来源核验记录。</p>}<h2>关联事件</h2>{d.data.event_links.length ? d.data.event_links.map(r => <p key={r.revision_id}><NavLink to={`/events/${r.event_id}`}>{r.event_id} · 修订 {r.revision_id}</NavLink></p>) : <p>尚未关联事件，不能视为已确认。</p>}<p>关联 Evidence：{d.data.evidence_ids.join('、') || '尚无'}</p></>}</>; }
function Decisions() { const i = useData<Page<{
    id: string;
    action: string;
    name?: string;
    reason: string;
    scope: string;
    status: string;
    actor: string;
}>>('identity-decisions', { limit: '100' }); const c = useData<Page<{
    id: string;
    reason: string;
    status: string;
    assertion_revision_ids?: string[];
    relation_revision_ids?: string[];
    evidence_ids: string[];
    incompatibility_basis: string;
}>>('conflicts', { limit: '100' }); return <><h2>身份决策 · 按历史上下文</h2>{i.data?.items.map(r => <article key={r.id}><Status value={r.status}/><h3>{r.action} · {r.name || r.id}</h3><p>{r.scope}</p><p>{r.actor} · {r.reason}</p></article>)}{!i.data?.total && <Empty />}<h2>冲突观察 · 按历史上下文</h2>{c.data?.items.map(r => <article key={r.id}><Status value={r.status}/><h3>{r.incompatibility_basis}</h3><p>{r.reason}</p><p>双方断言版本：{r.assertion_revision_ids?.join('、')}</p><p>双方关系版本：{r.relation_revision_ids?.join('、')}</p><p>证据：{r.evidence_ids.join('、')}</p></article>)}{!c.data?.total && <p>没有符合当前查询条件的已登记冲突。不代表已自动证明所有主张互相一致。</p>}</>; }
function Quality() { const d = useData<Page<Candidate>>('candidates', { limit: '100' }); return <><h1>质量与审核工作台</h1><p className="notice">当前只读审核目录。accepted 是审核决定，不等于 verified。写入继续使用显式 CLI。</p><Load loading={d.isPending} error={d.error}/>{d.data?.items.map(c => <article key={c.id}><Status value={c.status}/><h3><NavLink to={`/quality/${c.id}`}>{c.title}</NavLink></h3><p>{c.organization_key} · Candidate {c.id}</p><p>原新闻：{c.news_id}</p><p>{c.reason}</p></article>)}<Decisions /></>; }
const atlasRoutes = ['/', '/history', '/history/china', '/paradigms', '/models', '/products'];
const primaryNavigation = [
    ['/', 'AI 演化总览'], ['/history', '历史里程碑'], ['/paradigms', '技术范式'],
    ['/models', '模型演化'], ['/products', '产品演化'], ['/sources', '信息源检索'],
];
const secondaryTitles: Record<string, string> = {
    '/history/china': '中国 AI 历史里程碑',
    '/observations': '产业演化总览',
    '/events': '演化事件库',
    '/catalog': '当前事件目录',
    '/organizations': '研究机构',
    '/entities': '实体目录',
    '/quality': '质量与审核',
};
const detailTitles: Record<string, string> = {
    products: '产品详情', knowledge: '知识阅读', sources: '资料详情',
    events: '事件与证据', entities: '实体详情', quality: '候选审核详情',
};

function routeTitle(pathname: string, search: string) {
    if (pathname === '/') return pageTitle();
    if (import.meta.env.MODE === 'public-static' && pathname === '/about') return '关于' + brand.title;
    if (pathname === '/models' && new URLSearchParams(search).has('node')) return pageTitle('模型详情');
    const [, section, id] = pathname.split('/');
    return pageTitle(secondaryTitles[pathname] ??
        (id ? detailTitles[section] : primaryNavigation.find(([path]) => path === pathname)?.[1]));
}

function App() {
    const { pathname, key, search, state } = useLocation();
    const navigation = useNavigationType();
    const positions = useRef(new Map<string, number>());
    const previousPath = useRef(pathname);
    const title = routeTitle(pathname, search);
    useLayoutEffect(() => {
        document.title = title;
    }, [title]);
    useEffect(() => {
        const previous = window.history.scrollRestoration;
        window.history.scrollRestoration = 'manual';
        return () => { window.history.scrollRestoration = previous; };
    }, []);
    useLayoutEffect(() => {
        const changedPage = previousPath.current !== pathname;
        previousPath.current = pathname;
        const restore = (state as ReadingOrigin | null)?.restoreScroll;
        const saved = navigation === 'POP' ? positions.current.get(key) : undefined;
        const target = new URLSearchParams(search);
        const nativeTarget = pathname.startsWith('/knowledge/') || target.has('update');
        const nextScroll = saved ?? restore ?? (changedPage && !nativeTarget ? 0 : undefined);
        const remember = () => positions.current.set(key, window.scrollY);
        window.addEventListener('scroll', remember, { passive: true });
        const frame = requestAnimationFrame(() => {
            if (nextScroll !== undefined) window.scrollTo(0, nextScroll);
            remember();
        });
        return () => {
            cancelAnimationFrame(frame);
            window.removeEventListener('scroll', remember);
        };
    }, [key, navigation, pathname, search, state]);
    const [params] = useSearchParams();
    const historical = ledgerContext(params);
    const to = (path: string) => !atlasRoutes.includes(path) && historical.size ? path + '?' + historical : path;
    const atlas = atlasRoutes.includes(pathname) || pathname.startsWith('/knowledge/') || pathname.startsWith('/products/');
    const sources = pathname === '/sources' || pathname.startsWith('/sources/');
    return <div className="shell atlas-shell">
        <aside>
            <Link className="atlas-brand" to="/" aria-label={`${brand.name}，返回 AI 演化总览`}>
                <span className="atlas-brand-name">{brand.name}</span>
                <span className="atlas-brand-english">{brand.english}</span>
            </Link>
            <nav aria-label="主导航">{primaryNavigation.map(([path, title]) =>
                <RouterNavLink key={path} to={to(path)} end={path === '/'}>{title}</RouterNavLink>)}</nav>
        </aside>
        <main><AtlasDataGate>
            {import.meta.env.MODE !== 'public-static' && !atlas && !sources && publication && <p className="notice">
                {publication.mode === 'simulation' ? '隔离模拟发布' : '已批准的本地发布'} · 版次 {publication.release_id.slice(0, 12)}
            </p>}
            {atlas ? <>
                {offline && <small className="atlas-reading-meta" data-review-banner>离线审阅版</small>}
                <Routes>
                    <Route path="/" element={<AtlasHome />} />
                    <Route path="/history" element={<HistoryHome />} />
                    <Route path="/history/china" element={<HistoryHome />} />
                    <Route path="/paradigms" element={<Paradigms />} />
                    <Route path="/models" element={<Evolution mode="model" />} />
                    <Route path="/products" element={<Evolution mode="product" />} />
                    <Route path="/products/:id" element={<ProductPage key={pathname} />} />
                    <Route path="/knowledge/:id" element={<KnowledgeReading key={pathname} />} />
                </Routes>
            </> : sources ? <Routes>
                <Route path="/sources" element={<SourceSearch />} />
                <Route path="/sources/:id" element={<SourceSearch />} />
            </Routes> : import.meta.env.MODE === 'public-static' ? <Routes>
                <Route path="/about" element={<About />} />
                <Route path="/ledger" element={<Navigate replace to="/" />} />
                <Route path="*" element={<section className="atlas-section"><h1>本版未收录该页面</h1>
                    <Link to="/">返回演化总览</Link></section>} />
            </Routes> : <>
                <OfflineNotice /><HistoryBar />
                <SnapshotBoundary><Routes>
                    <Route path="/observations" element={<Overview />} />
                    <Route path="/events" element={<><h1>演化事件库</h1><EventList /></>} />
                    <Route path="/catalog" element={<><h1>当前事件目录</h1><EventList catalog /></>} />
                    <Route path="/events/:id" element={<EventDetail />} />
                    <Route path="/organizations" element={<><h1>研究机构</h1><Entities organizations /></>} />
                    <Route path="/entities" element={<><h1>实体目录</h1><Entities /></>} />
                    <Route path="/entities/:id" element={<EntityDetail />} />
                    <Route path="/quality" element={<Quality />} />
                    <Route path="/quality/:id" element={<CandidateDetail />} />
                </Routes></SnapshotBoundary>
            </>}
            {import.meta.env.MODE !== 'public-static' && !atlas && !sources && <nav className="atlas-research-menu" aria-label="研究工具">
                <Link to={to('/organizations')}>机构研究</Link>
                <Link to={to('/observations')}>数据观察</Link>
                <Link to={to('/events')}>事件与证据</Link>
                <Link to={to('/catalog')}>当前事件目录</Link>
                <Link to={to('/entities')}>实体目录</Link>
                <Link to={to('/quality')}>质量与审核</Link>
            </nav>}
        </AtlasDataGate>
            <footer className={import.meta.env.MODE === 'public-static' ? 'reader-footer' : undefined}>
                {brand.title}
                {import.meta.env.MODE === 'public-static' && <Link to="/about">关于观变</Link>}
            </footer>
        </main>
    </div>;
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><QueryClientProvider client={queryClient}><HashRouter><App /></HashRouter></QueryClientProvider></React.StrictMode>);
