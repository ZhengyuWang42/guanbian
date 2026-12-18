import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { publicNotices } from './public-data';
import './about.css';

function Notices() {
    const { data, isError } = useQuery({
        queryKey: ['public-notices'], queryFn: ({ signal }) => publicNotices(signal),
        retry: false, staleTime: Infinity,
    });
    if (isError) return <p role="alert">来源与许可暂时无法读取。<button onClick={() => window.location.reload()}>刷新页面</button></p>;
    if (!data) return <p role="status">正在读取来源与许可…</p>;

    return <div className="reader-notices">
        <p>报道是研究线索，收录不代表事实已核实。引用时请核对原文、日期与适用版本。</p>
        {data.credits.trim().split(/\r?\n\r?\n/).map(block => {
            const [name, url, ...lines] = block.split(/\r?\n/);
            return <section key={name}>
                <h3>{name}</h3>
                {url?.startsWith('https://') ? <a href={url}>{url}</a> : <p>{url}</p>}
                {lines.map((line, index) => <p key={index}>{line}</p>)}
            </section>;
        })}
        <h3>软件声明</h3>
        <pre>{data.notice}</pre>
        <details><summary>软件许可全文</summary><pre>{data.licenses}</pre></details>
    </div>;
}

export function About() {
    const [expanded, setExpanded] = useState(false);
    return <div className="reader-about">
        <section>
            <h1>关于观变</h1>
            <p className="about-lead">不止记录变化，<wbr />更理解变化。</p>
            <p>观变是一份持续演化的人工智能知识图谱。</p>
            <p>从历史里程碑、技术范式，到模型与产品的演化，记录人工智能的发展脉络，理解每一次重要变化背后的技术与思想。</p>
            <p>希望这里既能帮助初学者建立对人工智能的整体认识，也能为持续关注 AI 的朋友提供一个值得反复查阅的知识空间。</p>
        </section>
        <section>
            <h2>做这个站的人</h2>
            <p className="about-hello">嗨，我是 <strong>Zhengyu</strong></p>
            <p>希望我做的这个小网站，能对大家有用～</p>
            <p>遇到问题、有改进建议，欢迎联系：</p>
            <address>
                <a href="mailto:ahwangzhengyu1997@163.com">ahwangzhengyu1997@163.com</a>
                <a href="https://github.com/ZhengyuWang42">https://github.com/ZhengyuWang42</a>
            </address>
        </section>
        <details onToggle={event => setExpanded(event.currentTarget.open)}>
            <summary>来源与许可</summary>
            {expanded && <Notices />}
        </details>
    </div>;
}
