import { useState } from 'react';
import './context-clues.css';

export type Comparison = {
    question: string;
    options: [[string,string,string],[string,string,string]];
    lesson: string;
};

function Illustration({id,second}:{id:string;second:boolean}) {
    if (id==='history-vision-transformer-2020') {
        const n=second ? 4 : 2;
        return <div className="patch-demo" aria-hidden="true" style={{gridTemplateColumns:'repeat('+n+',1fr)'}}>
            <svg viewBox="0 0 120 120"><rect width="120" height="120" fill="#dcebe4"/>
                <circle cx="82" cy="32" r="19" fill="#e9ae63"/>
                <path d="M0 82L38 36L102 120H0Z" fill="#367369"/>
                <path d="M14 120L90 59L120 88V120Z" fill="#93b6a6"/>
            </svg>
            {Array.from({length:n*n},(_,i)=><span key={i}/>)}
        </div>;
    }
    if (id==='technology-moe') {
        return <div className="expert-demo" aria-hidden="true">
            {(second ? [3,5,9] : [8,5,2]).map((score,i)=><div key={i}>
                <span>{'甲乙丙'[i]}</span><meter min={0} max={10} value={score}/>
                <span>{score>=5?'入选':'未选'}</span></div>)}
        </div>;
    }
    return null;
}

export function CompareLesson({id,caseStudy}:{id:string;caseStudy:Comparison}) {
    const [index,setIndex]=useState(0);
    const [label,result,reason]=caseStudy.options[index];
    return <figure className="context-clues pair-demo">
        <figcaption>教学示例 · 切换选项看变化</figcaption>
        <div className="clue-options" role="group" aria-label={caseStudy.question}>
            {caseStudy.options.map(([name],i)=><button key={name} type="button"
                aria-pressed={i===index} onClick={()=>setIndex(i)}>{name}</button>)}
        </div>
        <Illustration id={id} second={index===1}/>
        <div aria-live="polite" aria-atomic="true">
            <div key={index} className="pair-result">
                <span>{label}</span><span aria-hidden="true"> → </span><strong>{result}</strong>
                <p>{reason}</p>
            </div>
        </div>
        <small>这里用简化情境说明原理，选项和结果由作者编写。</small>
    </figure>;
}
