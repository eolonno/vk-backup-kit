"use strict";

// All content from the backup is inserted as text nodes or checked attributes. Never build HTML
// from strings here.

const $ = (id) => document.getElementById(id);
const main = $("main");

const KINDS = {
    dm: "Direct messages",
    self: "Saved Messages",
    group: "Groups",
    community: "Communities",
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
const NEAR = 900; // pixels from the edge at which more is loaded

let chats = [];
let hasText = true;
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

function longDate(day) {
    if (!day) return "Unknown date";
    // The server has already applied the time zone; UTC keeps the day as it is.
    return new Date(`${day}T00:00:00Z`).toLocaleDateString(undefined, {
        timeZone: "UTC",
        day: "numeric",
        month: "long",
        year: "numeric",
    });
}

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

function bar(title, ...tools) {
    return el(
        "header.bar",
        {},
        el("a.back", { href: "#/", ariaLabel: "Back to the chats" }, "‹"),
        el("h1", { title }, title),
        ...tools,
    );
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
    const kind = $("kind-filter").value;
    const found = chats.filter(
        (chat) => (!kind || chat.kind === kind) && chat.title.toLowerCase().includes(title),
    );
    $("chats").replaceChildren(
        ...found.map((chat) =>
            el(
                chat.id === view?.chat ? "a.chat.current" : "a.chat",
                { href: chatLink(chat.id), title: chat.title },
                el(
                    "div.line",
                    {},
                    el("span.title", {}, chat.title),
                    el("span.muted", {}, chat.last_date || ""),
                ),
                el(
                    "div.muted",
                    {},
                    `${number(chat.messages)} messages · ${number(chat.media)} media`,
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
        { href: file.url, download: file.name },
        `⬇ ${file.name}`,
        el("div.muted", {}, `${file.ext.toUpperCase()} · ${bytes(file.size)}`),
    );
}

function tile(item, chat, message, single) {
    const { file } = item;
    const button = el(single ? "button.tile.single" : "button.tile", {
        type: "button",
        title: `${message.sender || ""} ${message.date || ""} ${message.time}`.trim(),
    });
    if (file.thumb) {
        const image = el("img", { alt: "Photo", loading: "lazy" });
        image.addEventListener("error", () => button.replaceWith(fileLink(item)));
        image.src = file.thumb;
        button.append(image);
    } else {
        button.append(el("span.play", {}, "▶"), el("span.caption", {}, bytes(file.size)));
    }
    button.addEventListener("click", () => openLightbox(chat, { ...item, message }));
    return button;
}

function attachment(item, chat, message, single) {
    const { file } = item;
    if (!file) {
        return el(
            "div.missing",
            {},
            item.type || item.category,
            el("div.muted", {}, ...note(item.reason)),
            item.link ? external(item.link, "Open the original page") : null,
        );
    }
    if (file.kind === "photo") return tile(item, chat, message, single);
    if (file.kind === "video" || file.kind === "audio") {
        const player = el(file.kind, { controls: true, preload: "none" });
        player.addEventListener("error", () => player.replaceWith(fileLink(item)));
        player.src = file.url;
        return player;
    }
    return fileLink(item);
}

// -- chat ------------------------------------------------------------------------------

function messageNode(message, chat) {
    const single = message.attachments.length === 1;
    const empty = !message.text && !message.attachments.length;
    return el(
        message.own ? "article.message.own" : "article.message",
        {},
        el("div.day", {}, longDate(message.date)),
        el(
            "div.bubble",
            {},
            el("div.sender", {}, message.sender || "Unknown"),
            message.text ? el("div.text", {}, ...linkified(message.text)) : null,
            empty
                ? el("div.muted", {}, hasText ? "No text in the export" : "Text is not indexed")
                : null,
            message.attachments.length
                ? el(
                      "div.attachments",
                      {},
                      ...message.attachments.map((item) =>
                          attachment(item, chat.id, message, single),
                      ),
                  )
                : null,
            el("div.time", {}, el("a", { href: chatLink(chat.id, message.id) }, message.time)),
        ),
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
        bar(
            chat.title,
            day,
            el("a", { href: `#/media/${id}` }, "Media"),
            el("a", { href: `#/search//${id}` }, "Search"),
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

    // Day and sender are part of each message and only hidden, so that adding messages never
    // moves a node: moving would stop a playing video.
    function decorate(index) {
        if (index < 0 || index >= items.length) return;
        const { message, node } = items[index];
        const previous = items[index - 1]?.message;
        const sameDay = previous !== undefined && previous.date === message.date;
        node.querySelector(".day").hidden = sameDay;
        node.querySelector(".sender").hidden =
            message.own ||
            !["group", "community"].includes(chat.kind) ||
            (sameDay &&
                previous.sender_id === message.sender_id &&
                previous.sender === message.sender);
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
                for (let i = 0; i <= added.length; i += 1) decorate(i);
            });
            if (items.length > MAX_MESSAGES) {
                drop(items.splice(MAX_MESSAGES));
                newer = true;
            }
        } else {
            newer = page.newer;
            list.append(...added.map((item) => item.node));
            items.push(...added);
            for (let i = items.length - added.length; i < items.length; i += 1) decorate(i);
            if (items.length > MAX_MESSAGES) {
                keepPosition(() => {
                    drop(items.splice(0, items.length - MAX_MESSAGES));
                    decorate(0);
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
            items.forEach((_, index) => decorate(index));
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
    const grid = el("div.grid");
    const list = el("div.scroll", { tabIndex: 0 }, grid);
    const tab = (value, text) =>
        el(value === kind ? "button.active" : "button", {
            type: "button",
            textContent: text,
            onclick: () => location.replace(`#/media/${id}${value ? `/${value}` : ""}`),
        });
    show(
        chat.title,
        bar(
            chat.title,
            tab("", "All"),
            tab("photo", "Photos"),
            tab("video", "Videos"),
            el("a", { href: chatLink(id) }, "Messages"),
        ),
        list,
    );
    let before = null;
    endless(current, list, async () => {
        const page = await api(`chats/${id}/media`, { kind: kind || null, before });
        if (view !== current) return false;
        grid.append(...page.items.map((item) => tile(item, id, item.message, false)));
        if (!grid.children.length) list.append(el("p.empty", {}, "No stored photos or videos"));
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
    const results = el("div.page");
    const list = el("div.scroll", { tabIndex: 0 }, results);
    show(
        "Search",
        bar(
            chat ? `Search in ${chat.title}` : "Search",
            chat
                ? el("a", { href: `#/search/${encodeURIComponent(text)}` }, "Search all chats")
                : null,
        ),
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
                    el(
                        "div.muted",
                        {},
                        `${from.title} · ${message.own ? "You" : message.sender || "Unknown"} · ` +
                            `${longDate(message.date)}, ${message.time}`,
                    ),
                    el(
                        "div.text",
                        {},
                        ...snippet.map(([part, hit]) => (hit ? el("mark", {}, part) : part)),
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
    const cell = (tag, content, right) => el(right ? `${tag}.number` : tag, {}, content);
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
        const card = (value, text) => el("div.card", {}, el("b", {}, value), text);
        page.append(
            el(
                "div.cards",
                {},
                card(number(data.totals.conversations), "chats"),
                card(number(data.totals.messages), "messages"),
                card(number(data.totals.attachments), "attachments"),
                card(number(data.totals.files), "unique files"),
                card(bytes(data.totals.bytes), "in total"),
            ),
            el("h2", {}, "Attachments by status"),
            table(
                [
                    ["Status", ([status]) => STATUSES[status] || status],
                    ["Attachments", ([, count]) => number(count)],
                ],
                Object.entries(data.statuses),
            ),
            el("h2", {}, "Attachments by type"),
            table(
                [
                    ["Type", (row) => row.category],
                    ["Stored", (row) => number(row.stored)],
                    ["Total", (row) => number(row.total)],
                ],
                data.categories,
            ),
            el("h2", {}, "Chats by kind"),
            table(
                [
                    ["Kind", (row) => KINDS[row.kind] || row.kind],
                    ["Chats", (row) => number(row.chats)],
                    ["Messages", (row) => number(row.messages)],
                ],
                data.kinds,
            ),
            el("h2", {}, "Largest chats"),
            table(
                [
                    ["Chat", (row) => el("a", { href: chatLink(row.chat_id) }, row.title)],
                    ["Attachments", (row) => number(row.attachments)],
                    ["Files", (row) => number(row.files)],
                    ["Size", (row) => bytes(row.bytes)],
                ],
                data.chats,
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
    const toChat = el("a", { href: chatLink(chat, message.id) }, "Show in chat");
    toChat.addEventListener("click", () => lightbox.close());
    $("lightbox-info").replaceChildren(
        `${message.own ? "You" : message.sender || ""} · ${message.date || ""} ${message.time}`,
        toChat,
        el("a", { href: file.url, download: file.name }, "Download"),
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
$("kind-filter").addEventListener("change", renderChats);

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
