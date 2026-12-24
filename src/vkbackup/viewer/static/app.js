"use strict";

// All content from the backup is inserted as text nodes or checked attributes. Never build HTML
// from strings here.

const $ = (id) => document.getElementById(id);
const main = $("main");

// Lucide icons, see licenses.txt
const ICONS = {
    back: ["m15 18-6-6 6-6"],
    next: ["m9 18 6-6-6-6"],
    close: ["M18 6 6 18", "m6 6 12 12"],
    search: ["m21 21-4.34-4.34", "M3 11a8 8 0 1 0 16 0 8 8 0 1 0-16 0"],
    download: ["M12 15V3", "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4", "m7 10 5 5 5-5"],
    message: [
        "M22 17a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 21.286V5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2z",
    ],
    play: ["M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z"],
    pause: [
        "M15 3h3a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1h-3a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z",
        "M6 3h3a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z",
    ],
    clip: [
        "m16 6-8.414 8.586a2 2 0 0 0 2.829 2.829l8.414-8.586a4 4 0 1 0-5.657-5.657l-8.379 8.551a6 6 0 1 0 8.485 8.485l8.379-8.551",
    ],
};
const KINDS = {
    dm: "Direct messages",
    self: "Saved Messages",
    group: "Groups",
    community: "Communities",
};
const KIND = {
    dm: "Direct message",
    self: "Saved Messages",
    group: "Group chat",
    community: "Community",
};
const STATUSES = {
    verified: "Stored",
    pending: "Not downloaded yet",
    spooled: "Waiting for upload",
    retryable: "Temporary error",
    not_found_or_denied: "Deleted or not accessible",
    auth_required: "Needs a login",
    external: "Hosted outside VK",
    unsupported: "No file to download",
    not_a_file: "Empty or damaged",
    excluded: "Left out of the backup",
    placeholder: "Not in the export",
};
const MAX_MESSAGES = 600; // in the page at once; older or newer ones are loaded again
const GROUP_MINUTES = 5; // messages of one sender this close together form a group
const NEAR = 900; // pixels from the edge at which more is loaded

let chats = [];
let hasText = true;
let kindFilter = "";
let view = null; // the current page; replies for an earlier one are dropped

// -- helpers ---------------------------------------------------------------------------

/** el("a.name", {href: "x"}, "text", otherElement) */
function el(spec, props = {}, ...children) {
    const [tag, ...classes] = spec.split(".");
    const node = document.createElement(tag);
    node.className = classes.join(" ");
    for (const [key, value] of Object.entries(props)) {
        if (key in node) node[key] = value;
        else node.setAttribute(key, value);
    }
    node.append(...children.filter((child) => child !== null && child !== undefined));
    return node;
}

async function api(path, params = {}) {
    const query = new URLSearchParams(
        Object.entries(params).filter(([, value]) => value !== null && value !== undefined),
    );
    const response = await fetch(`api/${path}?${query}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.statusText);
    return data;
}

function icon(name) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("class", "icon");
    svg.setAttribute("aria-hidden", "true");
    for (const d of ICONS[name]) {
        const path = document.createElementNS(svg.namespaceURI, "path");
        path.setAttribute("d", d);
        svg.append(path);
    }
    return svg;
}

const HUES = [12, 40, 70, 110, 150, 185, 220, 255, 295, 335];

/** Initials on a color that stays the same for a chat or person, as in the web app. */
function avatar(id, name) {
    const words = name.match(/[\p{L}\p{N}]+/gu) ?? [];
    const letters = words.slice(0, 2).map((word) => [...word][0].toUpperCase());
    const node = el("span.avatar", { ariaHidden: "true" }, letters.join("") || "#");
    let mixed = Math.imul(Math.abs(id) | 0, 2654435761);
    mixed = Math.imul(mixed ^ (mixed >>> 15), 2246822519);
    node.style.setProperty("--hue", HUES[((mixed ^ (mixed >>> 13)) >>> 0) % HUES.length]);
    return node;
}

const number = (value) => value.toLocaleString();

function bytes(value) {
    const units = ["B", "KB", "MB", "GB", "TB"];
    let unit = 0;
    while (value >= 1000 && unit < units.length - 1) {
        value /= 1000;
        unit += 1;
    }
    return `${value.toLocaleString(undefined, { maximumFractionDigits: unit ? 1 : 0 })} ${units[unit]}`;
}

/** A day or month from the server, which has already applied the time zone; UTC keeps it. */
function dateText(day, options) {
    if (!day) return "Unknown date";
    return new Date(`${day}T00:00:00Z`).toLocaleDateString(undefined, {
        timeZone: "UTC",
        ...options,
    });
}

const longDate = (day) => dateText(day, { day: "numeric", month: "long", year: "numeric" });
const shortDate = (day) => dateText(day, { day: "numeric", month: "short", year: "numeric" });

const chatLink = (chat, message) =>
    `#/chat/${chat}${message ? `/${encodeURIComponent(message)}` : ""}`;

function external(url, text) {
    return el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text);
}

/** Text with clickable web addresses. */
function linkified(text) {
    const out = [];
    let end = 0;
    for (const match of text.matchAll(/https?:\/\/[^\s<>"]+[^\s<>".,;:!?)\]]/g)) {
        out.push(text.slice(end, match.index), external(match[0], match[0]));
        end = match.index + match[0].length;
    }
    out.push(text.slice(end));
    return out;
}

