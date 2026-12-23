import { reviewImportance, reviewName, type Review } from './milestone-review';
import current from '../../seeds/presentation-v295-1.json';
import previous from '../../seeds/presentation-v29-2.json';
import { atlasSnapshot } from './offline';
import type { AtlasNode } from './atlas-data';
import type { DisplayTrack } from './timeline-layout';

type Domain = keyof typeof current.stars;
type Presentation = Review & { series: typeof current.series; products: string[]; stars: Record<Domain, Record<string, string>>;
    as_of?: string; milestones?: Partial<Record<Domain, Record<string, { category: 'field' | 'lineage' }>>> };
let seed = (atlasSnapshot ? atlasSnapshot.presentation ?? previous : current) as Presentation;
export let series = seed.series;
export let featuredProducts = new Set(seed.products);
export function refreshPresentation() {
    seed = (atlasSnapshot?.presentation ?? current) as Presentation;
    series = seed.series;
    featuredProducts = new Set(seed.products);
}
export function importanceFor(domain: Domain, id: string, withinSeries = false): string | undefined {
    return reviewImportance(seed, domain, id, seed.stars[domain][id], withinSeries);
}
export function termFor(id: string) {
    return reviewName(seed, id);
}
export function reviewedAbbreviations() {
    const aliases = Object.values(seed.terms ?? {}).flatMap(row => row.slice(2));
    return new Set(aliases.filter(name => /^[a-z]{2,5}$/i.test(name)).map(name => name.toLowerCase()));
}
export function inSeries(node: AtlasNode): AtlasNode {
    return { ...node, withinSeries: true };
}
export function curationDate() {
    return seed.as_of;
}

export function nodeImportance(node: AtlasNode) {
    if (node.kind === 'CuratedMilestone') return importanceFor('history', node.id);
    return importanceFor(node.product ? 'product' : node.concept || node.kind === 'EngineeringObservation'
        ? 'technology' : 'model', node.id, node.withinSeries);
}

export function mainSeriesTracks(tracks: DisplayTrack[], parts = false): DisplayTrack[] {
    const byTrack = new Map(tracks.map(track => [track.id, track]));
    return series.flatMap(row => {
        const members = row.tracks.flatMap(id => {
            const track = byTrack.get(id);
            return track ? [track] : [];
        });
        return parts ? members : members.length ? [{ id: 'series-' + row.id, label: row.title, members }] : [];
    });
}
