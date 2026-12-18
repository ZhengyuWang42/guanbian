import { useSearchParams } from 'react-router-dom';
import { detailAnchor, safeSourceUrl, type SelectAtlasNode } from './AtlasDetail';
import { kindLabels, positionedTime, type AtlasNode, type AtlasTrack } from './atlas-data';
import { modelRole, parameterText, roleLabels, type ModelKnowledge } from './model-history';
import { SourceDate } from './SourceDate';
import { importanceFor } from './presentation';

const pageSize = 24;
const units = { M: 0.001, B: 1, T: 1000, '亿': 0.1 };

function variantSize(node: AtlasNode) {
    const match = node.model?.parameters?.match(/^(\d+(?:\.\d+)?)\s*([MBT]|亿)/);
    return match ? Number(match[1]) * units[match[2] as keyof typeof units] : Number.POSITIVE_INFINITY;
}

export function ModelCatalog({ models, tracks, selected, onSelect, onLocate, onFamily, knowledge, undatedOnly, onDate }: {
    models: AtlasNode[]; tracks: AtlasTrack[]; selected?: string; onSelect: SelectAtlasNode;
    onLocate: (node: AtlasNode) => void; onFamily: (id: string) => void;
    knowledge?: ModelKnowledge; undatedOnly?: boolean; onDate: (undatedOnly: boolean) => void;
}) {
    const [params, setParams] = useSearchParams();
    const query = params.get('catalog-q') ?? '';
    const order = params.get('catalog-order') ?? 'oldest';
    const page = Math.max(0, Number.parseInt(params.get('catalog-page') ?? '', 10) || 0);
    const update = (key: string, value: string) => setParams(previous => {
        const next = new URLSearchParams(previous);
        if (key !== 'catalog-page') next.delete('catalog-page');
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
    }, { replace: true });
    const byTrack = new Map(tracks.map(track => [track.id, track.label]));
    const byId = new Map(models.map(node => [node.id, node]));
    const keywords = query.trim().toLowerCase().split(/\s+/);
    const rows = models.filter(node => {
        if (undatedOnly && positionedTime(node.time) !== undefined) return false;
        const generation = knowledge?.generations[node.model?.generation ?? ''];
        const parent = byId.get(node.model?.parent_id ?? '');
        const baseModel = byId.get(node.model?.base_model_id ?? '');
        const name = [node.title, node.english, node.organization, node.model_category,
            ...node.model?.aliases ?? [], generation?.title, parent?.title, baseModel?.title]
            .join(' ').toLowerCase();
        return keywords.every(token => name.includes(token));
    }).sort((a, b) => {
        const before = positionedTime(a.time);
        const after = positionedTime(b.time);
        if (before === undefined || after === undefined) {
            return Number(before === undefined) - Number(after === undefined) || a.english.localeCompare(b.english);
        }
        const date = order === 'oldest' ? before - after : after - before;
        if (date) return date;
        const groupA = knowledge?.generations[a.model?.generation ?? ''];
        const groupB = knowledge?.generations[b.model?.generation ?? ''];
        const group = (groupA?.title ?? a.english).localeCompare(groupB?.title ?? b.english);
        return group || variantSize(a) - variantSize(b) || a.english.localeCompare(b.english);
    });
    const pages = Math.max(1, Math.ceil(rows.length / pageSize));
    const current = Math.min(page, pages - 1);
    return <section className="atlas-model-catalog" aria-label="模型目录" data-testid="model-catalog">
        <div className="atlas-catalog-controls">
            <label>搜索模型<input type="search" value={query} placeholder="名称、代际、别名或 API 型号"
                onChange={event => update('catalog-q', event.target.value)} /></label>
            <label>日期排序<select value={order} onChange={event => update('catalog-order', event.target.value)}>
                <option value="oldest">最早优先</option><option value="newest">最近优先</option>
            </select></label>
            {knowledge && <label className="atlas-catalog-date"><input type="checkbox" checked={undatedOnly ?? false}
                onChange={event => onDate(event.target.checked)} />日期未明确</label>}
            <span aria-live="polite" data-testid="model-catalog-count">{rows.length} 条记录</span>
        </div>
        <div className="atlas-catalog-table"><table>
            <thead><tr><th>名称</th><th>公开或观察时间</th><th>参数量</th><th>技术与用途</th><th>家族与代际</th><th>原始资料</th></tr></thead>
            <tbody>{rows.slice(current * pageSize, (current + 1) * pageSize).map(node => {
                const source = node.sources.find(item => safeSourceUrl(item.url));
                const generation = knowledge?.generations[node.model?.generation ?? ''];
                return <tr key={node.id} data-model-row={node.id}>
                    <td><button className="text-button atlas-node-label" type="button" aria-pressed={node.id === selected}
                        data-important={!!importanceFor('model', node.id) || undefined}
                        onClick={event => onSelect(node.id, detailAnchor(event.currentTarget, event))}>{node.english || node.title}</button>
                        <small>{displayLabel(node.organization, knowledge ? roleLabels[modelRole(node)] : kindLabels[node.kind], publicStatus(node.status))}</small>
                        {positionedTime(node.time) !== undefined && <button type="button" onClick={() => onLocate(node)}>定位到时间轴</button>}</td>
                    <td><SourceDate date={node.time ? { ...node.time, label: node.time.role } : null} /></td>
                    <td>{knowledge ? parameterText(node.model) : node.model?.parameters ?? '未公开'}</td>
                    <td>{node.model?.variant_note || node.summary || (generation ? '见代际技术说明' : '技术资料待核')}</td>
                    <td><button className="text-button" type="button" onClick={() => onFamily(node.track)}>
                        {byTrack.get(node.track) ?? node.track}</button>{generation && <small>{generation.title}</small>}</td>
                    <td>{source ? <a href={source.url} target="_blank" rel="noopener noreferrer">{source.kind}</a> : <small>出处待补</small>}</td>
                </tr>;
            })}</tbody>
        </table></div>
        {!rows.length && <p className="atlas-empty">没有匹配记录。</p>}
        {pages > 1 && <div className="atlas-catalog-pagination">
            <button type="button" disabled={!current} onClick={() => update('catalog-page', String(current - 1))}>上一页</button>
            <span>{current + 1} / {pages}</span>
            <button type="button" disabled={current + 1 === pages} onClick={() => update('catalog-page', String(current + 1))}>下一页</button>
        </div>}
    </section>;
}
import { displayLabel, publicStatus } from './display-label';
