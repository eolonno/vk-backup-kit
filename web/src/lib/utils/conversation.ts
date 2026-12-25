import type { ChatKind, Message } from '#lib/types/api.ts';
import { isNotice } from './text.ts';

const WINDOW_SECONDS = 5 * 60;

export interface MessageRowModel {
    message: Message;
    /** Set on the first message of a day. */
    day: string | null;
    /** First and last of a group: same sender, at most five minutes apart. */
    first: boolean;
    last: boolean;
    /** Name and avatar are only useful where several people write. */
    withAuthor: boolean;
    /** Such as "Anna Example left the chat". */
    notice: boolean;
}

const noticeIn = (message: Message, kind: ChatKind) =>
    kind === 'group' && !message.attachments.length && isNotice(message.sender, message.text);

function together(a: Message | undefined, b: Message | undefined, kind: ChatKind): boolean {
    return (
        !!a &&
        !!b &&
        !noticeIn(a, kind) &&
        !noticeIn(b, kind) &&
        a.own === b.own &&
        a.senderId === b.senderId &&
        // Without an id, others are known only by their name.
        (a.senderId !== null || a.own || a.sender === b.sender) &&
        a.date === b.date &&
        Math.abs(b.ts - a.ts) <= WINDOW_SECONDS
    );
}

export function toRows(messages: readonly Message[], kind: ChatKind): MessageRowModel[] {
    return messages.map((message, i) => {
        const previous = messages[i - 1];
        return {
            message,
            day: message.date && message.date !== previous?.date ? message.date : null,
            first: !together(previous, message, kind),
            last: !together(message, messages[i + 1], kind),
            withAuthor: kind === 'group' && !message.own,
            notice: noticeIn(message, kind),
        };
    });
}
