import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AtlasTimeline } from './AtlasCharts';
import { AtlasDetail, detailAnchor, type DetailAnchor, type SelectAtlasNode } from './AtlasDetail';
import { ModelCatalog } from './ModelCatalog';
import { ModelOrganizations } from './ModelOrganizations';
import { ProductHistory } from './ProductHistory';
import { SourceDate } from './SourceDate';
import { activity, dailyModelLinks, detailFor, filterEvolution, kindLabels, modelEvolution, modelKnowledge, modelOrganizations, productEvolution, productKnowledge, modalities, productCategories, scenarios, organizations, positionedTime, timelineYears, type AtlasNode } from './atlas-data';
import { inModelLevel, institutionTracks, isVersion, modelRole, roleLabels, type ModelLevel } from './model-history';
import { modelDisplayTracks, productDisplayTracks } from './timeline-layout';
import { productBacklinks } from './product-history';
import { addReading, familyReadings, hasInteractiveKnowledge, knowledgePath } from './knowledge';
import { ReadingDirectory } from './KnowledgeReading';
import { ModelComparison, ProductComparison } from './KnowledgeComparison';
import { mainSeriesTracks, nodeImportance, inSeries, series } from './presentation';
import { ResearchLink } from './ResearchAtlas';
import { useAtlasViewState } from './view-state';

const modelLevels: [ModelLevel, string][] = [
    ['generations', '代际演化'], ['versions', '完整版本'], ['materials', '全部资料'],
];

export function Evolution(props: { mode: 'model' | 'product'; organization?: string }) {
    const [params] = useSearchParams();
    if (!props.organization && hasInteractiveKnowledge && params.has('compare')) {
        return props.mode === 'model' ? <ModelComparison /> : <ProductComparison />;
    }
    return props.mode === 'product' && productKnowledge
        ? <ProductHistory knowledge={productKnowledge} organization={props.organization} /> : <LegacyEvolution {...props} />;
}