/** Our own notes: `commands` in backticks become <code>. */
function note(text) {
    return text.split("`").map((part, i) => (i % 2 ? el("code", {}, part) : part));
}

/** The header of a page. `lead` is an avatar, `detail` a second line. */
function bar(title, { lead, detail, tools = [] } = {}) {
    return el(
        "header.bar",
        {},
        el("a.back.tool", { href: "#/", ariaLabel: "Back to the chats" }, icon("back")),
        lead,
        el("div.heading", {}, el("h1", { title }, title), detail ? el("p", {}, detail) : null),
        el("div.tools", {}, ...tools),
    );
}

function tab(text, href, active) {
    const link = el("a.tab", { href }, text);
    if (active) link.setAttribute("aria-current", "page");
    return link;
}

function chatBar(chat, page, ...tools) {
    return bar(chat.title, {
        lead: avatar(chat.id, chat.title),
        detail: `${KIND[chat.kind] || chat.kind} · ${number(chat.messages)} messages`,
        tools: [
            tab("Messages", chatLink(chat.id), page === "messages"),
            tab("Media", `#/media/${chat.id}`, page === "media"),
            ...tools,
        ],
    });
}

function show(title, ...nodes) {
    document.title = title ? `${title} · VK backup` : "VK backup";
    main.replaceChildren(...nodes);
}

/** Runs a loader; errors end up on the page. Results of a page that was left are ignored. */
async function guarded(current, work) {
    try {
        await work();
    } catch (error) {
        if (view === current) {
            main.append(el("p.notice", { role: "alert" }, `Could not load: ${error.message}`));
        }
    }
}

// -- sidebar ---------------------------------------------------------------------------

function renderChats() {
    const title = $("chat-filter").value.trim().toLowerCase();
    const found = chats.filter(
        (chat) =>
            (!kindFilter || chat.kind === kindFilter) && chat.title.toLowerCase().includes(title),
    );
    $("chats").replaceChildren(
        ...found.map((chat) =>
            el(
                chat.id === view?.chat ? "a.chat.current" : "a.chat",
                { href: chatLink(chat.id), title: chat.title },
                avatar(chat.id, chat.title),
                el(
                    "div.about",
                    {},
                    el(
                        "div.line",
                        {},
                        el("span.title", {}, chat.title),
                        el("span.when", {}, chat.last_date ? shortDate(chat.last_date) : ""),
                    ),
                    el(
                        "div.muted",
                        {},
                        `${number(chat.messages)} messages · ${number(chat.media)} media`,
                    ),
                ),
            ),
        ),
    );
    if (!found.length) $("chats").append(el("p.empty", {}, "No chats"));
}

// -- attachments -----------------------------------------------------------------------

