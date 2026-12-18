const name = '观变';
const title = name + ' · 人工智能演化图谱';
const tagline = '不止记录变化，更理解变化';

export const brand = {
    name,
    title,
    tagline,
    english: 'AI EVOLUTION ATLAS',
    description: `${title}。沿历史里程碑、技术范式、模型和产品演化查阅研究正文与原始资料。${tagline}。`,
};

export function pageTitle(page?: string) {
    return page ? `${page} · ${brand.name}` : brand.title;
}
