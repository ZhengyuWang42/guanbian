import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AtlasTimeline } from './AtlasCharts';
import { AtlasDetail, detailAnchor, safeSourceUrl, type DetailAnchor, type SelectAtlasNode } from './AtlasDetail';
import { detailFor, productHistoryEvolution, timelineYears, type AtlasNode } from './atlas-data';
import { inProductLevel, productPagePath, productReferenceLink, type ProductEntry, type ProductKnowledge, type ProductLevel } from './product-history';
import { SourceDate } from './SourceDate';
import { productDisplayTracks, type DisplayTrack } from './timeline-layout';
import { addReading, hasInteractiveKnowledge, knowledgeById, readingTarget } from './knowledge';
import { ReadingDirectory } from './KnowledgeReading';
import { ModelOrganizations } from './ModelOrganizations';
import { ResearchLink } from './ResearchAtlas';
import { useAtlasViewState } from './view-state';
import { displayLabel, updateTitle } from './display-label';
import { featuredProducts, importanceFor, inSeries } from './presentation';

const levels: [ProductLevel, string][] = [
    ['evolution', '重点产品演化'], ['features', '完整产品演化'], ['materials', '全部资料'],
];
const kindLabels = { Product: '独立产品', Framework: '开发框架', Platform: '开发平台', Runtime: '运行时' };

function ProductCatalog({ products, nodes, onLocate, undated }: {
    products: ProductEntry[]; nodes: AtlasNode[]; onLocate: (id: string) => void; undated: boolean;
}) {
    const [params, setParams] = useSearchParams();
    const query = params.get('catalog-q') ?? '';
    const page = Math.max(0, Number.parseInt(params.get('catalog-page') ?? '', 10) || 0);
    const update = (key: string, value: string) => setParams(previous => {
        const next = new URLSearchParams(previous);
        if (key === 'catalog-q') next.delete('catalog-page');
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
    }, { replace: true });
    const byProduct = new Map<string, AtlasNode[]>();
    for (const node of nodes) {
        if (!node.product?.product_id || node.product.role === 'report') continue;
        const children = byProduct.get(node.product.product_id) ?? [];
        children.push(node);
        byProduct.set(node.product.product_id, children);
    }
    const terms = query.toLocaleLowerCase().trim().split(/\s+/);
    const rows = products.map(product => {
        const history = byProduct.get(product.id) ?? [];
        const models = [...new Set(history.flatMap(node => node.product?.refs?.filter(item => item.kind === 'model')
            .map(item => item.title) ?? []))];
        const stages = history.filter(node => node.product?.role !== 'product' && node.product?.primary)
            .sort((a, b) => (b.time?.value ?? '').localeCompare(a.time?.value ?? ''));
        return { product, history, models, stages };
    }).filter(({ product, history, models }) => {
        if (undated && product.time) return false;
        const text = [product.name, ...product.aliases, product.organization, product.category, product.summary,
            ...models, ...history.map(node => node.title)].join(' ').toLocaleLowerCase();
        return terms.every(term => text.includes(term));
    }).sort((a, b) => (a.product.time?.value ?? '9999').localeCompare(b.product.time?.value ?? '9999'));
    const pageSize = 20;
    const pages = Math.max(1, Math.ceil(rows.length / pageSize));
    const current = Math.min(page, pages - 1);
    return <section className="atlas-model-catalog" aria-label="产品目录" data-testid="product-catalog">
        <div className="atlas-catalog-controls">
            <label>搜索产品<input type="search" value={query} placeholder="产品、历史名称、功能或关联模型"
                onChange={event => update('catalog-q', event.target.value)} /></label>
            <span aria-live="polite" data-testid="product-catalog-count">{rows.length} 个产品和开发入口</span>
        </div>
        <div className="atlas-catalog-table"><table>
            <thead><tr><th>产品</th><th>公开或观察时间</th><th>应用类别</th><th>核心功能</th><th>历史变化</th><th>关联模型</th><th>原始资料</th></tr></thead>
            <tbody>{rows.slice(current * pageSize, (current + 1) * pageSize).map(({ product, stages, models }) => {
                const source = product.sources.find(item => safeSourceUrl(item.url));
                return <tr key={product.id} data-product-row={product.id}>
                    <td><ResearchLink className="text-button" to={productPagePath(product.id)}>{product.name}</ResearchLink>
                        <small>{displayLabel(product.organization === product.name ? '' : product.organization,
                            kindLabels[product.kind], product.state)}</small>
                        <button type="button" onClick={() => onLocate(product.id)}>查看产品时间轴</button></td>
                    <td><SourceDate date={product.time ? { ...product.time, label: product.time.role } : null} /></td>
                    <td>{product.category}</td>
                    <td>{product.summary}</td>
                    <td>{stages.length ? stages.slice(0, 3).map(node => node.title).join('、') : '见产品详情'}</td>
                    <td>{models.slice(0, 3).join('、') || '—'}{models.length > 3 && <small>共 {models.length} 个</small>}</td>
                    <td>{source && <a href={source.url} target="_blank" rel="noopener noreferrer">{source.kind}</a>}</td>
                </tr>;
            })}</tbody>
        </table></div>
        {!rows.length && <p className="atlas-empty">没有匹配产品。</p>}
        {pages > 1 && <div className="atlas-catalog-pagination">
            <button disabled={!current} type="button" onClick={() => update('catalog-page', String(current - 1))}>上一页</button>
            <span>{current + 1} / {pages}</span>
            <button disabled={current === pages - 1} type="button" onClick={() => update('catalog-page', String(current + 1))}>下一页</button>
        </div>}
    </section>;
}

