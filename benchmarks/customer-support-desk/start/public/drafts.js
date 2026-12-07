(() => {
    const form = document.querySelector('[data-draft-url]');
    const message = form.elements.message;
    const files = form.querySelector('input[type="file"]');
    const status = document.getElementById('draft-status');
    const drafts = JSON.parse(form.dataset.drafts);
    const kinds = Object.keys(drafts);
    const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });
    let active = form.elements.type?.value || 'reply';
    let resuming = false;
    let leaving = false;
    let postingKind;

    for (const draft of Object.values(drafts)) {
        draft.message = draft.message.replace(/\r\n?/g, '\n');
        draft.saved = draft.message;
    }

    function showStatus() {
        const draft = drafts[active];
        if (draft.error) {
            status.textContent = 'Draft could not be saved.';
        } else if (draft.message !== draft.saved || draft.pending) {
            status.textContent = 'Saving draft…';
        } else if (draft.updated_at) {
            status.textContent = 'Draft saved ' + dateFormat.format(new Date(draft.updated_at));
        } else {
            status.textContent = '';
        }
    }

    async function save(kind) {
        if (kind === postingKind) {
            return;
        }
        const draft = drafts[kind];
        clearTimeout(draft.timer);
        if (draft.pending) {
            return draft.pending;
        }
        if (draft.message === draft.saved) {
            return;
        }
        draft.error = false;
        draft.pending = (async () => {
            try {
                while (draft.message !== draft.saved) {
                    const snapshot = draft.message;
                    const body = JSON.stringify({ message: snapshot });
                    const response = await fetch(form.dataset.draftUrl + kind, {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body,
                        keepalive: new Blob([body]).size <= 60000,
                    });
                    if (!response.ok) {
                        throw new Error('Draft save failed');
                    }
                    const result = await response.json();
                    draft.saved = snapshot;
                    draft.updated_at = result.updated_at;
                }
            } catch {
                draft.error = true;
            } finally {
                draft.pending = null;
                showStatus();
            }
        })();
        showStatus();
        return draft.pending;
    }

    function trackChanges() {
        const kind = active;
        const draft = drafts[kind];
        draft.message = message.value;
        draft.error = false;
        clearTimeout(draft.timer);
        draft.timer = setTimeout(() => save(kind), 300);
        showStatus();
    }

    function flush() {
        return Promise.all(kinds.map(save));
    }

    function hasPendingChanges() {
        return kinds.some(kind => drafts[kind].pending || drafts[kind].message !== drafts[kind].saved);
    }

    message.addEventListener('input', trackChanges);
    form.addEventListener('change', event => {
        if (event.target.name !== 'type' || event.target.value === active) {
            return;
        }
        const previous = active;
        active = event.target.value;
        message.value = drafts[active].message;
        files.value = '';
        showStatus();
        void save(previous);
    });

    document.addEventListener('submit', event => {
        if (resuming || !hasPendingChanges()) {
            if (event.target === form) {
                postingKind = active;
            }
            return;
        }
        event.preventDefault();
        if (leaving) {
            return;
        }
        leaving = true;
        void flush().then(() => {
            resuming = true;
            event.target.requestSubmit(event.submitter);
            resuming = false;
            leaving = false;
        });
    });

    document.addEventListener('click', event => {
        const link = event.target.closest('a[href]');
        if (!link || link.origin !== location.origin || link.pathname === location.pathname
            || link.pathname.startsWith('/api/attachments/') || link.target || event.defaultPrevented
            || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey
            || !hasPendingChanges()) {
            return;
        }
        event.preventDefault();
        if (!leaving) {
            leaving = true;
            void flush().then(() => location.assign(link.href));
        }
    });

    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') {
            void flush();
        }
    });
    window.addEventListener('pagehide', () => void flush());
    window.addEventListener('pageshow', event => {
        if (event.persisted) {
            location.reload();
        }
    });

    if (message.value !== drafts[active].saved) {
        trackChanges();
    } else {
        showStatus();
    }
})();
