import type { AtlasSource, ModelNotes } from './AtlasDetail';
import type { AtlasNode, AtlasTrack } from './atlas-data';

export const roleLabels = {
    model: '独立型号', variant: '具体变体', generation: '代际概括', distribution: '权重分发',
    api_snapshot: 'API 快照', api_alias: 'API 别名', service: '模型服务', component: '配套组件',
    research: '技术研究', product_mode: '产品模式', navigation: '目录导航',
    observation: '关联观察', duplicate: '同型号原记录', pending: '归属待核',
};
export type ModelRole = keyof typeof roleLabels;
export type ModelLevel = 'generations' | 'versions' | 'materials';
export type ModelFamilyNotes = { summary: string; sources: AtlasSource[]; aliases?: string[] };
export type ModelGeneration = {
    title: string; organization: string; track: string; anchor: string; summary: string;
    architecture?: string; training?: string; comparison?: string; capabilities?: string;
    context?: string; availability?: string; sources: AtlasSource[];
};
export type ModelKnowledge = {
    families?: Record<string, ModelFamilyNotes>;
    generations: Record<string, ModelGeneration>;
    linked_nodes: Record<string, ModelNotes>;
};

export function modelRole(node: AtlasNode): ModelRole {
    return node.model?.role ?? (node.kind === 'ModelServing' ? 'service' : 'model');
}

export function isVersion(node: AtlasNode) {
    const role = modelRole(node);
    return role === 'model' || role === 'variant';
}

export function inModelLevel(node: AtlasNode, level: ModelLevel, knowledge: ModelKnowledge) {
    if (level === 'materials') return modelRole(node) !== 'duplicate';
    if (level === 'versions') return isVersion(node);
    const generation = knowledge.generations[node.model?.generation ?? ''];
    return generation?.anchor === node.id && node.model?.date_basis !== 'repository';
}

export function parameterText(model?: ModelNotes) {
    if (model?.parameters) return model.parameters;
    if (model?.parameter_basis === 'undisclosed') return '未公开';
    return model?.parameter_basis === 'unverified' ? '待核实' : '—';
}

export function institutionTracks(tracks: AtlasTrack[], expanded: readonly string[]) {
    const groups = new Map<string, AtlasTrack[]>();
    for (const track of tracks) {
        if (!track.organization) continue;
        const group = groups.get(track.organization) ?? [];
        group.push(track);
        groups.set(track.organization, group);
    }
    return [...groups].flatMap(([organization, members]): (AtlasTrack & { members?: AtlasTrack[] })[] =>
        expanded.includes(organization) ? members : [{
            id: `institution-${members[0].id}`, label: organization, organization, members,
        }]);
}
