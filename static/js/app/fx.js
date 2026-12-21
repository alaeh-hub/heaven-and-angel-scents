// Small shared animations for the table tools, menus, toasts and the bulk bar.
// Motion (window.Motion) does the enter/exit of single things; anime.js (window.anime) does
// the staggers and number counts. Transform and opacity only, nothing runs under
// prefers-reduced-motion, and if either library is missing the page just behaves as before.
// (Part of the app's main script; loaded in order by _app_scripts.html, before tables.js.)

(function () {
    const EASE_OUT = [0.22, 1, 0.36, 1];
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');

    const canMotion = () => !reduced.matches && !!window.Motion && typeof window.Motion.animate === 'function';
    const canAnime = () => !reduced.matches && !!window.anime && typeof window.anime.animate === 'function';

    // Motion's last keyframe stays inline; hand the element back to its CSS afterwards.
    function release(el, props) {
        window.setTimeout(() => { props.forEach((p) => { el.style[p] = ''; }); }, 0);
    }

    const fx = {
        // A menu or popover opening: it grows out of its button, then its rows slide in one by one.
        menuIn(panel, fromBottom) {
            if (canMotion()) {
                panel.style.transformOrigin = fromBottom ? 'bottom right' : 'top right';
                const a = window.Motion.animate(
                    panel,
                    { opacity: [0, 1], transform: ['scale(0.94) translateY(' + (fromBottom ? 6 : -6) + 'px)', 'scale(1) translateY(0px)'] },
                    { duration: 0.2, ease: EASE_OUT }
                );
                if (a && a.then) a.then(() => release(panel, ['opacity', 'transform']), () => release(panel, ['opacity', 'transform']));
            }
            if (canAnime()) {
                const items = Array.prototype.slice.call(panel.querySelectorAll('.tool-menu-row'));
                if (!items.length) return;
                window.anime.animate(items, {
                    opacity: [0, 1],
                    translateX: [-8, 0],
                    delay: window.anime.stagger(24, { start: 60 }),
                    duration: 240,
                    ease: 'outQuad',
                    onComplete: () => items.forEach((el) => { el.style.opacity = ''; el.style.transform = ''; })
                });
            }
        },

        // The same menu closing: a quick fade, then `done` removes it.
        menuOut(panel, done) {
            if (!canMotion()) { done(); return; }
            const a = window.Motion.animate(panel, { opacity: [1, 0], transform: ['scale(1)', 'scale(0.97)'] }, { duration: 0.12, ease: 'ease-in' });
            if (a && a.then) a.then(done, done); else done();
        },

        // Rows slide up and in, one after another (a page change, a search, a filter).
        rowsIn(rows) {
            if (!canAnime() || !rows.length) return;
            const list = rows.slice(0, 14);
            window.anime.animate(list, {
                opacity: [0, 1],
                translateY: [10, 0],
                delay: window.anime.stagger(22),
                duration: 260,
                ease: 'outQuad',
                onComplete: () => list.forEach((el) => { el.style.opacity = ''; el.style.transform = ''; })
            });
        },

        // Cells of a column that was switched back on fade in.
        cellsIn(cells) {
            if (!canMotion() || !cells.length) return;
            const list = cells.slice(0, 60);
            const a = window.Motion.animate(list, { opacity: [0, 1] }, { duration: 0.28, ease: 'ease-out' });
            if (a && a.then) a.then(() => list.forEach((el) => release(el, ['opacity'])), () => { });
        },

        // A small "it worked" bounce (copy button, exported, current page).
        pop(el) {
            if (!canMotion() || !el) return;
            const a = window.Motion.animate(el, { transform: ['scale(1)', 'scale(1.18)', 'scale(1)'] }, { duration: 0.32, ease: EASE_OUT });
            if (a && a.then) a.then(() => release(el, ['transform']), () => release(el, ['transform']));
        },

        // Something slides in from below (the bulk bar, a toast).
        slideIn(el) {
            if (!canMotion() || !el) return;
            const a = window.Motion.animate(el, { opacity: [0, 1], transform: ['translateY(10px)', 'translateY(0px)'] }, { duration: 0.28, ease: EASE_OUT });
            if (a && a.then) a.then(() => release(el, ['opacity', 'transform']), () => release(el, ['opacity', 'transform']));
        },

        // ... and out again; `done` removes or hides it.
        slideOut(el, done) {
            if (!canMotion() || !el) { done(); return; }
            const a = window.Motion.animate(el, { opacity: [1, 0], transform: ['translateY(0px)', 'translateY(8px)'] }, { duration: 0.18, ease: 'ease-in' });
            if (a && a.then) a.then(done, done); else done();
        },

        // A bar that empties over `ms` (the Undo countdown).
        countdown(el, ms) {
            if (!canMotion() || !el) return;
            el.style.transformOrigin = 'left center';
            window.Motion.animate(el, { transform: ['scaleX(1)', 'scaleX(0)'] }, { duration: ms / 1000, ease: 'linear' });
        },

        // A number that rolls to its new value instead of jumping.
        countTo(el, to, suffix) {
            const text = (n) => n + (suffix || '');
            const from = parseInt(el.dataset.fxN || '', 10);
            el.dataset.fxN = String(to);
            if (!canAnime() || isNaN(from) || from === to) { el.textContent = text(to); return; }
            const state = { v: from };
            if (el._fxAnim && el._fxAnim.pause) el._fxAnim.pause();
            el._fxAnim = window.anime.animate(state, {
                v: to,
                duration: 320,
                ease: 'outQuad',
                onUpdate: () => { el.textContent = text(Math.round(state.v)); },
                onComplete: () => { el.textContent = text(to); }
            });
        }
    };

    window.HAFx = fx;
})();