export function ProductHistory({ knowledge, organization }: { knowledge: ProductKnowledge; organization?: string }) {
    const [params, setParams] = useSearchParams();
    const [anchor, setAnchor] = useState<DetailAnchor>();
    const viewKey = 'products:' + (organization ?? 'all');
    const [folded, setFolded] = useAtlasViewState<string[]>(viewKey + ':folded', []);
    const [expanded, setExpanded] = useAtlasViewState<string[]>(viewKey + ':expanded', []);
    const prefix = organization ? 'product-' : '';
    const read = (key: string) => params.get(prefix + key) ?? '';
    const orgs = [...new Set(Object.values(knowledge.families).map(family => family.organization))];
    const registry = knowledge.organizations ? Object.values(knowledge.organizations) : undefined;
    const selectedOrgs = organization ? [organization] : params.getAll('org').filter(org => orgs.includes(org));
    const includesOrg = (org?: string) => !selectedOrgs.length || !!org && selectedOrgs.includes(org);
    const catalog = read('view') === 'catalog';
    const layer = ['curated', 'historical', 'report'].includes(read('content')) ? read('content') : '';
    const level = levels.find(([id]) => id === read('level'))?.[0] ?? (layer === 'report' ? 'materials' : 'evolution');
    const legacyTrack = knowledge.legacy_tracks[read('family')];
    const family = legacyTrack ? '' : read('family');
    const selectedProduct = read('product') || Object.values(knowledge.products).find(product => product.track === legacyTrack)?.id || '';
    const category = read('category') === '办公与生产力' ? '企业应用与工作流' : read('category');
    const kind = read('layer');
    const importantOnly = read('focus') === 'important';
    const productKind = read('kind');
    const state = read('state');
    const globalFocus = !selectedOrgs.length && !family && !selectedProduct && !category && !kind && !productKind && !state && !layer;
    const scenarioTracks = read('tracks') === 'scenario' || (globalFocus && level === 'evolution' && !read('tracks'));
    const states = [...new Set(Object.values(knowledge.products).map(entry => entry.state ?? '状态待核'))];
    const categories = [...new Set(Object.values(knowledge.products).map(product => product.category))];
    const families = Object.values(knowledge.families).filter(entry => includesOrg(entry.organization));
    const choices = Object.values(knowledge.products).filter(product => includesOrg(product.organization) &&
        (!family || product.family === family) && (!category || product.category === category) &&
        (!kind || (product.kind === 'Platform' ? 'Product' : product.kind) === kind) &&
        (!productKind || product.kind === productKind) &&
        (!state || (product.state ?? '状态待核') === state));
    const products = choices.filter(product => !selectedProduct || selectedProduct === product.id);
    const trackSet = new Set(products.map(product => product.track));
    const scopedItems = family || selectedProduct ? productHistoryEvolution.items.map(inSeries) : productHistoryEvolution.items;
    const filtered = scopedItems.filter(node => includesOrg(node.organization) &&
        (!family && !selectedProduct && !category && !kind && !productKind && !state || trackSet.has(node.track)) &&
        (!layer || (layer === 'report' ? !!node.report_id : layer === 'historical' ? !!node.reference_edition && !node.report_id : !node.reference_edition && !node.report_id)));
    const visible = filtered.filter(node => !folded.includes(node.organization) &&
        (!importantOnly || !!importanceFor('product', node.id, node.withinSeries)) &&
        (inProductLevel(node, level) || level === 'evolution' && !!importanceFor('product', node.id, node.withinSeries)) &&
        (!globalFocus || level !== 'evolution' || !!importanceFor('product', node.id, node.withinSeries) ||
            node.product?.role === 'product' && featuredProducts.has(node.product.product_id)));
    const visibleTracks = new Set(visible.map(node => node.track));
    const lanes = productHistoryEvolution.tracks.filter(track => visibleTracks.has(track.id));
    const productByTrack = new Map(Object.values(knowledge.products).map(item => [item.track, item]));
    const tracks = scenarioTracks ? productDisplayTracks(lanes) : orgs.filter(includesOrg).flatMap(org => {
        const groups = new Map<string, DisplayTrack>();
        for (const track of lanes.filter(item => item.organization === org)) {
            const group = productByTrack.get(track.id)?.family;
            if (!group || family || selectedProduct || expanded.includes(org)) {
                groups.set(track.id, { ...track, label: displayLabel(org, track.label) });
            } else if (groups.has(group)) {
                groups.get(group)?.members?.push(track);
            } else {
                groups.set(group, { id: group, label: displayLabel(org, knowledge.families[group].title), members: [track] });
            }
        }
        return [...groups.values()];
    });
    const grouped = new Set(tracks.filter(track => (track.members?.length ?? 0) > 1)
        .flatMap(track => track.members?.map(member => member.id) ?? []));
    const chartNodes = visible.map(node => node.product && node.product.role !== 'product' && !node.label
        ? { ...node, label: grouped.has(node.track) && !node.report_id
            ? displayLabel(node.english, updateTitle(node.english, node.title)) : node.title }
        : node);
    const selected = scopedItems.find(node => node.id === read('node') && (!organization || node.organization === organization));

    function change(values: Record<string, string>) {
        const next = new URLSearchParams(params);
        for (const [key, value] of Object.entries(values)) {
            if (value) next.set(prefix + key, value);
            else next.delete(prefix + key);
        }
        setParams(next, { replace: true });
    }
    function filter(values: Record<string, string>) { change({ ...values, node: '' }); }
    const select: SelectAtlasNode = (id, origin) => { setAnchor(origin); change({ node: id }); };
    function selectOrgs(selection: string[]) {
        const next = new URLSearchParams(params);
        next.delete('org');
        for (const org of selection) {
            next.append('org', org);
        }
        for (const key of ['family', 'product', 'node']) next.delete(key);
        setParams(next, { replace: true });
    }
    function toggle(values: string[], name: string) {
        return values.includes(name) ? values.filter(item => item !== name) : [...values, name];
    }
    function locate(id: string) {
        filter({ product: id, view: '', date: '', level: 'evolution' });
        setFolded([]);
    }

    const linked = selected?.product?.product_id ? knowledge.products[selected.product.product_id] : undefined;
    const detail = selected && detailFor(selected);
    if (selected && detail) {
        addReading(detail, 'product', selected.id);
        if (linked?.anchor === selected.id) {
            detail.title = linked.name;
            detail.english = undefined;
            detail.profile = linked.profile;
            if (linked.summary) {
                detail.summary = linked.summary;
                detail.sources = [...linked.sources, ...detail.sources];
            }
        }
        detail.product = {
            entry: linked?.anchor === selected.id ? selected.title : undefined,
            family: linked && knowledge.families[linked.family]?.title,
            category: linked?.category,
            role: selected.product && knowledge.roles[selected.product.role],
            scope: linked?.anchor === selected.id ? linked.scope || selected.product?.scope : selected.product?.scope, change: selected.product?.change,
            state: selected.time?.role === '计划生效' ? selected.action
                : selected.product?.role === 'product' ? linked?.state : undefined,
        };
        detail.related = (selected.product?.refs ?? []).map(ref => ({
            id: ref.id, title: ref.title + ' · ' + ref.label,
            group: ref.kind === 'model' ? '关联模型' : ref.kind === 'technology' ? '技术范式' : '关联产品',
            path: productReferenceLink(ref, knowledge),
        }));
        if (selected.product?.daily) detail.related.push({
            id: 'product-daily-' + selected.id, title: selected.product.daily.title, path: selected.product.daily.path,
        });
        const article = linked && knowledgeById.get('product-' + linked.anchor);
        if (linked) detail.related.unshift({
            id: 'product-home-' + linked.id, title: linked.name + ' 产品主页',
            path: productPagePath(linked.id),
        }, {
            id: 'product-updates-' + linked.id, title: '查看产品更新',
            path: productPagePath(linked.id, selected.id === linked.anchor ? { tab: 'updates' }
                : { tab: 'updates', update: selected.id, scope: 'all' }),
        });
        if (article) for (const feature of article.features ?? []) {
            if (selected.id === linked.anchor || feature.events.some(event => event.node === selected.id)) {
                detail.related.push({ id: 'feature-' + feature.id, title: feature.title, group: '功能发展史',
                    path: readingTarget(article.id, 'feature', feature.id) });
            }
        }
        if (selected.product?.canonical_stage) {
            detail.related.push({ id: selected.product.canonical_stage, title: '查看合并后的产品阶段' });
        }
        if (linked && selected.id !== linked.anchor) {
            detail.related.push({ id: linked.anchor, title: linked.name + ' · 产品目录' });
        }
    }
    const specificReadings = products.filter(product => knowledgeById.has('product-' + product.anchor));
    const focusReadings = !!(selectedProduct || selectedOrgs.length);
    const selectedEntry = products.length === 1 ? products[0] : undefined;
    const advancedFilters = <>
            {!organization && (registry
                ? <ModelOrganizations organizations={registry} selected={selectedOrgs} onChange={selectOrgs} title="产品研发及维护主体" />
                : <fieldset className="atlas-companies"><legend>机构</legend>
                {orgs.map(org => <label key={org}><input type="checkbox" checked={selectedOrgs.includes(org)}
                    onChange={() => selectOrgs(toggle(selectedOrgs, org))} />{org}</label>)}
            </fieldset>)}
            <div className="atlas-product-filter-group">
            <div className="atlas-filterbar">
                <label>应用场景<select value={category} onChange={event => filter({ category: event.target.value, product: '' })}>
                    <option value="">全部场景</option>{categories.map(label => <option key={label}>{label}</option>)}
                </select></label>
                <label>产品家族<select value={family} onChange={event => filter({ family: event.target.value, product: '' })}>
                    <option value="">全部家族</option>{families.map(entry => <option key={entry.id} value={entry.id}>{entry.title}</option>)}
                </select></label>
                <label>产品<select aria-label="产品" value={selectedProduct} onChange={event => filter({ product: event.target.value })}>
                    <option value="">全部产品</option>{choices.map(entry => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                </select></label>
                <button type="button" onClick={() => {
                    setFolded([]); setExpanded([]);
                    if (organization) filter({ family: '', product: '', category: '', content: '', layer: '', kind: '', state: '', date: '' });
                    else setParams({}, { replace: true });
                }}>清空筛选</button>
            </div>
            <div className="atlas-product-options">
                {registry && <details className="atlas-track-controls"><summary>身份与生命周期</summary>
                    <div className="atlas-filterbar">
                        <label>产品身份<select value={productKind} onChange={event => filter({ kind: event.target.value, product: '' })}>
                            <option value="">全部身份</option>{Object.entries(kindLabels).map(([value, label]) =>
                                <option key={value} value={value}>{label}</option>)}
                        </select></label>
                        <label>生命周期<select value={state} onChange={event => filter({ state: event.target.value, product: '' })}>
                            <option value="">全部状态</option>{states.map(value => <option key={value}>{value}</option>)}
                        </select></label>
                    </div>
                </details>}
                {!organization && <details className="atlas-track-controls" data-testid="product-readings"
                    open={!!selectedProduct && specificReadings.length > 0 || undefined}>
                    <summary>核心产品研究正文{focusReadings && ` · ${specificReadings.length} 篇`}</summary>
                    {focusReadings ? <div className="atlas-research-links">{specificReadings.map(product =>
                        <Link key={product.id} to={'/knowledge/product-' + product.anchor}>{product.name}</Link>)}</div>
                        : <ReadingDirectory kind="product" />}
                </details>}
            </div>
            </div>
            {!catalog && <div className="atlas-tabs atlas-model-view" role="group" aria-label="产品轨道组织">
                <button type="button" aria-pressed={!scenarioTracks} onClick={() => change({ tracks: 'companies' })}>机构与产品</button>
                <button type="button" aria-pressed={scenarioTracks} onClick={() => change({ tracks: 'scenario' })}>应用场景</button>
            </div>}
            {!catalog && !scenarioTracks && <details className="atlas-track-controls"><summary>机构与产品家族轨道</summary>
                {orgs.filter(includesOrg).map(org => <div key={org}>
                    <button type="button" aria-expanded={!folded.includes(org)} onClick={() => setFolded(toggle(folded, org))}>
                        {org} · {folded.includes(org) ? '显示机构' : '折叠机构'}</button>
                    {!folded.includes(org) && <button type="button" aria-pressed={expanded.includes(org)}
                        onClick={() => setExpanded(toggle(expanded, org))}>
                        {org} · {expanded.includes(org) ? '收起产品轨道' : '展开产品轨道'}</button>}
                </div>)}
            </details>}
            {!organization && hasInteractiveKnowledge &&
                <Link className="atlas-product-compare" to="/products?compare=products">比较产品功能</Link>}
    </>;
    return <section className={registry ? 'atlas-section atlas-global-models atlas-product-page' : 'atlas-section'}
        aria-label="产品演化" data-testid="product-evolution">
        {organization ? <h2 className="atlas-track-title">产品演化</h2> : <header className="atlas-page-head">
            <h1>产品演化</h1><p>查看重要发布和功能变化，或打开一个产品，阅读它的全部更新。</p>
        </header>}
        <div className="atlas-panel">
            <div className="atlas-model-timeline-options">
            <div className="atlas-tabs atlas-model-view" role="group" aria-label="产品视图">
                <button type="button" aria-pressed={!catalog} onClick={() => change({ view: '', date: '' })}>时间轴</button>
                <button type="button" aria-pressed={catalog} onClick={() => change({ view: 'catalog' })}>产品目录</button>
            </div>
            {!catalog && <div className="atlas-tabs atlas-model-view" role="group" aria-label="产品内容粒度">
                {levels.map(([value, label]) => <button type="button" key={value} aria-pressed={level === value}
                    onClick={() => change({ level: value, content: '' })}>{label}</button>)}
            </div>}
            </div>
            {!catalog && selectedEntry && <div className="atlas-research-links">
                <ResearchLink to={productPagePath(selectedEntry.id)}>{selectedEntry.name} 产品主页</ResearchLink>
                <ResearchLink to={productPagePath(selectedEntry.id, { tab: 'updates' })}>查看产品更新</ResearchLink>
            </div>}
            {!catalog && !selectedEntry && selectedOrgs.length === 1 && products.length > 1 &&
                <details className="atlas-track-controls">
                    <summary>{selectedOrgs[0]} 产品线</summary>
                    <div className="atlas-research-links">{products.map(product =>
                        <ResearchLink key={product.id} to={productPagePath(product.id)}>{product.name}</ResearchLink>)}</div>
                </details>}
            {catalog && <details className="atlas-track-controls"><summary>高级筛选</summary>{advancedFilters}</details>}
            {catalog ? <ProductCatalog products={products} nodes={productHistoryEvolution.items} onLocate={locate}
                undated={read('date') === 'undated'} /> : <>
                <label className="atlas-focus-toggle"><input type="checkbox" checked={importantOnly}
                    onChange={event => change({ focus: event.target.checked ? 'important' : '' })} />仅显示重要里程碑</label>
                <p className="atlas-caption" aria-live="polite" data-testid="product-node-count">{visible.length} 条记录</p>
                <AtlasTimeline key={[...selectedOrgs, family, selectedProduct, category, level].join('|')}
                    rememberKey="products"
                    nodes={chartNodes} tracks={tracks}
                    years={timelineYears(productHistoryEvolution.items, [2006, 2026])} historyControls
                    compactControls compactLanes={globalFocus && level === 'evolution'} advanced={advancedFilters}
                    initialYear={!selectedOrgs.length && !selectedProduct && !family && !category ? 2022 : undefined}
                    selection={selected?.id} onSelect={select} relations={productHistoryEvolution.relations}
                    label="产品演化时间轨道" testId="product-timeline" />
                {products.some(product => !product.time) && <button type="button" className="atlas-undated-link"
                    onClick={() => change({ view: 'catalog', date: 'undated' })}>查阅日期待核的产品</button>}
            </>}
            {detail && <AtlasDetail item={detail} onRelated={select} onClose={() => change({ node: '' })} anchor={anchor} />}
        </div>
    </section>;
}