function fileLink(item) {
    const { file } = item;
    return el(
        "a.file",
        { href: file.url, download: file.name, title: file.name },
        el("span.ext", {}, file.ext.slice(0, 5)),
        el(
            "span.about",
            {},
            el("span.title", {}, file.name),
            el("span.size.figures", {}, bytes(file.size)),
        ),
        icon("download"),
    );
}

function tile(item, chat, message) {
    const { file } = item;
    const button = el("button.tile", {
        type: "button",
        title: `${message.sender || ""} ${message.date || ""} ${message.time}`.trim(),
    });
    if (file.thumb) {
        const image = el("img", { alt: "Photo", loading: "lazy" });
        image.addEventListener("load", () => {
            const ratio = image.naturalWidth / image.naturalHeight;
            button.style.setProperty("--ratio", Math.min(2.6, Math.max(0.5, ratio)));
        });
        image.addEventListener("error", () => {
            const pictures = button.closest(".album");
            if (!pictures) return button.replaceWith(fileLink(item));
            button.remove();
            pictures.after(fileLink(item));
        });
        image.src = file.thumb;
        button.append(image);
    } else {
        button.ariaLabel = "Video";
        button.append(
            el("span.play", {}, icon("play")),
            el("span.caption.figures", {}, bytes(file.size)),
        );
    }
    button.addEventListener("click", () => openLightbox(chat, { ...item, message }));
    return button;
}

/** Photos and videos of a message, two or three in a row. */
function album(items, chat, message) {
    const tiles = items.map((item) => tile(item, chat, message));
    if (tiles.length === 1) return el("div.album.single", {}, ...tiles);
    const node = el("div.album");
    while (tiles.length) {
        const three = tiles.length === 3 || tiles.length > 4;
        node.append(
            el(three ? "div.strip.three" : "div.strip", {}, ...tiles.splice(0, three ? 3 : 2)),
        );
    }
    return node;
}

function clock(seconds) {
    if (!Number.isFinite(seconds)) return "-:--";
    const s = Math.round(seconds);
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** The player of the browser with our own controls. */
function voice(item) {
    const audio = el("audio", { preload: "none" });
    const toggle = el("button.toggle", { type: "button", ariaLabel: "Play" }, icon("play"));
    const seek = el("input", {
        type: "range",
        min: 0,
        max: 100,
        step: 0.5,
        value: 0,
        disabled: true,
        ariaLabel: "Position",
    });
    const time = el("span.figures", {}, "-:--");
    const node = el("div.voice", {}, audio, toggle, el("div.track", {}, seek, time));

    function update() {
        const known = Number.isFinite(audio.duration) && audio.duration > 0;
        seek.disabled = !known;
        seek.value = known ? (audio.currentTime / audio.duration) * 100 : 0;
        seek.style.setProperty("--done", `${seek.value}%`);
        time.textContent = clock(audio.currentTime || audio.duration);
    }
    function showState() {
        toggle.replaceChildren(icon(audio.paused ? "play" : "pause"));
        toggle.ariaLabel = audio.paused ? "Play" : "Pause";
    }
    for (const event of ["timeupdate", "durationchange", "ended"]) {
        audio.addEventListener(event, update);
    }
    for (const event of ["play", "pause"]) audio.addEventListener(event, showState);
    audio.addEventListener("error", () => node.replaceWith(fileLink(item)));
    toggle.addEventListener("click", () => {
        if (audio.paused)
            audio.play().catch(() => {}); // the error event replaces the player
        else audio.pause();
    });
    seek.addEventListener("input", () => {
        audio.currentTime = (seek.value / 100) * audio.duration;
    });
    audio.src = item.file.url;
    return node;
}

/** What was attached; the reason why it is not here opens below. */
function missing(item) {
    const status = item.status === "placeholder" ? "" : STATUSES[item.status] || item.status;
    return el(
        "details.missing",
        {},
        el(
            "summary",
            {},
            icon("clip"),
            `${item.type || item.category}${status ? `: ${status.toLowerCase()}` : ""}`,
        ),
        el(
            "p",
            {},
            ...note(item.reason || "No details in the catalog"),
            item.link ? external(item.link, "Open the original page") : null,
        ),
    );
}

function attachment(item) {
    if (!item.file) return missing(item);
    return item.file.kind === "audio" ? voice(item) : fileLink(item);
}

// -- chat ------------------------------------------------------------------------------

const isPicture = ({ file }) => file?.kind === "photo" || file?.kind === "video";
const hasSenders = (chat) => ["group", "community"].includes(chat.kind);

function messageNode(message, chat) {
    const sender = message.sender || "Unknown";
    const pictures = message.attachments.filter(isPicture);
    const others = message.attachments.filter((item) => !isPicture(item));
    const named = hasSenders(chat) && !message.own;
    const empty = !message.text && !message.attachments.length;
    // VK writes notices such as "Anna Example left the chat" like any message.
    const event =
        chat.kind === "group" &&
        !message.attachments.length &&
        sender.includes(" ") &&
        message.text?.startsWith(`${sender} `);
    return el(
        `article.message${message.own ? ".own" : ""}${event ? ".event" : ""}`,
        {},
        el("div.day", {}, longDate(message.date)),
        el(
            "div.row",
            {},
            named ? avatar(message.sender_id ?? 0, sender) : null,
            el(
                "div.bubble",
                {},
                named ? el("div.sender", {}, sender) : null,
                pictures.length ? album(pictures, chat.id, message) : null,
                message.text || others.length || empty
                    ? el(
                          "div.body",
                          {},
                          message.text ? el("div.text", {}, ...linkified(message.text)) : null,
                          empty
                              ? el(
                                    "div.no-text",
                                    {},
                                    hasText ? "No text in the export" : "Text is not indexed",
                                )
                              : null,
                          ...others.map(attachment),
                      )
                    : null,
            ),
            el(
                "div.time.figures",
                {},
                el(
                    "a",
                    {
                        href: chatLink(chat.id, message.id),
                        title: `${longDate(message.date)}, ${message.time}`,
                    },
                    message.time,
                ),
            ),
        ),
    );
}

const minutes = ({ time }) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3));

