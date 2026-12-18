import { useEffect, useState } from 'react';

const viewStates = new Map<string, unknown>();

// Keep temporary controls within this browser session and preserve shareable filters in the URL.
export function useAtlasViewState<T>(key: string, initial: T) {
    const [value, setValue] = useState(() => (viewStates.get(key) as T | undefined) ?? initial);
    useEffect(() => { viewStates.set(key, value); }, [key, value]);
    return [value, setValue] as const;
}
