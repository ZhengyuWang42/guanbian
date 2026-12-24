import type { AtlasNode, AtlasTrack } from './atlas-data';

export type DisplayTrack = AtlasTrack & { members?: AtlasTrack[] };
export type LabelMode = 'smart' | 'all' | 'points';
export type TimedNode = { node: AtlasNode; time: number; lane: string };
type TextLabel = { text: string; left: number; width: number; y: number; important: boolean };
export type TimelineMarker = {
    id: string;
    members: TimedNode[];
    x: number;
    y: number;
    colorIndex: number;
    label?: TextLabel;
};
type LaneLayout = { track: DisplayTrack; top: number; center: number; height: number };

const deepseekFamilies = new Set(['deepseek-r', 'deepseek-v3', 'deepseek-v4', 'deepseek-llm', 'deepseek-v2']);

export function modelDisplayTracks(tracks: AtlasTrack[]): DisplayTrack[] {
    const members = tracks.filter(track => deepseekFamilies.has(track.id));
    const first = members[0];
    const display = members.length < 2 ? tracks : tracks.flatMap<DisplayTrack>(track => {
        if (track === first) return [{ id: 'deepseek-core', label: 'DeepSeek 核心模型', organization: 'DeepSeek', members }];
        return deepseekFamilies.has(track.id) ? [] : [track];
    });
    const institutions = new Map<string | undefined, DisplayTrack[]>();
    for (const track of display) {
        const group = institutions.get(track.organization) ?? [];
        group.push(track);
        institutions.set(track.organization, group);
    }
    return [...institutions.values()].flat();
}

export function productDisplayTracks(tracks: AtlasTrack[]): DisplayTrack[] {
    const groups = new Map<string, AtlasTrack[]>();
    for (const track of tracks) {
        const category = track.category ?? '其他产品';
        const members = groups.get(category) ?? [];
        members.push(track);
        groups.set(category, members);
    }
    return [...groups].map(([label, members]) => ({ id: `product-category-${label}`, label, members }));
}

// Editorial display names for entries where the archived name alone loses the channel or action.
const displayLabels: Record<string, string> = {
    'deepseek-r1': 'DeepSeek R1',
    'deepseek-v4pro-ga': 'V4-Pro · 正式开放',
    'report-deepseek-v4pro-plan': 'V4-Pro · API',
    'report-deepseek-v4-vision-exp': 'V4-Flash · Vision Exp',
    'report-deepseek-v41-flash-1017': 'DeepSeek V4.1 Flash-1017',
    'report-deepseek-v41-flash-opencode-1017': 'V4.1 Flash · OpenCode',
    'report-gpt62-sol-chat': 'GPT-6.2 · Chat',
    'report-gpt62-responses-reuse': 'GPT-6.2 · 推理复用',
    'report-gpt56-chat-work-retirement': 'Sol / Terra · 停用计划',
    'report-claude-fable52': 'Fable 5.2',
    'report-claude-mythos52': 'Mythos 5.2',
    'report-claude-effort-beta': 'Claude API · 推理强度',
    'report-kimi-k31-weights': 'K3.1 Pro · 权重',
    'report-kimi-k31-pro-highspeed': 'K3.1 Pro · 高速服务',
    'report-kimi-k3-weights': 'Kimi K3 · 权重',
    'report-glm53-weights': 'GLM-5.3 · 权重',
    'report-glm53-api': 'GLM-5.3 · API',
    'report-codex-thread-updates': 'Codex · 会话切换',
    'report-codex-websocket-limit': 'Codex · 请求上限',
    'report-gemini-api-file-slicing': 'Gemini · 文件切片',
    'report-claude-plugins-personal': 'Claude · 个人插件',
    'report-claude-code-sidebar': 'Claude Code · 桌面侧栏',
    'report-antigravity-orchestrator-model-presets': 'Antigravity · 模型编排',
    'report-google-ai-mode-personal-apps': 'AI Mode · 个人资料',
    'report-qwen-code-schedules': 'Qwen Code · 移动与定时',
    'report-deepseek-harness-v02': 'DeepSeek Harness · 桌面预览',
    'report-claude-code-review-ga': 'Claude Code Review · 开放',
    'report-claude-code-projects': 'Claude Code · 项目进度',
    'report-claude-code-cloud-env': 'Claude Code · 复用仓库环境',
    'report-claude-ship-beta': 'Claude Ship · 团队测试',
    'report-amp-spaces': 'Amp Spaces · 多线程协作',
    'report-devin-bots': 'Devin Bots · 协调开发',
    'report-antigravity-knowledge': 'Antigravity · 知识工作',
    'report-antigravity-dynamic': 'Antigravity · 工作流调度',
    'report-aistudio-maps': 'AI Studio · 接入地图',
    'report-chatgpt-space-plus': 'ChatGPT Space · Plus 开放',
    'report-chatgpt-business-agent-global': 'Business Agent · 扩展认领',
    'report-claude-managed-plugin-auth': 'Claude · 插件统一连接',
    'report-claude-agents-self-hosted': 'Claude Agents · 自托管内测',
    'report-gemini-managed-sandbox': 'Gemini Agents · 自托管沙箱',
    'report-kimi-google-connectors': 'Kimi.ai · 接入 Google 服务',
    'translate-alternatives': 'Google 翻译 · 上下文译法',
    'managed-beta': 'Managed Agents · 测试版',
    'report-genie-project-upgrade': 'Project Genie · 可编辑世界',
    'report-opencode-browse': 'OpenCode Browse · 浏览器',
    'report-gemini-mac-computer-use': 'Gemini Mac · 电脑操作',
    'report-chatgpt-sales': 'ChatGPT for Sales · 集成',
    'report-stitch-loop': 'Stitch Loop · 候补开放',
    'report-perplexity-monitor': 'Perplexity Monitor · 跟踪',
    'report-perplexity-context': 'Perplexity Context · 网页',
    'report-ai-mode-temporary': 'AI Mode · 临时对话',
    'report-dots-multi-device': 'ChatGPT dots · 指定设备',
    'report-grok-bot10': 'Grok Bot 1.0 · 会议协作',
};