/** Whether two messages in a row belong to one group. */
function together(a, b) {
    return (
        a !== undefined &&
        b !== undefined &&
        a.date === b.date &&
        a.own === b.own &&
        a.sender_id === b.sender_id &&
        a.sender === b.sender &&
        Math.abs(minutes(b) - minutes(a)) <= GROUP_MINUTES
    );
}

function openChat(current, id, messageId) {
    const chat = chats.find((c) => c.id === id);
    if (!chat) {
        show("", bar("No such chat"));
        return;
    }
    current.chat = id;
    const list = el("div.scroll", { tabIndex: 0 });
    const day = el("input", { type: "date", ariaLabel: "Go to a date" });
    if (chat.last_date) day.max = chat.last_date;
    show(
        chat.title,
        chatBar(
            chat,
            "messages",
            day,
            el(
                "a.tool",
                { href: `#/search//${id}`, ariaLabel: "Search in this chat", title: "Search" },
                icon("search"),
            ),
        ),
        hasText
            ? ""
            : el(
                  "p.notice",
                  {},
                  ...note("The catalog has no message texts. Run `vkbackup index` to add them."),
              ),
        list,
    );

    let items = []; // {message, node}, oldest first
    let older = false;
    let newer = false;
    let busy = false;
    let generation = 0; // raised when the list is replaced

    // Day, avatar and sender are part of each message and only hidden, so that adding messages
    // never moves a node: moving would stop a playing recording.
    function decorate(from, to) {
        for (let i = Math.max(0, from); i <= Math.min(to, items.length - 1); i += 1) {
            const { message, node } = items[i];
            const previous = items[i - 1]?.message;
            node.querySelector(".day").hidden =
                previous !== undefined && previous.date === message.date;
            node.classList.toggle("first", !together(previous, message));
            node.classList.toggle("last", !together(message, items[i + 1]?.message));
        }
    }

    const wrap = (messages) =>
        messages.map((message) => ({ message, node: messageNode(message, chat) }));

    function drop(removed) {
        for (const { node } of removed) node.remove();
    }

    /** Changes above the visible part must not move it. */
    function keepPosition(change) {
        const before = list.scrollHeight;
        const top = list.scrollTop;
        change();
        list.scrollTop = top + list.scrollHeight - before;
    }

    async function more(direction) {
        const mine = generation;
        const edge = direction === "before" ? items[0] : items[items.length - 1];
        const page = await api(`chats/${id}/messages`, { [direction]: edge.message.id });
        if (view !== current || mine !== generation) return;
        const added = wrap(page.messages);
        if (direction === "before") {
            older = page.older;
            keepPosition(() => {
                list.prepend(...added.map((item) => item.node));
                items = [...added, ...items];
                decorate(0, added.length);
            });
            if (items.length > MAX_MESSAGES) {
                drop(items.splice(MAX_MESSAGES));
                decorate(items.length - 1, items.length - 1);
                newer = true;
            }
        } else {
            newer = page.newer;
            list.append(...added.map((item) => item.node));
            items.push(...added);
            decorate(items.length - added.length - 1, items.length);
            if (items.length > MAX_MESSAGES) {
                keepPosition(() => {
                    drop(items.splice(0, items.length - MAX_MESSAGES));
                    decorate(0, 0);
                });
                older = true;
            }
        }
    }

    async function fill() {
        if (busy || view !== current || !items.length) return;
        const nearTop = older && list.scrollTop < NEAR;
        const nearEnd = newer && list.scrollHeight - list.scrollTop - list.clientHeight < NEAR;
        if (!nearTop && !nearEnd) return;
        busy = true;
        let loaded = false;
        await guarded(current, async () => {
            await more(nearTop ? "before" : "after");
            loaded = true;
        });
        busy = false;
        if (loaded) requestAnimationFrame(fill);
    }

    async function open(position, target) {
        generation += 1;
        const mine = generation;
        await guarded(current, async () => {
            const page = await api(`chats/${id}/messages`, position);
            if (view !== current || mine !== generation) return;
            ({ older, newer } = page);
            items = wrap(page.messages);
            list.replaceChildren(...items.map((item) => item.node));
            decorate(0, items.length);
            if (!items.length) list.append(el("p.empty", {}, "No messages"));
            const wanted = target ?? page.target;
            const found = items.find((item) => item.message.id === wanted);
            if (found) {
                found.node.classList.add("target");
                found.node.scrollIntoView({ block: "center" });
            } else {
                list.scrollTop = list.scrollHeight;
            }
            fill();
        });
    }

    list.addEventListener("scroll", fill, { passive: true });
    day.addEventListener("change", () => {
        if (day.value) open({ date: day.value });
    });
    open(messageId ? { around: messageId } : {}, messageId);
}

