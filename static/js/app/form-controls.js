// Custom selects, datalist inputs and date pickers
// (Part of the app's main script; loaded in order by base.html.)

function initCustomSelects(root) {
    (root || document).querySelectorAll('select').forEach(enhanceSelect);
    (root || document).querySelectorAll('input[list]').forEach(enhanceDatalistInput);
}

// Replaces the browser's <datalist> popup with the custom select panel; the input keeps
// its name/id/value and fires the same input + change events.
function enhanceDatalistInput(input) {
    if (input.dataset.dlEnhanced) return;
    const dl = document.getElementById(input.getAttribute('list'));
    if (!dl) return;
    input.dataset.dlEnhanced = '1';
    input.removeAttribute('list');

    const wrap = document.createElement('div');
    wrap.className = 'cs-select';
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);

    const panel = document.createElement('div');
    panel.className = 'cs-panel';
    panel.setAttribute('role', 'listbox');
    wrap.appendChild(panel);
    // Floats over the page while open (see enhanceSelect): never clipped by the card around it.
    panel.classList.add('cs-panel-floating');

    let items = [];
    let active = -1;

    const place = () => {
        const r = input.getBoundingClientRect();
        const below = window.innerHeight - r.bottom - 12;
        const above = r.top - 12;
        const w = Math.min(Math.max(r.width, 176), window.innerWidth - 16);
        panel.style.width = w + 'px';
        panel.style.left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8)) + 'px';
        panel.style.right = 'auto';
        if (panel.scrollHeight > below && above > below) {
            panel.style.top = 'auto';
            panel.style.bottom = (window.innerHeight - r.top + 6) + 'px';
            panel.style.maxHeight = Math.min(320, above) + 'px';
        } else {
            panel.style.bottom = 'auto';
            panel.style.top = (r.bottom + 6) + 'px';
            panel.style.maxHeight = Math.min(320, below) + 'px';
        }
    };
    const close = () => {
        wrap.classList.remove('cs-open');
        panel.classList.remove('cs-panel-open');
        active = -1;
    };
    window.addEventListener('scroll', (e) => {
        if (!wrap.isConnected) { panel.remove(); return; }
        if (wrap.classList.contains('cs-open') && !panel.contains(e.target)) close();
    }, true);
    const mark = () => {
        Array.from(panel.children).forEach((el, i) => el.classList.toggle('cs-active', i === active));
        const el = panel.children[active];
        if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
    };
    const pick = (value) => {
        input.value = value;
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));
        close();
    };
    const render = () => {
        const q = input.value.trim().toLowerCase();
        // <option label="..."> text is also searched and shown, so a code is found by its name.
        const hints = {};
        const all = Array.from(dl.options).filter((o) => o.value && o.value.toLowerCase() !== q).map((o) => {
            hints[o.value] = o.getAttribute('label') || '';
            return o.value;
        });
        items = (window.SmartMatch
            ? window.SmartMatch.rank(all, q, (v) => v, (v) => hints[v])
            : all.filter((v) => v.toLowerCase().includes(q))).slice(0, 8);
        panel.replaceChildren();
        items.forEach((v) => {
            const el = document.createElement('div');
            el.className = 'cs-option';
            el.setAttribute('role', 'option');
            if (window.SmartMatch && q) el.appendChild(window.SmartMatch.highlight(v, q, 'cs-match'));
            else el.textContent = v;
            if (hints[v]) {
                const hint = document.createElement('span');
                hint.className = 'cs-option-desc';
                hint.textContent = ' ' + hints[v];
                el.appendChild(hint);
            }
            el.addEventListener('mousedown', (e) => e.preventDefault());
            el.addEventListener('click', () => pick(v));
            panel.appendChild(el);
        });
        active = -1;
        if (items.length) {
            if (panel.parentNode !== document.body) document.body.appendChild(panel);
            wrap.classList.add('cs-open');
            panel.classList.add('cs-panel-open');
            place();
        } else close();
    };

    input.addEventListener('focus', render);
    input.addEventListener('input', render);
    input.addEventListener('blur', close);
    input.addEventListener('keydown', (e) => {
        if (!wrap.classList.contains('cs-open')) return;
        if (e.key === 'ArrowDown') {
            e.preventDefault();
            active = (active + 1) % items.length;
            mark();
        } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            active = (active - 1 + items.length) % items.length;
            mark();
        } else if (e.key === 'Enter' && active >= 0) {
            e.preventDefault();
            pick(items[active]);
        } else if (e.key === 'Escape') {
            close();
        }
    });
}

