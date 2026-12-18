const comparable = (label: string) => label.normalize('NFKC').trim().replace(/\s+/g, ' ').toLocaleLowerCase();

export function displayLabel(...labels: (string | undefined)[]) {
    const used = new Set<string>();
    return labels.flatMap(label => {
        if (!label?.trim()) return [];
        const key = comparable(label);
        if (used.has(key)) return [];
        used.add(key);
        return [label.trim()];
    }).join(' · ');
}

export function updateTitle(product: string, title: string) {
    const [prefix, ...tail] = title.trim().split(/\s+·\s+/);
    return tail.length && comparable(prefix) === comparable(product)
        ? displayLabel(...tail) : title.trim();
}

const publicStatuses: Record<string, string> = {
    '史料待审': '历史资料', '已有策展': '历史资料', '研究史料 · 待审': '历史资料',
    '技术研究 · 待审': '技术研究', '历史策展': '历史资料', '策展待审': '',
    'M2 已核验事实': '已核对事件', 'M2 核验事件': '历史事件', '报道线索': '日报报道',
};

export const publicStatus = (status: string) => publicStatuses[status] ?? status;