// -- gallery ---------------------------------------------------------------------------

/** Calls load() until it returns false, whenever the end of the list comes near. */
function endless(current, list, load) {
    let busy = false;
    let done = false;
    async function check() {
        if (busy || done || view !== current) return;
        if (list.scrollHeight - list.scrollTop - list.clientHeight > NEAR) return;
        busy = true;
        done = true; // also after an error
        await guarded(current, async () => {
            done = !(await load());
        });
        busy = false;
        if (!done) requestAnimationFrame(check);
    }
    list.addEventListener("scroll", check, { passive: true });
    check();
}

function openGallery(current, id, kind) {
    const chat = chats.find((c) => c.id === id);
    if (!chat) {
        show("", bar("No such chat"));
        return;
    }
    current.chat = id;
    const list = el("div.scroll", { tabIndex: 0 });
    const filter = (value, text) => {
        const link = tab(text, `#/media/${id}${value ? `/${value}` : ""}`, value === kind);
        link.addEventListener("click", (event) => {
            if (event.metaKey || event.ctrlKey || event.shiftKey) return;
            event.preventDefault();
            location.replace(link.href); // filters are not steps to go back through
        });
        return link;
    };
    show(
        chat.title,
        chatBar(chat, "media"),
        el(
            "nav.subbar",
            { ariaLabel: "Type of media" },
            filter("", "All"),
            filter("photo", "Photos"),
            filter("video", "Videos"),
        ),
        list,
    );
    let group = null; // {from, to, grid, title}; months with little share a heading within a year
    function add(item) {
        const month = item.message.date?.slice(0, 7) ?? "";
        const fits =
            group &&
            (group.from === month ||
                (group.grid.childElementCount < 6 &&
                    month &&
                    group.to.slice(0, 4) === month.slice(0, 4)));
        if (!fits) {
            group = { to: month, title: el("h2"), grid: el("div.grid") };
            list.append(el("section.month", {}, group.title, group.grid));
        }
        if (group.from !== month) {
            group.from = month;
            const to = month && dateText(`${group.to}-01`, { month: "long", year: "numeric" });
            const from = month && dateText(`${month}-01`, { month: "long" });
            group.title.textContent = !month
                ? "Unknown date"
                : month === group.to
                  ? to
                  : `${from} – ${to}`;
        }
        group.grid.append(tile(item, id, item.message));
    }
    let before = null;
    endless(current, list, async () => {
        const page = await api(`chats/${id}/media`, { kind: kind || null, before });
        if (view !== current) return false;
        page.items.forEach(add);
        if (!list.children.length) list.append(el("p.empty", {}, "No stored photos or videos"));
        before = page.items.at(-1)?.id;
        return page.more;
    });
}

