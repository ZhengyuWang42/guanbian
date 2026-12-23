import { useEffect, useMemo } from 'react';
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom';
import { ProfileReading, ExternalLink, safeSourceUrl } from './AtlasDetail';
import { productHistoryEvolution, productKnowledge } from './atlas-data';
import { knowledgeById, knowledgePath, readingTarget, type ProductFeature } from './knowledge';
import { officialLinkLabels, productPagePath, productReferenceLink, productUpdates, updateTypes, type ProductUpdate } from './product-history';
import { SourceDate } from './SourceDate';
import { ResearchLink, type ReadingOrigin } from './ResearchAtlas';
import { displayLabel } from './display-label';
import { importanceFor } from './presentation';

const pageSize = 12;
const sections = { overview: '产品概览', updates: '产品更新', features: '功能演化', models: '关联模型' };
type Section = keyof typeof sections;

function UpdateCard({ row, selected, features = [], origin }: {
    row: ProductUpdate; selected?: boolean; features?: ProductFeature[]; origin?: ReadingOrigin | null;
}) {
    const node = row.node;
    const scope = node.product?.scope;
    const change = node.product?.change && node.product.change !== node.summary ? node.product.change : undefined;
    return <li className="product-update" id={'update-' + node.id} tabIndex={-1} data-update-id={node.id}
        data-important={row.important || undefined} aria-current={selected ? 'true' : undefined}>
        <div><SourceDate date={node.time} /><span className="product-update-type">{row.type}</span></div>
        <h3 className="atlas-node-label" data-important={row.important || undefined}>{row.title}</h3>
        {node.summary && node.summary !== node.title && <p>{node.summary}</p>}
        {change && <p>{change}</p>}
        {scope && scope !== node.title && <p className="atlas-reading-meta">{scope}</p>}
        <p className="product-update-links">
            {row.sources.map(source => <ExternalLink key={source.url} url={source.url}>
                {source.display_title || '原始资料'}</ExternalLink>)}
            {node.product?.refs?.filter(ref => ref.kind !== 'product').map(ref => <ResearchLink
                key={ref.id} to={productReferenceLink(ref)}>{ref.title}</ResearchLink>)}
            {features.map(feature => <Link key={feature.id}
                to={productPagePath(feature.product, { tab: 'features', feature: feature.id })}
                state={origin}>{feature.title}</Link>)}
            {node.product?.daily && <ResearchLink to={node.product.daily.path}>{node.product.daily.title}</ResearchLink>}
        </p>
    </li>;
}

