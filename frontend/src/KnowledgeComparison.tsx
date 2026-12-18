import { useState, type ReactNode } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { ExternalLink, type AtlasSource } from './AtlasDetail';
import { modelEvolution, modelKnowledge, productHistoryEvolution, productKnowledge, type AtlasNode } from './atlas-data';
import { productReferenceLink } from './product-history';
import { knowledge, knowledgeById, knowledgePath, nodePath, readings, type FieldObservation } from './knowledge';
import { isVersion } from './model-history';
import { SourceDate } from './SourceDate';
import { normalizeSearch } from './knowledge-search';

const unknown = '未公开或资料待核';
const locales = new Intl.NumberFormat('zh-CN');
function comparisonData() {
    const modelById = new Map(modelEvolution.items.map(node => [node.id, node]));
    const modelOptions = modelEvolution.items.filter(item => !item.report_id && item.kind === 'Model' && isVersion(item));
    const records = readings.flatMap(article => (article.observations ?? []).map(observation =>
        ({ ...observation, model_node: observation.model_node ?? article.target })));
    const endPoints = knowledge?.source_endpoints ?? [];
    return { modelById, modelOptions, records, endPoints };
}
const fieldRoles: Record<string, string> = {
    provider_endpoint: '第三方服务端点', official_endpoint: '官方 API 文档',
    official_model: '官方模型卡', catalog_observation: '研究目录',
    official_config: '固定版公开配置', primary_source: '发布方原始资料',
};

function Sources({ sources }: { sources: AtlasSource[] }) {
    return <ul>{sources.map((item, i) => <li key={item.url + i}><ExternalLink url={item.url}>
        {item.display_title}</ExternalLink></li>)}</ul>;
}

function ComparisonTable({ title, columns, rows }: { title: string; columns: ReactNode[]; rows: [string, ReactNode[]][] }) {
    if (!columns.length) return null;
    return <div className="atlas-study-scroll" tabIndex={0} aria-label={title}>
        <table className="atlas-study-table comparison-table">
            <thead><tr><th scope="col">比较维度</th>{columns.map((column, i) => <th key={i} scope="col">{column}</th>)}</tr></thead>
            <tbody>{rows.map(([heading, cells]) => <tr key={heading}><th scope="row">{heading}</th>
                {cells.map((cell, i) => <td key={i}>{cell}</td>)}</tr>)}</tbody>
        </table>
    </div>;
}

function ComparisonPicker({ options, labels, ids, add, remove }: {
    options: { id: string; label: string; names?: string }[]; labels: string; ids: string[];
    add: (id: string) => void; remove: (id: string) => void;
}) {
    const [query, setQuery] = useState('');
    const [selected, setSelected] = useState('');
    const candidates = options.filter(option => !ids.includes(option.id) && normalizeSearch(
        [option.label, option.id, option.names].join(' ')).includes(normalizeSearch(query)));
    const value = candidates.some(row => row.id === selected) ? selected : (candidates[0]?.id ?? '');
    return <>
        <div className="atlas-filterbar">
            <label>查找{labels}<input type="search" value={query} onChange={event => setQuery(event.target.value)} /></label>
            <label>候选{labels}<select value={value} onChange={event => setSelected(event.target.value)}>
                {candidates.length ? candidates.map(row => <option key={row.id} value={row.id}>{row.label}</option>)
                    : <option value="">无候选项</option>}
            </select></label>
            <button type="button" disabled={!value || ids.length >= 4} onClick={() => { add(value); setSelected(''); }}>加入比较</button>
        </div>
        <ul className="comparison-selection">{ids.map(id => {
            const option = options.find(row => row.id === id);
            return <li key={id}>{option?.label ?? id} <button type="button"
                onClick={() => remove(id)} aria-label={'移除 ' + (option?.label ?? id)}>移除</button></li>;
        })}</ul>
    </>;
}

function navigation(params: URLSearchParams, key: string, values: string[]) {
    const next = new URLSearchParams(params);
    next.delete(key);
    for (const value of values) next.append(key, value);
    return next;
}

