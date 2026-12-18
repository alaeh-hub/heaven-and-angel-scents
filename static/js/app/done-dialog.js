// "Done" dialog: opens when an action finishes (sale recorded, batch logged, file saved...).
// Motion (motion.dev) pops the card in; anime.js draws the check and fires a small burst.
// Server side: flash_done() (services/feedback.py) renders <div class="flash flash-done">.
// Client side: window.showDoneDialog({ title, message }). Plain toast text is the fallback
// when scripts fail, and reduced-motion users get the same dialog without movement.
// (Part of the app's main script; loaded in order by _app_scripts.html.)

var doneDialogQueue = [];
var doneDialogOpen = false;

function doneDialogMotionOk() {
    return !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

function showDoneDialog(opts) {
    if (!opts || !opts.message) return;
    doneDialogQueue.push(opts);
    if (!doneDialogOpen) openNextDoneDialog();
}

function openNextDoneDialog() {
    var opts = doneDialogQueue.shift();
    if (!opts) { doneDialogOpen = false; return; }
    doneDialogOpen = true;
    var previousFocus = document.activeElement;

    var overlay = document.createElement('div');
    overlay.className = 'done-overlay';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-labelledby', 'doneDialogTitle');
    overlay.setAttribute('aria-describedby', 'doneDialogText');
    overlay.innerHTML =
        '<div class="done-card">' +
        '<div class="done-badge" aria-hidden="true">' +
        '<span class="done-ripple"></span><span class="done-ripple"></span>' +
        '<div class="done-burst"></div>' +
        '<svg class="done-check" viewBox="0 0 52 52">' +
        '<circle class="done-check-bg" cx="26" cy="26" r="24"/>' +
        '<path class="done-check-tick" d="M15 27l8 8 14-16" fill="none" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>' +
        '</svg>' +
        '</div>' +
        '<h2 class="done-title" id="doneDialogTitle"></h2>' +
        '<p class="done-text" id="doneDialogText"></p>' +
        '<button type="button" class="btn btn-accent done-ok">OK</button>' +
        '<span class="done-hint" aria-hidden="true">Press Enter or Esc to close</span>' +
        '</div>';
    overlay.querySelector('.done-title').textContent = opts.title || 'Done';
    overlay.querySelector('.done-text').textContent = opts.message;
    document.body.appendChild(overlay);

    var card = overlay.querySelector('.done-card');
    var okBtn = overlay.querySelector('.done-ok');
    var closed = false;

    function close() {
        if (closed) return;
        closed = true;
        document.removeEventListener('keydown', onKey, true);
        var finish = function () {
            overlay.remove();
            if (previousFocus && previousFocus.focus && document.contains(previousFocus)) {
                try { previousFocus.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
            }
            openNextDoneDialog();
        };
        if (!doneDialogMotionOk() || !window.Motion || typeof window.Motion.animate !== 'function') {
            finish();
            return;
        }
        var a = window.Motion.animate(overlay, { opacity: [1, 0] }, { duration: 0.18 });
        window.Motion.animate(card, { transform: ['scale(1)', 'scale(0.94)'] }, { duration: 0.18 });
        if (a && a.finished) a.finished.then(finish, finish); else finish();
        // Safety net: never leave an invisible overlay blocking the page.
        window.setTimeout(function () { if (overlay.isConnected) finish(); }, 600);
    }

    function onKey(e) {
        if (e.key === 'Escape' || e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); close(); }
        else if (e.key === 'Tab') { e.preventDefault(); okBtn.focus(); }
    }
    document.addEventListener('keydown', onKey, true);
    okBtn.addEventListener('click', close);
    overlay.addEventListener('mousedown', function (e) { if (e.target === overlay) close(); });
    okBtn.focus({ preventScroll: true });

    if (doneDialogMotionOk()) playDoneAnimation(overlay, card);
}

function playDoneAnimation(overlay, card) {
    var M = window.Motion;
    var A = window.anime;
    try {
        if (M && typeof M.animate === 'function') {
            M.animate(overlay, { opacity: [0, 1] }, { duration: 0.2 });
            M.animate(card,
                { opacity: [0, 1], transform: ['scale(0.86) translateY(20px)', 'scale(1) translateY(0px)'] },
                { duration: 0.55, easing: [0.22, 1.2, 0.36, 1] });
            // The green badge pops in, then the title, text and button rise in one by one.
            M.animate(overlay.querySelector('.done-check-bg'),
                { transform: ['scale(0)', 'scale(1)'] },
                { duration: 0.55, delay: 0.12, easing: [0.34, 1.56, 0.64, 1] });
            ['.done-title', '.done-text', '.done-ok', '.done-hint'].forEach(function (sel, i) {
                M.animate(overlay.querySelector(sel),
                    { opacity: [0, 1], transform: ['translateY(10px)', 'translateY(0px)'] },
                    { duration: 0.4, delay: 0.32 + i * 0.07, easing: [0.22, 1, 0.36, 1] });
            });
        }
        if (A && typeof A.animate === 'function') {
            var tick = overlay.querySelector('.done-check-tick');
            var tickLen = tick.getTotalLength();
            tick.style.strokeDasharray = tickLen;
            tick.style.strokeDashoffset = tickLen;
            A.animate(tick, { strokeDashoffset: [tickLen, 0], duration: 380, delay: 460, ease: 'outCubic' });

            // Two soft rings spread out from the badge.
            overlay.querySelectorAll('.done-ripple').forEach(function (r, i) {
                A.animate(r, {
                    scale: [0.8, 2],
                    opacity: [{ to: 0.4, duration: 120 }, { to: 0, duration: 780 }],
                    duration: 900,
                    delay: 420 + i * 170,
                    ease: 'outCubic',
                });
            });

            // Burst of dots: mixed sizes and shades, flying out on a slight spiral.
            var burst = overlay.querySelector('.done-burst');
            var count = 14;
            for (var i = 0; i < count; i++) {
                var d = document.createElement('span');
                d.className = 'done-dot' + (i % 3 === 0 ? ' done-dot-lg' : i % 3 === 1 ? ' done-dot-sm' : '') + (i % 2 ? ' done-dot-alt' : '');
                burst.appendChild(d);
                var ang = (Math.PI * 2 * i) / count + 0.25;
                var dist = 58 + (i % 3) * 14;
                A.animate(d, {
                    translateX: [0, Math.cos(ang) * dist],
                    translateY: [0, Math.sin(ang) * dist],
                    opacity: [{ to: 1, duration: 80 }, { to: 0, duration: 560 }],
                    scale: [0.3, 1],
                    duration: 680,
                    delay: 470 + (i % 4) * 25,
                    ease: 'outCubic',
                });
            }
        }
    } catch (e) { /* animation is decoration: the dialog works without it */ }
}

// Turns server-rendered "done" flashes (and ones cloned in by soft navigation) into dialogs.
function openDoneFlash(el) {
    if (!el || el.dataset.doneHandled) return;
    el.dataset.doneHandled = '1';
    var message = el.textContent.trim();
    var title = el.getAttribute('data-title') || 'Done';
    el.remove();
    showDoneDialog({ title: title, message: message });
}

function initDoneFlashes() {
    document.querySelectorAll('.flash.flash-done').forEach(openDoneFlash);
}

window.showDoneDialog = showDoneDialog;
