import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, mkdirSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const out = join(root, 'demo-dist');
const events = JSON.parse(readFileSync(new URL('./demo-events.json', import.meta.url), 'utf8'));
const hash = bytes => createHash('sha256').update(bytes).digest('hex');
const digest = data => hash(JSON.stringify(data));
const sourceRows = events.map(({id, title, date, fact}) => ({
    id, title: '模拟记录 · ' + title, kind: 'curated', version: 'demo-1',
    publisher: '萤港小组（虚构）', category: '教学示例', topics: ['潮声'], excerpt: fact,
    url: null, canonical_url: null, host: '', archive: '原创示例', storage: 'link_only',
    access: { state: 'unobserved', at: null, note: '虚构资料，无外部链接。', last_success: null },
    dates: [{ value: date, start: date, end: date, precision: 'day', role: 'document' }],
    atlas_links: [{ path: '/history?milestone=' + id, title, group: '历史', revision: null }],
}));
const sourceVersion = digest(sourceRows);
const history = {
    updated_on: '2024-09-05', range: {start: 2022, end: 2024},
    phases: [{id:'demo', start:2022, end:2024, range:'2022—2024', title:'潮声实验（虚构）',
        description:'从研究问题到试用产品', color:'#976332'}],
    items: events.map(({id, title, date, fact, lesson}, index) => ({
        milestone_id:id, title, short_label:title, time:{value:date, precision:'day', basis:'教学示例'},
        fact, significance:lesson, phase:'demo', category:'深度学习和模型架构', regions:['萤港'],
        participants:[{name:'萤港小组（虚构）',role:'研究团队'}], sources:[], reviews:[],
        related:index ? [{id:events[index-1].id,kind:'editorial',basis:'上一阶段'}] : [],
        fact_status:'research_pending', editorial_status:'research_pending', juya_event_id:null,
        curation:{level:'featured',reason:lesson,impact:lesson}, content_version:1,
    })),
};
const payloads = {
    start: { history, presentation: {series:[], products:[], stars:{
        history:Object.fromEntries(events.map(e => [e.id,e.lesson])), model:{}, product:{}, technology:{},
    }}},
    sources:{index_version:'demo', index_revision:sourceVersion, view:'published_source_index', items:sourceRows},
    models:{}, products:{}, technology:{}, research:{}, search:{}, 'model-fields':{},
};
const version = digest(payloads);
const files = {}, shards = {};
function record(path) {
    const bytes = readFileSync(join(out,path));
    files[path] = {sha256:hash(bytes),bytes:bytes.length};
}
if (!readFileSync(join(out,'LICENSES.txt'),'utf8').trim()) throw Error('Missing license bundle');
const html = join(out,'index.html');
writeFileSync(html,readFileSync(html,'utf8').replace('<body>', '<body><aside class="notice">虚构教学示例 · <a href="#/history">浏览潮声实验时间轴</a> · <a href="#/sources">查看模拟资料</a></aside>'));
writeFileSync(join(out,'CONTENT-ATTRIBUTIONS.txt'),'潮声实验为原创虚构示例，按 MIT 许可提供。');
for (const name of ['index.html','CONTENT-ATTRIBUTIONS.txt','NOTICE-ECHARTS.txt','LICENSES.txt']) record(name);
for (const name of readdirSync(join(out,'assets'))) record('assets/' + name);
mkdirSync(join(out,'data',version),{recursive:true});
for (const [key,data] of Object.entries(payloads)) {
    const path = shards[key] = 'data/'+version+'/'+key+'.json';
    writeFileSync(join(out,path), JSON.stringify({key,version,source_version:sourceVersion,data}));
    record(path);
}
writeFileSync(join(out,'manifest.json'),JSON.stringify({
    contract:'juya-public-static-v1',state:'simulation',release_id:digest(files),
    content_version:version,source_index_version:sourceVersion,generated_at:new Date().toISOString(),files,shards,
},null,2));