function ModelColumns({ ids }: { ids: string[] }) {
    const { modelById, records } = comparisonData();
    const nodes = ids.map(id => modelById.get(id)).filter((node): node is AtlasNode => !!node);
    const generation = (node: AtlasNode) => modelKnowledge?.generations[node.model?.generation ?? ''];
    const modelFields = (node: AtlasNode, fields: string[]) => records
        .filter(row => row.model_node === node.id && row.source_role === 'official_model' && fields.includes(row.field))
        .map(row => row.field + ' ' + row.value + ' · 官方模型卡').join(' / ');
    const config = (node: AtlasNode, names: string[]) => records
        .filter(row => row.model_node === node.id && row.source_role === 'official_config' && names.includes(row.field))
        .map(row => row.field + ' ' + row.value).join(' · ');
    const rows: [string, ReactNode[]][] = [
        ['公开或观察日期', nodes.map(node => node.time ? <><SourceDate date={node.time} /> · {node.time.role}</> : '日期待核')],
        ['机构', nodes.map(node => node.organization)],
        ['架构', nodes.map(node => node.model?.architecture || generation(node)?.architecture || unknown)],
        ['参数与激活口径', nodes.map(node => modelFields(node, ['总参数', '激活参数']) || (node.model?.parameters
            ? `${node.model.parameters} · ${node.model.parameter_basis === 'disclosed' ? '已披露' : '型号或目录口径，见出处'}`
            : node.model?.parameter_basis === 'undisclosed' ? '未公开' : unknown))],
        ['上下文', nodes.map(node => modelFields(node, ['原生上下文', '扩展上下文', '模型卡上下文'])
            || node.model?.context || generation(node)?.context || unknown)],
        ['已登记模态', nodes.map(node => node.modalities?.join('、') || unknown)],
        ['训练', nodes.map(node => node.model?.training || generation(node)?.training || unknown)],
        ['固定版 Attention 配置', nodes.map(node => config(node, ['解码层数', '查询头数', 'KV 头数字段', 'KV 压缩秩']) || unknown)],
        ['固定版专家配置', nodes.map(node => config(node, ['路由专家数', '共享专家数', '每词元选择专家数']) || unknown)],
        ['推理与工具说明', nodes.map(node => node.model?.capabilities || generation(node)?.capabilities || unknown)],
        ['权重及服务', nodes.map(node => [node.model?.distribution, node.model?.availability || generation(node)?.availability].filter(Boolean).join(' · ') || unknown)],
        ['技术变化', nodes.map(node => node.model?.comparison || generation(node)?.comparison || generation(node)?.summary || node.summary || unknown)],
        ['原始出处', nodes.map(node => <Sources sources={node.sources} />)],
        ['字段比较', nodes.map(node => <Link to={'/models?' + new URLSearchParams({ compare: 'fields', model: node.id })}>观察来源与适用范围</Link>)],
    ];
    return <ComparisonTable title="模型代际比较" columns={nodes.map(node => <Link to={nodePath('model', node.id)}>{node.title}</Link>)} rows={rows} />;
}

function ObservationRow({ row }: { row: FieldObservation }) {
    const source = knowledge?.external[row.source];
    return <tr>
        <th scope="row">{row.field}</th>
        <td>{row.value}{row.unit && <small> · {row.unit}</small>}</td>
        <td>{row.scope}{row.date_role && <small> · {row.date_role}</small>}</td>
        <td>{row.observed_at?.slice(0, 10) || '观察日待核'} · {fieldRoles[row.source_role ?? ''] ?? '口径待核'}
            {row.estimate && ' · 估算'}{row.disputed && ' · 上游争议'}<small> · {row.citation_status ?? '字段口径待核'}</small></td>
        <td>{source && <ExternalLink url={source.url}>{source.publisher}</ExternalLink>}
            {row.citations?.map(citation => <p key={citation.url}><ExternalLink url={citation.url}>{citation.kind}</ExternalLink></p>)}</td>
    </tr>;
}

