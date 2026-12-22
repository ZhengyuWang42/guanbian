import { useEffect, useRef, useState } from 'react';
import type { KnowledgeArticle, KnowledgeKind } from './knowledge';
import './reading-guide.css';
import { CompareLesson, type Comparison } from './CompareLesson';
import { ContextClues } from './ContextClues';

export type Guide = {
    question: string; flow: [string,string,string]; example: string; mechanism: string; impact: string;
    plain?: string;
    comparison?: Comparison;
    figures?: {number: 1|2; src:string}[];
};

export function GuidePicker({articles, labels, current}:{
    articles:KnowledgeArticle[];labels:Record<KnowledgeKind,string>;current:string
}) {
    const [query,setQuery]=useState('');
    const matches=articles.filter(r=>[r.title,r.english,r.reading_mode ? r.paragraphs[0] : undefined,r.guide?.comparison?.question,r.guide?.question ?? r.depth?.lead]
        .join(' ').toLowerCase().includes(query.trim().toLowerCase()));
    return <details className="rg-picker" onKeyDown={event=>{
        if (event.key==='Escape' && event.currentTarget.open) {
            event.currentTarget.open=false;
            event.currentTarget.querySelector('summary')?.focus();
        }
    }}>
        <summary>浏览全部知识卡</summary>
        <div className="rg-picker-panel">
        <small>共 {articles.length} 张知识卡</small>
        <input type="search" aria-label="搜索知识卡" placeholder="按名称或问题查找" value={query}
            onChange={e=>setQuery(e.target.value)}/>
        <select aria-label="选择知识卡" value={matches.some(r=>r.id===current)?current:''}
            onChange={e=>{if(e.target.value)window.location.hash='/knowledge/'+encodeURIComponent(e.target.value);}}>
            <option value="">选择条目（{matches.length} 张）</option>
            {Object.entries(labels).map(([kind,label])=><optgroup label={label} key={kind}>
                {matches.filter(r=>r.kind===kind).map(r=><option key={r.id} value={r.id}>{r.title}</option>)}
            </optgroup>)}
        </select>
        </div>
    </details>;
}

const fmt = (value: number) => Number(value.toFixed(5));
export function updateWeight(rate: number) {
    const x = 2, w = 1, scale = 3, target = 4;
    const hidden = x * w, prediction = scale * hidden, error = prediction - target;
    const gradient = error * scale * x, next = w - rate * gradient;
    const updated = scale * x * next;
    return { gradient, weight: fmt(next), prediction: fmt(updated), loss: fmt((updated-target)**2 / 2) };
}

function Backprop() {
    const [rate, setRate] = useState(0.02);
    const [step, setStep] = useState(0);
    const [running, setRunning] = useState(false);
    const result = updateWeight(rate);
    const stages = [
        ['输入', '2', '先用一条最简单的计算路径。目标是 4，初始权重 w = 1。'],
        ['隐藏层', '2 × 1 = 2', '输入乘以权重，得到隐藏层的数值 2。'],
        ['输出层', '3 × 2 = 6', '第二层把它放大三倍。预测 6，比目标多 2。'],
        ['损失', '½ × (6 − 4)² = 2', '平方让偏大和偏小都产生损失。对预测值求导，得到 6 − 4 = 2。'],
        ['传回隐藏层', '2 × 3 = 6', '预测对隐藏值的变化率是 3，所以损失对隐藏值的变化率是 6。'],
        ['传回权重', '6 × 2 = 12', '隐藏值对 w 的变化率是输入 2。连乘得到梯度 12，它表示当前位置的斜率。'],
        ['更新权重', '1 − ' + rate + ' × 12 = ' + result.weight, '现在才更新参数。负梯度给出局部下降方向，学习率决定这一步走多远。'],
        ['重新预测', '3 × 2 × ' + result.weight + ' = ' + result.prediction,
            '损失从 2 变成 ' + result.loss + '。' + (result.loss < 2 ? '试试把学习率改成 0.06，看看走得太远会怎样。' : '这一步跨过最低点太远，反而让损失变大了。')],
    ];
    const last = stages.length - 1;
    const position = [0,1,2,3,2,1,1,3][step];
    useEffect(() => {
        if (!running || step === last) return;
        const timer = window.setTimeout(() => {
            setStep(step + 1);
            if (step + 1 === last) setRunning(false);
        }, 3000);
        return () => window.clearTimeout(timer);
    }, [running,step,last]);
    function jump(value: number) { setRunning(false); setStep(value); }
    return <section className="rg-demo" aria-label="反向传播教学演示">
        <div className="rg-bar"><b>跟着一个权重走一轮</b><span>{step+1} / {last+1}</span></div>
        <div className="rg-path" data-reverse={step===4 || step===5}>
            {['输入','隐藏层','预测','损失'].map((label,i)=><div key={label} aria-current={position===i?'step':undefined}>
                    {label}<strong>{[2,step<1 || step===6?'·':step<6?2:fmt(2*result.weight),step<2 || step===6?'·':step===7?result.prediction:6,
                step<3 || step===6?'·':step===7?result.loss:2][i]}</strong>
            </div>)}
            <i style={{left: (position * 25 + 12.5)+'%'}} />
        </div>
        <div className="rg-equation" aria-live="polite"><b>{stages[step][0]}</b><strong>{stages[step][1]}</strong>{stages[step][2]}</div>
        <div className="rg-bar"><label>学习率 <select value={rate} onChange={e=>{setRate(Number(e.target.value));jump(Math.min(5,step));}}>
            {[0.01,0.02,0.04,0.06].map(n=><option key={n}>{n}</option>)}</select></label>
            <div><button onClick={()=>{if(step===last)setStep(0);setRunning(!running);}}>{running?'暂停':step===last?'重播':step?'继续':'播放'}</button>
            <button disabled={!step} onClick={()=>jump(step-1)}>上一步</button>
            <button disabled={step===last} onClick={()=>jump(step+1)}>下一步</button>
            <button onClick={()=>jump(0)}>复位</button></div>
        </div>
    </section>;
}

