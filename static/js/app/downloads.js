// Report generation overlay and blob downloads
// (Part of the app's main script; loaded in order by base.html.)

function getGenerateOverlay() {
    if (generateOverlayEl) return generateOverlayEl;
    const el = document.createElement('div');
    el.className = 'loading-overlay';
    el.hidden = true;
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    el.innerHTML =
        '<div class="loading-dialog">' +
        '<div class="loading-dialog-text" id="genOverlayText">Preparing your file…</div>' +
        '<div class="gen-progress-track indeterminate" id="genProgressTrack">' +
        '<div class="gen-progress-fill" id="genProgressFill"></div>' +
        '</div>' +
        '</div>';
    document.body.appendChild(el);
    generateOverlayEl = el;
    return el;
}

function showGenerateOverlay() {
    generateOverlayShownAt = Date.now();
    const el = getGenerateOverlay();
    el.querySelector('#genProgressTrack').classList.add('indeterminate');
    el.querySelector('#genProgressFill').style.removeProperty('--p');
    el.querySelector('#genOverlayText').textContent = 'Preparing your file…';
    el.classList.remove('loading-overlay-exit');
    el.hidden = false;
}

// Called as response bytes arrive: switches the bar from indeterminate to a real width
// (Content-Length is only known once the file is fully built).
function setGenerateProgress(fraction) {
    if (!generateOverlayEl) return;
    generateOverlayEl.querySelector('#genProgressTrack').classList.remove('indeterminate');
    generateOverlayEl.querySelector('#genProgressFill').style.setProperty('--p', String(Math.min(Math.max(fraction, 0), 1)));
    generateOverlayEl.querySelector('#genOverlayText').textContent = 'Downloading…';
}

function hideGenerateOverlay() {
    if (!generateOverlayEl || generateOverlayEl.hidden) return;
    const token = generateOverlayShownAt;

    const doHide = () => {
        // A newer dialog was opened meanwhile: this stale timer must not close it.
        if (token !== generateOverlayShownAt) return;
        generateOverlayEl.classList.add('loading-overlay-exit');
        setTimeout(() => {
            if (token !== generateOverlayShownAt) return;
            generateOverlayEl.hidden = true;
            generateOverlayEl.classList.remove('loading-overlay-exit');
        }, LOADING_OVERLAY_EXIT_MS);
    };

    const remaining = GENERATE_OVERLAY_MIN_VISIBLE_MS - (Date.now() - generateOverlayShownAt);
    if (remaining > 0) {
        setTimeout(doHide, remaining);
    } else {
        doHide();
    }
}

function generateFileNameFromHeader(contentDisposition) {
    if (!contentDisposition) return null;
    const starMatch = /filename\*=UTF-8''([^;]+)/i.exec(contentDisposition);
    if (starMatch) {
        try { return decodeURIComponent(starMatch[1]); } catch (e) { /* fall through */ }
    }
    const match = /filename="?([^";]+)"?/i.exec(contentDisposition);
    return match ? match[1] : null;
}

function triggerBlobDownload(blob, filename) {
    const blobUrl = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = blobUrl;
    a.download = filename || 'download';
    document.body.appendChild(a);
    a.click();
    a.remove();
    // A sound failure must never count as a failed download.
    try { if (window.Sfx) window.Sfx.play('download'); } catch (e) { /* ignore */ }
    // Revoke later: some browsers start the save asynchronously after the click.
    setTimeout(() => URL.revokeObjectURL(blobUrl), 30000);
}

// Gives up when no bytes arrive for this long, so the dialog can never hang forever.
const GENERATE_STALL_MS = 120000;

async function runFileGeneration(url) {
    if (generateInFlight) return;
    generateInFlight = true;
    showGenerateOverlay();
    let blob = null;
    let filename = null;
    try {
        const ctrl = new AbortController();
        let stall = setTimeout(() => ctrl.abort(), GENERATE_STALL_MS);
        const bump = () => { clearTimeout(stall); stall = setTimeout(() => ctrl.abort(), GENERATE_STALL_MS); };
        try {
            const res = await fetch(url, { credentials: 'same-origin', signal: ctrl.signal });
            const contentType = res.headers.get('content-type') || '';
            const isFile = /application\/pdf|application\/zip|spreadsheetml|text\/csv/i.test(contentType);

            if (!res.ok || !isFile) {
                // Not a file (e.g. expired session redirect or a "no data" flash); res.url is where it landed.
                window.location.href = res.url || url;
                return;
            }

            bump();
            const total = parseInt(res.headers.get('content-length') || '0', 10);
            const chunks = [];
            if (res.body && res.body.getReader && total) {
                const reader = res.body.getReader();
                let received = 0;
                setGenerateProgress(0);
                for (; ;) {
                    const { done, value } = await reader.read();
                    if (done) break;
                    bump();
                    chunks.push(value);
                    received += value.length;
                    setGenerateProgress(received / total);
                }
            } else {
                chunks.push(new Uint8Array(await res.arrayBuffer()));
                setGenerateProgress(1);
            }

            blob = new Blob(chunks, { type: contentType });
            filename = generateFileNameFromHeader(res.headers.get('content-disposition'));
        } finally {
            clearTimeout(stall);
        }
    } catch (err) {
        // Network failure or stall while fetching: fall back to a plain navigation.
        window.location.href = url;
    } finally {
        generateInFlight = false;
        // Never leave a button spinning: clear any busy state the generic submit handler set.
        document.querySelectorAll('form[data-generate-file]').forEach((f) => {
            delete f.dataset.submitting;
            f.querySelectorAll('.is-loading').forEach((b) => {
                b.classList.remove('is-loading'); b.removeAttribute('aria-busy'); b.removeAttribute('aria-disabled');
            });
        });
        hideGenerateOverlay();
    }
    // Saving happens outside the fetch error handling: a save problem must not
    // navigate to the URL again once the file is already downloaded.
    if (blob) {
        try {
            triggerBlobDownload(blob, filename);
            if (window.showDoneDialog) {
                window.showDoneDialog({ title: 'File ready', message: (filename || 'Your file') + ' was saved to your downloads.' });
            }
        } catch (e) { /* the file is already built */ }
    }
}

function initGenerateFileFeedback() {
    document.querySelectorAll('[data-generate-file]').forEach((el) => {
        if (el.generateWired) return;
        el.generateWired = true;
        if (el instanceof HTMLFormElement) {
            el.addEventListener('submit', (e) => {
                if (e.defaultPrevented) return;
                e.preventDefault();
                const params = new URLSearchParams(new FormData(el, e.submitter));
                const query = params.toString();
                runFileGeneration(query ? `${el.action}?${query}` : el.action);
            });
        } else {
            el.addEventListener('click', (e) => {
                e.preventDefault();
                runFileGeneration(el.href);
            });
        }
    });
}

