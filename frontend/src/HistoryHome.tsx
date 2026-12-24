import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import * as echarts from 'echarts/core';
import { ScatterChart } from 'echarts/charts';
import { GridComponent, TooltipComponent, DataZoomComponent, MarkAreaComponent } from 'echarts/components';
import { LabelLayout } from 'echarts/features';
import { SVGRenderer } from 'echarts/renderers';
import { history, historyCategories, historyCategoryLabel, decimalYear, filterMilestones, historyDetail, phaseRange, precisionLabel, type Milestone } from './history-data';
import { AtlasDetail, detailAnchor, type DetailAnchor, type SelectAtlasNode } from './AtlasDetail';
import { HistoricalPeriods, KnowledgePaths, ReadingDirectory } from './KnowledgeReading';
import { curationDate, importanceFor } from './presentation';
import { nodeLabelStyle, timelineLabelSize } from './node-label';
import './history.css';
echarts.use([ScatterChart, GridComponent, TooltipComponent, DataZoomComponent, MarkAreaComponent, LabelLayout, SVGRenderer]);

const historyWindows = new Map<string, { start: number; end: number }>();

function Timeline({ items, years, selected, onSelect, reset, scope }: {
    items: Milestone[]; years: [number, number]; selected: string; onSelect: SelectAtlasNode; reset: number; scope: string;
}) {
    const node = useRef<HTMLDivElement>(null);
    const categories = historyCategories();
    const instance = useRef<echarts.EChartsType | null>(null);
    const callback = useRef(onSelect); callback.current = onSelect;
    const [windowText, setWindowText] = useState(`${history.range.start}—${history.range.end}`);
    const [rangeStart, rangeEnd] = years;
    const priorReset = useRef(reset);
    const windowLabel = (start: number, end: number) => {
        const span = rangeEnd - rangeStart;
        return `${Math.floor(rangeStart + span * start / 100 + 1e-7)}—${Math.min(rangeEnd - 1, Math.floor(rangeStart + span * end / 100 + 1e-7))}`;
    };
    useEffect(() => {
        const chart = echarts.init(node.current!, undefined, {renderer:'svg'}); instance.current = chart;
        chart.on('click', p => {
            const id = (p.data as {milestone_id?:string})?.milestone_id;
            if (id && node.current) {
                chart.dispatchAction({ type: 'hideTip' });
                callback.current(id, detailAnchor(node.current, p.event?.event as MouseEvent | undefined));
            }
        });
        chart.on('datazoom', () => {
            const option = chart.getOption() as {dataZoom:{start:number;end:number}[]};
            const zoom = option.dataZoom[0];
            historyWindows.set(scope, { start: zoom.start, end: zoom.end });
            setWindowText(windowLabel(zoom.start, zoom.end));
        });
        const observer = new ResizeObserver(() => chart.resize()); observer.observe(node.current!);
        return () => { observer.disconnect(); chart.dispose(); instance.current = null; };
    }, [rangeStart, rangeEnd, scope]);
    useEffect(() => {
        const chart = instance.current!;
        const zoom = historyWindows.get(scope);
        setWindowText(windowLabel(zoom?.start ?? 0, zoom?.end ?? 100));
        // Among equal-sized scatter points, ECharts resolves label collisions in data order.
        const data = items.map(milestone => ({ milestone, important: !!importanceFor('history', milestone.milestone_id) }))
            .sort((a, b) => Number(b.important) - Number(a.important))
            .map(({ milestone, important }) => {
                const when = decimalYear(milestone.time.value);
                const fraction = (when - rangeStart) / (rangeEnd - rangeStart);
                return {
                    value: [when, categories.indexOf(milestone.category)],
                    milestone_id: milestone.milestone_id, milestone,
                    itemStyle: { color: history.phases.find(p => p.id === milestone.phase)!.color,
                        borderWidth: milestone.milestone_id === selected ? 3 : 1, borderColor: '#fff' },
                    label: { show: important, formatter: milestone.short_label, position: 'top', fontSize: timelineLabelSize,
                        ...nodeLabelStyle(important), distance: 10, padding: [0, 5], width: 145,
                        overflow: 'truncate', align: fraction > .96 ? 'right' : fraction < .04 ? 'left' : 'center' },
                };
            });
        chart.setOption({animation:false, grid:{left:140,right:35,top:40,bottom:80},
            tooltip:{trigger:'item',renderMode:'richText',confine:true,formatter:(p:unknown)=>{const m=(p as {data:{milestone:Milestone}}).data.milestone;return `${m.time.value} · ${precisionLabel(m)}\n${m.title}\n${m.participants.map(x=>x.name).join(' / ')}\n${m.category}\n${m.fact}`; }},
            xAxis:{type:'value',min:rangeStart,max:rangeEnd-0.000001,splitNumber:7,axisLabel:{formatter:(v:number)=>String(Math.floor(v)),color:'#746f68'},splitLine:{lineStyle:{color:'#e8e4de',type:'dashed'}}},
            yAxis:{type:'category',data:categories,inverse:true,axisLabel:{color:'#6e6a64',fontSize:12,formatter:historyCategoryLabel},axisLine:{show:false},axisTick:{show:false},splitLine:{show:true,lineStyle:{color:'#eeeae4'}}},
            dataZoom:[{type:'slider',start:zoom?.start ?? 0,end:zoom?.end ?? 100,xAxisIndex:0,bottom:12,height:22,showDetail:false,borderColor:'#ddd7ce',fillerColor:'rgba(181,83,47,.12)',handleStyle:{color:'#b5532f'},brushSelect:false},{type:'inside',xAxisIndex:0,zoomOnMouseWheel:'ctrl',moveOnMouseWheel:false}],
            series:[{type:'scatter',symbolSize:12,data,labelLayout:{hideOverlap:true},emphasis:{scale:1.4},markArea:{silent:true,itemStyle:{opacity:.045},data:history.phases.map(p=>[{xAxis:p.start,itemStyle:{color:p.color}},{xAxis:p.end+1}])}}]
        },true);
    }, [items, selected, rangeStart, rangeEnd, scope, categories]);
    useEffect(() => {
        if (priorReset.current === reset) return;
        priorReset.current = reset;
        instance.current?.dispatchAction({ type: 'dataZoom', start: 0, end: 100 });
    }, [reset]);
    const zoom = () => instance.current?.dispatchAction({
        type: 'dataZoom', start: 100 * (Math.max(rangeStart, 2003) - rangeStart) / (rangeEnd - rangeStart), end: 100,
    });
    const zoomTwoYears = () => instance.current?.dispatchAction({
        type: 'dataZoom', start: (2025 - rangeStart) / (rangeEnd - rangeStart) * 100, end: 100,
    });
    return <div className="time-plot"><div className="plot-meta"><span>横轴 · 公历年份　／　纵向 · 技术方向</span><div className="atlas-controls"><button onClick={() => instance.current?.dispatchAction({ type: 'dataZoom', start: 0, end: 100 })}>完整视窗</button>{rangeStart < 2003 && rangeEnd > 2003 && <button onClick={zoom}>聚焦近代</button>}{rangeStart < 2025 && rangeEnd === 2027 && <button onClick={zoomTwoYears}>聚焦 2025—2026</button>}</div></div><div ref={node} className="echarts-history" role="img" tabIndex={-1} aria-label="按真实年份间距排列的 AI 历史时间轴" data-testid="history-chart"/><div className="chart-caption"><span data-testid="zoom-window">视窗 {windowText}</span><span>拖动滑块缩放 · Ctrl + 滚轮 · 悬停或点击节点</span></div><p className="precision-note">年、月级节点置于所属区间中部，仅作绘图定位；精度以详情为准。纵向不表示智能水平。</p></div>;
}

