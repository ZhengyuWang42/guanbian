import { useEffect, useId, useRef, useState } from 'react';
import type { ReadingDiagram as Diagram } from './knowledge';

const colors: Record<string, [string, string]> = {
    input: ['#f7ebdd', '#a76d43'], data: ['#e9eee8', '#678772'], model: ['#f0ebf4', '#8e76a4'],
    control: ['#f7e8e4', '#ac654e'],
};

export function ReadingDiagram({ diagram, name }: { diagram: Diagram; name: string }) {
    const marker = useId();
    const viewport = useRef<HTMLDivElement>(null);
    const [fit, setFit] = useState(false);
    const [narrow, setNarrow] = useState(false);
    useEffect(() => {
        const observer = new ResizeObserver(([entry]) => setNarrow(entry.contentRect.width < 630));
        observer.observe(viewport.current!);
        return () => observer.disconnect();
    }, []);
    const sequence = 'messages' in diagram;
    const rowHeight = 139;
    const height = sequence ? 98 + diagram.messages.length * 40 : 112 + Math.max(...diagram.nodes.map(node => node[1])) * rowHeight;
    const arrow = 'url(#' + marker + ')';
    return <figure className="atlas-study-figure" data-diagram={name}>
        <figcaption><strong>{diagram.title}</strong></figcaption>
        {narrow && <p>{fit ? '全图预览' : '左右滑动查看细节'} · <button type="button" aria-pressed={fit}
            onClick={() => setFit(!fit)}>{fit ? '放大阅读' : '查看全图'}</button></p>}
        <div ref={viewport} className="atlas-study-scroll" data-fit={fit} tabIndex={0} aria-label={diagram.title}>
            <svg viewBox={`0 0 820 ${height}`} role="img" aria-label={diagram.title} className="atlas-study-diagram">
                <title>{diagram.title}</title>
                <desc>{diagram.caption}</desc>
                <defs><marker id={marker} viewBox="0 0 10 10" refX="9" refY="5"
                    markerWidth="6" markerHeight="6" orient="auto"><path d="M 0 0 L 10 5 L 0 10 z" fill="#876756" /></marker></defs>
                {sequence ? <>
                    {diagram.participants.map((title, i) => <g key={title} transform={`translate(${128 + 282 * i},0)`}>
                        <rect x="-95" y="14" width="190" height="34" rx="8" fill="#f3e8d9" stroke="#b88f70" />
                        <text y="36" textAnchor="middle" fontWeight="650">{title}</text>
                        <path d={`M 0 48 V ${height - 14}`} stroke="#a9a29a" strokeDasharray="4 5" />
                    </g>)}
                    {diagram.messages.map(([from, to, label], i) => {
                        const x1 = 128 + 282 * from, x2 = 128 + 282 * to, y = 85 + i * 40;
                        return <g key={i}>
                            <path d={`M ${x1} ${y} H ${x2}`} stroke="#876756" strokeDasharray={from > to ? '6 4' : undefined}
                                markerEnd={arrow} />
                            <text className="atlas-diagram-edge" x={(x1 + x2) / 2} y={y - 7} textAnchor="middle">{label}</text>
                        </g>;
                    })}
                </> : <>
                    {diagram.edges.map(([from, to, label], i) => {
                        const a = diagram.nodes[from], b = diagram.nodes[to];
                        const x1 = 136 + a[0] * 274, y1 = 49 + a[1] * rowHeight;
                        const x2 = 136 + b[0] * 274, y2 = 49 + b[1] * rowHeight;
                        const dx = x2 - x1, dy = y2 - y1;
                        const padding = Math.min(dx ? 97 / Math.abs(dx) : Infinity, dy ? 33 / Math.abs(dy) : Infinity);
                        const x = x1 + dx * padding, y = y1 + dy * padding;
                        const endX = x2 - dx * padding, endY = y2 - dy * padding;
                        const labelX = (x + endX) / 2 + (dx ? 0 : 10);
                        return <g key={i}>
                            <path d={`M ${x} ${y} L ${endX} ${endY}`} stroke="#876756" fill="none"
                                strokeDasharray={dy < 0 ? '6 4' : undefined} markerEnd={arrow} />
                            <text className="atlas-diagram-edge" x={labelX} y={(y + endY) / 2 - 7}
                                textAnchor={dx ? 'middle' : 'start'}>{label}</text>
                        </g>;
                    })}
                    {diagram.nodes.map(([col, row, title, subtitle, role]) => {
                        const [fill, stroke] = colors[role] ?? colors.input;
                        return <g key={title} transform={`translate(${136 + col * 274},${49 + row * rowHeight})`}>
                            <rect x="-95" y="-30" width="190" height="60" rx="9" fill={fill} stroke={stroke} />
                            <text textAnchor="middle" y="-3" fontWeight="650">{title}</text>
                            <text className="atlas-diagram-subtitle" textAnchor="middle" y="16">{subtitle}</text>
                        </g>;
                    })}
                </>}
            </svg>
        </div>
        <p>{diagram.caption}</p>
    </figure>;
}
