import { StorageUsedView } from 'recipes-web'

export const Used = () => <StorageUsedView used={{ used_bytes: 312_000_000, limit_bytes: 1_000_000_000, warn: false }} />
export const Warning = () => <StorageUsedView used={{ used_bytes: 860_000_000, limit_bytes: 1_000_000_000, warn: true }} />
export const Unavailable = () => <StorageUsedView error="Network error" />
