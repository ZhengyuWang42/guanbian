import type { ReactNode } from 'react';
import { safeSourceUrl } from './AtlasDetail';

export function BibliographyLink({ url, accessStatus, children }: {
    url: string; accessStatus?: string; children: ReactNode;
}) {
    const href = accessStatus === 'withdrawn' ? undefined : safeSourceUrl(url);
    return href ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>;
}
