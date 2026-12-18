export const timelineLabelSize = 12;

export function nodeLabelStyle(important: boolean) {
    return {
        color: important ? 'var(--atlas-accent)' : 'var(--atlas-node-ink)',
        fontWeight: important ? 700 : 400,
    };
}

export function timelineLabelFont(important: boolean) {
    return `${nodeLabelStyle(important).fontWeight} ${timelineLabelSize}px system-ui, sans-serif`;
}
