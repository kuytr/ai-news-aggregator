/**
 * app.js - AI News Aggregator Frontend JavaScript
 *
 * Handles:
 * - Light / dark theme switch (remembered)
 * - Category checkbox toggle, OTP input
 * - Article card reveal + pointer glow
 * - Count-up numbers, scroll progress, back-to-top, navbar shadow
 * - Category pill auto-centering (mobile)
 * - Toast notifications
 */

document.addEventListener('DOMContentLoaded', function () {

    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const root = document.documentElement;

    // ---- Theme switch (dark <-> light) ----
    const themeBtn = document.getElementById('themeToggle');
    if (themeBtn) {
        themeBtn.addEventListener('click', function () {
            const next = root.getAttribute('data-bs-theme') === 'light' ? 'dark' : 'light';
            root.classList.add('theme-anim');
            root.setAttribute('data-bs-theme', next);
            root.setAttribute('data-theme', next);
            try { localStorage.setItem('theme', next); } catch (e) {}
            setTimeout(function () { root.classList.remove('theme-anim'); }, 450);
        });
    }

    // ---- Footer year ----
    const yearEl = document.getElementById('year');
    if (yearEl) yearEl.textContent = new Date().getFullYear();

    // ---- Category checkbox labels: toggle active class visually ----
    document.querySelectorAll('.category-check-label input').forEach(function (checkbox) {
        checkbox.addEventListener('change', function () {
            this.closest('.category-check-label').classList.toggle('active', this.checked);
        });
    });

    // ---- OTP Input: digits only, auto-submit on 6 digits ----
    const otpInput = document.querySelector('.otp-input');
    if (otpInput) {
        otpInput.addEventListener('input', function () {
            this.value = this.value.replace(/\D/g, '');
            if (this.value.length === 6) {
                const form = this.closest('form');
                if (form) setTimeout(function () { form.submit(); }, 300);
            }
        });
        otpInput.focus();
    }

    // ---- Count-up numbers ----
    if (!reduceMotion) {
        document.querySelectorAll('[data-count]').forEach(function (el) {
            const target = parseInt(el.getAttribute('data-count'), 10);
            if (!target) return;
            const duration = 900;
            const start = performance.now();
            el.textContent = '0';
            (function tick(now) {
                const p = Math.min((now - start) / duration, 1);
                el.textContent = Math.round(target * (1 - Math.pow(1 - p, 3))).toLocaleString();
                if (p < 1) requestAnimationFrame(tick);
            })(start);
        });
    }

    // ---- Article cards: reveal on scroll (classes removed afterwards so hover works) ----
    const cards = document.querySelectorAll('.article-card');
    if (cards.length && 'IntersectionObserver' in window && !reduceMotion) {
        const observer = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                if (!entry.isIntersecting) return;
                const card = entry.target;
                card.classList.add('is-visible');
                observer.unobserve(card);
                setTimeout(function () {
                    card.classList.remove('card-reveal', 'is-visible');
                }, 900);
            });
        }, { threshold: 0.08, rootMargin: '0px 0px -30px 0px' });

        cards.forEach(function (card, i) {
            card.style.setProperty('--i', i % 6);
            card.classList.add('card-reveal');
            observer.observe(card);
        });
    }

    // ---- Pointer glow on cards (mouse devices only) ----
    if (window.matchMedia('(hover: hover)').matches && !reduceMotion) {
        document.addEventListener('pointermove', function (e) {
            const card = e.target.closest ? e.target.closest('.article-card') : null;
            if (!card) return;
            const rect = card.getBoundingClientRect();
            card.style.setProperty('--mx', (e.clientX - rect.left) + 'px');
            card.style.setProperty('--my', (e.clientY - rect.top) + 'px');
        }, { passive: true });
    }

    // ---- Scroll progress bar, back-to-top, navbar shadow ----
    const navbar = document.querySelector('.navbar');

    const progress = document.createElement('div');
    progress.className = 'scroll-progress';
    document.body.appendChild(progress);

    const topBtn = document.createElement('button');
    topBtn.type = 'button';
    topBtn.className = 'back-to-top';
    topBtn.setAttribute('aria-label', 'Back to top');
    topBtn.innerHTML = '<i class="bi bi-arrow-up"></i>';
    topBtn.addEventListener('click', function () {
        window.scrollTo({ top: 0, behavior: reduceMotion ? 'auto' : 'smooth' });
    });
    document.body.appendChild(topBtn);

    let ticking = false;
    function onScroll() {
        const y = window.scrollY || document.documentElement.scrollTop;
        const max = document.documentElement.scrollHeight - window.innerHeight;
        progress.style.transform = 'scaleX(' + (max > 0 ? Math.min(y / max, 1) : 0) + ')';
        if (navbar) navbar.classList.toggle('is-scrolled', y > 10);
        topBtn.classList.toggle('show', y > 500);
        ticking = false;
    }
    window.addEventListener('scroll', function () {
        if (!ticking) {
            ticking = true;
            requestAnimationFrame(onScroll);
        }
    }, { passive: true });
    onScroll();

    // ---- Active nav link highlighting ----
    const currentPath = window.location.pathname;
    document.querySelectorAll('.nav-link').forEach(function (link) {
        if (link.getAttribute('href') === currentPath) link.classList.add('active');
    });

    // ---- Category pills: one swipeable row ----
    const pills = document.querySelector('.category-pills');
    if (pills) {
        const activePill = pills.querySelector('.category-pill.active');
        if (activePill && pills.scrollWidth > pills.clientWidth) {
            pills.scrollLeft = activePill.offsetLeft - (pills.clientWidth - activePill.clientWidth) / 2;
        }

        // soft fade on the sides that still have more pills
        const updateFades = function () {
            const maxScroll = pills.scrollWidth - pills.clientWidth;
            pills.style.setProperty('--fl', pills.scrollLeft > 4 ? '32px' : '0px');
            pills.style.setProperty('--fr', pills.scrollLeft < maxScroll - 4 ? '32px' : '0px');
        };
        pills.addEventListener('scroll', updateFades, { passive: true });
        window.addEventListener('resize', updateFades);
        updateFades();

        // mouse wheel scrolls the row sideways (page scrolls normally at the ends)
        pills.addEventListener('wheel', function (e) {
            if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
            const maxScroll = pills.scrollWidth - pills.clientWidth;
            const goingRight = e.deltaY > 0;
            if ((goingRight && pills.scrollLeft >= maxScroll - 1) || (!goingRight && pills.scrollLeft <= 0)) return;
            e.preventDefault();
            pills.scrollLeft += e.deltaY;
        }, { passive: false });
    }
});

// ---- Toast notification helper (styles live in custom.css) ----
window.showToast = function (message, type) {
    type = type || 'info';
    const toast = document.createElement('div');
    toast.className = 'toast-notification toast-' + type;
    toast.textContent = message;
    document.body.appendChild(toast);
    setTimeout(function () { toast.remove(); }, 4000);
};