export function HistoryHome({ compact = false }: { compact?: boolean }) {
    const [params,setParams]=useSearchParams(); const location=useLocation();
    const phase=params.get('phase')||'', organization=params.get('organization')||'', category=params.get('category')||'';
    const categories = historyCategories();
    const region=params.get('region') || (location.pathname==='/history/china'?'中国关联':'');
    const all=params.get('all')==='1'||location.pathname.startsWith('/history');
    const period = params.get('period') ?? '';
    const cutoff = curationDate() ?? `${history.range.end}-12-31`;
    const before = new Date(cutoff + 'T00:00:00Z');
    before.setUTCFullYear(before.getUTCFullYear() - (period === 'recent-1' ? 1 : 2));
    const recent = period === 'recent-1' || period === 'recent-2';
    const recentBounds = [decimalYear(before.toISOString().slice(0, 10)), decimalYear(cutoff) + 1 / 366] as const;
    const start = Number(params.get('year-from'));
    const end = Number(params.get('year-to'));
    const custom = !phase && Number.isInteger(start) && Number.isInteger(end) &&
        start >= history.range.start && end <= history.range.end && start <= end;
    const years: [number, number] = recent ? [...recentBounds] : custom ? [start, end + 1] : phaseRange(phase);
    const [reset,setReset]=useState(0);
    const [anchor,setAnchor]=useState<DetailAnchor>();
    const focused=params.get('focus')==='important';
    const items=useMemo(()=>filterMilestones(history.items,phase,organization,category,region,all)
        .filter(m => (!focused || !!importanceFor('history', m.milestone_id)) &&
            (!recent || (decimalYear(m.time.value) >= recentBounds[0] && decimalYear(m.time.value) < recentBounds[1])) &&
            (!custom || (Number(m.time.value.slice(0, 4)) >= start && Number(m.time.value.slice(0, 4)) <= end))),
        [phase, organization, category, region, all, focused, custom, start, end, recent, cutoff, period]);
    const chosen=items.find(m=>m.milestone_id===params.get('milestone'));
    const organizations=[...new Set(history.items.flatMap(m=>m.participants.map(p=>p.name)))].sort();
    function update(key: string, value: string) {
        const next = new URLSearchParams(params);
        if (value) next.set(key, value);
        else next.delete(key);
        if (key === 'phase' || key === 'period') {
            next.delete('year-from');
            next.delete('year-to');
            next.delete(key === 'phase' ? 'period' : 'phase');
        }
        next.delete('milestone');
        setParams(next, { replace: true });
    }
    function select(id:string, origin?:DetailAnchor) {setAnchor(origin);const p=new URLSearchParams(params);p.set('milestone',id);setParams(p,{replace:true});}
    function related(id:string) {setParams({all:'1',milestone:id},{replace:true});}
    function resetView(){setParams(location.pathname==='/history/china'?{region:'全球'}:{},{replace:true});setReset(n=>n+1);}
    function closeDetail() {
        const next = new URLSearchParams(params);
        next.delete('milestone');
        setParams(next, { replace: true });
    }
    const scope = JSON.stringify([location.pathname, phase, organization, category, region, all, focused, years]);
    return <div className={compact ? 'history-home history-compact' : 'history-home'}>{!compact && <header className="atlas-page-head">
        <h1>历史里程碑</h1><p>从计算理论到生成式 AI，沿六个时期看研究问题和方法怎样变化。</p>
    </header>}
    {compact && <section className="phase-section" aria-label="六个发展阶段"><div className="section-label"><h2>{compact ? '全球 AI 历史里程碑' : '六个阶段，一段仍在继续的历史'}</h2>{!compact && <span>选择阶段，阅读相应节点</span>}</div><div className="phase-nav">{history.phases.map(p=><button key={p.id} style={{'--phase-color':p.color} as React.CSSProperties} className={phase===p.id?'active':''} aria-pressed={phase===p.id} onClick={()=>update('phase',phase===p.id?'':p.id)}><span>{p.range}</span><strong>{p.title}</strong></button>)}</div>{phase && <p className="phase-note">{history.phases.find(p=>p.id===phase)?.description}</p>}</section>}
    {!compact && <HistoricalPeriods />}
    <section className="timeline-section" aria-labelledby="timeline-title"><div className="section-label"><h2 id="timeline-title">关键技术转折</h2><button className="reset" onClick={resetView}>重置视图</button></div>
    <div className="history-primary-filters">
        {!compact && <label>时间范围 <select value={recent ? period : custom ? 'custom' : phase}
            onChange={e=>update(e.target.value.startsWith('recent-') ? 'period' : 'phase',e.target.value)}>
            <option value="">完整历史</option><option value="recent-2">近两年</option><option value="recent-1">近一年</option>
            {custom && <option value="custom">{start}—{end}</option>}{history.phases.map(p => <option value={p.id} key={p.id}>{p.range} · {p.title}</option>)}
        </select></label>}
        <label><input type="checkbox" checked={focused} onChange={e=>update('focus',e.target.checked?'important':'')}/>仅显示重要里程碑</label>
        <span className="result-count" aria-live="polite">{items.length} 个节点</span>
    </div>
    {phase && !compact && <p className="phase-note">{history.phases.find(p=>p.id===phase)?.description}</p>}
    <details className="atlas-track-controls history-advanced" open={!!(organization || category || region || custom) || undefined}>
        <summary>更多筛选与自定义年份</summary>
        {!compact && <form key={scope} className="history-primary-filters" onSubmit={event => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            const from = Number(form.get('from'));
            const to = Number(form.get('to'));
            const fields = event.currentTarget.elements.namedItem('to') as HTMLInputElement;
            if (from > to) {
                fields.setCustomValidity('结束年份不能早于开始年份');
                fields.reportValidity();
                return;
            }
            const next = new URLSearchParams(params);
            next.delete('phase');
            next.delete('period');
            next.delete('milestone');
            next.set('year-from', String(from));
            next.set('year-to', String(to));
            setParams(next, { replace: true });
        }}>
            <label>开始年份<input type="number" name="from" min={history.range.start} max={history.range.end} required
                defaultValue={custom ? start : undefined} onChange={event => {
                    const to = event.currentTarget.form?.elements.namedItem('to') as HTMLInputElement | null;
                    to?.setCustomValidity('');
                }} /></label>
            <label>结束年份<input type="number" name="to" min={history.range.start} max={history.range.end} required
                defaultValue={custom ? end : undefined} onChange={event => event.currentTarget.setCustomValidity('')} /></label>
            <button type="submit">应用年份</button>
        </form>}
        <div className="history-filters"><label>机构 / 研究团队<select value={organization} onChange={e=>update('organization',e.target.value)}><option value="">所有参与者</option>{organizations.map(o=><option key={o}>{o}</option>)}</select></label><label>技术方向<select value={category} onChange={e=>update('category',e.target.value)}><option value="">所有技术方向</option>{category && !categories.includes(category) && <option value={category}>智能体与具身智能（旧筛选）</option>}{categories.map(c=><option key={c} value={c}>{historyCategoryLabel(c)}</option>)}</select></label><label>地域关联<select value={region} onChange={e=>update('region',e.target.value)}><option value="">全球 · 包含中国</option><option value="中国关联">中国关联</option><option value="全球">全球全部</option></select></label>{compact && <label className="show-all"><input type="checkbox" checked={all} onChange={e=>update('all',e.target.checked?'1':'')}/>包含背景节点</label>}</div></details>
    {items.length?<div className="timeline-workspace"><div><div className="desktop-timeline"><Timeline items={items} years={years} selected={chosen?.milestone_id||''} onSelect={select} reset={reset} scope={scope}/></div><div className="milestone-index" aria-label="按时间排列的可选里程碑">{items.map(m=><button key={m.milestone_id} data-milestone={m.milestone_id} data-direction={m.category} aria-pressed={chosen?.milestone_id===m.milestone_id} onClick={event=>select(m.milestone_id, detailAnchor(event.currentTarget, event))}><time>{m.time.value}<small>{precisionLabel(m)}</small></time><span><span className="atlas-node-label" data-important={!!importanceFor('history',m.milestone_id) || undefined}>{m.title}</span><small>{[m.participants[0]?.name, historyCategoryLabel(m.category)].filter(Boolean).join(' · ')}</small></span><span className="milestone-mark" style={{background:history.phases.find(p=>p.id===m.phase)?.color}}/></button>)}</div></div>{chosen&&<AtlasDetail item={historyDetail(chosen)} testId="milestone-detail" anchor={anchor} onRelated={related} onClose={closeDetail}/>}</div>:<p className="empty">这组筛选暂无历史节点。</p>}</section>
    {!compact && <><details className="atlas-reading-disclosure"><summary>历史知识目录与学习路径</summary>
        <KnowledgePaths title="人工智能史" /><ReadingDirectory kind="history" />
    </details><section className="evolution-lines"><h2>AI 如何从规则系统走向执行型智能？</h2><div className="reading-paths">{[
        {from:'规则驱动',to:'数据驱动',text:'从编写知识与搜索规则，到让模型从样本学习表示。规则并未因此消失。',ids:['deep-blue-1997','backprop-1986','alexnet-2012']},
        {from:'专用模型',to:'预训练与通用交互',text:'从具体任务的架构设计，到预训练、任务适配与面向用户的对话。',ids:['transformer-2017','bert-2018','chatgpt-2022']},
        {from:'内容生成与推理',to:'工具使用与任务执行',text:'把推理、外部反馈和行动连接起来；可靠执行仍是需要检验的问题。',ids:['react-2022','mcp-2024','gemini-robotics-2025']}
    ].map(p=><div className="reading-path" key={p.from}><h3><span>{p.from}</span><i aria-hidden="true"/><span>{p.to}</span></h3><p>{p.text}</p><div>{p.ids.map(id=><Link key={id} to={`/?all=1&milestone=${id}`}>{history.items.find(m=>m.milestone_id===id)?.title}</Link>)}</div></div>)}</div></section>
    </>}</div>;
}
