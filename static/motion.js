/* motion.js — Depot Air K9 Animation Engine
   Handles: page transitions, navbar scroll, scroll reveal,
            button ripple, hero entrance, water bubble canvas
*/
(function () {
  'use strict';

  const REDUCED = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ══════════════════════════════════════
     1. PAGE TRANSITION
     Fade body out before navigating away.
     Body fades in naturally via CSS on new page load.
  ══════════════════════════════════════ */
  function initPageTransition() {
    // Intercept all internal link clicks
    document.querySelectorAll('a[href]').forEach(function (link) {
      var href = link.getAttribute('href');
      if (!href || href.startsWith('#') || href.startsWith('javascript') ||
          href.startsWith('mailto') || link.target === '_blank' ||
          link.hostname !== location.hostname) return;
      link.addEventListener('click', function (e) {
        // Allow ctrl/cmd click for new tab
        if (e.metaKey || e.ctrlKey || e.shiftKey) return;
        e.preventDefault();
        document.body.classList.add('page-exit');
        var dest = this.href;
        setTimeout(function () { location.href = dest; }, 220);
      });
    });
  }

  /* ══════════════════════════════════════
     2. NAVBAR SCROLL BEHAVIOR
     Adds `.scrolled` class after 60px scroll.
  ══════════════════════════════════════ */
  function initNavbar() {
    var nav = document.querySelector('nav.top');
    if (!nav) return;
    function onScroll() {
      nav.classList.toggle('scrolled', window.scrollY > 60);
    }
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll(); // run once on load
  }

  /* ══════════════════════════════════════
     3. SCROLL REVEAL (Intersection Observer)
     Auto-assigns [data-sr] attributes to key elements,
     then observes them and adds "visible" class when in view.
     Never re-animates (unobserve after first reveal).
  ══════════════════════════════════════ */
  function initScrollReveal() {
    if (!('IntersectionObserver' in window)) {
      // Fallback: show everything
      document.querySelectorAll('[data-sr]').forEach(function (el) {
        el.classList.add('visible');
      });
      return;
    }

    // Auto-tag element groups with data-sr and stagger delays
    var groups = [
      { sel: '.cards > *',    type: 'fade-up',  stagger: true  },
      { sel: '.steps > li',   type: 'fade-up',  stagger: true  },
      { sel: '.stats > .stat',type: 'scale-in', stagger: true  },
      { sel: '.sec > div',    type: 'fade-up',  stagger: true  },
      { sel: '.simgrid > *',  type: 'fade-up',  stagger: true  },
      { sel: '.sect',         type: 'fade-up',  stagger: false },
      { sel: '.scroll',       type: 'fade-up',  stagger: false },
      { sel: '.result',       type: 'scale-in', stagger: false },
      { sel: '.notes',        type: 'fade-up',  stagger: false },
      { sel: '.card.sim',     type: 'fade-up',  stagger: true  },
      { sel: 'h1',            type: 'fade-up',  stagger: false },
      { sel: '.pagelead',     type: 'fade-up',  stagger: false },
    ];

    groups.forEach(function (group) {
      document.querySelectorAll(group.sel).forEach(function (el, idx) {
        if (el.hasAttribute('data-sr')) return; // don't double-tag
        // Skip hero section children (they have their own entrance)
        if (el.closest('.hero')) return;
        el.setAttribute('data-sr', group.type);
        if (group.stagger && idx > 0) {
          el.setAttribute('data-sr-delay', Math.min(idx + 1, 6));
        }
      });
    });

    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('visible');
          observer.unobserve(entry.target);
        }
      });
    }, {
      threshold: 0.12,
      rootMargin: '0px 0px -48px 0px'
    });

    document.querySelectorAll('[data-sr]').forEach(function (el) {
      observer.observe(el);
    });
  }

  /* ══════════════════════════════════════
     4. BUTTON RIPPLE
     Creates a radial ripple from click position.
  ══════════════════════════════════════ */
  function initRipple() {
    document.addEventListener('click', function (e) {
      var btn = e.target.closest('.btn');
      if (!btn || btn.disabled) return;

      var rect = btn.getBoundingClientRect();
      var x = e.clientX - rect.left;
      var y = e.clientY - rect.top;
      var size = Math.max(rect.width, rect.height) * 1.8;

      var ripple = document.createElement('span');
      ripple.className = 'ripple';
      ripple.style.cssText =
        'position:absolute;border-radius:50%;pointer-events:none;' +
        'width:' + size + 'px;height:' + size + 'px;' +
        'left:' + (x - size / 2) + 'px;top:' + (y - size / 2) + 'px;' +
        'transform:scale(0);opacity:1;' +
        'background:rgba(244,250,253,.22);' +
        'animation:ripple-out .55s ease-out forwards;';

      btn.appendChild(ripple);
      ripple.addEventListener('animationend', function () {
        ripple.remove();
      });
    });
  }

  /* ══════════════════════════════════════
     5. HERO ENTRANCE ANIMATION
     Triggers after a short delay on the homepage.
     Adds `.hero-animate` class to trigger CSS transitions.
  ══════════════════════════════════════ */
  function initHero() {
    var heroText   = document.querySelector('.hero-text');
    var heroVisual = document.querySelector('.hero-visual');
    if (!heroText) return;

    // Small delay so browser has painted
    setTimeout(function () {
      heroText.classList.add('hero-animate');
      if (heroVisual) heroVisual.classList.add('hero-animate');
    }, 80);
  }

  /* ══════════════════════════════════════
     6. WATER BUBBLE CANVAS
     Lightweight floating bubble animation in hero.
     Uses requestAnimationFrame — capped at 60fps.
  ══════════════════════════════════════ */
  function initWaterCanvas() {
    var canvas = document.getElementById('hero-canvas');
    if (!canvas) return;

    var parent = canvas.parentElement;
    function resize() {
      canvas.width  = parent.offsetWidth  || 400;
      canvas.height = parent.offsetHeight || 400;
    }
    resize();
    window.addEventListener('resize', resize, { passive: true });

    var ctx = canvas.getContext('2d');

    // Create 14 bubbles
    var bubbles = [];
    for (var i = 0; i < 14; i++) {
      bubbles.push(makeBubble(canvas));
    }
    function makeBubble(c) {
      return {
        x:      Math.random() * c.width,
        y:      c.height + Math.random() * c.height * 0.5,
        r:      1.5 + Math.random() * 5,
        speed:  0.25 + Math.random() * 0.45,
        alpha:  0.08 + Math.random() * 0.22,
        wobble: Math.random() * Math.PI * 2,
        wSpeed: 0.018 + Math.random() * 0.025,
      };
    }

    var lastTime = 0;
    var raf;
    function draw(ts) {
      raf = requestAnimationFrame(draw);
      if (ts - lastTime < 16) return; // cap ~60fps
      lastTime = ts;

      ctx.clearRect(0, 0, canvas.width, canvas.height);

      bubbles.forEach(function (b) {
        b.wobble += b.wSpeed;
        b.x += Math.sin(b.wobble) * 0.4;
        b.y -= b.speed;

        if (b.y + b.r < 0) {
          b.y = canvas.height + b.r;
          b.x = Math.random() * canvas.width;
        }

        // Bubble ring
        ctx.beginPath();
        ctx.arc(b.x, b.y, b.r, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(56,189,248,' + b.alpha + ')';
        ctx.lineWidth = 1;
        ctx.stroke();

        // Specular highlight
        if (b.r > 2) {
          ctx.beginPath();
          ctx.arc(b.x - b.r * 0.28, b.y - b.r * 0.28, b.r * 0.22, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(255,255,255,' + (b.alpha * 0.9) + ')';
          ctx.fill();
        }
      });
    }

    raf = requestAnimationFrame(draw);

    // Pause when not visible (page hidden)
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) {
        cancelAnimationFrame(raf);
      } else {
        raf = requestAnimationFrame(draw);
      }
    });
  }

  /* ══════════════════════════════════════
     7. INIT
  ══════════════════════════════════════ */
  function init() {
    initPageTransition();
    initNavbar();
    initScrollReveal();

    if (!REDUCED) {
      initRipple();
      initHero();
      initWaterCanvas();
    } else {
      // Reduced motion: immediately show hero
      var heroText   = document.querySelector('.hero-text');
      var heroVisual = document.querySelector('.hero-visual');
      if (heroText)   heroText.classList.add('hero-animate');
      if (heroVisual) heroVisual.classList.add('hero-animate');
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

})();
