/** Shapes of the JSON API (`/api/v1`). Shared by the server and the browser. */

export const CHAT_KINDS = ['dm', 'self', 'group', 'community'] as const;
export type ChatKind = (typeof CHAT_KINDS)[number];

export const CATEGORIES = [
    'photo',
    'video',
    'doc',
    'voice',
    'audio',
    'sticker',
    'wall',
    'link',
    'forward',
    'call',
    'gift',
    'poll',
    'other',
] as const;
export type Category = (typeof CATEGORIES)[number];

export const STATUSES = [
    'verified',
    'spooled',
    'retryable',
    'not_found_or_denied',
    'auth_required',
    'external',
    'unsupported',
    'not_a_file',
    'excluded',
    'placeholder',
    'pending',
] as const;
export type Status = (typeof STATUSES)[number];

export const MEDIA_KINDS = ['photo', 'video', 'audio', 'other'] as const;
export type MediaKind = (typeof MEDIA_KINDS)[number];

/** Why an attachment has no file. The texts are in `#lib/i18n`. */
export type Reason =
    | 'pending'
    | 'no_details'
    | 'not_in_export'
    | 'removed_from_backup'
    | 'too_large'
    | 'private_album'
    | 'deleted'
    | 'private_profile'
    | 'denied'
    | 'gone_or_denied'
    | 'spooled'
    | 'retryable'
    | 'auth_required'
    | 'external'
    | 'unsupported'
    | 'not_a_file';

export interface ChatPreview {
    text: string;
    own: boolean;
    /** Something that happened in the chat, rather than something that was written. */
    notice: boolean;
    /** Null in one-to-one chats, where the name would only repeat the title. */
    sender: string | null;
    /** The kind of the first attachment, for messages without text. */
    category: Category | null;
}

export interface Chat {
    id: number;
    title: string;
    kind: ChatKind;
    messages: number;
    /** Attachments with a stored file. */
    media: number;
    /** Unix time; 0 if there are no dated messages. */
    lastTs: number;
    /** `YYYY-MM-DD` in the configured time zone. */
    firstDate: string | null;
    lastDate: string | null;
    preview: ChatPreview | null;
}

export interface MediaFile {
    sha256: string;
    kind: MediaKind;
    size: number;
    ext: string;
    /** Name offered for downloads. */
    name: string;
    /** Of photos, if known. */
    width: number | null;
    height: number | null;
}

export interface Attachment {
    id: number;
    type: string;
    category: Category;
    status: Status;
    /** Page on VK or elsewhere. Never a signed file link. */
    link: string | null;
    file: MediaFile | null;
    reason: Reason | null;
}

export interface MessageHead {
    id: string;
    senderId: number | null;
    sender: string | null;
    own: boolean;
    ts: number;
    /** `YYYY-MM-DD` and `HH:MM` in the configured time zone. */
    date: string | null;
    time: string;
}

export interface Message extends MessageHead {
    text: string;
    attachments: Attachment[];
}

export interface MessagePage {
    messages: Message[];
    older: boolean;
    newer: boolean;
    /** The message to scroll to, for `around` and `date`. */
    target: string | null;
}

export interface MediaItem extends Attachment {
    file: MediaFile;
    message: MessageHead;
}

export interface MediaPage {
    /** Newest first. */
    items: MediaItem[];
    newer: boolean;
    older: boolean;
}

export interface SnippetPart {
    text: string;
    match: boolean;
}

export interface SearchHit {
    chat: { id: number; title: string; kind: ChatKind };
    message: MessageHead;
    snippet: SnippetPart[];
}

export interface SearchPage {
    hits: SearchHit[];
    total: number;
    /** Chats with the most matches. Only on the first page. */
    chats: { id: number; title: string; kind: ChatKind; count: number }[];
    next: string | null;
}

export interface Participant {
    id: number | null;
    name: string;
    own: boolean;
    messages: number;
}

export const PEOPLE_KINDS = ['all', 'friends', 'requests', 'communities'] as const;
export type PeopleKind = (typeof PEOPLE_KINDS)[number];

/** A person or a community. */
export interface Person {
    /** Negative for communities. */
    id: number;
    name: string;
    /** In all chats. */
    messages: number;
    lastDate: string | null;
    friend: boolean;
}

export interface PeoplePage {
    people: Person[];
    total: number;
    page: number;
    pages: number;
}

/** `current`: the newest archive still has it. */
export interface PersonNote {
    /** Null if the texts were left out of the catalog. */
    text: string | null;
    date: string | null;
    current: boolean;
}

export interface PersonProfile {
    id: number;
    name: string;
    otherNames: string[];
    messages: number;
    firstDate: string | null;
    lastDate: string | null;
    /** Null if they were never in the list of friends. */
    friend: { current: boolean; since: string | null } | null;
    /** There is a friend request in the newest archive. */
    request: boolean;
    subscribed: boolean;
    /** Page on VK. */
    link: string;
    /** `messages`: only those of this person. */
    chats: { id: number; title: string; kind: ChatKind; messages: number }[];
    /** Newest first. */
    gifts: PersonNote[];
    comments: PersonNote[];
}

/** Sections of the archive next to the chats, in the order of the page. */
export const SECTIONS = [
    'profile',
    'names',
    'friends',
    'requests',
    'subscriptions',
    'idols',
    'gifts',
    'photos',
    'photo_comments',
    'videos',
    'stories',
    'wall',
    'comments',
    'likes',
    'bookmarks',
    'documents',
    'music',
    'apps',
] as const;
export type SectionId = (typeof SECTIONS)[number];

