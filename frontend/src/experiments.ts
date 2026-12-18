type Matrix = number[][];

export const attentionExample = {
    Q: [[1, 0], [1, 1]], K: [[1, 0], [1, 1]], V: [[2, 0], [0, 4]],
};

export function softmax(values: number[]) {
    const max = Math.max(...values);
    const exp = values.map(value => Math.exp(value - max));
    const sum = exp.reduce((total, value) => total + value, 0);
    return exp.map(value => value / sum);
}

export function attention(q: Matrix, k: Matrix, v: Matrix, causal: boolean) {
    const dot = q.map(query => k.map(key => query.reduce((sum, value, i) => sum + value * key[i], 0)));
    const scaled = dot.map(row => row.map(value => value / Math.sqrt(q[0].length)));
    const masked = scaled.map((row, i) => row.map((value, j) => causal && j > i ? -Infinity : value));
    const weights = masked.map(softmax);
    const output = weights.map(row => v[0].map((_, d) => row.reduce((sum, weight, j) => sum + weight * v[j][d], 0)));
    return { dot, scaled, masked, weights, output };
}

function ranked(values: number[]) {
    return values.map((value, index) => ({ value, index })).sort((a, b) => b.value - a.value || a.index - b.index);
}

export function routeExperts(scores: number[], outputs: Matrix, count: number, shared: number, expert: number) {
    const selected = ranked(scores).slice(0, count);
    const weights = softmax(selected.map(row => row.value));
    const routes = selected.map((row, i) => ({ expert: row.index, weight: weights[i] }));
    const output = outputs[0].map((_, d) => routes.reduce((sum, route) => sum + route.weight * outputs[route.expert][d], 0));
    return { routes, output, total: shared + expert * scores.length, active: shared + expert * routes.length };
}

export function sampleDistribution(logits: number[], temperature: number, topK: number, topP: number, quantile: number) {
    const probabilities = softmax(logits.map(value => value / temperature));
    const top = ranked(probabilities).slice(0, topK);
    const mass = top.reduce((sum, row) => sum + row.value, 0);
    let cumulative = 0;
    const selected = top.filter(row => {
        const keep = cumulative < topP * mass;
        cumulative += row.value;
        return keep;
    });
    const retained = selected.reduce((sum, row) => sum + row.value, 0);
    const candidates = selected.map(row => ({ index: row.index, value: row.value / retained }));
    let threshold = 0;
    const sample = candidates.find(row => { threshold += row.value; return quantile < threshold; }) ?? candidates.at(-1);
    return { probabilities, candidates, sample: sample?.index };
}

export function cacheBytes(tokens: number, layers: number, heads: number, headDim: number, bytes: number, batch: number) {
    return 2 * tokens * layers * heads * headDim * bytes * batch;
}

export type ContextItem = { id: string; score: number; tokens: number; source: string; summaryTokens?: number };

export function assembleContext(items: ContextItem[], budget: number, compress = false) {
    const selected: ContextItem[] = [];
    const seen = new Set<string>();
    const skipped: { item: ContextItem; reason: string }[] = [];
    let used = 0;
    for (const item of [...items].sort((a, b) => b.score - a.score)) {
        const length = compress && used + item.tokens > budget ? item.summaryTokens ?? item.tokens : item.tokens;
        if (seen.has(item.source)) skipped.push({ item, reason: '同上游出处' });
        else if (used + length > budget) skipped.push({ item, reason: '剩余预算不足，保留外部引用' });
        else {
            selected.push({ ...item, tokens: length });
            seen.add(item.source);
            used += length;
        }
    }
    return { selected, skipped, used };
}

export function planContext(items: ContextItem[], window: number, reserve: number[], compress: boolean) {
    const fixed = reserve.reduce((sum, tokens) => sum + tokens, 0);
    const available = Math.max(0, window - fixed);
    const overflow = Math.max(0, fixed - window);
    return { fixed, available, overflow, ...assembleContext(overflow ? [] : items, available, compress) };
}

export type AgentScenario = 'success' | 'failed' | 'retry' | 'budget' | 'approval' | 'invalid';
export type AgentAction = 'next' | 'approve' | 'deny' | 'cancel' | 'resume';
export type AgentState = {
    phase: 'inspect' | 'validate' | 'approval' | 'call' | 'retry' | 'checkpoint' | 'stop';
    remaining: number;
    attempts: number;
    modelCalls: number;
    result?: 'completed' | 'failed' | 'budget' | 'denied' | 'invalid' | 'cancelled';
    trace: string[];
};

export function startAgent(scenario: AgentScenario): AgentState {
    return { phase: 'inspect', remaining: scenario === 'retry' ? 2 : 1, attempts: 0,
        modelCalls: 0, trace: ['检查任务与文件范围'] };
}

export function advanceAgent(state: AgentState, scenario: AgentScenario, action: AgentAction = 'next'): AgentState {
    if (state.phase === 'stop') return state;
    const next = (phase: AgentState['phase'], event: string, changes: Partial<AgentState> = {}) => ({
        ...state, ...changes, phase, trace: [...state.trace, event],
    });
    if (action === 'cancel') return next('stop', '已取消，保留最后检查点', { result: 'cancelled' });
    if (state.phase === 'inspect' || state.phase === 'retry') {
        return next('validate', '模型调用返回测试工具请求', { modelCalls: state.modelCalls + 1 });
    }
    if (state.phase === 'validate') {
        if (scenario === 'invalid') return next('stop', '参数无效，工具未执行', { result: 'invalid' });
        return scenario === 'approval'
            ? next('approval', '参数已验证，保存待批准动作')
            : next('call', '参数已验证，当前只读范围允许执行');
    }
    if (state.phase === 'approval') {
        if (action === 'approve') return next('call', '批准当前工具请求');
        return action === 'deny' ? next('stop', '权限拒绝，工具未执行', { result: 'denied' }) : state;
    }
    if (state.phase === 'checkpoint') {
        return action === 'resume'
            ? next('stop', '从检查点恢复，核对回执后完成', { result: 'completed' })
            : state;
    }
    const attempts = state.attempts + 1;
    const remaining = state.remaining - 1;
    const usage = { attempts, remaining };
    if (scenario === 'failed') {
        return next('stop', '工具执行失败，停止并保留错误回执', { ...usage, result: 'failed' });
    }
    if (scenario === 'success' || scenario === 'approval' || attempts > 1) {
        return next('checkpoint', '测试通过，保存结果和回执检查点', usage);
    }
    return remaining
        ? next('retry', '测试失败，读取回执并准备重试', usage)
        : next('stop', '测试失败且预算耗尽，停止并保存状态', { ...usage, result: 'budget' });
}