type Lab = [string, number, number, number, number, (x:number)=>string];
const labs:Record<string,Lab> = {
    'history-astar-1968':['乙路估计剩余时间（分钟）',0,8,1,3,x=>
        '甲路 2 + 7 = 9，乙路 4 + '+x+' = '+(4+x)+'。'+(x<5?'先看乙路。':x>5?'先看甲路。':'分数相同，需要另外约定先后顺序。')],
    'history-resnet-2015':['残差支路的输出',-8,8,1,-2,x=>'保留原值 10，叠加变化量 '+x+'，得到 '+(10+x)+'。'],
    'technology-gradient-optimization':['学习率',0.05,1.25,0.05,0.1,x=>
        '更新后 w = '+fmt(1+4*x)+'，损失由 4 变为 '+fmt((1+4*x-3)**2)+'。'],
    'technology-attention':['第一个位置的权重',0,1,0.05,0.75,x=>
        '10 × '+x+' + 30 × '+fmt(1-x)+' = '+fmt(30-20*x)+'。两个权重的和始终为 1。'],
    'technology-quantization':['待编码的值',0,1,0.01,0.34,x=>{
        const code=Math.round(x*100/10+1e-9);
        return '刻度 0.1，四舍五入得到编码 '+code+'，还原值 '+fmt(code/10)+'，绝对误差 '+fmt(Math.abs(x-code/10))+'。';
    }],
    'technology-bayesian-inference':['似然比',1,12,1,3,x=>'先验赔率 1∶3，更新为 '+x+'∶3。第一种解释的概率约为 '+(100*x/(x+3)).toFixed(1)+'%。'],
};
function Slider({lab:[label,min,max,unit,start,describe]}:{lab:Lab}) {
    const [x,set]=useState(start);
    return <div className="rg-demo">
        <label>{label} <b>{x}</b><input type="range" min={min} max={max} step={unit} value={x}
            onChange={event=>set(event.currentTarget.valueAsNumber)} /></label>
        <output>{describe(x)}</output> <button onClick={()=>set(start)}>复位</button>
    </div>;
}

