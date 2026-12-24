import { describe, expect, it, vi } from 'vitest';
import { layoutTimeline, type TimedNode, type LabelMode, type DisplayTrack } from './timeline-layout';

vi.mock('./presentation', () => ({ nodeImportance: (node: {id: string}) => node.id === 'important' }));
const layout = (ids: string[], mode: LabelMode = 'smart', importantLabelsOnly = true) =>
    layoutTimeline([{ id: 'lane', label: 'Test' } as DisplayTrack],
        ids.map(id => ({ lane: 'lane', time: 1, node: { id, title: id, kind: 'EngineeringObservation', action: '' } } as TimedNode)),
        { min: 0, max: 2, width: 940, mode, selected: 'plain', importantLabelsOnly, measure: s => s.length * 8 });

describe('paradigm labels', () => {
    it('keeps sparse and selected ordinary points without persistent labels', () => {
        const result = layout(['plain']);
        expect(result.markers).toHaveLength(1);
        expect(result.labelCount).toBe(0);
    });
    it('preserves clusters while choosing the important member for the label', () => {
        const ids = [...Array.from({ length: 10 }, (_, i) => 'n' + i), 'plain', 'important'];
        const result = layout(ids);
        expect(result.markers.flatMap(x => x.members)).toHaveLength(ids.length);
        expect(result.markers.filter(x => x.label).map(x => x.label?.text)).toEqual(['important 等']);
        expect(layout(ids.slice(0, -1)).labelCount).toBe(0);
    });
    it('leaves explicit modes and other timelines intact', () => {
        expect(layout(['plain'], 'all').labelCount).toBe(1);
        expect(layout(['important'], 'points').labelCount).toBe(0);
        expect(layout(['plain'], 'smart', false).labelCount).toBe(1);
    });
});