function enhanceSelect(select) {
    if (select.dataset.csEnhanced || select.multiple || select.dataset.csSkip !== undefined) return;
    select.dataset.csEnhanced = '1';

    const wrap = document.createElement('div');
    wrap.className = 'cs-select';
    // Optional look (e.g. "status": coloured pill with a dot and a description per option).
    if (select.dataset.csVariant) wrap.classList.add('cs-variant-' + select.dataset.csVariant);
    select.parentNode.insertBefore(wrap, select);
    wrap.appendChild(select);

    const trigger = document.createElement('button');
    trigger.type = 'button';
    trigger.className = 'cs-trigger';
    // Not a tab stop: the invisible real <select> keeps focus, Tab order and native validation.
    trigger.tabIndex = -1;
    trigger.setAttribute('aria-hidden', 'true');
    trigger.innerHTML =
        '<span class="cs-trigger-label"></span>' +
        '<svg class="cs-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">' +
        '<path d="m6 9 6 6 6-6"/></svg>';
    wrap.appendChild(trigger);

    const panel = document.createElement('div');
    panel.className = 'cs-panel';
    panel.setAttribute('role', 'listbox');
    wrap.appendChild(panel);
    // Every list moves to <body> while open and is fixed to the viewport, so no card, dialog or
    // scrolling table around the field can clip it (a transformed ancestor would also re-anchor
    // position:fixed to itself). Do not turn this off: lists used to be cut at the card's edge.
    const floating = true;
    panel.classList.add('cs-panel-floating');
    const isStatus = wrap.classList.contains('cs-variant-status');

    const labelEl = trigger.querySelector('.cs-trigger-label');
    let triggerDot = null;
    let activeIndex = -1;

    // ---- Type-to-search: 7+ choices (or data-cs-search) get a search box; data-cs-nosearch
    // opts out. Uses the shared SmartMatch scorer; data-search="..." adds searchable text. ----
    let searchRow = null;
    let searchInput = null;
    let emptyEl = null;
    let query = '';

    function isSearchable() {
        if (isStatus || select.dataset.csNosearch !== undefined || !window.SmartMatch) return false;
        return select.dataset.csSearch !== undefined || select.options.length >= 7;
    }

    function ensureSearch() {
        if (searchRow) return;
        searchRow = document.createElement('div');
        searchRow.className = 'cs-search';
        searchInput = document.createElement('input');
        searchInput.type = 'text';
        searchInput.className = 'cs-search-input';
        searchInput.placeholder = 'Type to search…';
        searchInput.autocomplete = 'off';
        searchInput.spellcheck = false;
        searchInput.setAttribute('aria-label', 'Search options');
        searchRow.appendChild(searchInput);
        // Typing here must not look like an edit of the form's real field.
        ['input', 'change'].forEach(function (evt) {
            searchInput.addEventListener(evt, function (e) { e.stopPropagation(); });
        });
        searchInput.addEventListener('input', function () {
            query = searchInput.value;
            applyFilter();
            position();
        });
        searchInput.addEventListener('blur', function (e) {
            if (e.relatedTarget && wrap.contains(e.relatedTarget)) return;
            close();
        });
        // Panel clicks must not pull focus off the search box (it would blur-close the panel).
        panel.addEventListener('mousedown', function (e) {
            if (e.target !== searchInput) e.preventDefault();
        });
        emptyEl = document.createElement('div');
        emptyEl.className = 'cs-option-empty';
        emptyEl.textContent = 'No matches. Try a different spelling.';
    }

    function optionEls() {
        return Array.prototype.slice.call(panel.querySelectorAll('.cs-option'));
    }

    function visibleOptionEls() {
        return optionEls().filter(function (el) { return !el.hidden; });
    }

    function optionElFor(index) {
        return optionEls().filter(function (el) { return Number(el.dataset.index) === index; })[0] || null;
    }

    // Show only matching options, best first; an empty query restores the original order.
    function applyFilter() {
        const els = optionEls();
        const q = query.trim();
        if (emptyEl && emptyEl.parentNode) emptyEl.remove();
        els.forEach(function (el) {
            const nameEl = el.querySelector('.cs-option-name');
            if (nameEl) nameEl.textContent = select.options[Number(el.dataset.index)].textContent.trim() || ' ';
        });
        if (!q) {
            els.sort(function (a, b) { return Number(a.dataset.index) - Number(b.dataset.index); })
                .forEach(function (el) { el.hidden = false; panel.appendChild(el); });
            return;
        }
        const scored = els.map(function (el) {
            const opt = select.options[Number(el.dataset.index)];
            const s = opt.value === '' ? -1
                : window.SmartMatch.score(q, opt.textContent, (opt.dataset.search || '') + ' ' + (opt.dataset.desc || ''));
            return { el: el, opt: opt, s: s };
        });
        const hits = scored.filter(function (r) { return r.s !== -1; })
            .sort(function (a, b) { return a.s - b.s || Number(a.el.dataset.index) - Number(b.el.dataset.index); });
        scored.forEach(function (r) { r.el.hidden = r.s === -1; });
        hits.forEach(function (r) {
            panel.appendChild(r.el);
            const nameEl = r.el.querySelector('.cs-option-name');
            if (nameEl) nameEl.replaceChildren(window.SmartMatch.highlight(r.opt.textContent.trim(), q, 'cs-match'));
        });
        if (!hits.length) panel.appendChild(emptyEl);
        const first = hits.filter(function (r) { return !r.opt.disabled; })[0];
        activeIndex = first ? Number(first.el.dataset.index) : -1;
        highlightActive();
        const el = first && first.el;
        if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
    }

    function setQuery(text) {
        ensureSearch();
        query = text;
        searchInput.value = text;
        applyFilter();
        position();
    }

    function isOpen() {
        return wrap.classList.contains('cs-open');
    }

    // The status picker sits in a scrolling table, so its panel is fixed to the viewport
    // (and closed if the page scrolls).
    function positionFixed() {
        const r = trigger.getBoundingClientRect();
        const compact = !!wrap.closest('.dp-parts');
        panel.classList.toggle('cs-panel-compact', compact);
        const w = Math.min(isStatus ? 272 : Math.max(r.width, 176), window.innerWidth - 16);
        const left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8));
        const cap = compact ? 208 : 320;
        const below = window.innerHeight - r.bottom - 12;
        const above = r.top - 12;
        panel.style.width = w + 'px';
        panel.style.left = left + 'px';
        panel.style.right = 'auto';
        if (panel.scrollHeight > below && above > below) {
            wrap.classList.add('cs-open-up');
            panel.style.top = 'auto';
            panel.style.bottom = (window.innerHeight - r.top + 6) + 'px';
            panel.style.maxHeight = Math.min(cap, above) + 'px';
        } else {
            wrap.classList.remove('cs-open-up');
            panel.style.bottom = 'auto';
            panel.style.top = (r.bottom + 6) + 'px';
            panel.style.maxHeight = Math.min(cap, below) + 'px';
        }
    }

    function position() {
        positionFixed();
    }

    function open() {
        if (select.disabled || isOpen()) return;
        if (isSearchable()) {
            ensureSearch();
            query = '';
            searchInput.value = '';
        }
        rebuildPanel();
        if (floating) {
            document.body.appendChild(panel);
            panel.classList.add('cs-panel-open');
        }
        wrap.classList.add('cs-open');
        trigger.setAttribute('aria-expanded', 'true');
        activeIndex = select.selectedIndex;
        highlightActive();
        position();
        const activeEl = optionElFor(activeIndex);
        if (activeEl && activeEl.scrollIntoView) activeEl.scrollIntoView({ block: 'nearest' });
        // Short lists ease in one option after another. Opacity only: nothing moves or resizes.
        const items = optionEls();
        if (window.Motion && items.length <= 12 && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
            window.Motion.animate(Array.from(items), { opacity: [0, 1] },
                { duration: 0.22, delay: window.Motion.stagger(0.03) });
        }
        if (searchInput && isSearchable()) {
            searchInput.focus({ preventScroll: true });
            // Panel just became visible; retry once if the browser refused focus.
            if (document.activeElement !== searchInput) {
                requestAnimationFrame(function () {
                    if (isOpen()) searchInput.focus({ preventScroll: true });
                });
            }
        }
    }

    function close() {
        if (!isOpen()) return;
        // Return focus to the real <select> so Tab order continues.
        if (searchInput && document.activeElement === searchInput) select.focus({ preventScroll: true });
        wrap.classList.remove('cs-open');
        panel.classList.remove('cs-panel-open');
        // Do NOT clear 'cs-open-up' or the inline max-height here: the panel is still visible
        // during its closing transition and would jump to the top-anchored position.
        // position() resets both on every open.
        trigger.setAttribute('aria-expanded', 'false');
        activeIndex = -1;
    }

    function highlightActive() {
        optionEls().forEach(function (el) {
            el.classList.toggle('cs-active', Number(el.dataset.index) === activeIndex);
        });
    }

    // Walk the visible options (all, or search matches) in order, skipping disabled.
    function moveActive(delta) {
        const opts = visibleOptionEls();
        if (!opts.length) return;
        let pos = opts.findIndex(function (el) { return Number(el.dataset.index) === activeIndex; });
        for (let step = 0; step < opts.length; step++) {
            pos += delta;
            if (pos < 0) pos = opts.length - 1;
            if (pos > opts.length - 1) pos = 0;
            if (!select.options[Number(opts[pos].dataset.index)].disabled) break;
        }
        activeIndex = Number(opts[pos].dataset.index);
        highlightActive();
        const el = opts[pos];
        if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
    }

    function selectIndex(i) {
        if (i < 0 || i >= select.options.length || select.options[i].disabled) return;
        // Re-picking the current value of an auto-submitting select must not post again.
        if (i === select.selectedIndex && select.hasAttribute('data-autosubmit')) return;
        select.selectedIndex = i;
        sync();
        select.dispatchEvent(new Event('input', { bubbles: true }));
        select.dispatchEvent(new Event('change', { bubbles: true }));
    }

    function rebuildPanel() {
        const opts = Array.prototype.slice.call(select.options);
        if (!opts.length) {
            panel.innerHTML = '<div class="cs-option-empty">Nothing to choose from yet.</div>';
            return;
        }
        const withSearch = isSearchable();
        if (withSearch) ensureSearch();
        // Built with textContent, not an HTML string, so user-entered option text can't inject
        // HTML. Don't switch to innerHTML without escaping.
        panel.innerHTML = '';
        if (withSearch) panel.appendChild(searchRow);
        opts.forEach(function (opt, i) {
            const el = document.createElement('div');
            el.className = 'cs-option' + (opt.disabled ? ' cs-option-disabled' : '');
            el.setAttribute('role', 'option');
            el.dataset.index = i;
            // Per-option extras: data-tone paints a leading dot, data-desc a muted second line.
            if (opt.dataset.tone) {
                const dot = document.createElement('span');
                dot.className = 'cs-dot';
                dot.dataset.tone = opt.dataset.tone;
                el.appendChild(dot);
            }
            const body = document.createElement('span');
            body.className = 'cs-option-body';
            const name = document.createElement('span');
            name.className = 'cs-option-name';
            name.textContent = opt.textContent.trim() || ' ';
            body.appendChild(name);
            if (opt.dataset.desc) {
                const desc = document.createElement('span');
                desc.className = 'cs-option-desc';
                desc.textContent = opt.dataset.desc;
                body.appendChild(desc);
            }
            el.appendChild(body);
            panel.appendChild(el);
        });
        optionEls().forEach(function (el) {
            el.addEventListener('click', function () {
                const i = parseInt(el.dataset.index, 10);
                selectIndex(i);
                close();
            });
            // preventDefault on mousedown (like the .ac-combo-menu): else focus handling can close
            // the panel before the click registers.
            el.addEventListener('mousedown', function (e) { e.preventDefault(); });
        });
        syncSelectedMarker();
        // Options were rebuilt; keep the typed search applied.
        if (withSearch && query.trim()) applyFilter();
    }

    function syncSelectedMarker() {
        optionEls().forEach(function (el) {
            el.classList.toggle('cs-selected', Number(el.dataset.index) === select.selectedIndex);
        });
    }

    function syncTrigger() {
        const opt = select.options[select.selectedIndex];
        const text = opt ? opt.textContent.trim() : '';
        const nextText = text || ' ';
        const changed = labelEl.textContent !== nextText;
        if (changed) labelEl.textContent = nextText;
        // Fade new text in when script fills a dependent dropdown (not on first fill or no-op).
        if (changed && labelEl.dataset.csReady === '1') {
            labelEl.classList.remove('cs-label-in');
            void labelEl.offsetWidth;
            labelEl.classList.add('cs-label-in');
        }
        labelEl.dataset.csReady = '1';
        labelEl.classList.toggle('cs-placeholder', !!opt && select.selectedIndex === 0 && opt.value === '');
        // Tone dot on the trigger, and the tone on the wrapper so the variant can tint the pill.
        if (opt && opt.dataset.tone) {
            if (!triggerDot) {
                triggerDot = document.createElement('span');
                triggerDot.className = 'cs-dot';
                trigger.insertBefore(triggerDot, labelEl);
            }
            triggerDot.dataset.tone = opt.dataset.tone;
            wrap.dataset.tone = opt.dataset.tone;
        }
        wrap.classList.toggle('cs-disabled', select.disabled);
    }

    function sync() {
        syncTrigger();
        syncSelectedMarker();
    }

    // ---- .value interceptor: catches `select.value = x` from any script so the label stays in sync ----
    const valueDescriptor = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
    if (valueDescriptor && valueDescriptor.configurable) {
        Object.defineProperty(select, 'value', {
            configurable: true,
            enumerable: true,
            get: function () { return valueDescriptor.get.call(select); },
            set: function (v) {
                valueDescriptor.set.call(select, v);
                sync();
            },
        });
    }

    // ---- option-list rebuilds and disabled toggles from any script ----
    new MutationObserver(function () {
        rebuildPanel();
        syncTrigger();
    }).observe(select, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled'] });

    // ---- native events: a real 'change' still fires on native type-ahead; keep trigger synced and close ----
    select.addEventListener('change', function () { sync(); close(); });
    // a reset changes the value without any event on the list itself
    if (select.form) select.form.addEventListener('reset', function () { setTimeout(sync, 0); });
    select.addEventListener('focus', function () { wrap.classList.add('cs-focus'); });
    select.addEventListener('blur', function (e) {
        wrap.classList.remove('cs-focus');
        // Focus moving into the panel's own search box is not leaving.
        if (e.relatedTarget && panel.contains(e.relatedTarget)) return;
        close();
    });

    trigger.addEventListener('mousedown', function (e) { e.preventDefault(); });
    trigger.addEventListener('click', function () {
        if (select.disabled) return;
        select.focus({ preventScroll: true });
        if (isOpen()) close(); else open();
    });

    wrap.addEventListener('keydown', function (e) {
        if (select.disabled) return;
        const inSearch = !!searchInput && e.target === searchInput;
        if (e.key === 'Escape') { close(); return; }
        if (e.key === 'Tab') { close(); return; }
        if (!isOpen()) {
            if (e.key === 'Enter' || e.key === ' ' || e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                e.preventDefault();
                open();
            } else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey && isSearchable()) {
                // Typing on a focused dropdown opens it with that letter in the search box.
                e.preventDefault();
                open();
                setQuery(e.key);
            }
            return;
        }
        if (e.key === 'ArrowDown') { e.preventDefault(); moveActive(1); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); moveActive(-1); }
        else if (inSearch && e.key === ' ') { /* a space is just a space while typing */ }
        else if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            if (activeIndex >= 0) { selectIndex(activeIndex); close(); }
        }
    });

    // Page scripts rebuild rows with selects; drop these global listeners once it leaves the page.
    function onDocumentClick(e) {
        if (!wrap.isConnected) { detachGlobalListeners(); return; }
        if (isOpen() && !wrap.contains(e.target) && !panel.contains(e.target)) close();
    }
    function onWindowResize() {
        if (!wrap.isConnected) { detachGlobalListeners(); return; }
        if (isOpen()) position();
    }
    function onAnyScroll(e) {
        if (!wrap.isConnected) { detachGlobalListeners(); return; }
        if (isOpen() && !panel.contains(e.target)) close();
    }
    function detachGlobalListeners() {
        document.removeEventListener('click', onDocumentClick);
        window.removeEventListener('resize', onWindowResize);
        window.removeEventListener('scroll', onAnyScroll, true);
        if (floating) panel.remove();
    }
    document.addEventListener('click', onDocumentClick);
    window.addEventListener('resize', onWindowResize);
    window.addEventListener('scroll', onAnyScroll, true);

    rebuildPanel();
    sync();
}

