// Dispatch warnings, smart tables and lists
// (Part of the app's main script; loaded in order by base.html.)

function initDispatchQtyWarnings() {
    document.querySelectorAll('.dispatch-qty-input').forEach((input) => {
        const requested = parseInt(input.dataset.requestedQty, 10);
        const form = input.closest('form');
        if (Number.isNaN(requested)) return;

        function sync() {
            const val = parseInt(input.value, 10);
            const overLimit = !Number.isNaN(val) && val > requested;
            const differs = !Number.isNaN(val) && val !== requested && !overLimit;
            input.classList.toggle('dispatch-qty-invalid', overLimit);
            input.classList.toggle('dispatch-qty-diff', differs);
            input.setCustomValidity(overLimit ? `Can't dispatch more than the ${requested} requested.` : '');
        }

        input.addEventListener('input', sync);
        sync();

        if (form) {
            form.addEventListener('submit', (e) => {
                if (form.dataset.dispatchConfirmed === '1') { delete form.dataset.dispatchConfirmed; return; }
                const val = parseInt(input.value, 10);

                if (!Number.isNaN(val) && val > requested) {
                    e.preventDefault();
                    input.reportValidity();
                    return;
                }

                if (Number.isNaN(val) || val === requested) return;

                const message = `This branch requested ${requested}. You're about to dispatch ${val} instead, which is less than what was asked for.`;
                if (!window.appConfirm) {
                    if (!confirm(message + ' Continue?')) e.preventDefault();
                    return;
                }
                e.preventDefault();
                e.stopImmediatePropagation();
                const submitter = e.submitter || null;
                window.appConfirm({ title: 'Dispatch less than requested?', detail: message, ok: 'Dispatch ' + val, tone: 'accent' })
                    .then((ok) => {
                        if (!ok) return;
                        form.dataset.dispatchConfirmed = '1';
                        if (form.requestSubmit) form.requestSubmit(submitter && submitter.form === form ? submitter : undefined);
                        else form.submit();
                    });
            });
        }
    });
}

// Keeps a paginated list's top edge at the same scroll position on every Prev/Next,
// since a shorter page clamps scrollTop and leaves the user mid-table on a taller one.
function scrollPaginatedContainerIntoView(container) {
    const behavior = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
    container.scrollIntoView({ behavior, block: 'start' });
}

// Opt-in: data-fit-to="<selector>" on a [data-smart-table] makes its card as tall as the
// matched card, shows as many rows as fit and spreads leftover pixels so the table ends
// flush with pagination. Re-fits on reference or window resize; under the two-column
// breakpoint it uses its own data-page-size.
function setupFitToSibling(container, getRows, setRows) {
    const refSel = container.dataset.fitTo;
    const card = container.closest('.card');
    const ref = refSel && card && card.parentElement
        ? (document.querySelector(refSel) || null) : null;
    const table = container.querySelector('.smart-table');
    if (!ref || !card || !table) return;

    const baseRows = getRows();
    const wide = window.matchMedia('(min-width: 64.0625rem)');
    let queued = false;

    function fit() {
        if (!container.isConnected) { stop(); return; }
        if (!wide.matches) {
            container.style.removeProperty('--fit-row-h');
            if (getRows() !== baseRows) setRows(baseRows);
            return;
        }
        const tbody = table.querySelector('tbody');
        const rows = Array.prototype.filter.call(tbody.rows, (r) => r.style.display !== 'none');
        if (!rows.length) return;
        // Natural row height, measured without the previous fit's stretch. Every row is measured
        // (hidden ones shown for an instant, no repaint), so the answer is the same on every page.
        container.style.removeProperty('--fit-row-h');
        const everyRow = Array.prototype.slice.call(tbody.rows);
        const shown = everyRow.map((r) => r.style.display);
        everyRow.forEach((r) => { r.style.display = ''; });
        const rowH = everyRow.reduce((max, r) => Math.max(max, r.offsetHeight), 0);
        everyRow.forEach((r, i) => { r.style.display = shown[i]; });
        if (!rowH) return;
        const h = (sel) => { const el = sel instanceof Element ? sel : card.querySelector(sel); return el ? el.offsetHeight : 0; };
        const pag = container.querySelector('.smart-pagination');
        const pagH = (pag && pag.offsetHeight) || 62;
        const avail = card.clientHeight - h('.card-header') - h(container.querySelector('.table-toolbar'))
            - h(table.querySelector('thead')) - pagH - h('.pg-foot');
        const n = Math.max(5, Math.floor(avail / rowH));
        if (n !== getRows()) setRows(n);
        if (avail > 0) container.style.setProperty('--fit-row-h', Math.max(rowH, avail / n) + 'px');
    }

    function schedule() {
        if (queued) return;
        queued = true;
        requestAnimationFrame(() => { queued = false; fit(); });
    }

    let ro = null;
    function stop() {
        if (ro) ro.disconnect();
        window.removeEventListener('resize', schedule);
    }
    if (typeof ResizeObserver === 'function') {
        ro = new ResizeObserver(schedule);
        ro.observe(ref);
        // Surrounding parts (title, search, pagination) change height on wrap or font load: re-fit.
        ['.card-header', '.table-toolbar', '.smart-pagination', '.pg-foot'].forEach((sel) => {
            const el = card.querySelector(sel);
            if (el) ro.observe(el);
        });
    }
    window.addEventListener('resize', schedule);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(schedule);
    schedule();
}