function PaperFigure({number,src}:{number:1|2;src:string}) {
    const dialog = useRef<HTMLDialogElement>(null);
    const architecture = number===1;
    const title = architecture ? '从原句到译文' : '注意力怎样分配权重';
    const alt = architecture ? '左侧编码器的输出送到右侧解码器的中间注意力层，右侧底部输入已生成的译文，顶部给出下一个词的概率。'
        : '左图把查询和键相乘，缩放后按需遮蔽，经 Softmax 得到权重，再与值相乘。右图并行计算多组注意力，拼接后再做线性变换。';
    return <figure className="rg-paper" data-paper-figure={number}>
        <figcaption>原论文图 {number} · {title}</figcaption>
        <button type="button" className="rg-zoom" onClick={()=>dialog.current?.showModal()} aria-label={'放大图 '+number}>
            <img src={src} alt={alt}/><span>放大查看</span>
        </button>
        <dialog ref={dialog} aria-label={title}>
            <button type="button" onClick={()=>dialog.current?.close()}>关闭大图</button>
            <img src={src} alt={alt}/>
        </dialog>
        <small><a href={'https://arxiv.org/pdf/1706.03762v7#page='+(number+2)}
            target="_blank" rel="noopener noreferrer">Vaswani A, Shazeer N, Parmar N, et al. Attention Is All You Need[PP/OL]. V7. arXiv(2023-08-02)[2026-12-01]. https://arxiv.org/pdf/1706.03762v7.</a> 第 {number+2} 页，图 {number}。原图版权归原权利人所有，中文导读由本站编写。</small>
        {architecture ? <>
            <p><b>先从左下角往上读。</b>假设要把 “The cat sleeps” 翻译成中文。左侧的编码器把每个词变成向量，再加入位置信息。经过自注意力，每个位置都可以参考句中其他位置。读到 sleeps 时，模型就有机会把动作和主语 cat 联系起来。</p>
            <p><b>再看右下角。</b>假设已经译出“猫”，右侧解码器接收的是此前的译文。最下面的 Masked Multi-Head Attention 会遮住未来的位置，防止模型在训练时提前看到要预测的词。</p>
            <p><b>沿横向箭头看左右两边怎样合作。</b>左边把整句的表示送到右边中间的注意力模块。解码器一边参考已经写出的“猫”，一边查阅原句，在顶部给出下一个词元的概率。图中的 N× 表示这组层会重复堆叠，原论文的基础模型左右各有六层。</p>
        </> : <>
            <p><b>左图从底部的 Q、K、V 开始。</b>查询 Q 表示当前位置要找什么，键 K 用来判断各位置与查询有多匹配，值 V 则是各位置能提供的内容。</p>
            <p><b>顺着箭头走一遍。</b>先计算查询和各个键的点积，再除以键向量维度的平方根，避免分数过大。需要遮蔽时先排除不可见位置，Softmax 再把分数变成总和为 1 的权重。最上方的矩阵乘法用这些权重对 V 加权求和。</p>
            <p><b>右图把这条路径并排放了多份。</b>每个注意力头都有自己的线性投影，可以学到不同的关联。Concat 把各头的结果拼起来，顶部的 Linear 再把它们组合成下一层可以使用的表示。</p>
        </>}
    </figure>;
}

const illustratedModels = new Set([
    'model-deepseek-r1','model-ecosystem-mixtral','model-history-v22-deepseek-deepseek-v3',
    'model-history-v22-google-bert-base','model-history-v27d-dbrx-base',
    'model-history-v27d-mixtral-8x7b','model-history-v27d-mixtral-8x22b',
]);

const terms = [
    ['参数','训练时可以调整的数字。模型用这些数字控制每条线索对结果的影响。'],
    ['权重','给输入分配的分量。下载的模型权重文件保存了训练得到的数值。'],
    ['词元','模型一次读取或生成的文字片段，可能是一个字、一个词或词的一部分。'],
    ['上下文','模型回答时可以参考的内容，包括问题、历史消息和提供的资料。'],
    ['基座','已经接受通用训练、可以继续学习特定任务的基础模型。'],
    ['后训练','完成大规模预训练后，再用示范、偏好或奖励等方法调整模型。'],
    ['微调','在已训练的模型上继续练习，用新样本调整全部或部分参数。'],
    ['推理预算','回答当前问题时允许使用的计算资源，例如能生成多少思考词元。'],
    ['梯度','表示各个参数稍微变化时，目标函数会怎样变化的一组数。'],
    ['损失','衡量这次预测与训练目标相差多远的数值。训练通常希望把它降低。'],
    ['向量','一组按顺序排列的数字，可以用来表示词、图片或其他对象。'],
    ['矩阵','按行列排成的数字表。表中每个位置都有自己的数值。'],
    ['路由','根据输入选择处理路径，例如决定由哪几组专家参与计算。'],
    ['专家','在混合专家网络里，指负责部分计算的子网络。'],
    ['缓存','暂时保存已经算好的结果，方便下一步直接使用。'],
    ['量化','用更少的数值刻度来表示原来的数字，通常能减少存储需求。'],
    ['检查点','运行到某一步保存的状态。训练时可以保存当前模型，执行任务时可以保存进度。'],
    ['多模态','可以结合文字、图像、声音等多种形式的信息。'],
    ['智能体','可以根据目标选择动作、查看结果、继续行动的程序。'],
    ['代理','这里指替用户执行任务的软件助手。'],
    ['部署','把模型和它需要的程序装好、配置好，让它能实际运行。'],
    ['API','软件之间约定的调用方式，例如程序把问题发给模型服务，再接收回答。'],
    ['提示词','这次给模型的要求、背景或示范，用来说明想让它做什么。'],
    ['检索','根据问题，从已有资料中找到可能有用的内容。'],
    ['分词','按照一套规则，把连续文字切成模型可以读取的小片段。'],
    ['分支','在版本管理中，指一条可以继续更新的工作路线。'],
    ['显存','显卡工作时使用的存储空间，需要容纳模型数值和计算中的临时数据。'],
    ['强化学习','通过尝试行动并得到奖励，逐步学会怎样选择能带来更多累计回报的动作。'],
    ['预训练','先从大量材料中学习普遍规律，为后续任务打基础。'],
    ['随机种子','用来确定随机数序列起点的设置，便于重复实验。'],
] as const;