// Enhance selects/date inputs that scripts insert after load (a native select opens the
// OS full-screen picker on phones), so every dropdown looks the same.
function watchForNewFormControls() {
    if (typeof MutationObserver !== 'function' || !document.body) return;
    const FIELD = 'select, input[list], input[type="date"], input[type="month"]';
    const roots = new Set();
    let scheduled = false;

    new MutationObserver((mutations) => {
        mutations.forEach((m) => {
            m.addedNodes.forEach((node) => {
                if (node.nodeType !== 1 || node.tagName === 'OPTION') return;
                if (node.matches(FIELD)) roots.add(node.parentNode);
                else if (node.querySelector(FIELD)) roots.add(node);
            });
        });
        if (!roots.size || scheduled) return;
        scheduled = true;
        queueMicrotask(() => {
            scheduled = false;
            roots.forEach((root) => {
                if (!root || !root.isConnected) return;
                initCustomSelects(root);
                initDatePickers(root);
            });
            roots.clear();
        });
    }).observe(document.body, { childList: true, subtree: true });
}

// Date/month picker: three of the app's own dropdowns (month, day, year) in place of every
// <input type="date"|"month">, small lists that stay compact on a phone.
// The real input stays in place (invisible; see .dp in style.css) as the submitted field and the
// thing page scripts read/set via `.value`, min, max, required and disabled.
// Like enhanceSelect(): a `.value` override and a MutationObserver keep the dropdowns in sync.
// Opt out with `data-dp-skip`. Safe to re-run (dataset.dpEnhanced).
const DP_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
    'August', 'September', 'October', 'November', 'December'];