// ---- Click-to-sort headers ----
// A header becomes a button cycling ascending, descending, original (aria-sort).
// Column type comes from its cells: numbers (money, %, mL) numeric, dates by time,
// else text with embedded numbers in order. Empty/"None" cells sink to the bottom.
// Skipped when unsafe (spanning cells, input rows, misaligned header). data-no-sort opts out.
const SORT_BLANK = /^(|none|n\/a|not costed|-|—|–)$/i;
const SORT_NUMBER = /^[+\-−]?\d*\.?\d+(?:e\d+)?\s*(%|ml|l|g|kg|u|x|pcs?|bottles?)?$/i;
const SORT_LEADING = /^[+\-−]?\d*\.?\d+(?!\d*-\d)\s*[a-z%\/]/i;
const SORT_DATE = /\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}|\b\d{4}-\d{2}-\d{2}\b/i;

function sortCellText(cell) {
    if (!cell) return '';
    if (cell.dataset.sortValue !== undefined) return cell.dataset.sortValue;
    return cell.textContent.replace(/\s+/g, ' ').trim();
}

function sortColumnKind(values) {
    const filled = values.filter((v) => !SORT_BLANK.test(v));
    if (!filled.length) return 'text';
    const clean = (v) => v.replace(/[₱$,\s]/g, (m) => (m === ' ' ? ' ' : '')).replace('−', '-').trim();
    if (filled.every((v) => SORT_NUMBER.test(clean(v)))) return 'number';
    if (filled.every((v) => SORT_DATE.test(v) && !Number.isNaN(Date.parse(v.replace(/\s+/g, ' '))))) return 'date';
    // "₱0.13 / milliliter", "20 liter", "85 units": a number up front, then a unit.
    if (filled.every((v) => SORT_LEADING.test(clean(v)))) return 'leading';
    return 'text';
}

function sortValueOf(text, kind) {
    if (SORT_BLANK.test(text)) return null;
    if (kind === 'number' || kind === 'leading') return parseFloat(text.replace(/[₱$,\s]/g, '').replace('−', '-'));
    if (kind === 'date') return Date.parse(text.replace(/\s+/g, ' '));
    return text;
}

function makeSortable(table, rowsOf, applyOrder) {
    if (!table || table.dataset.sortReady || table.hasAttribute('data-no-sort')) return;
    const thead = table.tHead;
    const tbody = table.tBodies[0];
    if (!thead || !tbody || thead.rows.length !== 1) return;
    const heads = Array.prototype.slice.call(thead.rows[0].cells);
    const rows = rowsOf();
    if (rows.length < 3) return;
    if (table.querySelector('[colspan], [rowspan]')) return;
    if (tbody.querySelector('input, select, textarea')) return;
    if (rows.some((r) => r.cells.length !== heads.length)) return;
    table.dataset.sortReady = '1';

    const original = rows.slice();
    let active = null;
    let dir = 0;

    heads.forEach((th, col) => {
        const label = th.textContent.replace(/\s+/g, ' ').trim();
        if (!label || th.querySelector('button, input, select, a')) return;
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'th-sort';
        btn.append(label);
        const caret = document.createElement('span');
        caret.className = 'th-caret';
        caret.setAttribute('aria-hidden', 'true');
        btn.appendChild(caret);
        th.replaceChildren(btn);
        th.classList.add('is-sortable');
        btn.addEventListener('click', () => {
            dir = active === th ? (dir === 1 ? -1 : (dir === -1 ? 0 : 1)) : 1;
            active = dir === 0 ? null : th;
            heads.forEach((h) => {
                if (h === th && dir !== 0) h.setAttribute('aria-sort', dir === 1 ? 'ascending' : 'descending');
                else h.removeAttribute('aria-sort');
            });
            let ordered;
            if (dir === 0) {
                ordered = original.slice();
            } else {
                const cells = original.map((r) => sortCellText(r.cells[col]));
                const kind = sortColumnKind(cells);
                const keyed = original.map((r, i) => ({ r, i, v: sortValueOf(cells[i], kind) }));
                keyed.sort((a, b) => {
                    if (a.v === null && b.v === null) return a.i - b.i;
                    if (a.v === null) return 1;
                    if (b.v === null) return -1;
                    const c = kind === 'text'
                        ? a.v.localeCompare(b.v, undefined, { numeric: true, sensitivity: 'base' })
                        : a.v - b.v;
                    return (c * dir) || (a.i - b.i);
                });
                ordered = keyed.map((k) => k.r);
            }
            ordered.forEach((r) => tbody.appendChild(r));
            applyOrder(ordered);
        });
    });
}