// -- search ----------------------------------------------------------------------------

function openSearch(current, text, chatId) {
    const chat = chats.find((c) => c.id === chatId);
    current.searchChat = chat?.id ?? null;
    const input = $("search");
    if (document.activeElement !== input) input.value = text;
    input.placeholder = chat ? `Search in ${chat.title}` : "Search all messages ( / )";
    const results = el("div.results");
    const list = el("div.scroll", { tabIndex: 0 }, results);
    show(
        "Search",
        bar(chat ? `Search in ${chat.title}` : "Search", {
            tools: chat
                ? [tab("Search all chats", `#/search/${encodeURIComponent(text)}`, false)]
                : [],
        }),
        list,
    );
    if (!text.trim()) {
        results.append(
            el(
                "p.empty",
                {},
                "Type a few words, or the beginnings of words. Use quotes for an exact phrase.",
            ),
        );
        return;
    }
    let before = null;
    endless(current, list, async () => {
        const page = await api("search", { q: text, chat: chat?.id, before });
        if (view !== current) return false;
        results.append(
            ...page.results.map(({ chat: from, message, snippet }) =>
                el(
                    "a.result",
                    { href: chatLink(from.id, message.id) },
                    avatar(from.id, from.title),
                    el(
                        "div.about",
                        {},
                        el(
                            "div.line",
                            {},
                            el("span.title", {}, from.title),
                            el("span.muted", {}, message.own ? "You" : message.sender || "Unknown"),
                            el(
                                "span.when",
                                {},
                                `${message.date ? shortDate(message.date) : ""} ${message.time}`,
                            ),
                        ),
                        el(
                            "div.text",
                            {},
                            ...snippet.map(([part, hit]) => (hit ? el("mark", {}, part) : part)),
                        ),
                    ),
                ),
            ),
        );
        if (!results.children.length) results.append(el("p.empty", {}, "Nothing found"));
        before = page.next;
        return before !== null;
    });
}

// -- overview --------------------------------------------------------------------------

/** Columns are [title, value(row)]; numbers and sizes are right-aligned. */
function table(columns, rows) {
    const cell = (tag, content, right) =>
        el(right ? `${tag}.number${tag === "td" ? ".figures" : ""}` : tag, {}, content);
    return el(
        "div.table",
        {},
        el(
            "table",
            {},
            el("thead", {}, el("tr", {}, ...columns.map(([title], i) => cell("th", title, i > 0)))),
            el(
                "tbody",
                {},
                ...rows.map((row) =>
                    el("tr", {}, ...columns.map(([, value], i) => cell("td", value(row), i > 0))),
                ),
            ),
        ),
    );
}

