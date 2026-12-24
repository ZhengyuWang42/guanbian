import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AtlasDetail, type DetailAnchor } from './AtlasDetail';
import { AtlasTimeline, EngineeringGraph } from './AtlasCharts';
import { activity, detailFor, engineering, timelineYears } from './atlas-data';
import { KnowledgeLineage, KnowledgePaths, ReadingDirectory } from './KnowledgeReading';
import { addReading, knowledgeById } from './knowledge';
import { nodeImportance } from './presentation';

export function Paradigms({ compact = false, prefix = 'paradigm' }: { compact?: boolean; prefix?: string }) {
    const timelineTracks = [...engineering.tracks].sort((a, b) =>
        Number(b.id.startsWith('v29-')) - Number(a.id.startsWith('v29-')));
    const [params, setParams] = useSearchParams();
    const [localMode, setLocalMode] = useState<'graph' | 'timeline' | 'knowledge'>('graph');
    const [localConcept, setLocalConcept] = useState('');
    const [localObservation, setLocalObservation] = useState('');
    const [anchor, setAnchor] = useState<DetailAnchor>();
    const [localFeatured, setLocalFeatured] = useState(false);
    const [localAllTracks, setLocalAllTracks] = useState(false);
    const featured = compact ? localFeatured : params.get('focus') === 'important';
    const allTracks = compact ? localAllTracks : params.get('tracks') === 'all';
    function updateScope(key: 'focus' | 'tracks', value: string) {
        if (compact) {
            (key === 'focus' ? setLocalFeatured : setLocalAllTracks)(!!value);
            return;
        }
        const next = new URLSearchParams(params);
        if (value) next.set(key, value);
        else next.delete(key);
        setParams(next, { replace: true });
    }
    const mode = compact ? localMode : (params.get('view') ?? (params.has('concept') && !params.has('observation') ? 'graph' : 'timeline'));
    const concept = compact ? localConcept : params.get('concept') ?? '';
    const observation = compact ? localObservation : params.get('observation') ?? '';
    const selected = engineering.timeline.find(node => node.id === observation);
    const dated = featured ? engineering.timeline.filter(node => node.id === observation || nodeImportance(node)) : engineering.timeline;
    const historyYears = timelineYears(engineering.timeline, [1986, 2026]);
    const knownConcept = engineering.concepts.some(item => item.id === concept);
    const reading = !knownConcept && concept ? knowledgeById.get('technology-' + concept) : undefined;
    function select(view: 'graph' | 'timeline' | 'knowledge', id?: string) {
        if (compact) {
            setLocalMode(view);
            if (id !== undefined) (view === 'graph' ? setLocalConcept : setLocalObservation)(id);
            return;
        }
        const next = new URLSearchParams(params);
        next.set('view', view);
        const key = view === 'graph' ? 'concept' : 'observation';
        if (id) next.set(key, id);
        if (id === '') next.delete(key);
        setParams(next, { replace: true });
    }
    return <section className="atlas-section">
        {!compact && <header className="atlas-page-head"><h1>技术范式</h1><p>沿时间线了解深度学习、语言模型、智能体与机器人控制的发展。</p></header>}
        <div className="atlas-panel">
            <div className="atlas-panel-head">
                <h2>{mode === 'graph' ? '工程能力关系图' : mode === 'timeline' ? '技术演化时间线' : '原理与技术谱系'}</h2>
                <div className="atlas-tabs" aria-label="技术范式视图">
                    <button type="button" aria-pressed={mode === 'graph'} onClick={() => select('graph')}>关系图</button>
                    <button type="button" aria-pressed={mode === 'timeline'} onClick={() => select('timeline')}>时间线</button>
                    {!compact && <button type="button" aria-pressed={mode === 'knowledge'} onClick={() => select('knowledge')}>知识目录</button>}
                </div>
            </div>
            {mode === 'graph' ? <>
                <p className="atlas-caption">箭头沿所登记关系的方向，关系类型和依据可在图下阅读。</p>
                <EngineeringGraph selection={concept} onSelect={id => select('graph', id)} testId={`${prefix}-graph`} compact={compact} />
            </> : mode === 'knowledge' ? <><ReadingDirectory kind="technology" /><KnowledgeLineage />
                <details className="atlas-reading-disclosure"><summary>按问题阅读学习路径</summary><KnowledgePaths /></details></> : <>
                <div className="atlas-controls" aria-label="技术节点范围">
                    <button type="button" aria-pressed={!featured} onClick={() => updateScope('focus', '')}>完整节点</button>
                    <button type="button" aria-pressed={featured} onClick={() => updateScope('focus', 'important')}>仅显示重要里程碑</button>
                    <button type="button" aria-pressed={allTracks} onClick={() => updateScope('tracks', allTracks ? '' : 'all')}>全部轨道</button>
                </div>
                <AtlasTimeline importantLabelsOnly nodes={dated} tracks={timelineTracks} years={historyYears}
                    historyControls={!compact} initialYear={2003} rememberKey="technology" hideEmptyTracks compactControls={!compact}
                    presets={[[ '现代 AI · 2003 至今', 2003 ], [ 'LLM 时代 · 2017 至今', 2017 ]]}
                    activityWindow={activity ? [activity.start_date, activity.end_date] : undefined}
                    selection={observation} onSelect={(id, origin) => { setAnchor(origin); select('timeline', id); }}
                    label="技术范式按资料日期分轨" testId={`${prefix}-timeline`} preserveTracks={allTracks}>
                    {selected && <AtlasDetail item={detailFor(selected, [
                        ...engineering.concepts.filter(item => item.id === selected.concept).map(item => ({ id: item.id, title: item.title })),
                        ...selected.research_links?.map(path => ({ id: path, path, title: path.startsWith('/knowledge/')
                            ? knowledgeById.get(path.split('/').at(-1) ?? '')?.title ?? '专业阅读' : '模型详情' })) ?? [],
                    ])}
                        anchor={anchor} onRelated={id => select('graph', id)} onClose={() => select('timeline', '')} testId={`${prefix}-observation`} />}
                </AtlasTimeline>
            </>}
            {reading && mode === 'graph' && <AtlasDetail
                item={addReading({ title: reading.title, english: reading.english, organization: reading.organization, status: '技术研究 · 待审',
                    summary: reading.paragraphs[0], sources: reading.sources }, 'technology', reading.target)}
                onClose={() => select('graph', '')} />}
        </div>
    </section>;
}