function CardTerms({guide,challenge}:{guide:Guide;challenge?:Challenge}) {
    const text=[guide.question,guide.plain,...guide.flow,guide.example,guide.mechanism,guide.impact,challenge?.prompt].join(' ');
    const matches=terms.filter(([term])=>text.includes(term) &&
        (term!=='专家' || /路由|激活|混合专家/.test(text)) &&
        (term!=='分支' || /仓库|提交号/.test(text)));
    if(!matches.length) return null;
    return <details className="rg-terms">
        <summary>名词解释 · {matches.map(([term])=>term).join('、')}</summary>
        <dl>{matches.map(([term,definition])=><div key={term}><dt>{term}</dt><dd>{definition}</dd></div>)}</dl>
    </details>;
}

export function ReadingGuide({article,guide}:{article:KnowledgeArticle;guide:Guide}) {
    if (article.id==='history-transformer-2017') return <section className="reading-guide" aria-label="从一句话理解注意力">
        <p>{guide.plain}</p>
        <ContextClues/>
        <h2>模型怎样把两个词联系起来？</h2>
        <p>读到“它”时，光看离它最近的名词，很容易选中“书包”。读完整句话，“快烂了”却能把你的注意力引回更远的“苹果”。</p>
        <p>Transformer 读原句时，也能让每个位置参考同一句话里的其他位置。它给不同位置的信息分配不同的分量，再把信息合起来。这样，同一个“它”放进不同的句子里，就会得到不同的表示。这个过程叫<strong>自注意力</strong>。</p>
        <h2>为什么要有多个“头”？</h2>
        <p>想象两个人一起读这句话。一个人找出“它”可能指的东西，另一个人琢磨哪些东西会腐烂。把两条线索放在一起，就更容易判断。</p>
        <p>模型也可以同时算出多组联系，每一组叫一个“头”，再把各组结果合起来。这就是<strong>多头注意力</strong>。刚才的分工是个比喻。每个头怎样分配注意力，由模型在训练中学得，没有人事先给它指定岗位。</p>
        <h2>为什么它改变了机器翻译？</h2><p>{guide.impact}</p>
        <details className="clue-depth" data-calculation>
            <summary>深入理解 · 注意力怎样算？</summary>
            <p>刚才讲的是原句内部的联系。翻译时还有另一种联系，写译文的一侧会回看原句，这叫<strong>交叉注意力</strong>。两者都用同样的加权方法。</p>
            <p>{guide.example}</p><p>{guide.mechanism}</p>
        </details>
        {guide.figures?.length && <details className="clue-depth" data-paper-reading>
            <summary>对照论文 · 阅读架构图和注意力图</summary>
            {guide.figures.map(fig=><PaperFigure key={fig.number} {...fig}/>)}
        </details>}
    </section>;
    const lab=labs[article.id];
    if (guide.comparison) return <section className="reading-guide" aria-label="对照示例与原理">
        <CompareLesson key={article.id} id={article.id} caseStudy={guide.comparison}/>
        <h2>从这个例子能看出什么？</h2>
        <p>{guide.comparison.lesson}</p>
        <h2>{article.kind==='model'?'怎样理解这个模型？':'为什么重要？'}</h2>
        <p>{guide.impact}</p>
        <details className="clue-depth" data-calculation key={article.id}>
            <summary>深入理解 · {guide.question}</summary>
            {guide.plain && <p>{guide.plain}</p>}
            <CardTerms guide={guide} challenge={article.challenge}/>
            <figure><figcaption>图解 · {article.title}</figcaption>
                <ol>{guide.flow.map((label,i)=><li key={label}><small>0{i+1}</small>{label}</li>)}</ol>
            </figure>
            <p>{guide.example}</p>
            {article.id==='history-backprop-1986' && <Backprop/>}
            {lab && <Slider lab={lab} key={article.id}/>}
            <p>{guide.mechanism}</p>
            {article.kind==='model' && article.paragraphs.length===1 && <p>{article.paragraphs[0]}</p>}
        </details>
        {!!guide.figures?.length && <details className="clue-depth" data-paper-reading key={'paper-'+article.id}>
            <summary>对照论文 · 原图与导读</summary>
            {guide.figures.map(fig=><PaperFigure key={fig.number} {...fig}/>)}
        </details>}
    </section>;
    return <section className="reading-guide" aria-label="教学示例与原理">
        {guide.plain && <p className="rg-plain">{guide.plain}</p>}
        <CardTerms guide={guide} challenge={article.challenge}/>
        {guide.figures?.length ? guide.figures.map(fig=><PaperFigure key={fig.number} {...fig}/>) :
        (article.kind!=='model' || illustratedModels.has(article.id)) && <figure><figcaption>图解 · {article.title}</figcaption>
            <ol>{guide.flow.map((label,i)=><li key={label}><small>0{i+1}</small>{label}</li>)}</ol>
        </figure>}
        <h2>教学示例</h2><p>{guide.example}</p>
        {article.id==='history-backprop-1986' && <Backprop/>}
        {lab && <Slider lab={lab} key={article.id}/>}
        <h2>{article.kind==='product'?'它怎样工作':'背后的原理'}</h2><p>{guide.mechanism}</p>
        {article.kind==='model' && article.paragraphs.length===1 && <p>{article.paragraphs[0]}</p>}
        <h2>{article.kind==='model'?'读懂这个型号':article.kind==='product'?'它改变了哪一步':'为什么重要'}</h2>
        <p>{guide.impact}</p>
    </section>;
}
function DotTape({running}:{running:boolean}) {
    const [step,setStep]=useState(0);
    const written=step===4;
    const pen=Math.min(step,3);
    useEffect(()=>{
        if (!running || written) return;
        const timer=window.setTimeout(()=>setStep(n=>n+1),900);
        return ()=>window.clearTimeout(timer);
    },[running,step,written]);
    return <div className="rg-dots">
        <p>纸带上，每个点代表 1。点从左到右连着排，中间没有空格。箭头指着机器正在看的那一格。</p>
        <div className="rg-tape" aria-hidden="true">
            {[0,1,2,3,4].map(i=><span key={i} data-pen={pen===i}>
                {i<3 ? '●' : i===3 && written ? <em>●</em> : null}
            </span>)}
        </div>
        <p aria-live="polite">{!running ? '你能看到整条纸带上的三个点，机器只能看到第一个点。' :
            written ? '画一个点，停下。纸带上的数从 3 变成了 4。' :
            pen===3 ? '遇到空格了，就在这里画一个点。' :
            '第 '+(pen+1)+' 格有点，向右移一格。'}</p>
        {written && <button type="button" onClick={()=>setStep(0)}>再看一遍</button>}
    </div>;
}

