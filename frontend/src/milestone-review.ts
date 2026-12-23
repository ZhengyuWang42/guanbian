export type Review = {
    series_stars?: Partial<Record<'model' | 'product', Record<string, string>>>;
    terms?: Record<string, [string, string, ...string[]]>;
};

export function reviewName(review: Review | undefined, id: string) {
    const row = review?.terms?.[id];
    if (!Array.isArray(row)) return undefined;
    const [title, english, ...aliases] = row;
    return { title, english, aliases };
}

export function reviewImportance(review: Review, domain: 'history' | 'technology' | 'model' | 'product',
    id: string, original: string | undefined, withinSeries: boolean) {
    if (!withinSeries || (domain !== 'model' && domain !== 'product')) return original;
    return original ?? review.series_stars?.[domain]?.[id];
}