function openStats(current) {
    const page = el("div.page");
    show("Overview", bar("Overview"), el("div.scroll", { tabIndex: 0 }, page));
    guarded(current, async () => {
        const data = await api("stats");
        if (view !== current) return;
        const total = (label, value) => el("div", {}, el("dt", {}, label), el("dd", {}, value));
        const section = (spec, title, ...rows) => el(spec, {}, el("h2", {}, title), table(...rows));
        page.append(
            el(
                "dl.totals",
                {},
                total("Chats", number(data.totals.conversations)),
                total("Messages", number(data.totals.messages)),
                total("Attachments", number(data.totals.attachments)),
                total("Unique files", number(data.totals.files)),
                total("Total size", bytes(data.totals.bytes)),
            ),
            el(
                "div.sections",
                {},
                section(
                    "section",
                    "Attachments by status",
                    [
                        ["Status", ([status]) => STATUSES[status] || status],
                        ["Attachments", ([, count]) => number(count)],
                    ],
                    Object.entries(data.statuses),
                ),
                section(
                    "section",
                    "Attachments by type",
                    [
                        ["Type", (row) => row.category],
                        ["Stored", (row) => number(row.stored)],
                        ["Total", (row) => number(row.total)],
                    ],
                    data.categories,
                ),
                section(
                    "section.wide",
                    "Chats by kind",
                    [
                        ["Kind", (row) => KINDS[row.kind] || row.kind],
                        ["Chats", (row) => number(row.chats)],
                        ["Messages", (row) => number(row.messages)],
                    ],
                    data.kinds,
                ),
                section(
                    "section.wide",
                    "Largest chats",
                    [
                        ["Chat", (row) => el("a", { href: chatLink(row.chat_id) }, row.title)],
                        ["Attachments", (row) => number(row.attachments)],
                        ["Files", (row) => number(row.files)],
                        ["Size", (row) => bytes(row.bytes)],
                    ],
                    data.chats,
                ),
            ),
        );
    });
}

// -- lightbox --------------------------------------------------------------------------

const lightbox = $("lightbox");
let slides = null; // {chat, items (oldest first), index, older, newer, busy}

function openLightbox(chat, item) {
    slides = { chat, items: [item], index: 0, older: true, newer: true, busy: false };
    lightbox.showModal();
    showSlide();
}

function showSlide() {
    const { chat, items, index } = slides;
    const { file, message } = items[index];
    const media =
        file.kind === "video"
            ? el("video", { controls: true, autoplay: true, src: file.url })
            : el("img", { alt: "Photo", src: file.url });
    $("lightbox-stage").replaceChildren(media);
    const toChat = el(
        "a.tool",
        { href: chatLink(chat, message.id), ariaLabel: "Show in chat", title: "Show in chat" },
        icon("message"),
    );
    toChat.addEventListener("click", () => lightbox.close());
    $("lightbox-info").replaceChildren(
        el(
            "div.about",
            {},
            el("span.title", {}, message.own ? "You" : message.sender || "Unknown"),
            el(
                "span.when",
                {},
                `${message.date ? `${shortDate(message.date)}, ` : ""}${message.time}`,
            ),
        ),
        toChat,
        el(
            "a.tool",
            { href: file.url, download: file.name, ariaLabel: "Download", title: "Download" },
            icon("download"),
        ),
    );
    updateArrows();
    preloadSlides();
}

function updateArrows() {
    const { items, index, older, newer } = slides;
    $("lightbox-prev").disabled = index === 0 && !older;
    $("lightbox-next").disabled = index === items.length - 1 && !newer;
}

async function preloadSlides() {
    const mine = slides;
    if (mine.busy) return;
    const atStart = mine.older && mine.index < 3;
    const atEnd = mine.newer && mine.index > mine.items.length - 4;
    if (!atStart && !atEnd) return;
    mine.busy = true;
    try {
        const edge = atStart ? { before: mine.items[0].id } : { after: mine.items.at(-1).id };
        const page = await api(`chats/${mine.chat}/media`, { ...edge, limit: 20 });
        const added = page.items.reverse();
        if (atStart) {
            mine.items.unshift(...added);
            mine.index += added.length;
            mine.older = page.more;
        } else {
            mine.items.push(...added);
            mine.newer = page.more;
        }
    } catch {
        mine.older = false;
        mine.newer = false;
    }
    mine.busy = false;
    if (slides !== mine) return;
    updateArrows();
    preloadSlides();
}