function initDatePickers(root) {
    (root || document).querySelectorAll('input[type="date"], input[type="month"]').forEach(enhanceDateInput);
}

function enhanceDateInput(input) {
    if (input.dataset.dpEnhanced || input.dataset.dpSkip !== undefined) return;
    input.dataset.dpEnhanced = '1';
    const monthMode = input.type === 'month';

    const pad = (n) => String(n).padStart(2, '0');
    const toIso = (y, m, d) => monthMode ? `${y}-${pad(m + 1)}` : `${y}-${pad(m + 1)}-${pad(d)}`;
    // Parse as plain numbers: new Date("YYYY-MM-DD") is UTC and can land on the previous day.
    function parse(value) {
        const m = monthMode ? /^(\d{4})-(\d{2})$/.exec(value || '') : /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || '');
        return m ? { y: +m[1], m: +m[2] - 1, d: monthMode ? 1 : +m[3] } : null;
    }
    const daysIn = (y, m) => new Date(y, m + 1, 0).getDate();
    const today = new Date();
    const inRange = (iso) => !((input.min && iso < input.min) || (input.max && iso > input.max));

    const wrap = document.createElement('div');
    wrap.className = 'dp';
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    input.tabIndex = -1;

    const parts = document.createElement('div');
    parts.className = 'dp-parts';
    parts.setAttribute('role', 'group');
    const labelEl = input.id ? document.querySelector(`label[for="${input.id}"]`) : null;
    if (labelEl) parts.setAttribute('aria-label', labelEl.textContent.trim());
    wrap.appendChild(parts);

    function makeSelect(name) {
        const s = document.createElement('select');
        s.className = 'dp-select';
        s.dataset.csNosearch = '';      // a short list: no search box
        s.setAttribute('aria-label', name);
        parts.appendChild(s);
        enhanceSelect(s);               // the app's own compact dropdown, not the phone's full-screen list
        return s;
    }
    const selM = makeSelect('Month');
    const selD = monthMode ? null : makeSelect('Day');
    const selY = makeSelect('Year');

    function option(select, value, text, disabled) {
        const o = document.createElement('option');
        o.value = String(value);
        o.textContent = text;
        if (disabled) o.disabled = true;
        select.appendChild(o);
    }

    // A month is unavailable when it falls wholly before the minimum or after the maximum.
    function monthOff(y, m) {
        const first = toIso(y, m, 1), last = toIso(y, m, daysIn(y, m));
        return !!((input.min && last < input.min) || (input.max && first > input.max));
    }

    // Rebuild the three lists from the current value, min and max.
    function build() {
        const p = parse(input.value);
        const lo = parse(input.min), hi = parse(input.max);
        const y0 = lo ? lo.y : Math.min(today.getFullYear() - 10, p ? p.y : 9999);
        const y1 = hi ? hi.y : Math.max(today.getFullYear() + 5, p ? p.y : 0);
        const y = p ? p.y : (selY.value === '' ? null : +selY.value);
        const m = p ? p.m : (selM.value === '' ? null : +selM.value);
        // Read before the lists are emptied, or a day picked before the month and year is lost.
        const day = p ? String(p.d) : (selD ? selD.value : '');

        selY.replaceChildren();
        option(selY, '', 'Year');
        for (let yy = y1; yy >= y0; yy -= 1) option(selY, yy, yy, false);
        selM.replaceChildren();
        option(selM, '', 'Month');
        DP_MONTHS.forEach((name, i) => option(selM, i, name, y !== null && monthOff(y, i)));
        if (selD) {
            selD.replaceChildren();
            option(selD, '', 'Day');
            const n = y !== null && m !== null ? daysIn(y, m) : 31;
            for (let d = 1; d <= n; d += 1) {
                option(selD, d, d, y !== null && m !== null && !inRange(toIso(y, m, d)));
            }
        }
        selY.value = y === null ? '' : String(y);
        selM.value = m === null ? '' : String(m);
        if (selD) selD.value = day;
        [selM, selD, selY].forEach((s) => { if (s) s.disabled = input.disabled; });
        wrap.classList.toggle('dp-disabled', input.disabled);
    }

    const valueDescriptor = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');

    // A choice in any list: once month, day and year are all set the field holds that date.
    function onPick() {
        const y = selY.value, m = selM.value;
        const keepDay = selD ? selD.value : '1';
        let iso = '';
        if (y !== '' && m !== '' && keepDay !== '') {
            const d = Math.min(+keepDay, daysIn(+y, +m));
            iso = toIso(+y, +m, d);
            if (input.max && iso > input.max) iso = input.max;
            if (input.min && iso < input.min) iso = input.min;
        }
        valueDescriptor.set.call(input, iso);
        build();
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));
    }
    parts.addEventListener('change', (e) => { e.stopPropagation(); onPick(); });
    // A half-picked date leaves the field blank, which would be saved as today.
    if (input.form) input.form.addEventListener('submit', (e) => {
        if (input.value || ![selM, selD, selY].some((s) => s && s.value !== '')) return;
        e.preventDefault();
        e.stopPropagation();
        showToast('Finish the date, or leave all of it blank.', 'warning');
    }, true);

    Object.defineProperty(input, 'value', {
        configurable: true,
        enumerable: true,
        get() { return valueDescriptor.get.call(input); },
        set(v) { valueDescriptor.set.call(input, v); build(); },
    });

    new MutationObserver(build)
        .observe(input, { attributes: true, attributeFilter: ['min', 'max', 'disabled', 'required'] });

    // A label click or a validation focus on the hidden field lands on the first list.
    input.addEventListener('focus', () => selM.focus({ preventScroll: true }));

    build();
}
