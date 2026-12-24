import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it } from 'vitest';
import { KnowledgeReading } from './KnowledgeReading';
import { knowledgeById, knowledgePath, type KnowledgeArticle } from './knowledge';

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
