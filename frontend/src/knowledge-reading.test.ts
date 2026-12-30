import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { KnowledgeReading } from './KnowledgeReading';
import { knowledgeById, knowledgePath, type KnowledgeArticle } from './knowledge';

vi.mock('./knowledge', async importOriginal => {
    const original = await importOriginal<typeof import('./knowledge')>();
    return {
        ...original,
        knowledge: { edition: 'fixture', articles: [], external: {
            'withdrawn-source': { key: 'withdrawn-source', display_title: '停用的外部手册',
                publisher: '手册出版方', kind: 'book', url: 'https://example.org/withdrawn', access_status: 'withdrawn' },
            'print-source': { key: 'print-source', display_title: '纸本的外部手册',
                publisher: '纸本出版方', kind: 'book', url: '' },
            'available-source': { key: 'available-source', display_title: '可访问的外部手册',
                publisher: '公开出版方', kind: 'book', url: 'https://example.org/available' },
        } },
    };
});

const article: KnowledgeArticle = {
    id: 'fixture-reading', kind: 'technology', target: 'fixture-reading', title: '测试条目', english: 'Fixture',
    domain: '测试领域', organization: '', time: null, sources: [], external: [], relations: [], paragraphs: ['测试正文'],
};
const target = { ...article, id: 'fixture/next', title: '下一条' };

function renderReading(fixture: KnowledgeArticle) {
    knowledgeById.set(fixture.id, fixture);
    knowledgeById.set(target.id, target);
    return renderToStaticMarkup(createElement(MemoryRouter, { initialEntries: [knowledgePath(fixture.id)] },
        createElement(Routes, null, createElement(Route, {
            path: '/knowledge/:id', element: createElement(KnowledgeReading),
        })),
    ));
}

afterEach(() => {
    vi.unstubAllGlobals();
    knowledgeById.delete(article.id);
    knowledgeById.delete(target.id);
});

it('renders the reader intro under the title and links to recommendations by card ID', () => {
    const fixture = {
        ...article,
        reader_intro: '从一个具体问题开始。',
        reader_links: [
            { id: target.id, title: '下一条推荐', reason: '比较两条技术路径。' },
            { id: 'fixture-missing', title: '缺失目标', reason: '当前版次未收录。' },
        ],
    };
    const html = renderReading(fixture);
    expect(html).toMatch(/<h1>测试条目<\/h1><p[^>]*>从一个具体问题开始。<\/p>/);
    expect(html).toContain('测试正文');
    expect(html).toContain('<h2>推荐阅读</h2>');
    expect(html).toContain(`<a href="${knowledgePath(target.id)}"`);
    expect(html).toContain('下一条推荐');
    expect(html).toContain('比较两条技术路径。');
    expect(html).not.toContain('缺失目标');
});

it('renders older cards without an empty introduction or recommendation section', () => {
    const html = renderReading(article);
    expect(html).toContain('<h1>测试条目</h1>');
    expect(html).toContain('测试正文');
    expect(html).not.toContain('data-testid="reading-intro"');
    expect(html).not.toContain('<h2>推荐阅读</h2>');
});

