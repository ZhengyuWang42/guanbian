import { useState } from 'react';
import { advanceAgent, attention, attentionExample, cacheBytes, planContext, routeExperts, sampleDistribution, startAgent,
    type AgentAction, type AgentScenario } from './experiments';
import './experiments.css';

export type ExperimentId = 'attention' | 'moe' | 'sampling' | 'cache' | 'context' | 'agent';
const format = (value: number) => Number.isFinite(value) ? Number(value.toFixed(5)).toString() : '−∞';

function NumberInput({ label, value, range, step = 1, onChange }: {
    label: string; value: number; range: [number, number]; step?: number; onChange: (value: number) => void;
}) {
    return <label>{label}<input type="number" min={range[0]} max={range[1]} step={step} value={value}
        onChange={event => {
            const next = event.currentTarget.valueAsNumber;
            if (Number.isFinite(next)) onChange(Math.min(range[1], Math.max(range[0], next)));
        }} /></label>;
}

function Matrix({ name, matrix, heat = false }: { name: string; matrix: number[][]; heat?: boolean }) {
    const scale = Math.max(1, ...matrix.flat().filter(Number.isFinite).map(Math.abs));
    return <table className="experiment-matrix" aria-label={name} data-matrix={name}>
        <caption>{name} · {matrix.length} × {matrix[0].length}</caption>
        <tbody>{matrix.map((row, i) => <tr key={i}>{row.map((value, j) => <td key={j}
            style={heat && Number.isFinite(value) ? { backgroundColor: `rgb(175 94 44 / ${Math.abs(value) / scale * 0.34})` } : undefined}
        >{format(value)}</td>)}</tr>)}</tbody>
    </table>;
}

const matrices = ['Q', 'K', 'V'] as const;
function Attention() {
    const [input, setInput] = useState(attentionExample);
    const [causal, setCausal] = useState(true);
    const result = attention(input.Q, input.K, input.V, causal);
    return <>
        <p>两个词元，键维和价值维均为 2。每行一个词元。修改查询、键和值中的任一元素。</p>
        <div className="experiment-controls">
            {matrices.map(key => <fieldset key={key}><legend>{key} · 2 × 2</legend>
                <div className="experiment-cells">{input[key].flatMap((row, i) => row.map((value, j) =>
                    <NumberInput key={i * 2 + j} label={`${key}[${i + 1},${j + 1}]`} value={value} range={[-10, 10]}
                        step={0.1} onChange={next => setInput(prev => ({ ...prev, [key]: prev[key].map((old, r) =>
                            old.map((cell, c) => r === i && c === j ? next : cell)) }))} />))}</div>
            </fieldset>)}
        </div>
        <label><input type="checkbox" checked={causal} onChange={event => setCausal(event.target.checked)} /> 因果掩码</label>
        <p>先算 QKᵀ，再除以 √2。掩码把未来位置设为 −∞，对应权重为零。Softmax 沿各行归一，最终逐行加权 V。</p>
        <div className="experiment-values" aria-live="polite">
            <Matrix name="QKᵀ" matrix={result.dot} />
            <Matrix name="缩放" matrix={result.scaled} heat />
            <Matrix name="掩码" matrix={result.masked} />
            <Matrix name="权重" matrix={result.weights} heat />
            <Matrix name="加权输出" matrix={result.output} />
        </div>
        <button type="button" onClick={() => { setInput(attentionExample); setCausal(true); }}>恢复默认</button>
    </>;
}