export function ProductPage() {
    const { id } = useParams();
    const [params, setParams] = useSearchParams();
    const location = useLocation();
    const origin = location.state as ReadingOrigin | null;
    const product = productKnowledge?.products[id ?? ''];
    const nodes = useMemo(() => product ? productHistoryEvolution.items.filter(
        node => node.product?.product_id === product.id) : [], [product]);
    const updates = useMemo(() => product ? productUpdates(product, nodes, key => !!importanceFor('product', key, true)) : [],
        [product, nodes]);
    const byUpdateId = useMemo(() => new Map(updates.flatMap(row => row.aliases.map(key => [key, row]))), [updates]);
    const article = product && knowledgeById.get('product-' + product.anchor);
    const features = article?.features ?? [];
    const journey = article?.product_history_chapter ? features[0] : undefined;
    const featuresByUpdate = new Map<ProductUpdate, ProductFeature[]>();
    for (const feature of features) {
        for (const row of new Set(feature.events.flatMap(event => {
            const match = byUpdateId.get(event.node);
            return match ? [match] : [];
        }))) {
            const matches = featuresByUpdate.get(row) ?? [];
            matches.push(feature);
            featuresByUpdate.set(row, matches);
        }
    }
    const models = nodes.flatMap(node => (node.product?.refs ?? []).filter(ref => ref.kind === 'model')
        .map(ref => ({ ref, node }))).sort((a, b) => (b.node.time?.value ?? '').localeCompare(a.node.time?.value ?? ''));
    const knownModels = [...new Map(models.map(row => [
        [row.node.time?.value, row.ref.id, row.ref.label, row.node.product?.scope].join('|'), row,
    ])).values()];
    const topics = [...new Set(updates.flatMap(row => row.node.product?.topic ?? []))];
    const tabs: Section[] = ['overview'];
    const officialLinks = productKnowledge?.official_links?.[id ?? ''];
    if (updates.length || officialLinks?.changelog || officialLinks?.releases) tabs.push('updates');
    if (features.length || topics.length) tabs.push('features');
    if (knownModels.length) tabs.push('models');
    const section = tabs.find(tab => tab === params.get('tab')) ?? 'overview';
    const focused = params.get('update');
    const selected = focused && byUpdateId.get(focused);
    const query = params.get('q') ?? '';
    const searchTerms = query.normalize('NFKC').toLowerCase().split(/\s+/).filter(Boolean);
    const isFeatured = params.get('scope') === 'featured' ||
        (!params.has('scope') && !focused && !params.get('topic') && !query && !params.get('year') && !params.get('type'));
    const year = params.get('year');
    const type = params.get('type');
    const topic = params.get('topic');
    const recentImportant = updates.filter(row => row.important || row.node.product?.primary);
    const featured = new Set(recentImportant);
    const filtered = updates.filter(row => {
        if (row === selected) return true;
        if ((isFeatured && featured.size && !featured.has(row)) ||
            (year && !row.node.time?.value.startsWith(year)) || (type && row.type !== type) ||
            (topic && row.node.product?.topic !== topic)) return false;
        if (!searchTerms.length) return true;
        const text = [row.title, row.node.summary, row.type, row.node.product?.topic, row.node.product?.change,
            row.node.product?.scope, ...row.node.product?.refs?.map(ref => ref.title) ?? []]
            .filter(Boolean).join(' ').normalize('NFKC').toLowerCase();
        return searchTerms.every(term => text.includes(term));
    });
    const limit = Math.max(pageSize, Number(params.get('limit')) || pageSize);
    const offset = selected ? Math.floor(filtered.indexOf(selected) / pageSize) * pageSize : 0;
    const shown = filtered.slice(offset, offset + limit);
    const groups = new Map<string, ProductUpdate[]>();
    for (const row of shown) {
        const group = row.node.time!.value.slice(0, 4);
        const rows = groups.get(group) ?? [];
        rows.push(row);
        groups.set(group, rows);
    }
    useEffect(() => {
        if (section !== 'updates' || !selected) return;
        const element = document.getElementById('update-' + selected.node.id);
        element?.focus({ preventScroll: true });
        element?.scrollIntoView({ block: 'start' });
    }, [section, selected]);
    useEffect(() => {
        if (origin?.restoreScroll === undefined && !focused) window.scrollTo(0, 0);
    }, [id, focused, origin?.restoreScroll]);
    if (!product || !productKnowledge) return <section className="atlas-section"><h1>本版暂无该产品</h1>
        <Link to="/products?view=catalog">打开产品目录</Link></section>;

    const siblings = Object.values(productKnowledge.products).filter(entry => entry.id !== product.id && entry.family === product.family);
    const portfolio = Object.values(productKnowledge.products).filter(entry => entry.organization === product.organization && entry.id !== product.id);
    const relatedProducts = [...new Map(nodes.flatMap(node => (node.product?.refs ?? [])
        .filter(ref => ref.kind === 'product').map(ref => [ref.id, ref] as const))).values()];
    const back = origin?.atlasReturn?.startsWith('/') && !origin.atlasReturn.startsWith('//') ? origin.atlasReturn : '/products?view=catalog';
    const years = [...new Set(updates.map(row => row.node.time!.value.slice(0, 4)))];
    const launch = byUpdateId.get(product.anchor);
    const overviewUpdates = [...new Set([launch, ...(recentImportant.length ? recentImportant : updates)])]
        .filter((row): row is ProductUpdate => !!row).slice(0, 3);
    const aliases = product.aliases.filter(alias => alias !== product.name);
    const officialEntry = productKnowledge.organizations && Object.values(productKnowledge.organizations)
        .find(organization => organization.name === product.organization)?.homepage;
    const updateQuery = (values: Record<string, string>, replace = false) => {
        const query = new URLSearchParams(params);
        for (const [key, value] of Object.entries(values)) value ? query.set(key, value) : query.delete(key);
        setParams(query, { state: origin, replace, preventScrollReset: true });
    };
    const filters = (values: Record<string, string>) => updateQuery({ ...values, update: '', limit: '' });
    const updateLink = (node: string) => byUpdateId.has(node)
        ? productPagePath(product.id, { tab: 'updates', update: node, scope: 'all' }) : '/products?node=' + encodeURIComponent(node);

    return <section className="product-profile" data-testid="product-profile">
        <Link to={back} state={{ restoreScroll: origin?.atlasScroll }}>← 返回{back.startsWith('/products') ? '产品演化' : '上一页'}</Link>
        <header className="product-profile-head">
            <p className="atlas-reading-meta">{displayLabel(
                product.organization === product.name ? '' : product.organization,
                productKnowledge.families[product.family]?.title === product.name ? '' : productKnowledge.families[product.family]?.title)}</p>
            <h1>{product.name}</h1>
            <div className="product-profile-meta">
                <SourceDate date={product.time && { ...product.time, label: product.time.role }} />
                <span>{product.category}</span>{product.state && <span>{product.state}</span>}
            </div>
            {officialLinks && <nav className="product-update-links product-official-links" aria-label="产品官方入口">
                {Object.entries(officialLinkLabels).map(([kind, label]) => {
                    const url = officialLinks[kind as keyof typeof officialLinkLabels];
                    return url && <ExternalLink key={kind} url={url}>{label}</ExternalLink>;
                })}
            </nav>}
        </header>
        <nav className="atlas-tabs product-tabs" aria-label="产品栏目">
            {tabs.map(tab => <Link key={tab} to={productPagePath(product.id, tab === 'overview' ? undefined : { tab })}
                aria-current={tab === section ? 'page' : undefined} state={origin}>{sections[tab]}</Link>)}
        </nav>
        {section === 'overview' && <>
            {product.summary && <section className="product-profile-section">
                <h2>产品概览 · 涵盖历次更新</h2><p>{product.summary}</p>
            </section>}
            <ProfileReading profile={product.profile} />
            {!!updates.length && <section className="product-profile-section" data-testid="product-journey">
                <h2>主要发展阶段</h2>
                {journey && <p>{journey.summary}</p>}
                {journey ? <ol className="product-journey-list">{[...journey.events].sort((a, b) => a.time.value.localeCompare(b.time.value)).map(event =>
                    <li key={event.node}><SourceDate date={event.time} />
                        <Link to={updateLink(event.node)} state={origin}>{event.title}</Link>
                        <p>{event.description}</p></li>)}</ol>
                    : <ul className="product-update-list">{overviewUpdates.map(row =>
                        <UpdateCard key={row.node.id} row={row} features={featuresByUpdate.get(row)} origin={origin} />)}</ul>}
                <nav className="atlas-reading-jumps" aria-label="产品进一步阅读">
                    <Link to={productPagePath(product.id, { tab: 'updates' })} state={origin}>浏览产品更新</Link>
                    {article && <ResearchLink to={article.product_history_chapter
                        ? readingTarget(article.id, 'chapter', article.product_history_chapter) : knowledgePath(article.id)}>
                        {article.product_history_chapter ? '读完整产品发展史' : '读产品知识'}
                    </ResearchLink>}
                </nav>
            </section>}
            <details className="product-profile-section">
                <summary>产品渠道与原始资料</summary>
                {product.scope && <p>{product.scope}</p>}
                {!!aliases.length && <p>其他名称 · {aliases.join('、')}</p>}
                <p className="product-update-links">
                    {product.sources.filter(source => safeSourceUrl(source.url)).map(source => <ExternalLink key={source.url} url={source.url}>
                        {source.display_title || '产品官方资料'}</ExternalLink>)}
                    {officialEntry && <ExternalLink url={officialEntry}>{product.organization} 官网</ExternalLink>}
                    {article && !updates.length && <ResearchLink to={knowledgePath(article.id)}>读产品知识</ResearchLink>}
                </p>
            </details>
            {!!siblings.length && <section className="product-profile-section"><h2>同一产品线</h2>
                <ul className="product-siblings">{siblings.map(entry => <li key={entry.id}>
                    <ResearchLink to={productPagePath(entry.id)}>{entry.name}</ResearchLink>
                    {entry.state && <small>{entry.state}</small>}</li>)}</ul>
            </section>}
            {!!relatedProducts.length && <section className="product-profile-section"><h2>相关产品与渠道</h2>
                <ul className="product-siblings">{relatedProducts.map(ref => <li key={ref.id}>
                    <ResearchLink to={productReferenceLink(ref, productKnowledge)}>{ref.title}</ResearchLink>
                    <small>{ref.label}</small></li>)}</ul>
            </section>}
            {!!portfolio.length && <details className="product-profile-section"><summary>{product.organization} 的其他产品</summary>
                <ul className="product-siblings">{portfolio.map(entry => <li key={entry.id}>
                    <ResearchLink to={productPagePath(entry.id)}>{entry.name}</ResearchLink></li>)}</ul></details>}
        </>}
        {section === 'updates' && <section className="product-profile-section" data-testid="product-updates">
            <h2>产品更新</h2>
            <div className="product-update-controls">
                <label className="product-changelog-search">查找产品更新<input type="search" value={query}
                    placeholder="标题、功能或版本" onChange={event => updateQuery({
                        q: event.target.value, update: '', limit: '',
                    }, true)} /></label>
                <label>显示<select value={isFeatured ? 'featured' : 'all'} onChange={event => filters({ scope: event.target.value, topic: '' })}>
                    <option value="featured">重点更新</option><option value="all">全部更新</option></select></label>
                <label>年份<select value={year ?? ''} onChange={event => filters({ year: event.target.value })}>
                    <option value="">全部年份</option>{years.map(value => <option key={value}>{value}</option>)}</select></label>
                <label>类型<select value={type ?? ''} onChange={event => filters({ type: event.target.value })}>
                    <option value="">全部类型</option>{[...new Set(Object.values(updateTypes))].map(value => <option key={value}>{value}</option>)}
                </select></label>
                {topic && <button type="button" onClick={() => filters({ topic: '' })}>{topic} · 清除主题</button>}
                {(year || type || topic || query || isFeatured) && <button type="button"
                    onClick={() => filters({ year: '', type: '', topic: '', q: '', scope: 'all' })}>查看全部记录</button>}
            </div>
            <p data-testid="changelog-total" aria-live="polite">已收录 {updates.length} 条更新
                {filtered.length !== updates.length && `，当前 ${filtered.length} 条`}</p>
            {!filtered.length && <p>{updates.length ? '当前条件没有更新记录。' : '目前暂无带明确日期的更新。上方可继续查阅产品官方资料。'}</p>}
            {[...groups].map(([group, rows]) => <section key={group} className="product-update-year" aria-label={group}>
                <h3>{group}</h3><ul className="product-update-list">{rows.map(row =>
                    <UpdateCard key={row.node.id} row={row} selected={row === selected}
                        features={featuresByUpdate.get(row)} origin={origin} />)}</ul></section>)}
            {offset > 0 && <button type="button" onClick={() => filters({ scope: 'all' })}>从最新更新开始</button>}
            {filtered.length > offset + shown.length && <button type="button" onClick={() => updateQuery({ limit: String(limit + pageSize) })}>
                继续加载 · {offset + shown.length} / {filtered.length}</button>}
        </section>}
        {section === 'features' && <section className="product-profile-section" data-testid="product-features">
            <h2>功能演化</h2>
            {features.map(feature => <details key={feature.id} open={params.get('feature') === feature.id || undefined}>
                <summary>{feature.title}</summary><p>{feature.summary}</p>
                <ul className="product-feature-events">{[...feature.events].sort((a, b) => a.time.value.localeCompare(b.time.value)).map(event =>
                    <li key={event.node} data-feature-node={event.node}><SourceDate date={event.time} /> · <Link
                        className="atlas-node-label" data-important={!!importanceFor('product', event.node, true) || undefined}
                        to={updateLink(event.node)} state={origin}>{event.title}</Link>
                        <p>{event.description}</p>{event.scope && <small>{event.scope}</small>}
                        <p><ExternalLink url={event.url}>原始资料</ExternalLink></p></li>)}</ul>
            </details>)}
            {!!topics.length && <div className="product-profile-section"><h3>按更新主题浏览</h3>
                <ul className="product-siblings">{topics.map(value => <li key={value}><Link
                    to={productPagePath(product.id, { tab: 'updates', scope: 'all', topic: value })} state={origin}>{value}</Link></li>)}</ul>
            </div>}
        </section>}
        {section === 'models' && <section className="product-profile-section" data-testid="product-models">
            <h2>关联模型</h2>
            <ul className="product-feature-events">{knownModels.map(({ ref, node }) =>
                <li key={node.id + ref.id + ref.label}><ResearchLink to={productReferenceLink(ref)}>{ref.title}</ResearchLink>
                    <p>{ref.label} · <SourceDate date={node.time} />{node.product?.scope && ' · ' + node.product.scope}</p>
                    <Link to={updateLink(node.id)} state={origin}>{node.title}</Link></li>)}</ul>
        </section>}
    </section>;
}