function ModelFields({ params, set }: { params: URLSearchParams; set: (p: URLSearchParams) => void }) {
    const { endPoints, modelById, modelOptions, records } = comparisonData();
    const endpoint = endPoints.find(row => row.provider + '/' + row.id === params.get('endpoint'));
    const modelId = params.get('model') || endpoint?.model_node || '';
    const node = modelById.get(modelId);
    const [query, setQuery] = useState('');
    const [fieldQuery, setFieldQuery] = useState('');
    const documented = records.filter(row => row.model_node === modelId);
    const shown = documented.filter(row => normalizeSearch([row.field, row.scope, row.source].join(' '))
        .includes(normalizeSearch(fieldQuery)));
    const services = endPoints.filter(row => row === endpoint || (!!modelId && row.model_node === modelId));
    const choices = modelOptions.filter(row => normalizeSearch([row.title, row.id, ...row.model?.aliases ?? []].join(' '))
        .includes(normalizeSearch(query)) || row.id === modelId);
    return <>
        <div className="atlas-filterbar">
            <label>查找具体型号<input type="search" value={query} onChange={event => setQuery(event.target.value)} /></label>
            <label>具体型号<select value={node ? modelId : ''} onChange={event => {
                const next = new URLSearchParams({ compare: 'fields' });
                if (event.target.value) next.set('model', event.target.value);
                set(next);
            }}>
                <option value="">请选择具体型号</option>
                {choices.map(item => <option key={item.id} value={item.id}>{item.organization} · {item.title}</option>)}
            </select></label>
        </div>
        {node && <section data-testid="model-field-sources">
            <h3>{node.title} · 目录与已登记出处</h3>
            <dl><dt>上下文</dt><dd>{node.model?.context ?? unknown}</dd>
                <dt>参数与激活口径</dt><dd>{node.model?.parameters ?? unknown}</dd>
                <dt>日期角色</dt><dd>{node.time && <><SourceDate date={node.time} /> · {node.time.role}</>}</dd></dl>
            <Sources sources={node.sources} />
            <h3>多来源观测</h3>
            <p>按具体型号和服务口径阅读数值。上游估算和有争议的观测保留原值，引用对应的口径仍可复核。</p>
            {!!documented.length && <label className="comparison-filter">筛选字段、端点或来源
                <input type="search" value={fieldQuery} onChange={event => setFieldQuery(event.target.value)} />
            </label>}
            {shown.length ? <div className="atlas-study-scroll" tabIndex={0} aria-label="多来源字段">
                <table className="atlas-study-table comparison-table"><thead><tr><th>字段</th><th>原值</th><th>适用范围</th><th>观察口径</th><th>来源</th></tr></thead>
                    <tbody>{shown.map((row, i) => <ObservationRow key={i} row={row} />)}</tbody></table>
            </div> : <p>{documented.length ? '没有命中当前筛选的字段。' : '该型号暂无字段观测。'}</p>}
        </section>}
        {!!services.length && <section data-testid="endpoint-observations">
            <h3>服务端点观测</h3>
            <p>数值适用于所列服务商路由及观察版次。{endpoint && !endpoint.model_node && '该端点的底层模型身份待核。'}</p>
            <ul>{services.map(row => <li key={row.provider + '/' + row.id}>
                <strong>{row.provider} · {row.id}</strong>
                <p>{row.observed_at.slice(0, 10)} · 上下文 {row.fields.context ? locales.format(row.fields.context) + ' 词元' : '未登记'}
                    {' · '}输出上限 {row.fields.output ? locales.format(row.fields.output) + ' 词元' : '未登记'}</p>
                <ExternalLink url={knowledge?.external['models-dev']?.url ?? ''}>Models.dev 来源快照入口</ExternalLink>
            </li>)}</ul>
        </section>}
    </>;
}

