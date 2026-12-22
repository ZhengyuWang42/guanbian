import { useState } from 'react';
import './context-clues.css';

const endings = [
    { text: '有点重', answer: '还不能确定', reason: '苹果可能很重，装了东西的书包也可能很重。换个结尾，看看哪条线索能帮你判断。' },
    { text: '快烂了', answer: '更可能是苹果', reason: '水果放久了会腐烂。读到“快烂了”，你会回头找前面提过的水果。' },
    { text: '的拉链坏了', answer: '更可能是书包', reason: '书包上常有拉链。虽然“苹果”也出现在句子里，但它很难解释“拉链”这条线索。' },
];

export function ContextClues() {
    const [choice, choose] = useState(0);
    const ending = endings[choice];
    return <figure className="context-clues">
        <figcaption>换个结尾，看“它”指谁</figcaption>
        <div role="group" aria-label="选择句子结尾" className="clue-options">
            {endings.map(({text}, i) => <button key={text} type="button" aria-pressed={choice===i}
                onClick={()=>choose(i)}>{text}</button>)}
        </div>
        <div aria-live="polite" aria-atomic="true">
            <p className="clue-sentence">小明把<mark data-lit={choice===1}>苹果</mark>放进<mark data-lit={choice===2}>书包</mark>。后来，他发现<mark data-lit>它</mark><strong>{ending.text}</strong>。</p>
            <div className="clue-map" aria-hidden="true">
                <span data-active={choice===1}>苹果</span><span>它</span><span data-active={choice===2}>书包</span>
                <svg key={choice} viewBox="0 0 300 34" preserveAspectRatio="none">
                    {[50,250].map((x,i)=><path key={x} data-active={choice===i+1}
                        d={`M150 2 V10 Q150 25 ${(x+150)/2} 25 Q${x} 25 ${x} 2`}/>)}
                </svg>
            </div>
            <p><b>{ending.answer}。</b>{ending.reason}</p>
        </div>
        <small>教学示意 · 实线标出更符合语境的解释，虚线表示其他可能。连线由作者设定，未测量模型的注意力。</small>
    </figure>;
}
