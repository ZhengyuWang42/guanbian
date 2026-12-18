import { Link } from 'react-router-dom';
import { knowledgePath, readingTarget, type KnowledgeLevel } from './knowledge';
import { useEffect, useLayoutEffect, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { linkOnly, SourceDate, type DisplayDate } from './SourceDate';
import { roleLabels, type ModelFamilyNotes, type ModelGeneration, type ModelRole } from './model-history';
import { ResearchLink } from './ResearchAtlas';
import { displayLabel, publicStatus } from './display-label';

function ReadingLink({ id, level }: { id: string; level?: KnowledgeLevel }) {
    return <ResearchLink className="atlas-reading-link" to={knowledgePath(id)}>
        {level === 'L1' ? '阅读知识卡' : level === 'L3' ? '阅读深度专题' : '阅读完整知识'}
    </ResearchLink>;
}

export type AtlasSource = { display_title: string; description?: string; url: string; kind: string; publisher?: string; access_status?: string };
export type ModelNotes = {
    series?: string;
    version?: string;
    aliases?: string[];
    publisher?: string;
    parameters?: string;
    architecture?: string;
    context?: string;
    distribution?: string;
    availability?: string;
    comparison?: string;
    training?: string;
    capabilities?: string;
    variant_note?: string;
    parameter_basis?: 'disclosed' | 'label' | 'unverified' | 'undisclosed';
    role?: ModelRole;
    date_basis?: 'repository' | 'release' | 'publication' | 'observation';
    generation?: string;
    canonical_id?: string;
    parent_id?: string;
    base_model_id?: string;
    basis?: string;
    primary?: boolean;
    dates?: DisplayDate[];
};
export type DetailAnchor = { x: number; y: number; trigger: HTMLElement };
export type SelectAtlasNode = (id: string, anchor?: DetailAnchor) => void;

export function detailAnchor(trigger: HTMLElement, pointer?: Pick<MouseEvent, 'clientX' | 'clientY'>): DetailAnchor {
    const rect = trigger.getBoundingClientRect();
    return pointer && (pointer.clientX || pointer.clientY)
        ? { x: pointer.clientX, y: pointer.clientY, trigger }
        : { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2, trigger };
}

type Fact = [string, string];
type Profile = {
    facts: Fact[];
    spec?: Fact[];
    story: Fact[];
    reads: [string, string, string][];
    productId?: string;
    history?: [string, string, string, string][];
};

function Facts({ title, pairs }: { title: string; pairs: [string, ReactNode][] }) {
    const rows = pairs.filter(([, value]) => typeof value === 'string' ? value.trim() : Boolean(value));
    return rows.length ? <><h3>{title}</h3><dl className="atlas-model-facts profile-facts">{rows.map(([label, value]) =>
        <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl></> : null;
}

export function ProfileReading({ profile }: { profile?: Profile }) {
    if (!profile) return null;
    return <div className="profile-reading">
        <Facts title={profile.history ? '产品功能与平台' : '技术规格'} pairs={profile.spec ?? profile.facts} />
        {profile.story.map(([heading, body]) => <section key={heading}><h3>{heading}</h3><p>{body}</p></section>)}
        {!!profile.reads.length && <><h3>相关知识</h3>{profile.reads.map(([article, chapter, title]) =>
            <ResearchLink className="profile-chapter" key={chapter} to={readingTarget(article, 'chapter', chapter)}>{title} →</ResearchLink>)}</>}
        {!!profile.history?.length && <><h3>产品演化 · 节选</h3><ol>{profile.history.map(([date, title, text, id]) =>
            <li key={id}><time>{date}</time> <ResearchLink to={'/products/' + profile.productId + '?' + new URLSearchParams({ tab: 'updates', update: id, scope: 'all' })}>{title}</ResearchLink>
                <p>{text}</p></li>)}</ol></>}
    </div>;
}

export type AtlasDetailData = {
    profile?: Profile;
    reading?: string;
    readingLevel?: KnowledgeLevel;
    title: string;
    english?: string;
    time?: DisplayDate | null;
    organization: string;
    status?: string;
    summary: string;
    importance?: string;
    context?: string;
    relationshipBasis?: string;
    model?: ModelNotes;
    family?: ModelFamilyNotes;
    generation?: ModelGeneration;
    product?: { entry?: string; family?: string; category?: string; role?: string; scope?: string; state?: string; change?: string };
    tags?: string[];
    sources: AtlasSource[];
    related?: { id: string; title: string; group?: string; path?: string }[];
    event_id?: string;
    report_id?: string;
    atlas_path?: string;
};

export function safeSourceUrl(value: string): string | undefined {
    try {
        const url = new URL(value);
        if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) return value;
    } catch {
        return undefined;
    }
}

export function ExternalLink({ url, children }: { url: string; children: ReactNode }) {
    return safeSourceUrl(url) ? <a href={url} target="_blank" rel="noopener noreferrer">{children}</a> : null;
}

function SourceLinks({ sources, reportId }: { sources: AtlasSource[]; reportId?: string }) {
    const seen = new Set<string>();
    const links = sources.filter(source => {
        if (!safeSourceUrl(source.url) || seen.has(source.url)) return false;
        seen.add(source.url);
        return true;
    });
    return links.map(source => <div className="source-record" key={source.url}>
        <a href={source.url} target="_blank" rel="noopener noreferrer" data-atlas-source>{source.description ? source.display_title : displayLabel(source.kind, source.display_title)} ↗</a>
        {source.description ? <small className="profile-description">{source.description}</small> : <small> · {reportId && source.kind === '橘鸦日报' ? '已归档' : source.access_status === 'accessed' ? '已查看' : linkOnly}</small>}
    </div>);
}

export function AtlasDetail({ item, testId = 'atlas-detail', onRelated, onClose, anchor }: {
    item: AtlasDetailData;
    testId?: string;
    onRelated?: (id: string) => void;
    onClose?: () => void;
    anchor?: DetailAnchor;
}) {
    const panel = useRef<HTMLElement>(null);
    const closeButton = useRef<HTMLButtonElement>(null);
    const action = useRef(onClose);
    const trigger = useRef(anchor?.trigger);
    action.current = onClose;
    if (anchor) trigger.current = anchor.trigger;
    const dismissible = Boolean(onClose);
    useLayoutEffect(() => {
        const node = panel.current;
        if (!dismissible || !node) return;
        function position() {
            if (!node || window.matchMedia('(max-width: 760px)').matches || !anchor) {
                node?.style.removeProperty('--detail-left');
                node?.style.removeProperty('--detail-top');
                return;
            }
            const { width, height } = node.getBoundingClientRect();
            const right = anchor.x + 16;
            const side = right + width <= innerWidth - 12 ? right : anchor.x - width - 16;
            node.style.setProperty('--detail-left', Math.max(12, Math.min(side, innerWidth - width - 12)) + 'px');
            node.style.setProperty('--detail-top', Math.max(12, Math.min(anchor.y - 28, innerHeight - height - 12)) + 'px');
        }
        position();
        const observer = new ResizeObserver(position);
        observer.observe(node);
        window.addEventListener('resize', position);
        return () => { observer.disconnect(); window.removeEventListener('resize', position); };
    }, [anchor, dismissible]);
    useEffect(() => {
        if (!dismissible) return;
        const previous = document.activeElement;
        closeButton.current?.focus({ preventScroll: true });
        function keys(event: KeyboardEvent) {
            const node = panel.current;
            const dialogs = document.querySelectorAll('[data-atlas-popup]');
            if (!node || dialogs[dialogs.length - 1] !== node) return;
            if (event.key === 'Escape') {
                event.preventDefault();
                action.current?.();
            }
            if (event.key !== 'Tab' || !window.matchMedia('(max-width: 760px)').matches) return;
            const controls = [...node.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), summary')];
            const edge = event.shiftKey ? controls[0] : controls.at(-1);
            if (document.activeElement === edge || !node.contains(document.activeElement)) {
                event.preventDefault();
                (event.shiftKey ? controls.at(-1) : controls[0])?.focus({ preventScroll: true });
            }
        }
        document.addEventListener('keydown', keys);
        return () => {
            document.removeEventListener('keydown', keys);
            const opener = trigger.current?.isConnected ? trigger.current : previous;
            if (opener instanceof HTMLElement && opener.isConnected) opener.focus({ preventScroll: true });
        };
    }, [dismissible, item.title]);
    const model = item.model;
    const generation = item.generation;
    const product = item.product;
    const profile = item.profile;
    const hasIdentity = model || product;
    const generationText = generation && generation.summary !== item.summary && generation.summary;
    const generationFacts: Fact[] = generation ? [
        ['架构', generation.architecture], ['训练方式', generation.training],
        ['与前代的变化', generation.comparison], ['主要能力', generation.capabilities],
        ['上下文', generation.context], ['开放与服务', generation.availability],
    ].filter((row): row is Fact => Boolean(row[1])) : [];
    const sources = (item.sources.some(source => safeSourceUrl(source.url)) || item.event_id) && <section>
        <h3>原始资料</h3><SourceLinks sources={item.sources} reportId={item.report_id} />
    </section>;
    const related = new Map<string, NonNullable<AtlasDetailData['related']>>();
    for (const entry of item.related ?? []) {
        const group = entry.group ?? '';
        const entries = related.get(group) ?? [];
        entries.push(entry);
        related.set(group, entries);
    }
    const content = <section ref={panel} className={`milestone-detail atlas-detail${dismissible ? ' atlas-detail-popup' : ''}`}
        role={dismissible ? 'dialog' : undefined} data-atlas-popup={dismissible ? '' : undefined}
        aria-label={dismissible ? `节点详情 · ${item.title}` : '节点详情'} data-testid={testId}>
        <div className="detail-kicker">
            {item.status && publicStatus(item.status) && <span>{publicStatus(item.status)}</span>}
            {onClose && <button ref={closeButton} type="button" className="text-button" onClick={onClose}>关闭详情</button>}
        </div>
        {!hasIdentity && item.time !== undefined && <p className="detail-date"><SourceDate date={item.time} /></p>}
        <h2>{item.title}</h2>
        {item.english && item.english !== item.title && <p className="atlas-detail-en" lang="en">{item.english}</p>}
        {item.organization && <p className="atlas-detail-org">{displayLabel(item.organization,
            model?.role === 'variant' ? '具体型号' : model?.role && roleLabels[model.role], product?.role)}</p>}
        {product?.entry && item.summary?.trim() && <h3>产品概览 · 涵盖历次更新</h3>}
        {item.summary?.trim() && <p>{item.summary}</p>}
        {hasIdentity && <Facts title="基础信息" pairs={[
            ['历史节点', product?.entry && product.entry !== item.title && product.entry],
            [product?.entry ? '节点日期' : '日期', item.time && (item.time.value || item.time.role) && <SourceDate date={item.time} />],
            ['模型家族', model?.series], ['所属代际', generation?.title],
            ['发布主体', model?.publisher !== item.organization && model?.publisher],
            ['产品系列', product?.family], ['类别', product?.category],
            ['开放范围', product?.scope], ['产品状态', product?.state],
            ...(profile?.spec ? profile.facts : []),
        ]} />}
        {!!model?.dates?.length && <ul className="atlas-model-dates" aria-label="各阶段日期">{model.dates.map(date =>
            <li key={[date.label, date.value].join(':')}><SourceDate date={date} /></li>)}</ul>}
        {model && !profile && <Facts title="技术规格与获取方式" pairs={[
            ['参数量', model.parameters && model.parameter_basis !== 'unverified' &&
                (model.parameter_basis === 'label' ? model.parameters + '（型号标称）' : model.parameters)],
            ['架构', model.architecture], ['上下文', model.context], ['分发', model.distribution],
            ['可用方式', model.availability], ['训练方式', model.training], ['主要能力', model.capabilities],
        ]} />}
        <ProfileReading profile={profile} />
        {product?.change && <><h3>工作方式的变化</h3><p>{product.change}</p></>}
        {model?.variant_note && model.variant_note !== item.summary && <p>{model.variant_note}</p>}
        {model?.basis && <p className="atlas-caption">{model.basis}</p>}
        {model?.comparison && <><h3>带来的变化</h3><p>{model.comparison}</p></>}
        {item.importance && <><h3>入选理由</h3><p>{item.importance}</p></>}
        {item.context && <><h3>历史背景</h3><p>{item.context}</p></>}
        {item.relationshipBasis && <><h3>关联依据</h3><p>{item.relationshipBasis}</p></>}
        {generation && (generationText || generationFacts.length > 0) && <details className="atlas-related-group">
            <summary>{generation.title} · 代际技术</summary>
            {generationText && <p>{generationText}</p>}
            <Facts title="代际共性" pairs={generationFacts} />
            <SourceLinks sources={generation.sources} />
        </details>}
        {item.family?.summary?.trim() && <details className="atlas-related-group">
            <summary>{model?.series} · 家族共性</summary><p>{item.family.summary}</p>
            <SourceLinks sources={item.family.sources} />
        </details>}
        {item.reading && !profile?.reads.some(([article]) => article === item.reading) && <ReadingLink id={item.reading} level={item.readingLevel} />}
        {!!item.tags?.length && !profile && <ul className="atlas-tags" aria-label="相关技术和场景">{item.tags.map(tag => <li key={tag}>{tag}</li>)}</ul>}
        {[...related].map(([group, entries]) => {
            const visible = entries.filter(entry => entry.path || onRelated);
            if (!visible.length) return null;
            const list = <ul className="atlas-related">{visible.map(entry =>
                <li key={entry.path ?? entry.id}>{entry.path
                    ? <ResearchLink className="text-button" to={entry.path}>{entry.title}</ResearchLink>
                    : <button type="button" className="text-button" onClick={() => onRelated?.(entry.id)}>{entry.title}</button>}</li>)}</ul>;
            return group ? <details className="atlas-related-group" key={group} open={group === '功能发展史' || undefined}>
                <summary>{group} · {visible.length} 条</summary>{list}
            </details> : <section key="related"><h3>相关节点</h3>{list}</section>;
        })}
        {sources}
        {item.event_id && <Link className="atlas-evidence-link" to={`/events/${item.event_id}`}>事件与证据</Link>}
        {item.report_id && <ResearchLink className="atlas-evidence-link" to={`/sources/${item.report_id}`}>
            {import.meta.env.MODE === 'public-static' ? '查阅关联来源' : '查阅对应日报条目'}
        </ResearchLink>}
        {item.atlas_path && <Link className="atlas-evidence-link" to={item.atlas_path}>查看所属演化轨道</Link>}
    </section>;
    return dismissible ? createPortal(<>
        <div className="atlas-detail-scrim" onClick={onClose} aria-hidden="true" />{content}
    </>, document.body) : content;
}
