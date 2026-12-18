import katex from 'katex';

export function ReadingFormula({ source, display = false }: { source: string; display?: boolean }) {
    let formula: string;
    try {
        formula = katex.renderToString(source, {
            output: 'mathml', displayMode: display, trust: false, strict: 'error',
            maxExpand: 200, maxSize: 20,
        });
    } catch {
        return <code className="atlas-formula-fallback">{source}</code>;
    }
    return <span className="atlas-formula" dangerouslySetInnerHTML={{ __html: formula }} />;
}

export function ReadingProse({ text }: { text: string }) {
    const parts = text.split(/\\\((.+?)\\\)/g);
    return <p>{parts.map((part, i) => i % 2 ? <ReadingFormula key={i} source={part} /> : part)}</p>;
}