export function chartLabel(node: AtlasNode): string {
    const label = displayLabels[node.id] ?? node.label;
    if (label) return displayLabel(...label.split(/\s+·\s+/));
    const name = (node.english || node.title).replace(/\s+/g, ' ').trim();
    if ((node.kind === 'Product' || node.kind === 'Framework') && node.title.startsWith(name + ' ')) {
        return displayLabel(name, node.title.slice(name.length + 1));
    }
    return name;
}

export function nodeProvenance(node: AtlasNode): string {
    if (node.kind === 'LedgerEvent') return 'M2 已核验事实';
    if (node.reference_edition) return '史料待审';
    if (node.report_id || node.status === '报道线索') return '日报报道';
    return '已有策展';
}

export function isModelRelease(node: AtlasNode): boolean {
    return node.kind === 'Model' && (!!node.model?.primary || /发布|模型升级|模型公告|研究预览|开发者预览/.test(node.action));
}

export function labelPriority(node: AtlasNode): number {
    if (nodeImportance(node)) return 9;
    if (node.product?.role === 'product') return 5;
    if (node.product?.primary) return 4;
    if (node.model?.primary === false) return 1;
    if (node.model?.primary && node.kind === 'ModelServing') return 3;
    if (node.model?.primary) return 5;
    if (isModelRelease(node)) return 5;
    if (node.kind === 'LedgerEvent' || /产品发布|框架发布|功能公告|项目发布|评测发布|开放权重/.test(node.action)) return 4;
    if (node.kind !== 'ModelServing' && /模型开放|权重开放|范围扩展|功能更新|研究实践/.test(node.action)) return 3;
    return node.kind === 'ModelServing' ? 1 : 2;
}

const markerRows = [0, -24, 24, -48, 48];
const markerSpacing = 26;
const textRowHeight = 19;
type MeasureLabel = (text: string, important: boolean) => number;

function fitText(text: string, maxWidth: number, measure: (text: string) => number): string {
    if (measure(text) <= maxWidth) return text;
    const chars = Array.from(text);
    while (chars.length > 1 && measure(`${chars.join('')}…`) > maxWidth) chars.pop();
    return `${chars.join('')}…`;
}

