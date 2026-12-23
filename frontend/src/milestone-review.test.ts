import { expect, it } from 'vitest';
import { reviewImportance, reviewName, type Review } from './milestone-review';

const review: Review = {series_stars: {model: {shared: 'release'}, product: {shared: 'update'}},
    terms: {rf: ['随机森林（RF）', 'Random Forest', 'RF']}};

it('keeps series emphasis local and scopes shared identifiers by domain', () => {
    expect(reviewImportance(review, 'model', 'shared', undefined, false)).toBeUndefined();
    expect(reviewImportance(review, 'model', 'shared', undefined, true)).toBe('release');
    expect(reviewImportance(review, 'product', 'shared', undefined, true)).toBe('update');
    expect(reviewImportance(review, 'history', 'shared', undefined, true)).toBeUndefined();
    expect(reviewImportance({}, 'model', 'shared', 'prior', true)).toBe('prior');
});
it('retains both the term and aliases without changing legacy titles', () => {
    expect(reviewName(review, 'rf')).toEqual({title: '随机森林（RF）', english: 'Random Forest', aliases: ['RF']});
    expect(reviewName({}, 'rf')).toBeUndefined();
});
