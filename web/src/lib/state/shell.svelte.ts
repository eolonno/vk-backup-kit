import type { ChatKind } from '#lib/types/api.ts';

const KEY = 'vkbackup.sidebar';

class Shell {
    /** The drawer on small screens. */
    drawer = $state(false);
    /** The column on large screens. */
    collapsed = $state(false);
    palette = $state(false);
    /** Filter of the chat list. Kept here so that it survives closing the drawer. */
    filter = $state('');
    kind = $state<ChatKind | 'all'>('all');

    restore(): void {
        try {
            this.collapsed = localStorage.getItem(KEY) === 'collapsed';
        } catch {
            // Storage is off: start with the sidebar.
        }
    }

    toggle(): void {
        if (matchMedia('(min-width: 64rem)').matches) {
            this.collapsed = !this.collapsed;
            try {
                localStorage.setItem(KEY, this.collapsed ? 'collapsed' : 'open');
            } catch {
                // Not remembered.
            }
        } else this.drawer = !this.drawer;
    }
}

export const shell = new Shell();
