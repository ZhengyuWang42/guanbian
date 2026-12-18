import { useState } from 'react';
import { type ModelOrganization } from './atlas-data';

export function ModelOrganizations({ organizations, selected, onChange, title = '模型研发机构' }: {
    organizations: ModelOrganization[]; selected: string[]; onChange: (names: string[]) => void;
    title?: string;
}) {
    const [query, setQuery] = useState('');
    const [region, setRegion] = useState('');
    const [type, setType] = useState('');
    const terms = query.trim().toLowerCase().split(/\s+/);
    const regions = [...new Set(organizations.map(row => row.region))];
    const types = [...new Set(organizations.map(row => row.type))];
    const visible = organizations.filter(row =>
        (!region || row.region === region) && (!type || row.type === type) &&
        terms.every(term => [row.name, row.id, ...row.aliases].join(' ').toLowerCase().includes(term)));
    return <fieldset className="atlas-model-organizations">
        <legend>{title}</legend>
        <div className="atlas-filterbar" role="group" aria-label="机构范围">
            <button type="button" aria-pressed={!selected.length} onClick={() => onChange([])}>全部机构</button>
            <button type="button" onClick={() => onChange(organizations.filter(row => row.first_cohort).map(row => row.name))}>
                原七机构
            </button>
            <button type="button" onClick={() => onChange(organizations.filter(row => row.priority).map(row => row.name))}>
                重点研究机构
            </button>
        </div>
        <details className="atlas-track-controls">
            <summary>搜索与多选机构 · {selected.length ? `已选 ${selected.length} 家` : `全部 ${organizations.length} 家`}</summary>
            <div className="atlas-filterbar">
                <label>搜索机构<input type="search" value={query} placeholder="名称或别名" onChange={event => setQuery(event.target.value)} /></label>
                <label>地区<select value={region} onChange={event => setRegion(event.target.value)}>
                    <option value="">全部地区</option>{regions.map(value => <option key={value}>{value}</option>)}
                </select></label>
                <label>机构类型<select value={type} onChange={event => setType(event.target.value)}>
                    <option value="">全部类型</option>{types.map(value => <option key={value}>{value}</option>)}
                </select></label>
            </div>
            <div className="atlas-org-options">
                {visible.map(row => <div key={row.id}>
                    <label><input type="checkbox" checked={selected.includes(row.name)}
                        onChange={() => onChange(selected.includes(row.name) ?
                            selected.filter(name => name !== row.name) : [...selected, row.name])} />{row.name}</label>
                    <small>{row.region} · {row.type}</small>
                    {row.homepage && <a href={row.homepage} target="_blank" rel="noreferrer">官方网站</a>}
                    {row.model_sources?.[0] && <a href={row.model_sources[0]} target="_blank" rel="noreferrer">模型资料</a>}
                </div>)}
            </div>
            {!visible.length && <p>没有匹配机构。</p>}
        </details>
    </fieldset>;
}
