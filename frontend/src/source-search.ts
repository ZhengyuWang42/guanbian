import type { DisplayDate } from './SourceDate';

export const sourceKinds = {
    report: '橘鸦日报报道', reference: '报道引用的原链接', official: '已保存的官方证据', curated: '策展资料',
};

export const dateRoles = {
    document: '资料所载日期', issue: '日报期日', observation: '观察日期', node: '图谱节点日期',
};

export const sourceFilters = ['q', 'source', 'kind', 'date_role', 'start_date', 'end_date', 'offset'] as const;
export type SourceKind = keyof typeof sourceKinds;
export type SourceDateRole = keyof typeof dateRoles;
type IndexedDate = DisplayDate & { role: SourceDateRole; start: string; end: string };
type SourceIdentity = { id: string; title: string; kind: SourceKind; version: string };
export type SourceEntry = SourceIdentity & {
    url: string | null;
    canonical_url: string | null;
    resolved_url?: string | null;
    host: string;
    publisher: string;
    archive: string;
    category: string;
    topics: string[];
    dates: IndexedDate[];
    storage: 'archived' | 'saved' | 'link_only';
    access: { state: 'observed' | 'unavailable' | 'unobserved'; at: string | null; note: string; last_success: string | null };
    excerpt?: string;
    date_quote?: string;
    parent_id?: string;
    parents?: string[];
    issue_id?: string;
    license?: string;
    archive_sha?: string;
    archive_commit?: string;
    archive_source?: string;
    sha256?: string;
    title_basis?: string;
    occurrences?: { id: string; role: string }[];
    event_links?: { event_id: string; evidence_id: string }[];
    atlas_links?: { path: string; title: string; group: string; revision: number | null }[];
};

export type SourceIndex = {
    index_version: string;
    index_revision: string;
    view: 'current_source_index' | 'frozen_source_index' | 'published_source_index';
    items: SourceEntry[];
};

export type SourcePage = SourceIndex & { total: number; indexed: number; offset: number; limit: number };
export type SourceDetail = Pick<SourceIndex, 'view' | 'index_revision'> & { item: SourceEntry; related: SourceIdentity[] };

const normalized = (value: string) => value.normalize('NFKC').trim().toLowerCase();
export const matchingSource = (row: SourceEntry, p: URLSearchParams) => {
    const q = normalized(p.get('q') || '');
    const source = normalized(p.get('source') || '');
    const from = p.get('start_date');
    const to = p.get('end_date');
    return (!p.get('kind') || row.kind === p.get('kind'))
        && (p.get('include_issues') === 'true' || !row.id.startsWith('archived-issue-'))
        && (!q || normalized([row.title, row.category, row.excerpt ?? '', row.publisher, row.host, ...row.topics,
            ...(row.atlas_links ?? []).map(link => link.title)].join('\n')).includes(q))
        && (!source || normalized([row.publisher, row.archive, row.host].join('\n')).includes(source))
        && (!(from || to) || row.dates.some(date => date.role === (p.get('date_role') || 'document')
            && (!from || date.end >= from) && (!to || date.start <= to)));
};

export function sourceSortDate(row: SourceEntry, role?: string | null) {
    const roles = role && role !== 'document' ? [role] : row.kind === 'report'
        ? ['issue', 'document'] : ['document', 'issue', 'node', 'observation'];
    for (const key of roles) {
        const dates = row.dates.filter(date => date.role === key && date.precision !== 'unknown');
        if (dates.length) return dates.reduce((latest, date) => date.start > latest.start ? date : latest);
    }
}

export function snapshotSourcePage(index: SourceIndex, p: URLSearchParams): SourcePage {
    const offset = Number(p.get('offset') || 0);
    const limit = Number(p.get('limit') || 12);
    const rows = index.items.filter(item => matchingSource(item, p))
        .map(item => ({ item, date: sourceSortDate(item, p.get('date_role'))?.start ?? '' }))
        .sort((a, b) => b.date.localeCompare(a.date)).map(row => row.item);
    return { ...index, items: rows.slice(offset, offset + limit), total: rows.length, indexed: index.items.length, offset, limit };
}

export function snapshotSourceDetail(index: SourceIndex, id: string): SourceDetail | undefined {
    const item = index.items.find(row => row.id === id);
    if (!item) return undefined;
    const parents = new Set([...(item.parents ?? []), item.parent_id]);
    const related = index.items.filter(other => other.id !== id && (parents.has(other.id)
        || other.parent_id === id || other.parents?.includes(id) || (item.canonical_url && item.kind !== 'report'
            && other.kind !== 'report' && item.canonical_url === other.canonical_url)))
        .map(({ id, title, kind, version }) => ({ id, title, kind, version }));
    return { item, related, view: index.view, index_revision: index.index_revision };
}