// Plain (non-paginated) tables: dashboards, detail pages, short lists.
function initPlainTableSort() {
    document.querySelectorAll('.table-wrap table').forEach((table) => {
        if (table.closest('[data-smart-table]')) return;
        const tbody = table.tBodies[0];
        if (!tbody) return;
        makeSortable(table, () => Array.prototype.slice.call(tbody.rows), () => {});
    });
}

// A table region that really scrolls must be reachable by keyboard.
function initScrollableTableRegions() {
    // Phone tables are stacked cards (680px): nothing scrolls, so skip layout reads.
    if (window.matchMedia('(max-width: 680px)').matches) return;
    document.querySelectorAll('.table-wrap').forEach((wrap) => {
        const scrolls = wrap.scrollHeight > wrap.clientHeight + 1 || wrap.scrollWidth > wrap.clientWidth + 1;
        if (scrolls && !wrap.hasAttribute('tabindex')) {
            wrap.tabIndex = 0;
            wrap.setAttribute('role', 'region');
            const heading = wrap.closest('.card') && wrap.closest('.card').querySelector('h2');
            wrap.setAttribute('aria-label', (heading ? heading.textContent.trim() + ' table' : 'Table') + ', scrollable');
        }
    });
}

// ---- Shared table helpers: page sizes, numbered pages, Export CSV, Columns menu ----
const PAGE_SIZES = [10, 25, 50, 100];

function readPref(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
}

function writePref(key, value) {
    try { window.localStorage.setItem(key, value); } catch (e) { /* private mode: not remembered */ }
}

// 1 2 3 ... 9 10 with the current page marked; a handful of buttons, never the whole list.
// Always the same number of slots (up to 7) so the bar never changes width while paging:
// 1 2 3 4 5 … N near the start, 1 … N-4 … N near the end, 1 … p-1 p p+1 … N in the middle.
function renderPageNumbers(el, page, total) {
    const SLOTS = 7;
    let list;
    if (total <= SLOTS) {
        list = Array.from({ length: total }, (_, i) => i + 1);
    } else if (page <= 4) {
        list = [1, 2, 3, 4, 5, 0, total];
    } else if (page >= total - 3) {
        list = [1, 0, total - 4, total - 3, total - 2, total - 1, total];
    } else {
        list = [1, 0, page - 1, page, page + 1, 0, total];
    }
    el.replaceChildren();
    list.forEach((n) => {
        if (!n) {
            const gap = document.createElement('span');
            gap.className = 'smart-gap';
            gap.textContent = '…';
            gap.setAttribute('aria-hidden', 'true');
            el.appendChild(gap);
            return;
        }
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'smart-page-btn' + (n === page ? ' is-current' : '');
        b.dataset.goto = String(n);
        b.textContent = String(n);
        if (n === page) b.setAttribute('aria-current', 'page');
        b.setAttribute('aria-label', 'Page ' + n);
        el.appendChild(b);
    });
}

