export function ledgerContext(params: URLSearchParams) {
    return new URLSearchParams([...params].filter(([key]) => ['valid_at', 'knowledge_mode', 'recorded_at'].includes(key)));
}

export function apiUrl(resource: string, context: string, extra: Record<string, string> = {}) {
    const p = new URLSearchParams(context);
    Object.entries(extra).forEach(([k, v]) => v ? p.set(k, v) : p.delete(k));
    return `/api/v1/${resource}?${p}`;
}
