import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { AtlasDetail, type DetailAnchor } from './AtlasDetail';
import { AtlasTimeline } from './AtlasCharts';
import { contextKey, offline, readData } from './offline';
import { apiUrl } from './context';
import { activity, detailFor, engineering, modelEvolution, productEvolution, positionedTime, type AtlasNode, type AtlasTime } from './atlas-data';
import { history, historyDetail } from './history-data';

export type ProjectedEvent = {
    id: string;
    statuses: string[];
    assertions: { status: string; valid_from: { value?: string; precision: AtlasTime['precision'] } }[];
};

export const recentTracks = [
    { id: 'history', label: '历史策展事件' },
    { id: 'engineering', label: '技术与工程资料' },
    { id: 'ledger', label: 'M2 产业核验事件' },
];
const reportTracks = [
    { id: 'report-models', label: '资讯动态 · 模型' },
    { id: 'report-products', label: '资讯动态 · 产品' },
    { id: 'report-engineering', label: '资讯动态 · 技术' },
];
const historyPreviewTrack = { id: 'history-preview', label: '2025 史料待审' };

const projectedMetadata = new Map([...modelEvolution.items, ...productEvolution.items].flatMap(node =>
    node.event_id && node.time && positionedTime(node.time) !== undefined ? [[node.event_id, node] as const] : []));

export function recentLedgerNodes(events: ProjectedEvent[]) {
    return events.flatMap(event => {
        const node = projectedMetadata.get(event.id);
        if (!node || !event.statuses.includes('verified')) return [];
        const fact = event.assertions.find(assertion => assertion.status === 'verified'
            && assertion.valid_from.precision === node.time?.precision && assertion.valid_from.value === node.time?.value);
        return fact ? [{ ...node, id: `ledger-${event.id}`, track: 'ledger', kind: 'LedgerEvent' as const,
            status: 'M2 已核验事实' }] : [];
    });
}

export function recentItems(events: ProjectedEvent[]) {
    const milestones: AtlasNode[] = history.items.map(milestone => {
        const detail = historyDetail(milestone);
        return {
            id: milestone.milestone_id, title: detail.title, english: milestone.short_label,
            label: milestone.short_label, track: 'history', kind: 'CuratedMilestone', organization: detail.organization,
            time: { value: milestone.time.value, precision: milestone.time.precision as AtlasTime['precision'], role: '历史节点' },
            action: '历史策展', status: '历史策展', summary: detail.summary, importance: detail.importance, sources: detail.sources,
        };
    });
    return [...milestones,
        ...engineering.observations.filter(node => !node.report_id).map(node => ({ ...node, track: 'engineering' })),
        ...recentLedgerNodes(events),
        ...(activity?.items.map(node => ({ ...node, track: `report-${node.collection}` })) ?? []),
        ...(activity?.historical?.map(node => ({ ...node, track: historyPreviewTrack.id })) ?? [])]
        .filter(node => {
            const time = positionedTime(node.time);
            return time !== undefined && time >= 2025 && time < 2027;
        });
}

export function RecentEvolution() {
    const [series, setSeries] = useState('');
    const [selected, select] = useState('');
    const [anchor, setAnchor] = useState<DetailAnchor>();
    const navigate = useNavigate();
    const url = apiUrl('events', '', { limit: '100', status: 'verified' });
    const events = useQuery({
        queryKey: [url, 'atlas-recent', offline ? contextKey(new URLSearchParams(), offline) : 'live'],
        queryFn: () => readData<{ items: ProjectedEvent[] }>(url),
        enabled: import.meta.env.MODE !== 'public-static',
    });
    const items = recentItems(events.data?.items ?? []);
    const displayed = series ? items.filter(node => series === 'activity' ? !!node.report_id : node.track === series) : items;
    const contextTracks = activity?.historical?.length ? [...recentTracks, historyPreviewTrack] : recentTracks;
    const tracks = series === 'activity' ? reportTracks : [...contextTracks, ...(activity ? reportTracks : [])];
    const current = displayed.find(node => node.id === selected);
    const milestone = history.items.find(item => item.milestone_id === current?.id);
    return <section className="atlas-section atlas-recent" aria-labelledby="recent-title" data-testid="atlas-recent">
        <header className="atlas-section-head"><div><p className="atlas-kicker">2025—2026</p><h2 id="recent-title">近两年</h2></div>
            <div className="atlas-tabs atlas-series" aria-label="近期数据系列">
                <button type="button" aria-pressed={!series} onClick={() => { setSeries(''); select(''); }}>全部系列</button>
                {contextTracks.map(track => <button type="button" key={track.id} aria-pressed={series === track.id}
                    onClick={() => { setSeries(track.id); select(''); }}>{track.label}</button>)}
                {activity && <button type="button" aria-pressed={series === 'activity'}
                    onClick={() => { setSeries('activity'); select(''); }}>资讯动态 · {activity.items.length} 条</button>}
            </div>
        </header>
        <div className="atlas-panel">
            {import.meta.env.MODE !== 'public-static' && events.isPending && <p role="status">正在读取 M2 事件</p>}
            {events.isError && <p role="alert">当前无法读取 M2 事件</p>}
            {activity && (!series || series === 'activity') && <p className="atlas-caption">空心点按报道日期显示。 <Link to={`/sources?kind=report&date_role=issue&start_date=${activity.start_date}&end_date=${activity.end_date}`}>检索本批日报</Link></p>}
            {series === historyPreviewTrack.id && <p className="atlas-caption">沿用已登记史料的日期与出处，供策展审核。</p>}
            <AtlasTimeline key={series} nodes={displayed} tracks={tracks}
                years={series === historyPreviewTrack.id ? [2025, 2025] : [2025, 2026]} selection={selected}
                activityWindow={activity && (!series || series === 'activity') ? [activity.start_date, activity.end_date] : undefined}
                onSelect={(id, origin) => { setAnchor(origin); select(id); }}
                label="2025—2026 近期演化" testId="recent-timeline" preserveTracks={!series} highlights>
                {current && <AtlasDetail testId="recent-detail" item={milestone ? historyDetail(milestone) : { ...detailFor(current), atlas_path: current.atlas_path }}
                    anchor={anchor} onClose={() => select('')} onRelated={id => navigate(`/history?milestone=${id}`)} />}
            </AtlasTimeline>
        </div>
    </section>;
}