function step(offset) {
    if (!slides?.items[slides.index + offset]) return;
    slides.index += offset;
    showSlide();
}

lightbox.addEventListener("close", () => {
    slides = null;
    $("lightbox-stage").replaceChildren(); // stops a video
});
$("lightbox-stage").addEventListener("click", (event) => {
    if (event.target === event.currentTarget) lightbox.close();
});
$("lightbox-close").addEventListener("click", () => lightbox.close());
$("lightbox-prev").addEventListener("click", () => step(-1));
$("lightbox-next").addEventListener("click", () => step(1));

// -- routing and keyboard --------------------------------------------------------------

function route() {
    const [page = "", first = "", second = ""] = location.hash
        .replace(/^#\/?/, "")
        .split("/")
        .map(decodeURIComponent);
    if (lightbox.open) lightbox.close();
    view = { chat: null, searchChat: null };
    document.body.classList.toggle("has-page", page !== "");
    if (page === "chat") openChat(view, Number(first), second);
    else if (page === "media") openGallery(view, Number(first), second);
    else if (page === "search") openSearch(view, first, second ? Number(second) : null);
    else if (page === "stats") openStats(view);
    else show("", el("p.empty", {}, "Select a chat"));
    if (page !== "search") {
        $("search").value = "";
        $("search").placeholder = "Search all messages ( / )";
    }
    if (page === "stats") $("overview").setAttribute("aria-current", "page");
    else $("overview").removeAttribute("aria-current");
    renderChats();
    $("chats").querySelector(".current")?.scrollIntoView({ block: "nearest" });
}

function search() {
    const text = encodeURIComponent($("search").value.trim());
    const target = `#/search/${text}${view.searchChat ? `/${view.searchChat}` : ""}`;
    if (location.hash === target) return;
    // One history entry per search, not one per letter.
    if (location.hash.startsWith("#/search")) location.replace(target);
    else location.hash = target;
}

let typing = 0;
$("search").addEventListener("input", () => {
    clearTimeout(typing);
    // On a phone the results replace the search field, so wait for the Enter key there.
    if (matchMedia("(min-width: 721px)").matches && $("search").value.trim()) {
        typing = setTimeout(search, 300);
    }
});
$("search-form").addEventListener("submit", (event) => {
    event.preventDefault();
    clearTimeout(typing);
    search();
});
$("chat-filter").addEventListener("input", renderChats);
$("kind-filter").addEventListener("click", ({ target }) => {
    if (target.tagName !== "BUTTON") return;
    kindFilter = target.value;
    for (const button of $("kind-filter").children) button.ariaPressed = String(button === target);
    renderChats();
});

document.addEventListener("keydown", (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (lightbox.open) {
        if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
            event.preventDefault(); // do not seek in the video as well
            step(event.key === "ArrowLeft" ? -1 : 1);
        }
        return; // the dialog itself closes on Esc
    }
    if (event.key === "/" && !/^(INPUT|SELECT|TEXTAREA)$/.test(event.target.tagName)) {
        event.preventDefault();
        document.body.classList.remove("has-page"); // on a phone: back to the list with the field
        $("search").focus();
        $("search").select();
    }
});

// Only one recording at a time.
document.addEventListener(
    "play",
    (event) => {
        for (const player of document.querySelectorAll("audio, video")) {
            if (player !== event.target) player.pause();
        }
    },
    true,
);

$("search-form").prepend(icon("search"));
$("lightbox-prev").append(icon("back"));
$("lightbox-next").append(icon("next"));
$("lightbox-close").append(icon("close"));

async function start() {
    try {
        const data = await api("chats");
        chats = data.chats;
        hasText = data.has_text;
        $("version").textContent = `vkbackup ${data.version}`;
    } catch (error) {
        document.body.classList.add("has-page");
        show("", el("p.notice", { role: "alert" }, `Could not load the chats: ${error.message}`));
        return;
    }
    window.addEventListener("hashchange", route);
    route();
}

start();
