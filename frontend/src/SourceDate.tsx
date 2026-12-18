export const precisionLabels: Record<string, string> = {
    day: '日精度', month: '月精度', year: '年精度', instant: '时点',
    upper_bound: '观察日期', unknown: '日期未明确',
};

export const linkOnly = '仅链接';
export type DisplayDate = { value?: string | null; precision: string; label?: string; role?: string };

export function SourceDate({ date }: { date?: DisplayDate | null }) {
    const role = date?.label ?? date?.role;
    if (!date?.value || date.precision === 'unknown') return <span>{role ?? precisionLabels.unknown}</span>;
    if (date.precision === 'upper_bound') {
        return <span>截至 <time dateTime={date.value}>{date.value.slice(0, 10)}</time> 已观察{role && <small> · {role}</small>}</span>;
    }
    const value = date.precision === 'instant' ? date.value.slice(0, 10) : date.value;
    return <span><time dateTime={date.value} title={date.precision === 'instant' ? date.value : undefined}>{value}</time>{' '}
        <small>{role ?? precisionLabels[date.precision]}</small></span>;
}