// A cell that starts with = + - @ would run as a formula in Excel; a plain number is left alone.
function csvCell(text) {
    let t = String(text || '').replace(/\s+/g, ' ').trim();
    if (/^[=+\-@]/.test(t) && !/^[+\-−]?[\d.,]+(?:\s?[a-z%₱]*)?$/i.test(t)) t = "'" + t;
    return '"' + t.replace(/"/g, '""') + '"';
}

function downloadCsv(filename, rows) {
    const body = '\ufeff' + rows.map((r) => r.map(csvCell).join(',')).join('\r\n');
    const url = URL.createObjectURL(new Blob([body], { type: 'text/csv;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
}

// A small menu that floats over the page (never clipped by a card), closed by click-away, Esc or scroll.
function openFloatingMenu(anchor, build) {
    const panel = document.createElement('div');
    panel.className = 'cs-panel cs-panel-floating cs-panel-open tool-menu';
    panel.setAttribute('role', 'menu');
    build(panel);
    document.body.appendChild(panel);
    const r = anchor.getBoundingClientRect();
    panel.style.width = 'max-content';
    const w = Math.min(Math.max(150, panel.offsetWidth + 2), 260, window.innerWidth - 16);
    panel.style.width = w + 'px';
    panel.style.left = Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8)) + 'px';
    const below = window.innerHeight - r.bottom - 12;
    let upward = false;
    // .cs-panel brings its own top/right (it normally sits inside a select), so set all four edges.
    panel.style.right = 'auto';
    if (panel.scrollHeight > below && r.top - 12 > below) {
        upward = true;
        panel.style.top = 'auto';
        panel.style.bottom = (window.innerHeight - r.top + 6) + 'px';
        panel.style.maxHeight = Math.min(300, r.top - 12) + 'px';
    } else {
        panel.style.bottom = 'auto';
        panel.style.top = (r.bottom + 6) + 'px';
        panel.style.maxHeight = Math.min(300, below) + 'px';
    }
    let closed = false;
    function close() {
        if (closed) return;
        closed = true;
        panel.style.pointerEvents = 'none';
        if (window.HAFx) window.HAFx.menuOut(panel, () => panel.remove()); else panel.remove();
        document.removeEventListener('mousedown', onDown, true);
        document.removeEventListener('keydown', onKey, true);
        window.removeEventListener('scroll', onScroll, true);
        anchor.setAttribute('aria-expanded', 'false');
    }
    function onDown(e) { if (!panel.contains(e.target) && !anchor.contains(e.target)) close(); }
    function onKey(e) { if (e.key === 'Escape') { close(); anchor.focus(); } }
    function onScroll(e) { if (!panel.contains(e.target)) close(); }
    document.addEventListener('mousedown', onDown, true);
    document.addEventListener('keydown', onKey, true);
    window.addEventListener('scroll', onScroll, true);
    anchor.setAttribute('aria-expanded', 'true');
    if (window.HAFx) window.HAFx.menuIn(panel, upward);
    return close;
}

const TOOL_ICONS = {
    select: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M8 12l3 3 5-6"/>',
    export: '<path d="M12 3v12m0 0l-4-4m4 4l4-4M4 17v3h16v-3"/>',
    columns: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M15 4v16"/>'
};

function toolButton(label, icon) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn btn-ghost btn-sm table-tool-btn';
    b.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + TOOL_ICONS[icon] + '</svg><span></span>';
    b.querySelector('span').textContent = label;
    return b;
}

// Adds "Columns" and "Export CSV" to a smart table's toolbar. Opt out with data-no-tools.
function addTableTools(container, table, getFiltered) {
    if ('noTools' in container.dataset) return;
    const toolbar = container.querySelector('.table-toolbar');
    const headRow = table.querySelector('thead tr');
    if (!toolbar || !headRow) return;
    const heads = Array.prototype.slice.call(headRow.children);
    const rowsAll = Array.prototype.slice.call(table.querySelectorAll('tbody tr'));
    if (!rowsAll.length || rowsAll.some((r) => r.querySelector('td[colspan]'))) return;

    // Data columns only: a header with no words is an action or toggle column.
    const label = (th) => th.textContent.replace(/\s+/g, ' ').trim();
    const cols = heads.map((th, i) => ({ i, name: label(th) })).filter((c) => c.name);
    if (cols.length < 2) return;

    const tools = document.createElement('div');
    tools.className = 'table-tools';
    toolbar.appendChild(tools);

    const allTables = Array.prototype.slice.call(document.querySelectorAll('[data-smart-table] .smart-table'));
    const prefKey = 'ha-cols:' + window.location.pathname + ':' + allTables.indexOf(table);
    let hidden = [];
    try { hidden = JSON.parse(readPref(prefKey) || '[]').filter((n) => cols.some((c) => c.i === n)); } catch (e) { hidden = []; }

    function applyHidden() {
        Array.prototype.forEach.call(table.rows, (row) => {
            Array.prototype.forEach.call(row.children, (cell, i) => cell.classList.toggle('col-off', hidden.indexOf(i) !== -1));
        });
    }
    applyHidden();

    const colBtn = toolButton('Columns', 'columns');
    colBtn.classList.add('tool-cols');
    colBtn.setAttribute('aria-haspopup', 'menu');
    colBtn.setAttribute('aria-expanded', 'false');
    tools.appendChild(colBtn);
    colBtn.addEventListener('click', () => {
        if (colBtn.getAttribute('aria-expanded') === 'true') return;
        openFloatingMenu(colBtn, (panel) => {
            panel.classList.add('tool-menu-cols');
            const title = document.createElement('div');
            title.className = 'tool-menu-title';
            const heading = document.createElement('span');
            heading.textContent = 'Show columns';
            const count = document.createElement('span');
            count.className = 'tool-menu-count';
            const all = document.createElement('button');
            all.type = 'button';
            all.className = 'tool-menu-all';
            all.textContent = 'Show all';
            title.appendChild(heading);
            title.appendChild(count);
            panel.appendChild(title);
            const boxes = [];
            const sync = () => {
                const left = cols.length - hidden.length;
                count.textContent = left + ' of ' + cols.length;
                all.hidden = hidden.length === 0;
                boxes.forEach((b) => {
                    b.disabled = b.checked && left <= 1;
                    b.parentNode.classList.toggle('is-locked', b.disabled);
                    b.parentNode.title = b.disabled ? 'At least one column stays on' : '';
                });
            };
            all.addEventListener('click', () => {
                hidden = [];
                writePref(prefKey, '[]');
                applyHidden();
                boxes.forEach((b) => { b.checked = true; });
                sync();
            });
            cols.forEach((c) => {
                const row = document.createElement('label');
                row.className = 'tool-menu-row';
                const box = document.createElement('input');
                box.type = 'checkbox';
                box.className = 'tool-switch';
                box.checked = hidden.indexOf(c.i) === -1;
                box.addEventListener('change', () => {
                    if (!box.checked && cols.length - hidden.length <= 1) { box.checked = true; return; }
                    hidden = box.checked ? hidden.filter((n) => n !== c.i) : hidden.concat(c.i);
                    writePref(prefKey, JSON.stringify(hidden));
                    applyHidden();
                    if (box.checked && window.HAFx) {
                        window.HAFx.cellsIn(Array.prototype.map.call(table.rows, (row) => row.children[c.i]).filter(Boolean));
                    }
                    sync();
                });
                boxes.push(box);
                const text = document.createElement('span');
                text.textContent = c.name;
                row.appendChild(text);
                row.appendChild(box);
                panel.appendChild(row);
            });
            const foot = document.createElement('div');
            foot.className = 'tool-menu-foot';
            foot.appendChild(all);
            panel.appendChild(foot);
            sync();
        });
    });

    function exportRows(list) {
        const shown = cols.filter((c) => hidden.indexOf(c.i) === -1);
        const data = [shown.map((c) => c.name)];
        list.forEach((row) => {
            data.push(shown.map((c) => sortCellText(row.children[c.i])));
        });
        const heading = container.closest('.card') && container.closest('.card').querySelector('h2');
        const base = (heading ? heading.textContent : document.title).trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'table';
        downloadCsv(base + '-' + new Date().toISOString().slice(0, 10) + '.csv', data);
    }
    container._exportRows = exportRows;

    // data-no-export: the page already has its own export button in the card header.
    if (!('noExport' in container.dataset)) {
        const exportBtn = toolButton('Export CSV', 'export');
        tools.appendChild(exportBtn);
        exportBtn.addEventListener('click', () => {
            exportRows(getFiltered());
            const label = exportBtn.querySelector('span');
            const before = label.textContent;
            label.textContent = 'Exported';
            if (window.HAFx) window.HAFx.pop(exportBtn);
            setTimeout(() => { label.textContent = before; }, 1400);
        });
    }
    return tools;
}

// Opt-in (data-bulk on the [data-smart-table]): a "Select" button shows a tick box on each row and
// a bar to export the ticked rows or run one action on them (data-bulk-action="Mark paid" sends
// each ticked row's form[data-bulk-form] to the same address a single click would, one by one).
function addBulkSelect(container, table, getFiltered) {
    if (!('bulk' in container.dataset)) return;
    const tools = container.querySelector('.table-tools');
    const toolbar = container.querySelector('.table-toolbar');
    if (!toolbar) return;
    const host = tools || (() => {
        const t = document.createElement('div');
        t.className = 'table-tools';
        toolbar.appendChild(t);
        return t;
    })();
    const rows = Array.prototype.slice.call(table.querySelectorAll('tbody tr'));
    const actionName = container.dataset.bulkAction || '';
    const boxes = new Map();

    rows.forEach((row) => {
        const first = row.children[0];
        if (!first) return;
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.className = 'bulk-box';
        box.setAttribute('aria-label', 'Select row');
        first.insertBefore(box, first.firstChild);
        boxes.set(row, box);
        box.addEventListener('change', () => {
            if (box.checked && window.HAFx) window.HAFx.pop(box);
            update();
        });
    });

    const bar = document.createElement('div');
    bar.className = 'bulk-bar';
    bar.hidden = true;
    bar.innerHTML = '<span class="bulk-count" aria-live="polite"></span>' +
        '<button type="button" class="btn btn-ghost btn-sm" data-bulk="all">Select all matching</button>' +
        '<button type="button" class="btn btn-ghost btn-sm" data-bulk="export">Export selected</button>' +
        (actionName ? '<button type="button" class="btn btn-accent btn-sm" data-bulk="act"></button>' : '') +
        '<button type="button" class="btn btn-ghost btn-sm" data-bulk="clear">Clear</button>';
    toolbar.insertAdjacentElement('afterend', bar);
    const actBtn = bar.querySelector('[data-bulk="act"]');

    const selected = () => rows.filter((r) => boxes.get(r) && boxes.get(r).checked);
    function update() {
        const n = selected().length;
        const wasHidden = bar.hidden;
        bar.hidden = !container.classList.contains('bulk-on') || n === 0;
        if (wasHidden && !bar.hidden && window.HAFx) window.HAFx.slideIn(bar);
        const countEl = bar.querySelector('.bulk-count');
        if (window.HAFx && !bar.hidden) window.HAFx.countTo(countEl, n, ' selected');
        else { countEl.textContent = n + ' selected'; delete countEl.dataset.fxN; }
        if (actBtn) actBtn.textContent = actionName + ' (' + n + ')';
    }

    const selBtn = toolButton('Select', 'select');
    selBtn.setAttribute('aria-pressed', 'false');
    host.insertBefore(selBtn, host.firstChild);
    selBtn.addEventListener('click', () => {
        const on = container.classList.toggle('bulk-on');
        selBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
        if (on && window.HAFx) window.HAFx.rowsIn(rows.filter((r) => r.style.display !== 'none'));
        if (!on) boxes.forEach((b) => { b.checked = false; });
        update();
    });

    bar.addEventListener('click', (e) => {
        const b = e.target.closest('[data-bulk]');
        if (!b) return;
        const kind = b.dataset.bulk;
        if (kind === 'clear') { boxes.forEach((x) => { x.checked = false; }); update(); }
        else if (kind === 'all') { getFiltered().forEach((r) => { if (boxes.get(r)) boxes.get(r).checked = true; }); update(); }
        else if (kind === 'export' && container._exportRows) container._exportRows(selected());
        else if (kind === 'act') runBulkAction(selected(), actionName, b);
    });
}

// Sends each ticked row's form to its own address, one after the other, then says how it went.
async function runBulkAction(list, actionName, button) {
    const forms = list.map((r) => r.querySelector('form[data-bulk-form]')).filter(Boolean);
    if (!forms.length) return;
    const ok = window.appConfirm
        ? await window.appConfirm({ title: actionName + ' for ' + forms.length + ' selected?', detail: 'Each one is done the same way as its own button, and each is logged.', ok: actionName, tone: 'accent' })
        : confirm(actionName + ' for ' + forms.length + ' selected?');
    if (!ok) return;
    button.disabled = true;
    let done = 0;
    for (const form of forms) {
        try {
            const res = await fetch(form.action, { method: 'POST', body: new FormData(form), credentials: 'same-origin', redirect: 'follow' });
            if (res.ok) done++;
        } catch (e) { /* counted as not done */ }
    }
    button.disabled = false;
    const failed = forms.length - done;
    const message = done + ' of ' + forms.length + ' done' + (failed ? '; ' + failed + ' failed, try those again.' : '.');
    if (window.showDoneDialog && !failed) window.showDoneDialog({ title: actionName + ' finished', message });
    else if (typeof showToast === 'function') showToast(message, failed ? 'warning' : 'success');
    setTimeout(() => window.location.reload(), failed ? 1500 : 2200);
}

// "batch" -> "batches", "branch" -> "branches", "SKU" -> "SKUs": the count line's plural.
function countWord(word, count) {
    if (count === 1) return word;
    if (/(ch|sh|s|x|z)$/i.test(word)) return word + 'es';
    return /[^aeiou]y$/i.test(word) ? word.slice(0, -1) + 'ies' : word + 's';
}

function initSmartTables() {
    document.querySelectorAll('[data-smart-table]').forEach((container) => {
        // A page with a filter bar has one search box: typing narrows the rows here, Enter or Apply searches every record.
        const filterForm = 'searchFromFilter' in container.dataset ? document.querySelector('.list-filter') : null;
        const input = filterForm ? filterForm.querySelector('input[name="q"]') : container.querySelector('.smart-search-input');
        // A link like /admin/products?q=A1-50ML (from the Ctrl K box) pre-fills the first table's search.
        if (input && !input.value && !document.querySelector('.list-filter') && !document.querySelector('.smart-search-input[data-q-applied]')) {
            const preset = new URLSearchParams(window.location.search).get('q');
            if (preset) { input.value = preset; input.dataset.qApplied = '1'; }
        }

        const filterSelect = container.querySelector('.smart-filter-select');
        const filterKey = filterSelect ? (filterSelect.dataset.filterKey || 'filter') : null;
        const table = container.querySelector('.smart-table');
        if (!table) return;

        const tbody = table.querySelector('tbody');
        let rows = Array.prototype.slice.call(tbody.querySelectorAll('tr'));
        const noMatch = container.querySelector('.smart-no-match');
        const pagination = container.querySelector('.smart-pagination');
        const pageInfo = container.querySelector('.smart-page-info');
        const prevBtn = container.querySelector('[data-page-prev]');
        const nextBtn = container.querySelector('[data-page-next]');
        const countTarget = container.dataset.countTarget ? document.getElementById(container.dataset.countTarget) : null;
        const countLabel = container.dataset.countLabel || 'row';
        const fitted = !!container.dataset.fitTo;
        const defaultSize = parseInt(container.dataset.pageSize, 10) || 10;
        let pageSize = defaultSize;
        if (!fitted) {
            const saved = parseInt(readPref('ha-page-size'), 10);
            if (PAGE_SIZES.indexOf(saved) !== -1) pageSize = saved;
        }

        const rowText = new Map();
        rows.forEach((r) => {
            const visible = r.textContent.replace(/\s+/g, ' ').trim().toLowerCase();
            const extra = (r.dataset.search || '').toLowerCase();
            rowText.set(r, extra && extra !== visible ? visible + ' ' + extra : visible);
        });

        // Opt-in (table-collapsible, mobile CSS): each row's card starts collapsed to its
        // .mobile-inline-anchor/.mobile-inline-action, with a "Details" bar to reveal the rest.
        if (table.classList.contains('table-collapsible')) {
            rows.forEach((row) => {
                const toggleBtn = row.querySelector('.row-toggle-btn');
                if (!toggleBtn) return;
                toggleBtn.addEventListener('click', () => {
                    const expanded = row.classList.toggle('row-expanded');
                    toggleBtn.setAttribute('aria-expanded', expanded ? 'true' : 'false');
                });
            });
        }

        // Opt-in: a [data-show-empty] tick box; unticked, rows marked data-empty stay out.
        const showEmpty = (container.closest('.card') || container).querySelector('[data-show-empty]');
        let filtered = rows.slice();
        let page = 1;

        // "Showing 1 to 8 of 31" at the left of the pagination bar.
        let rangeEl = null;
        if (pagination) {
            rangeEl = document.createElement('span');
            rangeEl.className = 'smart-range';
            pagination.insertBefore(rangeEl, pagination.firstChild);
        }
        // Numbered pages and a "rows per page" choice (not on tables that fit their card).
        let pagesEl = null;
        let sizeBtn = null;
        if (pagination) {
            pagesEl = document.createElement('span');
            pagesEl.className = 'smart-pages';
            if (nextBtn) pagination.insertBefore(pagesEl, nextBtn); else pagination.appendChild(pagesEl);
            pagesEl.addEventListener('click', (e) => {
                const b = e.target.closest('[data-goto]');
                if (!b || b.disabled) return;
                page = parseInt(b.dataset.goto, 10);
                animateNext = true;
                render();
                scrollPaginatedContainerIntoView(container);
            });
            if (!fitted) {
                const sizeWrap = document.createElement('div');
                sizeWrap.className = 'smart-size';
                const sizes = PAGE_SIZES.slice();
                if (sizes.indexOf(defaultSize) === -1) { sizes.push(defaultSize); sizes.sort((a, b) => a - b); }
                sizeBtn = document.createElement('button');
                sizeBtn.type = 'button';
                sizeBtn.className = 'btn btn-ghost btn-sm smart-size-btn';
                sizeBtn.setAttribute('aria-haspopup', 'menu');
                sizeBtn.setAttribute('aria-expanded', 'false');
                sizeBtn.setAttribute('aria-label', 'Rows per page');
                const showSize = () => {
                    sizeBtn.innerHTML = '<span class="smart-size-label">Rows</span><strong></strong><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
                    sizeBtn.querySelector('strong').textContent = String(pageSize);
                };
                showSize();
                sizeWrap.appendChild(sizeBtn);
                pagination.appendChild(sizeWrap);
                sizeBtn.addEventListener('click', () => {
                    if (sizeBtn.getAttribute('aria-expanded') === 'true') return;
                    const close = openFloatingMenu(sizeBtn, (panel) => {
                        panel.classList.add('tool-menu-pick');
                        const title = document.createElement('div');
                        title.className = 'tool-menu-title';
                        title.textContent = 'Rows per page';
                        panel.appendChild(title);
                        sizes.forEach((n) => {
                            const item = document.createElement('button');
                            item.type = 'button';
                            item.className = 'tool-menu-row tool-menu-item' + (n === pageSize ? ' is-on' : '');
                            item.setAttribute('role', 'menuitemradio');
                            item.setAttribute('aria-checked', n === pageSize ? 'true' : 'false');
                            item.innerHTML = '<span></span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 12 5 5 9-10"/></svg>';
                            item.firstChild.textContent = n + ' rows';
                            item.addEventListener('click', () => {
                                close();
                                if (n === pageSize) return;
                                pageSize = n;
                                writePref('ha-page-size', String(pageSize));
                                showSize();
                                page = 1;
                                animateNext = true;
                                render();
                            });
                            panel.appendChild(item);
                        });
                    });
                });
            }
        }
        // An empty search result offers the way out, not just the bad news.
        let clearBtn = null;
        if (noMatch && input) {
            clearBtn = document.createElement('button');
            clearBtn.type = 'button';
            clearBtn.className = 'btn btn-ghost btn-sm smart-clear';
            clearBtn.textContent = filterForm ? 'Search all records' : 'Clear search';
            clearBtn.hidden = true;
            noMatch.appendChild(clearBtn);
            clearBtn.addEventListener('click', () => {
                if (filterForm) { filterForm.requestSubmit(); return; }
                input.value = '';
                page = 1;
                animateNext = true;
                render();
                input.focus();
            });
        }

        let animateNext = false;
        if (showEmpty) {
            showEmpty.checked = readPref('ha-show-empty') === '1';
            showEmpty.addEventListener('change', () => {
                writePref('ha-show-empty', showEmpty.checked ? '1' : '0');
                page = 1;
                animateNext = true;
                render();
            });
        }
        function render() {
            // The words already searched on the server are not matched again against the shorter row text.
            const typed = input ? input.value.trim() : '';
            const q = filterForm && typed === input.defaultValue.trim() ? '' : typed.toLowerCase();
            const fval = filterSelect ? filterSelect.value : '';
            filtered = rows.filter((r) => {
                // Plain substring first (cheap, e.g. an OR# or phone), then the smart matcher.
                const text = rowText.get(r);
                const matchesSearch = !q || text.indexOf(q) !== -1
                    || (window.SmartMatch ? window.SmartMatch.score(q, text, '') !== -1 : false);
                const matchesFilter = !fval || (r.dataset[filterKey] || '') === fval;
                const kept = !showEmpty || showEmpty.checked || r.dataset.empty !== '1';
                return matchesSearch && matchesFilter && kept;
            });

            const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
            if (page > totalPages) page = totalPages;

            rows.forEach((r) => { r.style.display = 'none'; });
            const start = (page - 1) * pageSize;
            filtered.slice(start, start + pageSize).forEach((r) => { r.style.display = ''; });

            table.style.display = filtered.length ? '' : 'none';
            if (noMatch) noMatch.style.display = filtered.length ? 'none' : '';
            if (clearBtn) clearBtn.hidden = !(input && input.value.trim());

            if (pagination) {
                pagination.style.display = filtered.length > (sizeBtn ? Math.min(pageSize, 10) : pageSize) ? 'flex' : 'none';
                if (pageInfo) pageInfo.textContent = 'Page ' + page + ' of ' + totalPages;
                if (pagesEl) renderPageNumbers(pagesEl, page, totalPages);
                if (rangeEl) {
                    const from = filtered.length ? start + 1 : 0;
                    const to = Math.min(start + pageSize, filtered.length);
                    rangeEl.textContent = 'Showing ' + from + ' to ' + to + ' of ' + filtered.length;
                }
                if (prevBtn) prevBtn.disabled = page <= 1;
                if (nextBtn) nextBtn.disabled = page >= totalPages;
            }

            if (animateNext) {
                animateNext = false;
                if (window.HAFx) {
                    window.HAFx.rowsIn(filtered.slice(start, start + pageSize));
                    if (pagesEl) window.HAFx.pop(pagesEl.querySelector('.is-current'));
                }
            }

            if (countTarget) {
                // data-count-distinct counts unique data-count-key values, not rows (e.g. SKUs by base code).
                const count = 'countDistinct' in container.dataset
                    ? new Set(filtered.map((r) => r.dataset.countKey || r)).size
                    : filtered.length;
                const tail = ' ' + countWord(countLabel, count);
                if (window.HAFx) window.HAFx.countTo(countTarget, count, tail);
                else countTarget.textContent = count + tail;
            }
        }

        if (input) {
            input.addEventListener('input', () => { page = 1; animateNext = true; render(); });
        }
        if (filterSelect) {
            filterSelect.addEventListener('change', () => { page = 1; animateNext = true; render(); });
        }
        if (prevBtn) {
            prevBtn.addEventListener('click', () => {
                if (page > 1) { page--; animateNext = true; render(); scrollPaginatedContainerIntoView(container); }
            });
        }
        if (nextBtn) {
            nextBtn.addEventListener('click', () => {
                const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
                if (page < totalPages) { page++; animateNext = true; render(); scrollPaginatedContainerIntoView(container); }
            });
        }

        // A page can change data-page-size and fire this to re-paginate.
        container.addEventListener('smart-table-repage', () => {
            pageSize = parseInt(container.dataset.pageSize, 10) || 10;
            render();
        });

        render();
        addTableTools(container, table, () => filtered);
        addBulkSelect(container, table, () => filtered);
        makeSortable(table, () => rows, (ordered) => { rows = ordered.slice(); page = 1; animateNext = true; render(); });
        setupFitToSibling(container, () => pageSize, (n) => { pageSize = n; render(); });
    });
    initPlainTableSort();
    initScrollableTableRegions();
}

// Pagination-only counterpart of initSmartTables() for lists of cards/blocks (no search).
// Container needs data-smart-list, data-page-size and data-list-item-selector;
// controls reuse the .smart-pagination markup.
function initSmartLists() {
    document.querySelectorAll('[data-smart-list]').forEach((container) => {
        const itemSelector = container.dataset.listItemSelector || '.smart-list-item';
        const items = Array.prototype.slice.call(container.querySelectorAll(itemSelector));
        const pagination = container.querySelector('.smart-pagination');
        if (!items.length) {
            if (pagination) pagination.style.display = 'none';
            return;
        }

        const pageSize = parseInt(container.dataset.pageSize, 10) || 10;
        const pageInfo = container.querySelector('.smart-page-info');
        const prevBtn = container.querySelector('[data-page-prev]');
        const nextBtn = container.querySelector('[data-page-next]');
        const totalPages = Math.max(1, Math.ceil(items.length / pageSize));
        let page = 1;

        function render() {
            const start = (page - 1) * pageSize;
            items.forEach((el, i) => {
                el.style.display = (i >= start && i < start + pageSize) ? '' : 'none';
            });
            if (pagination) {
                pagination.style.display = items.length > pageSize ? 'flex' : 'none';
                if (pageInfo) pageInfo.textContent = 'Page ' + page + ' of ' + totalPages;
                if (prevBtn) prevBtn.disabled = page <= 1;
                if (nextBtn) nextBtn.disabled = page >= totalPages;
            }
        }

        if (prevBtn) {
            prevBtn.addEventListener('click', () => {
                if (page > 1) { page--; render(); scrollPaginatedContainerIntoView(container); }
            });
        }
        if (nextBtn) {
            nextBtn.addEventListener('click', () => {
                if (page < totalPages) { page++; render(); scrollPaginatedContainerIntoView(container); }
            });
        }

        render();
    });
}


// Empty-state buttons can click a page button: <button data-click-target="openNewSaleBtn">.
// Delegated on document, so it survives soft nav and re-rendered lists.
document.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-click-target]');
    if (!btn) return;
    const target = document.getElementById(btn.dataset.clickTarget);
    if (target) target.click();
});