function LegacyEvolution({ mode, organization }: { mode: 'model' | 'product'; organization?: string }) {
    const [params, setParams] = useSearchParams();
    const [anchor, setAnchor] = useState<DetailAnchor>();
    const [focusNode, setFocusNode] = useState<{ id: string }>();
    const viewKey = mode + ':' + (organization ?? 'all');
    const [folded, setFolded] = useAtlasViewState<string[]>(viewKey + ':folded', []);
    const [expanded, setExpanded] = useAtlasViewState<string[]>(viewKey + ':expanded', []);
    const prefix = organization ? `${mode}-` : '';
    const read = (key: string) => params.get(prefix + key) ?? '';
    const selectedOrganizations = organization ? [organization] : params.getAll('org');
    const model = mode === 'model';
    const catalog = model && read('view') === 'catalog';
    const knowledge = model ? modelKnowledge : undefined;
    const level = modelLevels.find(([key]) => key === read('level'))?.[0] ?? (catalog ? 'versions' : 'generations');
    const collection = model ? modelEvolution : productEvolution;
    const companyOptions = model ? organizations : [...new Set(collection.tracks.flatMap(track => track.organization ?? []))];
    const registry = model && modelOrganizations ? Object.values(modelOrganizations) : undefined;
    const modelCategories = [...new Set(collection.items.flatMap(node => node.model_category ?? []))].sort();
    const visibleReadings = selectedOrganizations.length
        ? familyReadings.filter(article => selectedOrganizations.includes(article.organization))
        : familyReadings;
    const eligibleTracks = collection.tracks.filter(track => !selectedOrganizations.length || selectedOrganizations.includes(track.organization ?? ''));
    const filter = {
        organizations: selectedOrganizations, track: read('family'), modality: read('modality'),
        scene: read('scene'), category: read('category'), kind: read('layer'), modelCategory: read('model-category'),
    };
    const contentFilter = read('content');
    const layer = ['report', 'curated', 'historical'].includes(contentFilter) ? contentFilter : '';
    const historical = collection.items.some(node => !!node.reference_edition);
    const selection = read('node');
    const chosenSeries = model && series.find(entry => entry.id === read('series'));
    const selectedReading = chosenSeries && familyReadings.find(article =>
        article.family_tracks?.includes(chosenSeries.tracks[0]));
    const timelineScope = JSON.stringify([filter, read('series'), read('scope')]);
    const featuredTracks = new Set(series.flatMap(entry => entry.tracks));
    const selectedTrack = selection && collection.items.find(node => node.id === selection)?.track;
    const mainScope = model && !!registry && !catalog && !chosenSeries && read('scope') !== 'all' &&
        !organization && !selectedOrganizations.length &&
        !(filter.track || filter.modality || filter.scene || filter.category || filter.kind || filter.modelCategory) &&
        !layer && (!selectedTrack || featuredTracks.has(selectedTrack));
    const seriesScope = chosenSeries ? new Set(chosenSeries.tracks) : mainScope ? featuredTracks : undefined;
    const importantOnly = read('focus') === 'important';
    const scopedItems = model && (chosenSeries || filter.track) ? collection.items.map(inSeries) : collection.items;
    const items = filterEvolution({ ...collection, items: scopedItems }, filter).filter(node => {
        const content = node.report_id ? 'report' : node.reference_edition ? 'historical' : 'curated';
        return (!layer || layer === content) && (!seriesScope || seriesScope.has(node.track));
    });
    const selected = items.find(node => node.id === selection)
        ?? (knowledge ? scopedItems.find(node => node.id === selection &&
            (!organization || node.organization === organization)) : undefined);
    const timelineItems = items.filter(node => catalog || !folded.includes(node.organization) || !knowledge);
    const shown = knowledge ? timelineItems.filter(node => {
        const important = !!nodeImportance(node);
        const inLevel = inModelLevel(node, level, knowledge) || level === 'generations' && important;
        return inLevel && (!importantOnly || important);
    }) : items;
    const chartNodes = knowledge && level === 'generations' ? shown.map(node => ({
        ...node, label: node.label ?? knowledge.generations[node.model?.generation ?? '']?.title,
    })) : shown;
    const undated = shown.filter(node => positionedTime(node.time) === undefined);
    const title = model ? '模型演化' : '产品演化';
    const expandedOrganizations = selectedOrganizations.length === 1 ? selectedOrganizations : expanded;
    const modelTracks = knowledge && level === 'generations'
        ? institutionTracks(eligibleTracks, expandedOrganizations) : eligibleTracks;
    const displayTracks = model
        ? (filter.track ? eligibleTracks : seriesScope
            ? mainSeriesTracks(eligibleTracks.filter(track => seriesScope.has(track.id)), !!chosenSeries && read('branches') === 'open')
            : modelDisplayTracks(modelTracks))
        : (filter.category ? eligibleTracks.filter(track => track.category === filter.category) : productDisplayTracks(eligibleTracks));

    function update(key: string, value: string) {
        const next = new URLSearchParams(params);
        if (value) next.set(prefix + key, value);
        else next.delete(prefix + key);
        if (knowledge && ((key === 'layer' && value && value !== 'Model') || (key === 'content' && value === 'report'))) {
            next.set(prefix + 'level', 'materials');
        }
        if (key !== 'node' && key !== 'view') {
            next.delete('catalog-page');
            next.delete(prefix + 'node');
            setFocusNode(undefined);
        }
        setParams(next, { replace: true });
    }
    const select: SelectAtlasNode = (id, origin) => { if (origin) setAnchor(origin); update('node', id); };
    function locate(node: AtlasNode) {
        const next = new URLSearchParams(params);
        next.delete(prefix + 'view');
        next.delete(prefix + 'date');
        if (knowledge && !inModelLevel(node, 'generations', knowledge)) {
            next.set(prefix + 'level', isVersion(node) ? 'versions' : 'materials');
        }
        next.set(prefix + 'node', node.id);
        setFolded(values => values.filter(value => value !== node.organization));
        setAnchor(undefined);
        setFocusNode({ id: node.id });
        setParams(next, { replace: true });
    }
    function selectOrganizations(names: string[]) {
        setFocusNode(undefined);
        const next = new URLSearchParams(params);
        next.delete('org');
        names.forEach(item => next.append('org', item));
        next.delete('family');
        next.delete('node');
        next.delete('series');
        next.delete('branches');
        setParams(next, { replace: true });
    }
    function toggleOrganization(value: string) {
        selectOrganizations(selectedOrganizations.includes(value)
            ? selectedOrganizations.filter(item => item !== value) : [...selectedOrganizations, value]);
    }
    function reset() {
        setFocusNode(undefined);
        setFolded([]);
        setExpanded([]);
        const next = new URLSearchParams(params);
        for (const key of ['org', 'family', 'modality', 'scene', 'category', 'model-category',
            'layer', 'content', 'node', 'date', 'series', 'scope', 'branches', 'focus']) next.delete(prefix + key);
        setParams(next, { replace: true });
    }
    const relations = selected ? collection.relations.filter(edge => edge.from === selected.id || edge.to === selected.id) : [];
    const related: NonNullable<ReturnType<typeof detailFor>['related']> = relations.flatMap(edge => {
        const other = items.find(node => node.id === (edge.from === selected?.id ? edge.to : edge.from));
        return other ? [{ id: other.id, title: `${other.title} · ${edge.type}` }] : [];
    });
    if (selected?.subject_id && model) {
        for (const other of items) {
            if (other.id !== selected.id && other.subject_id === selected.subject_id
                && selected.model?.parent_id !== other.id && other.model?.parent_id !== selected.id
                && (selected.kind === 'ModelServing' || other.kind === 'ModelServing')) {
                related.push({ id: other.id, title: other.title + ' · ' + kindLabels[other.kind] });
            }
        }
    }
    const detail = selected && detailFor(selected, related);
    if (detail && model && selected) {
        related.push(...dailyModelLinks(selected.id));
        for (const path of selected.research_links ?? []) {
            if (path.startsWith('/knowledge/')) related.push({ id: path, title: '相关专业章节', path });
        }
        addReading(detail, 'model', selected.id);
        if (selected.id === 'history-v22-openai-gpt-3-5') {
            related.push({ id: 'chatgpt-history', title: 'ChatGPT 公开研究预览 · 2022-11-30', path: '/history?milestone=chatgpt-2022' },
                { id: 'chatgpt-product', title: 'ChatGPT 产品主页', path: '/products/chatgpt' },
                { id: 'gpt35-api', title: 'GPT-3.5 Turbo API · 2023-03-01', path: '/models?node=history-v22-openai-gpt-3-5-turbo' });
        }
        if (hasInteractiveKnowledge && selected.kind === 'Model' && isVersion(selected)) {
            related.push({ id: 'compare-fields', title: '同型号多来源字段',
                path: '/models?' + new URLSearchParams({ compare: 'fields', model: selected.id }) });
            related.push({ id: 'compare-model', title: '从此型号开始比较',
                path: '/models?' + new URLSearchParams({ compare: 'generations', model: selected.id }) });
        }
        related.push(...productBacklinks(productKnowledge, 'model', selected.id));
        const byId = new Map(collection.items.map(node => [node.id, node]));
        const target = byId.get(selected.model?.canonical_id ?? '');
        const parent = byId.get(selected.model?.parent_id ?? '');
        const baseModel = byId.get(selected.model?.base_model_id ?? '');
        const generation = knowledge?.generations[selected.model?.generation ?? target?.model?.generation ?? ''];
        detail.model = { series: collection.tracks.find(track => track.id === selected.track)?.label, ...detail.model };
        detail.generation = generation;
        detail.family = knowledge?.families?.[selected.track];
        if (target) {
            related.push({ id: target.id, title: `${target.title} · 当前目录` });
            if (target.time) detail.model.dates = [...detail.model.dates ?? [],
                { ...target.time, label: `当前目录 · ${target.time.role}` }];
        }
        if (parent) related.push({ id: parent.id, title: `${parent.title} · 对应版本` });
        if (baseModel && baseModel.id !== parent?.id) {
            related.push({ id: baseModel.id, title: `${baseModel.title} · 底层型号` });
        }
        if (generation) {
            if (generation.anchor !== selected.id && !related.some(item => item.id === generation.anchor)) {
                const anchorNode = byId.get(generation.anchor);
                if (anchorNode) related.push({ id: anchorNode.id, title: generation.title + ' · 代际入口' });
            }
        }
        for (const node of collection.items) {
            if (selected.id === node.id || related.some(item => item.id === node.id)) continue;
            const role = modelRole(node);
            const sameGeneration = generation?.anchor === selected.id && node.model?.generation === selected.model?.generation;
            const hasParent = node.model?.parent_id;
            if (hasParent === selected.id || node.model?.base_model_id === selected.id || node.model?.canonical_id === selected.id ||
                (sameGeneration && (!hasParent || isVersion(node)))) {
                related.push({ id: node.id, title: node.title, group: roleLabels[role] });
            }
        }
    }
    if (detail && relations.length) {
        detail.sources = [...detail.sources, ...relations.flatMap(edge => edge.sources)];
        detail.relationshipBasis = relations.map(edge => edge.basis).join(' ');
    }
    const detailedFilters = <>
        {model && <label>模型能力类型<select value={filter.modality} onChange={event => update('modality', event.target.value)}>
            <option value="">全部能力</option>
            {modalities.map(value => <option key={value}>{value}</option>)}
        </select></label>}
        {!!modelCategories.length && <label>模型类别<select value={filter.modelCategory} onChange={event => update('model-category', event.target.value)}>
            <option value="">全部类别</option>
            {modelCategories.map(category => <option key={category}>{category}</option>)}
        </select></label>}
        <label>应用场景<select value={filter.scene} onChange={event => update('scene', event.target.value)}>
            <option value="">全部场景</option>
            {scenarios.map(value => <option key={value}>{value}</option>)}
        </select></label>
        <label>实体层次<select value={filter.kind} onChange={event => update('layer', event.target.value)}>
            <option value="">全部层次</option>
            {(knowledge ? ['Model', 'ModelFamily', 'ModelServing', 'ModelDistribution', 'ModelComponent',
                'ModelResearch', 'CatalogReference', 'ProductMode'] as const
                : model ? ['Model', 'ModelServing'] as const : ['Product', 'Framework'] as const)
                .map(kind => <option key={kind} value={kind}>{kindLabels[kind]}</option>)}
        </select></label>
        {(activity || historical) && <label>内容层<select value={layer} onChange={event => update('content', event.target.value)}>
            <option value="">全部内容</option><option value="curated">主要发布</option>{activity && <option value="report">日报报道</option>}
            {historical && <option value="historical">历史资料</option>}
        </select></label>}
    </>;
    const advancedFilters = <>
            {!organization && (registry
                ? <ModelOrganizations organizations={registry} selected={selectedOrganizations} onChange={selectOrganizations} />
                : <fieldset className="atlas-companies">
                <legend>机构</legend>
                {companyOptions.map(name => <label key={name}>
                    <input type="checkbox" checked={selectedOrganizations.includes(name)} onChange={() => toggleOrganization(name)} />
                    {name}
                </label>)}
            </fieldset>)}
            <div className="atlas-model-filter-group">
            <div className="atlas-filterbar">
                {model ? <label>模型家族<select value={filter.track} onChange={event => update('family', event.target.value)}>
                        <option value="">全部家族</option>
                        {eligibleTracks.map(track => <option key={track.id} value={track.id}>{track.label}</option>)}
                    </select></label> : <label>产品类别<select value={filter.category} onChange={event => update('category', event.target.value)}>
                    <option value="">全部产品类别</option>
                    {productCategories.map(value => <option key={value}>{value}</option>)}
                </select></label>}
                {!registry && detailedFilters}
                <button type="button" onClick={reset}>清空筛选</button>
            </div>
            {registry && <details className="atlas-track-controls"
                open={!!(filter.modality || filter.modelCategory || filter.scene || filter.kind || layer) || undefined}>
                <summary>更多模型筛选</summary>
                <div className="atlas-filterbar">{detailedFilters}</div>
            </details>}
            {model && !organization && !!visibleReadings.length &&
                <details className="atlas-track-controls" data-testid="model-family-readings"
                    open={!registry || selectedOrganizations.length === 1 || undefined}>
                    <summary>{registry ? '重点家族百科' : '七机构模型家族'} · {visibleReadings.length} 篇</summary>
                    <div className="atlas-research-links">{visibleReadings.map(article =>
                        <Link key={article.id} to={knowledgePath(article.id)}>{article.title}</Link>)}</div>
                </details>}
            </div>
            {knowledge && !catalog && <details className="atlas-track-controls">
                <summary>机构轨道与模型家族</summary>
                {companyOptions.filter(name => !selectedOrganizations.length || selectedOrganizations.includes(name)).map(name =>
                    <div key={name}>
                        <button type="button" aria-expanded={!folded.includes(name)} onClick={() =>
                            setFolded(values => values.includes(name) ? values.filter(item => item !== name) : [...values, name])}>
                            {name} · {folded.includes(name) ? '显示机构' : '折叠机构'}
                        </button>
                        {level === 'generations' && !filter.track && selectedOrganizations.length !== 1 && !folded.includes(name) &&
                            <button type="button" aria-pressed={expanded.includes(name)} onClick={() =>
                                setExpanded(values => values.includes(name) ? values.filter(item => item !== name) : [...values, name])}>
                                {name} · {expanded.includes(name) ? '收起家族轨道' : '展开家族轨道'}
                            </button>}
                    </div>)}
            </details>}
        {model && !organization && hasInteractiveKnowledge && <div className="atlas-research-links">
            <Link to="/models?compare=generations">比较模型代际</Link>
            <Link to="/models?compare=fields">同型号多来源字段</Link>
        </div>}
    </>;
    return <section className={registry ? `atlas-section atlas-global-models${catalog ? '' : ' atlas-model-timeline-mode'}` : 'atlas-section'}
        aria-label={title} data-testid={`${mode}-evolution`}>
        {organization ? <h2 className="atlas-track-title">{title}</h2> : <header className="atlas-page-head">
            <h1>{title}</h1>
            <p>{model ? '从常关注的模型系列出发，查看代际、技术分支和公开版本。' : '按应用场景查看产品发布、功能更新与渠道变化。'}</p>
        </header>}
        <div className="atlas-panel">
            {model && !!registry && !organization && <div className="atlas-series-controls" data-testid="model-series">
                <label>主系列<select value={chosenSeries ? chosenSeries.id : ''} onChange={event => {
                    const next = new URLSearchParams(params);
                    for (const key of ['org', 'family', 'node', 'branches']) next.delete(key);
                    if (event.target.value) next.set('series', event.target.value);
                    else next.delete('series');
                    setParams(next, { replace: true });
                }}><option value="">所有主系列</option>{series.map(row => <option key={row.id} value={row.id}>{row.title}</option>)}</select></label>
                <button type="button" onClick={() => {
                    const next = new URLSearchParams(params);
                    for (const key of ['series', 'branches', 'family', 'node']) next.delete(key);
                    if (read('scope') === 'all') next.delete('scope');
                    else next.set('scope', 'all');
                    setFocusNode(undefined);
                    setParams(next, { replace: true });
                }}>
                    {read('scope') === 'all' ? '返回十个重点系列' : '其他全球模型'}
                </button>
                {chosenSeries && <button type="button" aria-expanded={read('branches') === 'open'}
                    onClick={() => update('branches', read('branches') === 'open' ? '' : 'open')}>技术分支</button>}
                {selectedReading && <ResearchLink to={knowledgePath(selectedReading.id)}>读家族发展史</ResearchLink>}
                <label><input type="checkbox" checked={importantOnly} onChange={event =>
                    update('focus', event.target.checked ? 'important' : '')} />仅显示重要里程碑</label>
                {mainScope && <span className="atlas-visually-hidden" data-testid="featured-series">{series.map(row => row.title).join('、')}</span>}
                {chosenSeries && read('branches') === 'open' && <div className="atlas-research-links">
                    {eligibleTracks.filter(track => chosenSeries.tracks.includes(track.id)).map(track =>
                        <Link key={track.id} to={'/models?' + new URLSearchParams({ family: track.id })}>{track.label}</Link>)}
                </div>}
            </div>}
            {!mainScope && <p className="atlas-caption">{model ? registry
                ? `${chosenSeries ? chosenSeries.title : mainScope ? '十大重点系列' : selectedOrganizations.length ? `已选 ${selectedOrganizations.length} 个研发主体` : '全球模型'} · ${modelLevels.find(([key]) => key === level)?.[1]}`
                : '用模型家族筛选查看子系列。虚线表示已有出处的关系。' :
                filter.category ? `${filter.category} · 组内按具体产品分轨` : '按场景汇总。选择「产品类别」查看组内产品轨道。'}</p>}
            <div className={registry ? "atlas-model-timeline-options" : undefined}>
            {model && <div className="atlas-model-view-group">
                <div className="atlas-tabs atlas-model-view" role="group" aria-label="模型视图">
                    <button type="button" aria-pressed={!catalog} onClick={() => update('view', '')}>时间轴</button>
                    <button type="button" aria-pressed={catalog} onClick={() => update('view', 'catalog')}>模型目录</button>
                </div>
                {knowledge && <div className="atlas-tabs atlas-model-view" role="group" aria-label="版本层级"
                    title="代际演化以家族的代表记录组织。">
                    {modelLevels.map(([value, label]) => <button type="button" key={value} aria-pressed={level === value}
                        onClick={() => update('level', value)}>{label}</button>)}
                </div>}
            </div>}
            </div>
            {catalog && <details className="atlas-track-controls"><summary>高级筛选</summary>{advancedFilters}</details>}
            {catalog && <ModelCatalog models={shown} tracks={collection.tracks} selected={selected?.id} onSelect={select}
                onLocate={locate} onFamily={id => update('family', id)} knowledge={knowledge}
                undatedOnly={read('date') === 'undated'} onDate={value => update('date', value ? 'undated' : '')} />}
            <div hidden={catalog} className="atlas-model-timeline">
            <AtlasTimeline key={timelineScope} rememberKey={model ? 'models' : undefined}
                nodes={chartNodes} tracks={displayTracks}
                years={timelineYears(collection.items, [2025, 2026])}
                historyControls={model} focusNode={focusNode} compactControls={!!registry}
                compactLanes={mainScope && level === 'generations'} advanced={advancedFilters}
                selection={selected?.id} onSelect={select} relations={collection.relations}
                activityWindow={activity && (!knowledge || level === 'materials') && (!layer || layer === 'report') ? [activity.start_date, activity.end_date] : undefined}
                label={`${title}时间轨道`} testId={`${mode}-timeline`} />
            {!catalog && !!undated.length && knowledge && <button type="button" className="atlas-undated-link" onClick={() => {
                const next = new URLSearchParams(params);
                next.set(prefix + 'view', 'catalog');
                next.set(prefix + 'level', level === 'generations' ? 'versions' : level);
                next.set(prefix + 'date', 'undated');
                setParams(next, { replace: true });
            }}>查阅日期未明确的目录记录 · {undated.length} 条</button>}
            {!catalog && !!undated.length && !knowledge && <section className="atlas-catalog">
                <h3>其他目录记录</h3>
                <ul>{undated.map(node => <li key={node.id}>
                    <button type="button" aria-pressed={selected?.id === node.id} data-atlas-catalog={node.id}
                        onClick={event => select(node.id, detailAnchor(event.currentTarget, event))}>
                        <strong>{node.title}</strong><span>{node.status} · <SourceDate date={node.time} /></span>
                    </button>
                </li>)}</ul>
            </section>}
            </div>
            {detail && <AtlasDetail item={detail} anchor={anchor} onRelated={select} onClose={() => update('node', '')} />}
        </div>
        {model && !organization && <details className="atlas-reading-disclosure" open={params.has('reading') || undefined}>
            <summary>模型研究正文与生态参照</summary><ReadingDirectory kind="model" />
        </details>}
    </section>;
}