it('shows chapter bibliography titles with locators and links only to usable sources', () => {
    vi.stubGlobal('window', { matchMedia: () => ({ matches: false }) });
    const source = { publisher: '示例出版社', kind: 'book' };
    const html = renderReading({
        ...article,
        sources: [
            { ...source, key: 'linked', display_title: '示例手册', url: 'https://example.org/guide',
                section_locator: '第二章，第 4 页', verification_note: '另有修订版。' },
            { ...source, key: 'blank', display_title: '印刷文集', url: '', section_locator: '第 5 页' },
            { ...source, key: 'malformed', display_title: '馆藏目录', url: 'missing-address' },
            { ...source, key: 'unsafe', display_title: '会议手记', url: 'javascript:alert(1)' },
            { ...source, key: 'withdrawn', display_title: '旧版说明', url: 'https://example.org/old',
                access_status: 'withdrawn' },
            { ...source, key: 'unobserved', display_title: '更新说明', url: 'http://example.org/release',
                access_status: 'unobserved' },
            { ...source, key: 'other', display_title: '未在本章引用', url: 'https://example.org/other' },
        ],
        depth: { level: 'L2', lead: '', prerequisites: [], chapters: [
            { title: '测试章节', blocks: [{ type: 'paragraph', text: '章节正文' }],
                citations: ['linked', 'blank', 'malformed', 'unsafe', 'withdrawn', 'unobserved', 'missing'] },
            { title: '无参考资料', blocks: [], citations: ['missing'] },
        ] },
    });
    const chapters = html.split('class="atlas-study-chapter"').slice(1);
    expect(chapters[0]).toContain('本节出处');
    expect(chapters[0]).toContain('href="https://example.org/guide" target="_blank" rel="noopener noreferrer">示例手册</a>');
    expect(chapters[0]).toContain('第二章，第 4 页');
    expect(chapters[0]).toContain('印刷文集');
    expect(chapters[0]).toContain('第 5 页');
    expect(chapters[0]).toContain('馆藏目录');
    expect(chapters[0]).toContain('会议手记');
    expect(chapters[0]).toContain('旧版说明');
    expect(chapters[0]).toContain('href="http://example.org/release"');
    expect(chapters[0]).not.toMatch(/missing-address|javascript:|https:\/\/example.org\/old|另有修订版|未在本章引用/);
    expect(chapters[1]).not.toContain('本节出处');
});

it('retains dates supplied by the bibliography and displays each locator only once', () => {
    const html = renderReading({
        ...article,
        sources: [
            { key: 'dated', display_title: '前版资料', publisher: '示例出版社', kind: 'book', url: '',
                verification_note: '2030-10-12 修订，见第三章。', section_locator: '第三章' },
            { key: 'undated', display_title: '补充资料', publisher: '示例出版社', kind: 'book', url: '',
                verification_note: '另有修订版。', section_locator: '第四章' },
        ],
    });
    expect(html).toContain('<small> · 2030-10-12 修订，见第三章。</small>');
    expect(html).toContain('<small> · 另有修订版。</small>');
    expect(html).toContain('<small> · 第四章</small>');
    expect(html.match(/第三章/g)).toHaveLength(1);
});

it('retains disabled comparison source titles while linking to available sources', () => {
    const source = { publisher: '示例出版社', kind: 'book' };
    const html = renderReading({
        ...article,
        model_comparisons: [{ title: '两版比较', models: ['first', 'second'], summary: '比较正文',
            citations: ['old', 'print', 'new'] }],
        sources: [
            { ...source, key: 'old', display_title: '已撤回的比较资料', url: 'https://example.org/old',
                access_status: 'withdrawn' },
            { ...source, key: 'print', display_title: '纸本比较资料', url: '' },
            { ...source, key: 'new', display_title: '公开比较资料', url: 'https://example.org/new' },
        ],
    });
    const section = html.split('data-testid="family-comparisons"')[1].split('</section>')[0];
    expect(section).toContain('<span>已撤回的比较资料</span>');
    expect(section).toContain('<span>纸本比较资料</span>');
    expect(section).not.toContain('href="https://example.org/old"');
    expect(section).toContain('href="https://example.org/new"');
});

it.each([
    { marker: 'data-testid="field-observations"', withdrawn: '手册出版方', print: '纸本出版方' },
    { marker: '<h2>外部对账与署名</h2>', withdrawn: '停用的外部手册', print: '纸本的外部手册' },
])('preserves source labels and availability at $marker', ({ marker, withdrawn, print }) => {
    const external = ['withdrawn-source', 'print-source', 'available-source'];
    const html = renderReading({
        ...article,
        external,
        observations: external.map(source => ({ source, field: '示例字段', value: '示例观测', scope: '测试范围' })),
    });
    const section = html.split(marker)[1].split('</section>')[0];
    expect(section).toContain('<span>' + withdrawn + '</span>');
    expect(section).toContain('<span>' + print + '</span>');
    expect(section).not.toContain('href="https://example.org/withdrawn"');
    expect(section).toContain('href="https://example.org/available"');
});