const initialScores = [2, 1, 0];
const expertOutputs = [[2, 0], [0, 4], [1, 1]];
function MoE() {
    const [scores, setScores] = useState(initialScores);
    const [k, setK] = useState(2);
    const result = routeExperts(scores, expertOutputs, k, 10, 4);
    const batch = [result, ...[[0, 2, 1], [1, 2, 0]].map(row => routeExperts(row, expertOutputs, k, 10, 4))];
    const loads = expertOutputs.map((_, i) => batch.filter(token => token.routes.some(route => route.expert === i)).length);
    return <>
        <p>一个词元经过 Router，可调整三个专家得分。先按得分取 Top-k，再在入选专家上做 Softmax。并列时按编号选。</p>
        <div className="experiment-controls">{scores.map((value, i) =>
            <NumberInput key={i} label={`专家 ${i + 1} 得分`} value={value} range={[-10, 10]} step={0.1}
                onChange={next => setScores(prev => prev.map((score, j) => j === i ? next : score))} />)}
        <NumberInput label="Top-k" value={k} range={[1, 3]} onChange={next => setK(Math.round(next))} /></div>
        <div aria-live="polite">
            <table className="experiment-matrix"><caption>路由权重与固定专家输出</caption>
                <thead><tr><th>专家</th><th>权重</th><th>输出</th></tr></thead>
                <tbody>{expertOutputs.map((output, i) => <tr key={i}><th>{i + 1}</th>
                    <td>{format(result.routes.find(route => route.expert === i)?.weight ?? 0)}</td>
                    <td>{output.join(', ')}</td></tr>)}</tbody>
            </table>
            <p data-testid="moe-output">加权输出 [{result.output.map(format).join(', ')}] · 总参数 {result.total}M · 当前路径 {result.active}M</p>
        </div>
        <p>教学模型共享参数为 10M，每个专家 4M。真实系统还需要计入常驻权重、路由、注意力、通信及批内专家负载。</p>
        <details><summary>检查三词元批次的专家负载</summary>
            <p>词元 1 使用上方可调分数，词元 2、3 的分数为 (0,2,1)、(1,2,0)，共用 Top-k。</p>
            <table className="experiment-matrix" data-testid="moe-batch"><caption>各词元的入选专家</caption>
                <thead><tr><th>词元</th><th>专家及权重</th></tr></thead>
                <tbody>{batch.map((token, i) => <tr key={i}><th>{i + 1}</th>
                    <td>{token.routes.map(route => `${route.expert + 1} × ${format(route.weight)}`).join('、')}</td></tr>)}</tbody>
            </table>
            <p aria-live="polite" data-testid="moe-load">专家 1–3 的负载 [{loads.join(', ')}]</p>
        </details>
        <button type="button" onClick={() => { setScores(initialScores); setK(2); }}>恢复默认</button>
    </>;
}

const tokenLogits = [2.8, 1.9, 1.2, 0.6, -0.3];
const tokens = ['山', '河', '海', '风', '云'];
function Sampling() {
    const [temperature, setTemperature] = useState(1);
    const [k, setK] = useState(5);
    const [p, setP] = useState(0.9);
    const [quantile, setQuantile] = useState(0.5);
    const result = sampleDistribution(tokenLogits, temperature, k, p, quantile);
    const retained = result.candidates.map(candidate => tokens[candidate.index]);
    return <>
        <p>五个候选共用一组教学 logits。先用 logits ÷ 温度求 Softmax，在 Top-k 后的条件分布中累加到 Top-p，然后重新归一。</p>
        <div className="experiment-controls">
            <NumberInput label="Temperature" value={temperature} range={[0.1, 5]} step={0.1} onChange={setTemperature} />
            <NumberInput label="Top-k" value={k} range={[1, 5]} onChange={value => setK(Math.round(value))} />
            <NumberInput label="Top-p" value={p} range={[0.01, 1]} step={0.01} onChange={setP} />
            <NumberInput label="固定取样分位" value={quantile} range={[0, 0.99999]} step={0.01} onChange={setQuantile} />
        </div>
        <div aria-live="polite" className="experiment-values">
            <table className="experiment-matrix"><caption>候选与概率</caption>
                <thead><tr><th>Token</th><th>Logit</th><th>原概率</th><th>截断后</th></tr></thead>
                <tbody>{tokens.map((token, i) => <tr key={token}><th>{token}</th><td>{tokenLogits[i]}</td>
                    <td>{format(result.probabilities[i])}</td>
                    <td>{format(result.candidates.find(candidate => candidate.index === i)?.value ?? 0)}</td></tr>)}</tbody>
            </table>
        </div>
        <p data-testid="sample-output">分位 {format(quantile)} 选中 {result.sample === undefined ? '—' : tokens[result.sample]}</p>
        <p>保留 {retained.length} 个候选 · {retained.join('、')}</p>
        <button type="button" onClick={() => setQuantile(Math.random())}>抽取随机分位</button>{' '}
        <button type="button" onClick={() => { setTemperature(1); setK(5); setP(0.9); setQuantile(0.5); }}>恢复默认</button>
    </>;
}

