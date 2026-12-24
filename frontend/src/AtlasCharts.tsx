import { useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react';
import type { EChartsOption, CustomSeriesOption } from 'echarts';
import * as echarts from 'echarts/core';
import { CustomChart, GraphChart, LineChart } from 'echarts/charts';
import { DataZoomComponent, GraphicComponent, GridComponent, TooltipComponent } from 'echarts/components';
import { SVGRenderer } from 'echarts/renderers';
import { AtlasDetail, detailAnchor, safeSourceUrl, type DetailAnchor, type SelectAtlasNode } from './AtlasDetail';
import { engineering, conceptDetail, positionedTime, type AtlasNode, type AtlasRelation } from './atlas-data';
import { decimalYear } from './history-data';
import { chartLabel, isModelRelease, labelPriority, layoutTimeline, nodeProvenance,
    type DisplayTrack, type LabelMode, type TimelineMarker } from './timeline-layout';
import { curationDate, nodeImportance } from './presentation';
import { nodeLabelStyle, timelineLabelFont } from './node-label';
import { publicStatus } from './display-label';
import { useAtlasViewState } from './view-state';

echarts.use([GraphChart, LineChart, CustomChart, DataZoomComponent, GraphicComponent, GridComponent, TooltipComponent, SVGRenderer]);

export const atlasColors = ['#aa502f', '#557666', '#52738d', '#977738', '#806487', '#555c6f', '#a05e56', '#607a82'];
const axisColor = '#49463f';
const gridColor = '#e9e2d7';
const fullZoom: [number, number] = [0, 100];

type Chart = echarts.EChartsType;
type ChartOptions = {
    option: EChartsOption; label: string; testId: string; height: number;
    onSelect?: SelectAtlasNode;
    onZoom?: (zoom: [number, number]) => void;
    onWidth?: (width: number) => void;
    onGraphView?: (view: GraphView) => void;
    chartRef?: RefObject<Chart | null>;
};

type GraphView = { center?: [number | string, number | string]; zoom?: number };
const rememberedGraphs = new Map<string, GraphView>();

function ChartSurface({ option, label, testId, height, onSelect, onZoom, onWidth, onGraphView, chartRef }: ChartOptions) {
    const node = useRef<HTMLDivElement>(null);
    const instance = useRef<Chart | null>(null);
    const callbacks = useRef({ onSelect, onZoom, onWidth, onGraphView });
    callbacks.current = { onSelect, onZoom, onWidth, onGraphView };
    useLayoutEffect(() => {
        const element = node.current!;
        const chart = echarts.init(element, undefined, { renderer: 'svg' });
        instance.current = chart;
        if (chartRef) chartRef.current = chart;
        chart.on('click', event => {
            const point = event.data as { id?: string } | undefined;
            if (event.dataType !== 'edge' && point?.id) {
                const pointer = event.event?.event as MouseEvent | undefined;
                chart.dispatchAction({ type: 'hideTip' });
                callbacks.current.onSelect?.(point.id, detailAnchor(element, pointer));
            }
        });
        chart.on('graphroam', () => {
            const graph = (chart.getOption() as { series?: GraphView[] }).series?.[0];
            if (graph) callbacks.current.onGraphView?.({ center: graph.center, zoom: graph.zoom });
        });
        chart.on('datazoom', () => {
            const option = chart.getOption() as { dataZoom?: { start: number; end: number }[] };
            const zoom = option.dataZoom?.[0];
            if (zoom) callbacks.current.onZoom?.([zoom.start, zoom.end]);
        });
        const observer = new ResizeObserver(() => {
            chart.resize();
            if (element.clientWidth) callbacks.current.onWidth?.(element.clientWidth);
        });
        observer.observe(element);
        return () => {
            observer.disconnect();
            chart.dispose();
            instance.current = null;
            if (chartRef) chartRef.current = null;
        };
    }, [chartRef]);

    useLayoutEffect(() => {
        instance.current?.setOption(option, { replaceMerge: ['series', 'graphic'] });
    }, [option]);
    return <div ref={node} className="atlas-chart" role="img" tabIndex={-1} aria-label={label} data-testid={testId} style={{ height }} />;
}

const edges: Record<string, { color: string; dash: 'solid' | 'dashed' | 'dotted' }> = {
    '包含或组成': { color: '#a34e2c', dash: 'solid' },
    '实现依赖': { color: '#51738c', dash: 'solid' },
    '方法关联': { color: '#547666', dash: 'solid' },
    '发展背景': { color: '#937a50', dash: 'dashed' },
    '编辑关联': { color: '#806487', dash: 'dotted' },
};
const trackColor = (index: number) => atlasColors[index % atlasColors.length];

export function EngineeringGraph({ selection, onSelect, testId = 'engineering-graph', compact = false }: {
    selection?: string; onSelect: (id: string) => void; testId?: string; compact?: boolean;
}) {
    const [anchor, setAnchor] = useState<DetailAnchor>();
    const select: SelectAtlasNode = (id, origin) => { if (origin) setAnchor(origin); onSelect(id); };
    const selected = engineering.concepts.find(concept => concept.id === selection);
    const [allConcepts, setAllConcepts] = useAtlasViewState(testId + ':all-concepts', false);
    const primaryConcepts = ['prompt', 'context', 'harness', 'tools', 'mcp', 'evals', 'skills', 'memory'];
    const visible = new Set(allConcepts ? engineering.concepts.map(concept => concept.id) : primaryConcepts);
    if (selected) {
        visible.add(selected.id);
        for (const edge of engineering.relations) {
            if (edge.from === selected.id) visible.add(edge.to);
            if (edge.to === selected.id) visible.add(edge.from);
        }
    }
    const relations = engineering.relations.filter(edge => visible.has(edge.from) && visible.has(edge.to));
    const names = new Map(engineering.concepts.map(concept => [concept.id, concept.title]));
    const option: EChartsOption = {
        animation: false,
        tooltip: { trigger: 'item', renderMode: 'richText', confine: true, formatter: value => {
            const point = value as { dataType?: string; data?: { tooltip?: string } };
            return point.data?.tooltip ?? '';
        } },
        series: [{
            type: 'graph', layout: 'none', roam: true, left: '10%', right: '11%', top: 34, bottom: 44,
            ...rememberedGraphs.get(testId),
            scaleLimit: { min: .85, max: 2.5 },
            data: engineering.concepts.filter(concept => visible.has(concept.id)).map(concept => {
                const color = trackColor(engineering.tracks.findIndex(track => track.id === concept.track));
                return {
                    id: concept.id, name: concept.title, x: concept.column * 165, y: concept.row * 86,
                    symbol: concept.status === '研究方向' ? 'diamond' : concept.status === '关注层' ? 'roundRect' : 'circle',
                    symbolSize: concept.id === selection ? 31 : concept.status === '关注层' ? 23 : 17,
                    itemStyle: { color, borderColor: '#fffdf8', borderWidth: 2 },
                    tooltip: `${concept.title} · ${concept.english}\n${concept.summary}`,
                };
            }),
            edgeSymbol: ['none', 'arrow'], edgeSymbolSize: 7,
            links: relations.map((edge, i) => ({
                source: edge.from, target: edge.to, lineStyle: {
                    color: edges[edge.type].color, type: edges[edge.type].dash,
                    opacity: .65, width: 1.5, curveness: i % 2 ? -.11 : .11,
                },
                tooltip: `${edge.type}\n${edge.basis}`,
            })),
            label: { show: true, position: 'bottom', distance: 7, color: axisColor, fontSize: 14, fontWeight: 500,
                backgroundColor: '#fbf8f3', padding: [1, 3] },
            labelLayout: { hideOverlap: true },
            emphasis: { focus: 'adjacency', lineStyle: { width: 3 } },
        }],
    };
    return <div className="atlas-graph">
        <div className="atlas-controls">
            <button type="button" aria-pressed={allConcepts} onClick={() => setAllConcepts(!allConcepts)}>
                {allConcepts ? '返回核心关系' : '展开全部技术关系'}
            </button>
        </div>
        <ul className="atlas-legend" aria-label="技术关系类型">{Object.entries(edges).map(([name, style]) =>
            <li key={name}><i style={{ borderTopColor: style.color, borderTopStyle: style.dash }} />{name}</li>)}</ul>
        <div className="atlas-visual-layout">
            <div>
                <ChartSurface option={option} testId={testId} label="工程关注层、能力模块与研究方向的关系" height={compact ? 410 : 454} onSelect={select}
                    onGraphView={view => rememberedGraphs.set(testId, view)} />
                <div className="graph-picker" aria-label="选择技术概念">
                    {engineering.concepts.filter(concept => visible.has(concept.id)).map(concept => <button key={concept.id} className="atlas-node-chip" type="button"
                        data-concept={concept.id} aria-pressed={selection === concept.id}
                        onClick={event => select(concept.id, detailAnchor(event.currentTarget, event))}>{concept.title}</button>)}
                </div>
                <details className="atlas-track-controls"><summary>用列表阅读图中关系</summary>
                    <ul className="atlas-graph-relations">{relations.map(edge => <li key={edge.id}>
                        <strong>{names.get(edge.from)} → {names.get(edge.to)}</strong>
                        <span>{edge.type}</span><p>{edge.basis}</p>
                    </li>)}</ul>
                </details>
            </div>
            {selected && <AtlasDetail item={conceptDetail(selected)} anchor={anchor} onRelated={select} onClose={() => select('')} testId={`${testId}-detail`} />}
        </div>
    </div>;
}

const timelineGrid = { left: 170, right: 38, top: 14, bottom: 67 };
const trackFont = '600 12px system-ui, sans-serif';
const regularLabelFont = timelineLabelFont(false);
const importantLabelFont = timelineLabelFont(true);
const displayYear = (year: number) => Math.floor(year + 1e-7);
function dayLabel(value: number) {
    const year = displayYear(value);
    const yearStart = Date.UTC(year, 0, 1);
    const yearEnd = Date.UTC(year + 1, 0, 1);
    const days = Math.floor((value - year) * (yearEnd - yearStart) / 86400000 + 1e-7);
    return new Date(yearStart + days * 86400000).toISOString().slice(0, 10);
}
function tickLabel(value: number, showDay = false) {
    const year = displayYear(value);
    if (Math.abs(value - year) < .001) return String(year);
    if (showDay) return dayLabel(value).slice(5);
    const month = Math.min(12, Math.floor((value - year) * 12 + .0001) + 1);
    return `${year}-${String(month).padStart(2, '0')}`;
}

type Graphic = NonNullable<ReturnType<NonNullable<CustomSeriesOption['renderItem']>>>;
const rememberedRanges = new Map<string, [number, number]>();

function markerShape(marker: TimelineMarker, x: number, y: number, selection?: string): Graphic[] {
    const { node } = marker.members[0];
    const color = trackColor(marker.colorIndex);
    const current = marker.members.some(point => point.node.id === selection);
    if (marker.members.length > 1) {
        const r = 11;
        return [
            { type: 'circle', shape: { cx: x, cy: y, r }, style: { fill: '#f9efe0', stroke: color, lineWidth: 1.8 } },
            { type: 'text', style: { x, y, text: String(marker.members.length), font: '600 11px system-ui, sans-serif',
                align: 'center', verticalAlign: 'middle', fill: axisColor } },
        ];
    }
    const main = isModelRelease(node);
    const radius = main ? 7 : 4.6;
    const provenance = nodeProvenance(node);
    const solid = provenance === '已有策展' || provenance === 'M2 已核验事实';
    const tone = provenance === 'M2 已核验事实' ? '#426353' : color;
    const style = { fill: solid ? tone : '#fffdf8', stroke: tone, lineWidth: main ? 2.1 : 1.6 };
    const triangle = node.kind === 'Framework' || node.kind === 'Protocol'
        || /预览|实验/.test(`${node.action} ${node.status}`);
    const mark: Graphic = provenance === '史料待审' || provenance === 'M2 已核验事实'
        ? { type: 'polygon', shape: { points: [[x, y - radius], [x + radius, y], [x, y + radius], [x - radius, y]] }, style }
        : node.kind === 'ModelServing'
            ? { type: 'rect', shape: { x: x - radius, y: y - radius, width: 2 * radius, height: 2 * radius, r: 1 }, style }
            : triangle
                ? { type: 'polygon', shape: { points: [[x, y - radius], [x + radius, y + radius], [x - radius, y + radius]] }, style }
                : { type: 'circle', shape: { cx: x, cy: y, r: radius }, style };
    return [
        { type: 'circle', shape: { cx: x, cy: y, r: 10 }, style: {
            fill: 'transparent', stroke: current ? '#ad4c31' : 'transparent', lineWidth: 1.4,
        } },
        mark,
    ];
}

const labelModes: [LabelMode, string][] = [['smart', '智能标签'], ['all', '全部标签'], ['points', '仅节点']];

export function AtlasTimeline({ nodes, tracks, years, selection, onSelect, relations = [], label, testId,
    preserveTracks = false, activityWindow, highlights = false, historyControls = false, initialYear, focusNode,
    presets, rememberKey, children, hideEmptyTracks = false, compactControls = false, compactLanes = false,
    importantLabelsOnly = false, advanced }: {
    nodes: AtlasNode[]; tracks: DisplayTrack[]; years: [number, number]; selection?: string;
    onSelect: SelectAtlasNode; relations?: AtlasRelation[]; label: string; testId: string;
    preserveTracks?: boolean; activityWindow?: [string, string]; highlights?: boolean; children?: React.ReactNode;
    historyControls?: boolean; initialYear?: number; focusNode?: { id: string };
    presets?: [string, number][]; rememberKey?: string;
    hideEmptyTracks?: boolean; compactControls?: boolean; compactLanes?: boolean; importantLabelsOnly?: boolean; advanced?: React.ReactNode;
}) {
    const rangeKey = rememberKey ? JSON.stringify([rememberKey, years]) : '';
    const [zoom, setZoom] = useState<[number, number]>(() => rememberedRanges.get(rangeKey) ??
        (initialYear && initialYear > years[0]
            ? [100 * (initialYear - years[0]) / (years[1] + 1 - .000001 - years[0]), 100] : fullZoom));
    useLayoutEffect(() => {
        if (rangeKey) rememberedRanges.set(rangeKey, zoom);
    }, [rangeKey, zoom]);
    const [mode, setMode] = useAtlasViewState<LabelMode>(testId + ':labels', 'smart');
    const [width, setWidth] = useState(1160);
    const [pickerOpen, setPickerOpen] = useAtlasViewState(testId + ':picker', false);
    const [openCluster, setOpenCluster] = useState('');
    const [focused, setFocused] = useState('');
    const [fromDate, setFromDate] = useState('');
    const [toDate, setToDate] = useState('');
    const [showPlot, setShowPlot] = useState(() => !window.matchMedia('(max-width: 760px)').matches);
    const instance = useRef<Chart | null>(null);
    const groupList = useRef<HTMLDivElement>(null);
    const measure = useMemo(() => {
        const context = document.createElement('canvas').getContext('2d')!;
        return (text: string, important: boolean) => {
            context.font = important ? importantLabelFont : regularLabelFont;
            return context.measureText(text).width;
        };
    }, []);
    useLayoutEffect(() => {
        const query = window.matchMedia('(max-width: 760px)');
        const update = () => setShowPlot(!query.matches);
        query.addEventListener('change', update);
        return () => query.removeEventListener('change', update);
    }, []);
    useLayoutEffect(() => {
        if (openCluster) groupList.current?.scrollIntoView({ block: 'nearest' });
    }, [openCluster]);

    const [start, end] = years;
    const grid = compactControls ? { ...timelineGrid, top: 34 } : timelineGrid;
    const span = end + 1 - .000001 - start;
    const first = start + span * zoom[0] / 100;
    const last = start + span * zoom[1] / 100;
    const byFamily = new Map(tracks.flatMap(track => (track.members ?? [track]).map(member =>
        [member.id, { lane: track.id, label: member.label }] as const)));
    const placed = nodes.flatMap(node => {
        const time = positionedTime(node.time);
        const lane = byFamily.get(node.track)?.lane;
        return time !== undefined && time >= start && time < end + 1 && lane ? [{ node, time, lane }] : [];
    });
    const visible = placed.filter(point => point.time >= first - .0000001 && point.time <= last + .0000001)
        .sort((a, b) => a.time - b.time);
    const usedLanes = new Set((hideEmptyTracks ? visible : placed).map(point => point.lane));
    const lanes = tracks.filter(track => preserveTracks || usedLanes.has(track.id));
    const plotWidth = Math.max(76, width - timelineGrid.left - timelineGrid.right);
    const layout = layoutTimeline(lanes, visible, { min: first, max: last, width: plotWidth, mode, selected: selection, measure,
        primaryOnly: historyControls && last - first > 4, compactLanes, importantLabelsOnly });
    const clusters = layout.markers.filter(marker => marker.members.length > 1);
    const expanded = openCluster === 'all' ? clusters : clusters.filter(marker => marker.id === openCluster);
    const markerByNode = new Map(layout.markers.filter(marker => marker.members.length === 1).map(marker => [marker.id, marker]));
    const markersById = new Map(layout.markers.map(marker => [marker.id, marker]));
    const plotHeight = Math.max(100, layout.height);
    const option: EChartsOption = {
        animation: false,
        grid,
        tooltip: { trigger: 'item', renderMode: 'richText', confine: true, formatter: value =>
            (value as { data?: { tooltip?: string } }).data?.tooltip ?? '' },
        xAxis: { type: 'value', position: compactControls ? 'top' : 'bottom', min: start, max: start + span, splitNumber: 8,
            axisLine: { onZero: false, lineStyle: { color: '#d7cab9' } },
            axisLabel: { color: axisColor, fontSize: 12, formatter: value => tickLabel(Number(value), last - first < .16),
                hideOverlap: true },
            splitLine: { show: true, lineStyle: { color: gridColor, type: 'dashed' } } },
        yAxis: { type: 'value', min: 0, max: plotHeight, inverse: true, show: false },
        graphic: { elements: layout.lanes.flatMap(({ track, top, center, height }, i) => [
            { type: 'rect', silent: true, z: -5, shape: { x: grid.left, y: grid.top + top, width: plotWidth, height },
                style: { fill: i % 2 ? '#f6f0e8' : '#fbf8f3' } },
            { type: 'text', silent: true, z: 1, style: { x: 12, y: grid.top + center, verticalAlign: 'middle',
                text: track.label, width: timelineGrid.left - 25, overflow: 'break', font: trackFont, fill: axisColor } },
        ]) },
        dataZoom: [
            { id: 'slider', type: 'slider', xAxisIndex: 0, start: zoom[0], end: zoom[1], filterMode: 'none',
                bottom: 13, height: 18, realtime: false, showDetail: false, showDataShadow: false, brushSelect: false, minValueSpan: .02,
                borderColor: '#dfd3c1', backgroundColor: '#f8f1e8', fillerColor: 'rgba(170,80,47,.12)',
                handleStyle: { color: '#aa502f' } },
            { id: 'inside', type: 'inside', xAxisIndex: 0, start: zoom[0], end: zoom[1], filterMode: 'none', minValueSpan: .02,
                zoomOnMouseWheel: 'ctrl', moveOnMouseWheel: false },
        ],
        series: [
            ...relations.flatMap(edge => {
                const from = markerByNode.get(edge.from);
                const to = markerByNode.get(edge.to);
                if (!from || !to || !edge.basis || !edge.sources.some(source => safeSourceUrl(source.url))) return [];
                return [{
                    type: 'line' as const, id: edge.id, silent: true, showSymbol: false, z: 1,
                    data: [[from.members[0].time, from.y], [to.members[0].time, to.y]],
                    lineStyle: { width: 1.5, color: '#8a775f', type: 'dashed' as const },
                }];
            }),
            { type: 'custom', id: 'atlas-points', z: 2, encode: { x: 0, y: 1 },
                data: layout.markers.map(marker => {
                    const { node, time } = marker.members[0];
                    return { id: marker.id, value: [time, marker.y], tooltip: marker.members.length > 1
                        ? `${marker.members.length} 条相近记录 · 点击展开\n${marker.members.slice(0, 4).map(p => p.node.title).join('\n')}`
                        : `${node.time?.value} · ${node.time?.role ?? publicStatus(nodeProvenance(node))}\n${node.title}\n${node.summary}` };
                }),
                renderItem: (params, api) => {
                    const marker = layout.markers[params.dataIndex];
                    const [x, y] = api.coord([marker.members[0].time, marker.y]);
                    const shapes = markerShape(marker, x, y, selection);
                    if (marker.label) {
                        const { text, left, width: textWidth, y: labelY, important } = marker.label;
                        const labelX = timelineGrid.left + left + textWidth / 2;
                        const textY = grid.top + labelY;
                        shapes.unshift({ type: 'line', silent: true, z2: -1,
                            shape: { x1: x, y1: y, x2: labelX, y2: textY },
                            style: { fill: 'none', stroke: trackColor(marker.colorIndex), opacity: .38, lineWidth: .85 } });
                        shapes.push({ type: 'rect', z2: 3,
                            shape: { x: labelX - textWidth / 2, y: textY - 8, width: textWidth, height: 16 },
                            style: { fill: 'transparent' } },
                        { type: 'text', z2: 4, style: { x: labelX, y: textY, text,
                            align: 'center', verticalAlign: 'middle', font: important ? importantLabelFont : regularLabelFont,
                            fill: nodeLabelStyle(important).color,
                            backgroundColor: '#fbf8f3', padding: [1, 3] } });
                    }
                    return { type: 'group', children: shapes };
                },
            },
        ],
    };
    function setRange(low: number, high: number) {
        const next: [number, number] = [Math.max(0, (low - start) / span * 100), Math.min(100, (high - start) / span * 100)];
        setOpenCluster('');
        setZoom(next);
        instance.current?.dispatchAction({ type: 'dataZoom', start: next[0], end: next[1] });
    }
    useLayoutEffect(() => {
        if (!focusNode) return;
        const point = placed.find(item => item.node.id === focusNode.id);
        if (!point) return;
        setRange(Math.max(start, point.time - .4), Math.min(end + 1, point.time + .4));
        setFocused(point.node.id);
    }, [focusNode]);
    useLayoutEffect(() => {
        const chart = instance.current?.getDom();
        const marker = focused && layout.markers.find(item => item.members.some(point => point.node.id === focused));
        if (!chart || !marker || !showPlot) return;
        const top = chart.getBoundingClientRect().top + grid.top + marker.y - Math.min(200, innerHeight / 3);
        if (Math.abs(top) > 10) window.scrollBy(0, top);
        setFocused('');
    }, [focused, layout, showPlot]);
    function recentRange(years: number) {
        const cutoff = curationDate();
        const latest = cutoff ? decimalYear(cutoff) : Math.max(start, ...placed.map(point => point.time));
        const lastDay = cutoff ?? dayLabel(latest);
        const boundary = new Date(lastDay + 'T00:00:00Z');
        boundary.setUTCFullYear(boundary.getUTCFullYear() - years);
        const nextDay = new Date(Date.parse(lastDay + 'T00:00:00Z') + 86400000).toISOString().slice(0, 10);
        setRange(decimalYear(boundary.toISOString().slice(0, 10)) - .000001, decimalYear(nextDay) - .000001);
    }
    function selectMarker(id: string, anchor?: DetailAnchor) {
        if ((markersById.get(id)?.members.length ?? 0) > 1) setOpenCluster(id);
        else {
            setOpenCluster('');
            onSelect(id, anchor);
        }
    }
    const focusStart = positionedTime(activityWindow && { value: activityWindow[0], precision: 'day', role: '报道日期' });
    const focusEnd = positionedTime(activityWindow && { value: activityWindow[1], precision: 'day', role: '报道日期' });
    const focus = highlights ? [...visible].sort((a, b) => labelPriority(b.node) - labelPriority(a.node) || b.time - a.time)
        .filter(({ node }) => labelPriority(node) >= 3).slice(0, 5) : [];
    const dateButton = ({ node }: { node: AtlasNode }) => <button type="button" aria-pressed={selection === node.id}
        onClick={event => { setOpenCluster(''); onSelect(node.id, detailAnchor(event.currentTarget, event)); }} data-atlas-node={node.id}>
        <time>{node.time?.value}</time><span className="atlas-node-label" data-important={!!nodeImportance(node) || undefined}>{node.title}</span>
        <small>{byFamily.get(node.track)?.label} · {node.time?.role ?? node.action}{node.report_id && ' · 日报报道'}</small>
    </button>;

    const dateForm = <form onSubmit={event => {
        event.preventDefault();
        if (fromDate && toDate && fromDate <= toDate) {
            const nextDay = new Date(Date.parse(toDate + 'T00:00:00Z') + 86400000).toISOString().slice(0, 10);
            setRange(decimalYear(fromDate), decimalYear(nextDay) - .000001);
        }
    }}>
        <label>起始日期<input type="date" value={fromDate} min={`${start}-01-01`} max={toDate || `${end}-12-31`}
            required onChange={event => setFromDate(event.target.value)} /></label>
        <label>结束日期<input type="date" value={toDate} min={fromDate || `${start}-01-01`} max={`${end}-12-31`}
            required onChange={event => setToDate(event.target.value)} /></label>
        <button type="submit">应用日期</button>
    </form>;
    const labels = showPlot && <div className="atlas-tabs" role="group" aria-label="图表标签">{labelModes.map(([value, text]) =>
        <button key={value} type="button" aria-pressed={mode === value} onClick={() => setMode(value)}>{text}</button>)}</div>;
    const mobilePoints = [...new Map([...visible].sort((a,b) =>
        labelPriority(b.node) - labelPriority(a.node) || b.time - a.time).reverse()
        .map(point => [point.lane, point])).values()].sort((a,b) => b.time - a.time).slice(0, 5);
    return <div className={compactControls ? "atlas-time-surface atlas-quick-timeline" : "atlas-time-surface"}
        data-track-count={lanes.length} data-visible-node-count={visible.length} data-timeline={testId}>
        {historyControls && <div className="atlas-history-range">
            <div className="atlas-controls" aria-label="历史范围">
                <button type="button" onClick={() => setRange(start, end + 1)}>完整历史</button>
                {presets?.map(([name, year]) => <button key={name} type="button" onClick={() => setRange(year, end + 1)}>{name}</button>)}
                {!compactControls && <button type="button" onClick={() => recentRange(5)}>近五年</button>}
                <button type="button" onClick={() => recentRange(2)}>近两年</button>
                <button type="button" onClick={() => recentRange(1)}>近一年</button>
            </div>
            {!compactControls && dateForm}
        </div>}
        <div className="atlas-chart-toolbar">
            <span data-testid={`${testId}-window`}>视窗 {last - first < .19 ? `${dayLabel(first)} 至 ${dayLabel(last)}` :
                displayYear(first) === displayYear(last) ? String(displayYear(first)) :
                    `${displayYear(first)}—${displayYear(last)}`}</span>
            <span aria-live="polite">{visible.length} 个节点</span>
            {!compactControls && <div className="atlas-controls">
                {focusStart !== undefined && focusEnd !== undefined && <button type="button" onClick={() =>
                    setRange(focusStart - .02, focusEnd + .02)}>聚焦本批日报</button>}
                {start < 2025 && end === 2026 && <button type="button" onClick={() => setRange(2025, 2027)}>聚焦 2025—2026</button>}
                {start <= 2025 && end === 2026 && <button type="button" onClick={() => setRange(2026, 2027)}>只看 2026</button>}
                <button type="button" onClick={() => setRange(start, end + 1)}>重置时间范围</button>
            </div>}
        </div>
        {compactControls && <details className="atlas-track-controls atlas-timeline-advanced">
            <summary>高级筛选与日期</summary>
            {advanced}
            <div className="atlas-history-range">{dateForm}</div>
            {labels}
        </details>}
        {compactControls && !showPlot && !!mobilePoints.length && <ul aria-label="当前视窗重点节点"
            className="atlas-point-list is-open atlas-mobile-moments" data-testid={`${testId}-mobile`}>
            {mobilePoints.map(point => <li key={point.node.id}>{dateButton(point)}</li>)}</ul>}
        {showPlot && !compactControls && <div className="atlas-label-toolbar">
            {labels}
            <ul className="atlas-point-key" aria-label="时间轨图例">
                <li><i aria-hidden="true" /><span className="atlas-node-label">常规节点</span></li>
                <li><svg aria-hidden="true" viewBox="0 0 12 12">
                    <path d="M6 1.5 11 10.5H1Z" fill="#fffdf8" stroke="#895b43" strokeWidth="1.25" />
                </svg>框架、协议、预览或实验</li>
                <li><i className="atlas-mark-service" aria-hidden="true" />模型服务</li>
                <li className="atlas-node-label" data-important="true">重点节点</li>
                <li><i className="atlas-mark-cluster" aria-hidden="true">3</i><span>密集组 · 数字为条数</span></li>
            </ul>
        </div>}
        {focus.length > 0 && <div className="atlas-highlights" aria-label="当前视窗重点变化"><strong>重点变化</strong>
            {focus.map(({ node }) => <button key={node.id} type="button" className="atlas-node-chip"
                aria-pressed={selection === node.id} onClick={event => onSelect(node.id, detailAnchor(event.currentTarget, event))}>
                <span className="atlas-node-label" data-important={!!nodeImportance(node) || undefined}>{chartLabel(node)}</span>
            </button>)}
        </div>}
        {visible.length === 0 && <div className="atlas-empty">这个视窗暂无节点。 <button type="button"
            onClick={() => setRange(start, end + 1)}>扩大至完整历史</button></div>}
        {!!lanes.length && showPlot && <ChartSurface option={option} label={label} testId={testId} height={plotHeight + grid.top + grid.bottom}
                onSelect={selectMarker} onZoom={next => { setZoom(next); setOpenCluster(''); }} onWidth={setWidth} chartRef={instance} />}
        {showPlot && clusters.length > 0 && <button type="button" className="atlas-picker-toggle"
            aria-expanded={expanded.length > 0} onClick={() => setOpenCluster(expanded.length ? '' : 'all')}>展开密集节点 · {clusters.length} 组</button>}
        {showPlot && expanded.length > 0 && <div ref={groupList} className="atlas-cluster-list" aria-label="密集节点原始记录">
            {expanded.map(marker => <section key={marker.id}><h3>{marker.members[0].node.time?.value} 附近 · {marker.members.length} 条</h3>
                <ul className="atlas-point-list is-open">{marker.members.map(({ node }) =>
                    <li key={node.id}><button type="button" data-atlas-cluster-member={node.id}
                        onClick={event => { setOpenCluster(''); onSelect(node.id, detailAnchor(event.currentTarget, event)); }}>
                        <time>{node.time?.value}</time><span className="atlas-node-label" data-important={!!nodeImportance(node) || undefined}>{node.title}</span>
                        <small>{publicStatus(nodeProvenance(node))}</small>
                    </button></li>)}</ul></section>)}
        </div>}
        {children}
        <div className="atlas-point-picker">
            <button className="atlas-picker-toggle" type="button" aria-expanded={pickerOpen}
                onClick={() => setPickerOpen(value => !value)}>按日期选择节点</button>
            {showPlot && mode === 'all' && layout.labelCount < visible.length && <span className="atlas-label-notice">
                {visible.length - layout.labelCount} 个名称可从日期列表或密集组展开</span>}
            <ul className={`atlas-point-list${pickerOpen ? ' is-open' : ''}`} aria-label={`${label}节点名称`}>{visible.map(point =>
                <li key={point.node.id}>{dateButton(point)}</li>)}</ul>
        </div>
    </div>;
}