function placeLabels(markers: TimelineMarker[], width: number, mode: LabelMode, selected: string | undefined,
    count: number, measure: MeasureLabel, primaryOnly: boolean, importantLabelsOnly: boolean) {
    if (mode === 'points' || markers.length === 0) return 0;
    const top = Math.min(...markers.map(marker => marker.y)) - 18;
    const bottom = Math.max(...markers.map(marker => marker.y)) + 19;
    const rows = (mode === 'smart' ? [top, bottom, top - textRowHeight, bottom + textRowHeight] :
        [top, bottom, top - textRowHeight, bottom + textRowHeight, top - 2 * textRowHeight,
            bottom + 2 * textRowHeight, top - 3 * textRowHeight, bottom + 3 * textRowHeight])
        .map(y => ({ y, occupied: [] as [number, number][] }));
    const candidates = markers.flatMap(marker => {
        const eligible = mode === 'smart' && importantLabelsOnly
            ? marker.members.filter(point => nodeImportance(point.node)) : marker.members;
        if (!eligible.length) return [];
        const chosen = eligible.find(point => point.node.id === selected);
        const representative = chosen ?? eligible.reduce((best, point) =>
            labelPriority(point.node) > labelPriority(best.node) ? point : best);
        const priority = chosen ? 100 : labelPriority(representative.node);
        return [{ marker, representative, priority }];
    }).sort((a, b) => b.priority - a.priority || b.representative.time - a.representative.time);
    const sparse = count <= 5 || width / count >= 130;
    let shown = 0;
    const placedNames = new Map<string, number[]>();
    for (const { marker, representative, priority } of candidates) {
        const important = !!nodeImportance(representative.node);
        if (mode === 'smart' && primaryOnly && representative.node.model?.primary === false &&
            priority < 100 && !important) continue;
        if (mode === 'smart' && !sparse && priority < 3 && shown > 0) continue;
        const name = chartLabel(representative.node);
        const nearbyNames = placedNames.get(name) ?? [];
        if (mode === 'smart' && !important && priority < 100 &&
            nearbyNames.some(x => Math.abs(x - marker.x) < 95)) continue;
        const measureText = (text: string) => measure(text, important);
        const text = fitText(marker.members.length > 1 ? `${name} 等` : name, Math.min(174, width - 6), measureText);
        const textWidth = Math.min(width, Math.ceil(measureText(text)) + 8);
        const left = Math.max(0, Math.min(width - textWidth, marker.x - textWidth / 2));
        const row = rows.find(({ occupied }) => occupied.every(([min, max]) =>
            left >= max + 4 || left + textWidth + 4 <= min));
        if (!row) continue;
        row.occupied.push([left, left + textWidth]);
        marker.label = { text, left, width: textWidth, y: row.y, important };
        placedNames.set(name, [...nearbyNames, marker.x]);
        shown++;
    }
    return shown;
}

export function layoutTimeline(tracks: DisplayTrack[], points: TimedNode[], options: {
    min: number; max: number; width: number; mode: LabelMode;
    selected?: string; measure: MeasureLabel; primaryOnly?: boolean; compactLanes?: boolean; importantLabelsOnly?: boolean;
}) {
    const { min, max, width, mode, selected, measure, primaryOnly = false, compactLanes = false } = options;
    const offsetsForMarkers = compactLanes && mode === 'smart' ? [0, -12, 12] : markerRows;
    const lanes: LaneLayout[] = [];
    const markers: TimelineMarker[] = [];
    let height = 0;
    let labelCount = 0;
    for (const [colorIndex, track] of tracks.entries()) {
        const local = points.filter(point => point.lane === track.id).sort((a, b) => a.time - b.time);
        const previous: (TimelineMarker | undefined)[] = offsetsForMarkers.map(() => undefined);
        const arranged: TimelineMarker[] = [];
        for (const point of local) {
            const x = (point.time - min) / (max - min) * width;
            const available = previous.findIndex(marker => !marker || x - marker.x >= markerSpacing);
            if (available === -1) {
                const nearest = previous.reduce((best, marker) =>
                    marker && (!best || marker.x > best.x) ? marker : best)!;
                nearest.members.push(point);
                nearest.id = `cluster-${nearest.members[0].node.id}`;
                continue;
            }
            const marker = { id: point.node.id, members: [point], x, y: offsetsForMarkers[available], colorIndex };
            arranged.push(marker);
            previous[available] = marker;
        }
        labelCount += placeLabels(arranged, width, mode, selected, local.length, measure, primaryOnly, !!options.importantLabelsOnly);
        const offsets = arranged.flatMap(marker => [marker.y - 12, marker.y + 12,
            ...(marker.label ? [marker.label.y - 11, marker.label.y + 11] : [])]);
        const above = Math.max(23, -Math.min(0, ...offsets) + 5);
        const below = Math.max(23, Math.max(0, ...offsets) + 5);
        const center = height + above;
        for (const marker of arranged) {
            marker.y += center;
            if (marker.label) marker.label.y += center;
        }
        lanes.push({ track, top: height, center, height: above + below });
        markers.push(...arranged);
        height += above + below;
    }
    return { lanes, markers, height, labelCount };
}
import { displayLabel } from './display-label';
import { nodeImportance } from './presentation';
