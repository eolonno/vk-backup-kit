/*
 * Shown on the first visit, for every address, because the host answers all others with this page
 * as well. Installs the service worker, which answers from then on, and loads the page again.
 */
(async () => {
    const say = (message) => (document.getElementById('text').textContent = message);

    /** The demo can live under any path, and this page can be anywhere below it. */
    async function findBase() {
        const parts = location.pathname.split('/').slice(1, -1);
        for (let count = 0; count <= parts.length; count++) {
            const base = `/${parts.slice(0, count).join('/')}/`.replace('//', '/');
            try {
                const response = await fetch(`${base}demo.json`, { cache: 'no-cache' });
                if (response.ok && (await response.json()).demo === 'vk-backup-kit') return base;
            } catch {
                // Another site can have a page of its own there.
            }
        }
        throw new Error('no demo.json above this page');
    }

    /** Reloading again and again would not help. */
    function tooOften() {
        try {
            const key = 'vkbackup-demo.starts';
            const now = Date.now();
            // A hard reload by the visitor also ends up here, so a few now and then are fine.
            const starts = JSON.parse(sessionStorage.getItem(key) ?? '[]')
                .filter((time) => time <= now && now - time < 300_000)
                .concat(now);
            sessionStorage.setItem(key, JSON.stringify(starts));
            // The second limit is for slow connections, where every start takes a while.
            return starts.filter((time) => now - time < 20_000).length > 4 || starts.length > 10;
        } catch {
            return false;
        }
    }

    if (!('serviceWorker' in navigator)) {
        say(
            window.isSecureContext
                ? 'The demo needs service workers, which this browser turns off, for example in a private window. Open it in a normal window.'
                : 'The demo works only over HTTPS.',
        );
        return;
    }
    try {
        const base = await findBase();
        const registration = await navigator.serviceWorker.register(`${base}sw.js`, {
            scope: base,
            updateViaCache: 'none',
        });
        if (!registration.active) {
            const worker = registration.installing ?? registration.waiting;
            await new Promise((resolve, reject) => {
                const look = () => {
                    if (worker.state === 'activated') resolve();
                    if (worker.state === 'redundant') reject(new Error('not installed'));
                };
                worker.addEventListener('statechange', look);
                look();
            });
        }
        if (tooOften()) throw new Error('the service worker does not answer');
        location.reload();
    } catch (error) {
        console.error(error);
        say('The demo could not be loaded. Check your connection, then reload this page.');
    }
})();