export interface ArchiveOverview {
    /** Only those with entries. `old`: how many the newest archive no longer has. */
    sections: { id: SectionId; entries: number; old: number }[];
    /** Files of the newest archive that are not chats, by what happened to them. */
    files: Record<string, number>;
    /** Names of files that could not be read or are not known. */
    unread: string[];
}

export interface ArchiveEntry {
    id: number;
    title: string;
    /** Null if the texts were left out of the catalog. */
    text: string | null;
    extra: string;
    album: string;
    /** Only a web page, never another kind of link. */
    link: string | null;
    /** If there is a page about them here. */
    person: number | null;
    date: string | null;
    attachments: { title: string; link: string | null }[];
    /** The newest archive still has it. */
    current: boolean;
    /** Contact data: there is only a title. */
    hidden: boolean;
    /** Hash of the stored picture, for the media and thumbnail addresses. */
    picture: string | null;
}

export interface ArchivePage {
    entries: ArchiveEntry[];
    total: number;
    page: number;
    pages: number;
    /** How many entries of the section the newest archive no longer has. */
    old: number;
    /** Pictures that no download has asked for yet, of the entries in `total`. */
    pending: number;
    /** Albums, or kinds of likes and bookmarks, of all current or all old entries. */
    groups: { id: string; title: string; entries: number }[];
}

export interface AppInfo {
    version: string;
    /** False if the export was indexed without message texts. */
    hasText: boolean;
    timezone: string;
}

export interface ApiError {
    error: string;
    /** Only for refused settings: the key, or the reason in English. */
    detail?: string;
    requestId?: string;
}

/** `importing`: the first import into it has not finished. */
export type CatalogState = 'ready' | 'missing' | 'importing' | 'broken';

export interface WorkerStatus {
    /** `silent`: it has not reported for a while. */
    state:
        'waiting' | 'copying' | 'importing' | 'restoring' | 'idle' | 'failed' | 'busy' | 'silent';
    /** From 0 to 1, if known. */
    progress: number | null;
    /** Only another file helps. Other failures are tried again by the worker. */
    badArchive: boolean;
    /** The user stopped the import, so it does not begin again by itself. */
    stopped: boolean;
}

export const JOB_ACTIONS = ['import', 'fetch', 'retry', 'verify', 'metadata'] as const;
export type JobAction = (typeof JOB_ACTIONS)[number];

export interface BackupStatus {
    version: string;
    /** As in the status file of the worker, for example `idle`, `fetching` or `failed`. */
    state: string;
    /** `archive`, `stopped`, or something that the worker tries again. */
    error: string | null;
    startedAt: string | null;
    progress: { done: number; total: number } | null;
    job: { id: number; action: string } | null;
    /** `done`, `errors`, `paused`, `stopped`, `failed` or `nothing`. */
    lastJob: { id: number; action: string; result: string; finishedAt: string } | null;
    /** Since the worker started, also those without a job. Null if the worker is older. */
    imports: number | null;
}

export interface BackupRun {
    command: string;
    startedAt: string;
    finishedAt: string | null;
    result: string;
}

/** Files to request from VK, and about how long the pauses between them take. */
export interface BackupPlan {
    files: number;
    seconds: number;
}

/** Jobs that the worker can start by itself. */
export const PLANNED_ACTIONS = ['retry', 'verify'] as const;
export type PlannedAction = (typeof PLANNED_ACTIONS)[number];

export interface ScheduleRule {
    every: 'day' | 'week' | 'month';
    /** 1 is Monday or the first of the month. Not used for `day`. */
    on?: number;
    /** `03:00`, in the time zone of the schedule. */
    time: string;
}
export type ScheduleRules = Partial<Record<PlannedAction, ScheduleRule>>;

export interface BackupSchedule {
    schedule: ScheduleRules;
    /** When each job starts next, as ISO text. */
    next: Partial<Record<PlannedAction, string>>;
    timezone: string;
    /** Goes back with a change, so that nothing newer is overwritten. Older workers have none. */
    version?: string;
}

export type SettingValue = string | number | boolean | (string | number)[] | null;

export interface Setting {
    /** Such as `fetch.interval_s`. */
    key: string;
    /** Null if it is not set or hidden. */
    value: SettingValue;
    source: 'default' | 'file' | 'environment';
    /** The environment variable that sets it. It wins over the file. */
    variable: string | null;
    /** It may contain a password, so there is no value. */
    hidden: boolean;
    /** Others can only be changed in the file itself. */
    editable: boolean;
}

export interface SettingsInfo {
    settings: Setting[];
    /** `vkbackup.toml` with `#:hidden 1` for lines that may contain a password. Null if unsure. */
    text: string | null;
    /** Goes back with a change, so that nothing newer is overwritten. */
    version: string;
    /** Whether the worker can probably write the file. */
    writable: boolean;
}

export interface BackupInfo {
    /** Whether jobs can be started here. */
    access: 'ready' | 'no_worker';
    /** Null unless `access` is `ready`. */
    status: BackupStatus | null;
}

export interface SetupInfo {
    catalog: CatalogState;
    /** Null if the site runs without a worker. */
    worker: WorkerStatus | null;
}
