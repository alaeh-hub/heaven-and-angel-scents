// One shared tooltip for the whole back office.
// It shows, in this order, for the thing under the pointer (or the keyboard focus):
//   1. data-tip="Text"            the explicit way; use it on any button, link, icon or cell
//   2. title="Text"               the browser's own hint is replaced by this one (same text)
//   3. aria-label on an icon-only button or link (no visible words)
//   4. the full text of a cell or label that is cut off with "…"
// The bubble lives in <body> and floats, so a card or table edge never clips it. Hover devices
// only (and keyboard focus); on a phone it stays out of the way. Nothing here changes layout.
// (Part of the app's main script; loaded in order by _app_scripts.html.) Listeners are on
// `document`, so they keep working after a soft page swap.

(function () {
    const SHOW_DELAY = 350;   // a beat of rest before the first tip
    const WARM_MS = 500;      // right after one closes, the next opens at once
    const canHover = window.matchMedia('(hover: hover) and (pointer: fine)');

    let tip = null;
    let anchor = null;
    let timer = 0;
    let lastClosed = 0;
    let watcher = null;

    function ensureTip() {
        if (tip) return tip;
        tip = document.createElement('div');
        tip.className = 'ha-tip';
        tip.id = 'haTip';
        tip.setAttribute('role', 'tooltip');
        document.body.appendChild(tip);
        return tip;
    }

    const clean = (s) => String(s || '').replace(/\s+/g, ' ').trim();

    function hasVisibleText(el) {
        const clone = el.cloneNode(true);
        clone.querySelectorAll('svg, .btn-icon-label, [class*="badge"], [aria-hidden="true"]').forEach((n) => n.remove());
        return clean(clone.textContent) !== '';
    }

    function isCutOff(el) {
        const cs = window.getComputedStyle(el);
        if (cs.textOverflow === 'ellipsis' && el.scrollWidth > el.clientWidth + 1) return true;
        if (cs.webkitLineClamp && cs.webkitLineClamp !== 'none' && el.scrollHeight > el.clientHeight + 1) return true;
        return false;
    }

    // Finds what to show for the element under the pointer: { el, text } or null.
    function resolve(start) {
        let el = start && start.nodeType === 1 ? start : (start && start.parentElement);
        for (let depth = 0; el && el !== document.body && depth < 5; depth += 1, el = el.parentElement) {
            if (el.closest('.ha-tip')) return null;
            if (el.hasAttribute('data-no-tip')) return null;
            const explicit = el.getAttribute('data-tip');
            if (explicit) return { el, text: clean(explicit) };

            const stashed = el.getAttribute('data-tip-title');
            const title = el.getAttribute('title');
            if (title && !/^(IFRAME|SVG|IMG)$/i.test(el.tagName) && el.namespaceURI === 'http://www.w3.org/1999/xhtml') {
                // Take over the browser's hint: keep the words, drop the native bubble (no doubles).
                el.setAttribute('data-tip-title', title);
                el.removeAttribute('title');
                if (!el.getAttribute('aria-label') && !hasVisibleText(el)) el.setAttribute('aria-label', title);
                return { el, text: clean(title) };
            }
            if (stashed) return { el, text: clean(stashed) };

            if ((el.tagName === 'BUTTON' || el.tagName === 'A') && el.getAttribute('aria-label') && !hasVisibleText(el)) {
                return { el, text: clean(el.getAttribute('aria-label')) };
            }
            if (depth < 3 && el.namespaceURI === 'http://www.w3.org/1999/xhtml' && isCutOff(el)) {
                const full = clean(el.textContent);
                if (full) return { el, text: full };
            }
        }
        return null;
    }

    function place() {
        if (!tip || !anchor) return;
        const r = anchor.getBoundingClientRect();
        tip.style.maxWidth = Math.min(280, window.innerWidth - 16) + 'px';
        const w = tip.offsetWidth;
        const h = tip.offsetHeight;
        let top = r.top - h - 8;
        let side = 'top';
        if (top < 8) { top = r.bottom + 8; side = 'bottom'; }
        let left = r.left + r.width / 2 - w / 2;
        left = Math.max(8, Math.min(left, window.innerWidth - w - 8));
        tip.style.left = Math.round(left) + 'px';
        tip.style.top = Math.round(top) + 'px';
        tip.dataset.side = side;
    }

    function show(found) {
        const t = ensureTip();
        anchor = found.el;
        t.textContent = found.text;
        t.classList.remove('is-on');
        place();
        // Next frame so the fade runs from the placed position.
        requestAnimationFrame(() => { if (anchor === found.el) t.classList.add('is-on'); });
        anchor.setAttribute('aria-describedby', 'haTip');
        // A tip whose words change while it is showing ("Copy" to "Copied") follows the change.
        if (watcher) watcher.disconnect();
        if (typeof MutationObserver === 'function') {
            watcher = new MutationObserver(() => {
                const next = anchor && anchor.getAttribute('data-tip');
                if (next && tip) { tip.textContent = clean(next); place(); }
            });
            watcher.observe(anchor, { attributes: true, attributeFilter: ['data-tip'] });
        }
    }

    function hide() {
        window.clearTimeout(timer);
        timer = 0;
        if (watcher) { watcher.disconnect(); watcher = null; }
        if (anchor) {
            anchor.removeAttribute('aria-describedby');
            lastClosed = Date.now();
        }
        anchor = null;
        if (tip) tip.classList.remove('is-on');
    }

    function arm(found, instant) {
        if (anchor === found.el) return;
        hide();
        const open = () => { timer = 0; show(found); };
        if (instant || Date.now() - lastClosed < WARM_MS) open();
        else timer = window.setTimeout(open, SHOW_DELAY);
    }

    document.addEventListener('mouseover', (e) => {
        if (!canHover.matches) return;
        const found = resolve(e.target);
        if (!found) { if (anchor) hide(); return; }
        arm(found, false);
    });

    document.addEventListener('mouseout', (e) => {
        const from = anchor || null;
        if (!from && !timer) return;
        const to = e.relatedTarget;
        if (from && to && from.contains(to)) return;
        hide();
    });

    document.addEventListener('focusin', (e) => {
        const el = e.target;
        if (!(el instanceof Element) || !el.matches(':focus-visible')) return;
        const found = resolve(el);
        if (found) arm(found, true);
    });
    document.addEventListener('focusout', hide);
    document.addEventListener('mousedown', hide, true);
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') hide(); }, true);
    window.addEventListener('scroll', hide, true);
    window.addEventListener('resize', hide);
    window.addEventListener('pagehide', hide);
})();