export type Challenge = {bridge?:string; visual?:string; prompt:string; answer:string; alternative:string; why:string};

export function QuickCheck({challenge}:{challenge:Challenge}) {
    const {prompt,answer,alternative,why}=challenge;
    const [choice,setChoice]=useState<string>();
    const [reverse]=useState(()=>Math.random()<0.5);
    const tape=challenge.visual==='count-dots';
    const options=tape || reverse ? [alternative,answer] : [answer,alternative];
    return <section className="rg-check" aria-label="随堂小实验">
        <small>想一想 · 教学练习</small>
        {challenge.bridge && <p>{challenge.bridge}</p>}
        {tape && <DotTape key={choice} running={!!choice}/>}
        <h2>{prompt}</h2>
        <div className="rg-choices">{options.map((value,i)=>
            <button type="button" key={value} aria-pressed={value===choice}
                onClick={()=>setChoice(value)}>
                <b>{i===0?'A':'B'}</b>{value}
            </button>)}</div>
        <div role="status" aria-live="polite">{choice && <>
            <strong>{tape ? (choice===answer?'答对了！机器不用数点。':'选 B 就能完成加一。看看箭头是怎么走的。') :
                (choice===answer?'答对了！':'正确答案是 ')+answer}</strong>
            <p>{why}</p>
            <button type="button" onClick={()=>setChoice(undefined)}>重试</button>
        </>}</div>
    </section>;
}
