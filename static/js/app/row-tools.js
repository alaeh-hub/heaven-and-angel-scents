// Row click, copy buttons and undo-before-submit
// (Part of the app's main script; loaded in order by _app_scripts.html.)
// All three listen on `document`, so they keep working after a soft page swap.

// A click on a table row (not on a button, link or field) presses the row's main button,
// the one marked data-row-primary.
document.addEventListener('click', (e) => {
    const row = e.target.closest('tbody tr');
    if (!row || e.defaultPrevented) return;
    if (e.target.closest('a, button, input, select, textarea, label, form, .cs-select, [role="button"]')) return;
    const primary = row.querySelector('[data-row-primary]');
    if (!primary) return;
    const picked = window.getSelection && window.getSelection().toString();
    if (picked) return;
    primary.click();
});

// <button data-copy="TEXT">: copies TEXT and flips its tooltip to "Copied" for a moment.
function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    return new Promise((resolve, reject) => {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', '');
        ta.style.cssText = 'position:fixed;left:-9999px;top:0;';
        document.body.appendChild(ta);
        ta.select();
        let ok = false;
        try { ok = document.execCommand('copy'); } catch (err) { ok = false; }
        ta.remove();
        if (ok) resolve(); else reject(new Error('copy failed'));
    });
}

document.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-copy]');
    if (!btn) return;
    e.preventDefault();
    const label = btn.dataset.tip || 'Copy';
    copyText(btn.dataset.copy).then(() => {
        btn.dataset.tip = 'Copied';
        btn.classList.add('is-copied');
        if (window.HAFx) window.HAFx.pop(btn);
    }, () => {
        btn.dataset.tip = 'Press Ctrl+C';
    }).finally(() => {
        setTimeout(() => { btn.dataset.tip = label; btn.classList.remove('is-copied'); }, 1400);
    });
});

// <form data-undo="Removed Rose from the package">: the submit waits a few seconds behind a
// toast with an Undo button; nothing is sent if Undo is pressed. Leaving the page sends it at once.
const UNDO_MS = 6000;

document.addEventListener('submit', (e) => {
    const form = e.target;
    if (!(form instanceof HTMLFormElement) || form.dataset.undo === undefined) return;
    if (form.dataset.undoSent === '1') { delete form.dataset.undoSent; return; }
    e.preventDefault();
    e.stopImmediatePropagation();
    const submitter = e.submitter && e.submitter.form === form ? e.submitter : undefined;

    const box = document.createElement('div');
    box.className = 'flash flash-undo';
    box.setAttribute('role', 'status');
    const text = document.createElement('span');
    text.textContent = form.dataset.undo || 'Done';
    const undo = document.createElement('button');
    undo.type = 'button';
    undo.className = 'flash-undo-btn';
    undo.textContent = 'Undo';
    const bar = document.createElement('span');
    bar.className = 'flash-undo-bar';
    box.appendChild(text);
    box.appendChild(undo);
    box.appendChild(bar);
    (typeof getFlashContainer === 'function' ? getFlashContainer() : document.body).appendChild(box);
    if (window.HAFx) { window.HAFx.slideIn(box); window.HAFx.countdown(bar, UNDO_MS); }

    // Look removed straight away: the row fades while the timer runs.
    const row = form.closest('tr');
    if (row) row.classList.add('undo-pending');

    let finished = false;
    function finish(send) {
        if (finished) return;
        finished = true;
        clearTimeout(timer);
        window.removeEventListener('pagehide', onLeave);
        if (window.HAFx && !send) window.HAFx.slideOut(box, () => box.remove()); else box.remove();
        if (row) row.classList.remove('undo-pending');
        if (!send) return;
        form.dataset.undoSent = '1';
        if (form.requestSubmit) form.requestSubmit(submitter); else form.submit();
    }
    function onLeave() { finish(true); }
    const timer = setTimeout(() => finish(true), UNDO_MS);
    window.addEventListener('pagehide', onLeave);
    undo.addEventListener('click', () => finish(false));
}, true);