export function ModelComparison() {
    const { modelById, modelOptions } = comparisonData();
    const [params, setParams] = useSearchParams();
    const from = (useLocation().state as { from?: string } | null)?.from;
    const fields = params.get('compare') === 'fields';
    const ids = [...new Set(params.getAll('model'))].filter(id => modelById.has(id)).slice(0, 4);
    const options = modelOptions.map(item => ({ id: item.id, label: item.organization + ' · ' + item.title,
        names: item.model?.aliases?.join(' ') }));
    return <section className="atlas-page" data-testid="model-comparison">
        <header className="atlas-page-head">
            <Link to={from ?? '/models'}>{from ? '← 返回家族正文' : '← 返回模型演化'}</Link><h1>模型比较</h1>
        </header>
        <div className="atlas-tabs">
            <Link to="/models?compare=generations" aria-current={!fields ? 'page' : undefined}>模型代际</Link>
            <Link to="/models?compare=fields" aria-current={fields ? 'page' : undefined}>同型号多来源字段</Link>
        </div>
        {fields ? <ModelFields params={params} set={setParams} /> : <>
            <ComparisonPicker options={options} ids={ids} labels="模型" add={id => setParams(navigation(params, 'model', [...ids, id]))}
                remove={id => setParams(navigation(params, 'model', ids.filter(value => value !== id)))} />
            {ids.length < 2 && <p>选择 2–4 个具体型号以比较技术变化。</p>}
            <ModelColumns ids={ids} />
        </>}
    </section>;
}

export function ProductComparison() {
    const [params, setParams] = useSearchParams();
    const products = productKnowledge?.products ?? {};
    const ids = [...new Set(params.getAll('product'))].filter(id => Object.hasOwn(products, id)).slice(0, 4);
    const selection = ids.map(id => products[id]);
    const options = Object.values(products).map(item => ({ id: item.id, label: item.organization + ' · ' + item.name,
        names: item.aliases.join(' ') }));
    return <section className="atlas-page" data-testid="product-comparison">
        <header className="atlas-page-head"><Link to="/products">← 返回产品演化</Link><h1>产品功能比较</h1></header>
        <ComparisonPicker options={options} ids={ids} labels="产品" add={id => setParams(navigation(params, 'product', [...ids, id]))}
            remove={id => setParams(navigation(params, 'product', ids.filter(value => value !== id)))} />
        {ids.length < 2 && <p>选择 2–4 个同类产品，例如对话助手或编码代理。</p>}
        <ComparisonTable title="产品功能比较" columns={selection.map(item => <Link to={nodePath('product', item.anchor)}>{item.name}</Link>)}
            rows={[
                ['定位', selection.map(item => item.category + ' · ' + item.summary)],
                ['生命周期', selection.map(item => item.state ?? '状态待核')],
                ['已登记渠道与范围', selection.map(item => item.scope || '范围待核')],
                ['首次公开证据', selection.map(item => <SourceDate date={item.time} />)],
                ['功能及工作流', selection.map(item => {
                    const article = knowledgeById.get('product-' + item.anchor);
                    return article?.features?.length ? <ul>{article.features.map(feature =>
                        <li key={feature.id}>{feature.title} · {feature.summary}
                            <small>（截至所列更新 {feature.events.at(-1)?.time.value}）</small></li>)}</ul> : '功能资料待归纳';
                })],
                ['已登记技术与模型', selection.map(item => {
                    const refs = productHistoryEvolution.items.filter(node => node.product?.product_id === item.id)
                        .flatMap(node => node.product?.refs ?? []);
                    const unique = [...new Map(refs.map(ref => [ref.kind + ':' + ref.id, ref])).values()];
                    return unique.length ? <ul>{unique.slice(0, 8).map(ref =>
                        <li key={ref.kind + ':' + ref.id}><Link to={productReferenceLink(ref)}>{ref.title}</Link></li>
                    )}</ul> : '关联资料待核';
                })],
                ['关联研究正文', selection.map(item => knowledgeById.has('product-' + item.anchor)
                    ? <Link to={knowledgePath('product-' + item.anchor)}>功能、模型与技术</Link> : '待补')],
                ['发布出处', selection.map(item => <Sources sources={item.sources} />)],
            ]} />
    </section>;
}