function Cache() {
    const [prompt, setPrompt] = useState(512);
    const [decoded, setDecoded] = useState(0);
    const [heads, setHeads] = useState(2);
    const [batch, setBatch] = useState(1);
    const bytes = cacheBytes(prompt + decoded, 2, heads, 64, 2, batch);
    const reference = cacheBytes(prompt + decoded, 2, 32, 64, 2, batch);
    return <>
        <p>Prefill 一次写入输入序列的 K/V，Decode 每步把新词元加入缓存。教学口径固定两层、头维 64、每元素 2 字节，假设批中序列等长。</p>
        <div className="experiment-controls">
            <NumberInput label="输入词元" value={prompt} range={[1, 8192]} onChange={n => setPrompt(Math.round(n))} />
            <NumberInput label="KV 头" value={heads} range={[1, 32]} onChange={n => setHeads(Math.round(n))} />
            <NumberInput label="Batch" value={batch} range={[1, 16]} onChange={n => setBatch(Math.round(n))} />
        </div>
        <p aria-live="polite">Prefill {prompt} · Decode {decoded} · 每序列 {prompt + decoded} 词元 · 缓存估算 {format(bytes / 1024)} KiB</p>
        <p>计算式为 2 × 层数 × KV 头 × 头维 × 字节数 × Batch × 序列长度。权重和工作区另计。</p>
        <p>相同长度和头宽下，32 个 KV 头的有效载荷为 {format(reference / 1024)} KiB。</p>
        <button type="button" disabled={decoded >= 1024} onClick={() => setDecoded(decoded + 1)}>追加一个词元</button>{' '}
        <button type="button" onClick={() => { setPrompt(512); setDecoded(0); setHeads(2); setBatch(1); }}>恢复默认</button>
    </>;
}

const references = [
    { id: '官方接口说明', score: 0.96, tokens: 90, source: 'spec' },
    { id: '接口说明转载', score: 0.91, tokens: 70, source: 'spec' },
    { id: '版本变更记录', score: 0.88, tokens: 120, source: 'log', summaryTokens: 40 },
    { id: '维护者答疑', score: 0.72, tokens: 50, source: 'forum' },
];
const contextReserve = {
    '固定指令': 50, '历史消息': 40, '工具定义': 45, '任务状态': 30,
    'Memory': 25, 'Skills': 0, '输出预留': 80,
};
function Context() {
    const [window, setWindow] = useState(420);
    const [reserve, setReserve] = useState(contextReserve);
    const [compress, setCompress] = useState(true);
    const [pick, setPick] = useState(references.map(row => row.id));
    const result = planContext(references.filter(row => pick.includes(row.id)), window, Object.values(reserve), compress);
    return <>
        <p>查询「该接口何时改变？」。先为固定内容和输出留位置，再按预设重排分数选择证据。摘要与全文使用同一出处。</p>
        <div className="experiment-controls">
            <NumberInput label="窗口（词元）" value={window} range={[80, 1200]} onChange={n => setWindow(Math.round(n))} />
            {Object.entries(reserve).map(([label, value]) =>
                <NumberInput key={label} label={label} value={value} range={[0, 600]}
                    onChange={n => setReserve(prev => ({ ...prev, [label]: Math.round(n) }))} />)}
        </div>
        <label><input type="checkbox" checked={compress} onChange={event => setCompress(event.target.checked)} /> 允许预审摘要</label>
        <ul>{references.map(row => <li key={row.id}><label><input type="checkbox" checked={pick.includes(row.id)}
            onChange={event => setPick(prev => event.target.checked ? [...prev, row.id] : prev.filter(id => id !== row.id))} />
            {row.id} · {row.score} · {row.tokens} 词元</label></li>)}</ul>
        <p aria-live="polite" data-testid="context-budget-result">固定项及输出 {result.fixed}/{window} 词元。
            {result.overflow ? ` 超限 ${result.overflow} 词元，暂停装配。` : ` 证据使用 ${result.used}/${result.available} 词元。`}</p>
        {!result.overflow && <p>入选证据 {result.selected.map(row =>
            `${row.id}（${row.tokens} 词元${row.tokens === row.summaryTokens ? '，摘要' : ''}）`).join('、') || '无'}</p>}
        {!!result.skipped.length && <p>落选原因 {result.skipped.map(row => `${row.item.id}（${row.reason}）`).join('，')}</p>}
        <button type="button" onClick={() => {
            setWindow(420); setReserve(contextReserve); setCompress(true); setPick(references.map(row => row.id));
        }}>恢复默认</button>
    </>;
}

const scenarios: Record<AgentScenario, string> = {
    success: '执行成功', failed: '工具执行失败', retry: '测试失败后重试',
    budget: '耗尽预算', approval: '需要人工批准', invalid: '参数错误',
};
function Agent() {
    const [scenario, setScenario] = useState<AgentScenario>('success');
    const [state, setState] = useState(() => startAgent('success'));
    function select(value: AgentScenario) {
        setScenario(value);
        setState(startAgent(value));
    }
    const step = (action: AgentAction = 'next') => setState(previous => advanceAgent(previous, scenario, action));
    const paused = state.phase === 'approval' || state.phase === 'checkpoint';
    return <>
        <p>任务是检查文本处理函数。固定模拟给出模型请求和测试回执，每一步都显示当前状态与剩余工具预算。</p>
        <label>教学情境<select value={scenario} onChange={event => select(event.target.value as AgentScenario)}>
            {Object.entries(scenarios).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
        <p aria-live="polite" data-testid="agent-status">状态 {state.result ?? state.phase} · 模型调用 {state.modelCalls} 次
            · 工具调用 {state.attempts} 次 · 剩余预算 {state.remaining} 次</p>
        <ol aria-live="polite">{state.trace.map((text, i) => <li key={text}
            aria-current={i === state.trace.length - 1 ? 'step' : undefined}>{text}</li>)}</ol>
        <button type="button" disabled={paused || state.phase === 'stop'} onClick={() => step()}>推进一步</button>{' '}
        {state.phase === 'approval' && <>
            <button type="button" onClick={() => step('approve')}>批准</button>{' '}
            <button type="button" onClick={() => step('deny')}>拒绝</button>{' '}
        </>}
        {state.phase === 'checkpoint' && <button type="button" onClick={() => step('resume')}>从检查点恢复</button>}{' '}
        <button type="button" disabled={state.phase === 'stop'} onClick={() => step('cancel')}>取消任务</button>{' '}
        <button type="button" onClick={() => select('success')}>恢复默认</button>
    </>;
}

const experiments = {
    attention: ['Attention · 缩放点积', Attention], moe: ['MoE · 专家路由', MoE],
    sampling: ['Token 采样 · 条件概率', Sampling], cache: ['Prefill、Decode 与 KV Cache', Cache],
    context: ['RAG 与 Context · 证据装配', Context], agent: ['Agent Loop · 工具反馈', Agent],
} as const;

export function ReadingExperiment({ id }: { id: ExperimentId }) {
    const [title, Lab] = experiments[id];
    return <section className="reading-experiment" data-experiment={id}>
        <h3>{title}</h3><Lab />
    </section>;
}
