/* vvf code-layer runtime v1 (docs/motion/code-layer.md). Копия: frontend/src/motion/coderuntime.ts — тексты равны
   (tests/test_code_layer.py). Часы держит хозяин: страница рисует кадр только из t. */
(function () {
  "use strict";
  var init = window.__VVF_INIT || {};
  var FPS = Number(init.fps) > 0 ? Number(init.fps) : 30;
  function hashStr(s) {
    var h = 2166136261;
    for (var i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }
  function rng(seed) {
    var a = seed >>> 0;
    return function () {
      a = (a + 0x6d2b79f5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function clamp(v, a, b) {
    return Math.min(b, Math.max(a, v));
  }
  var nativeRaf = window.requestAnimationFrame ? window.requestAnimationFrame.bind(window) : null;
  var violations = [];
  function flag(name) {
    if (violations.indexOf(name) < 0) violations.push(name);
  }
  var VVF = {
    version: 1,
    id: String(init.id || ""),
    width: Number(init.width) || 0,
    height: Number(init.height) || 0,
    fps: FPS,
    duration: Number(init.duration) || 0,
    t: 0,
    frame: 0,
    props: init.props && typeof init.props === "object" ? init.props : {},
    random: function (key) {
      if (key === undefined || key === null || key === "") throw new Error("VVF.random(key): нужен ключ");
      return rng(hashStr(String(key)));
    },
    clamp: clamp,
    lerp: function (a, b, k) {
      return a + (b - a) * k;
    },
    progress: function (t, from, to) {
      if (!(to > from)) return t >= from ? 1 : 0;
      return clamp((t - from) / (to - from), 0, 1);
    },
    ease: {
      linear: function (k) { return clamp(k, 0, 1); },
      in: function (k) { k = clamp(k, 0, 1); return k * k * k; },
      out: function (k) { k = 1 - clamp(k, 0, 1); return 1 - k * k * k; },
      inOut: function (k) { k = clamp(k, 0, 1); return k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2; },
      outBack: function (k) { k = clamp(k, 0, 1) - 1; return 1 + 2.70158 * k * k * k + 1.70158 * k * k; },
      outExpo: function (k) { k = clamp(k, 0, 1); return k >= 1 ? 1 : 1 - Math.pow(2, -10 * k); },
    },
    violations: violations,
  };
  window.VVF = VVF;
  // Детерминизм: часы стоят на времени слоя, случайность с зерном кадра, таймеры и сеть — пустышки.
  var frameRandom = rng(1);
  Math.random = function () {
    flag("Math.random");
    return frameRandom();
  };
  Date.now = function () {
    flag("Date.now");
    return Math.round(VVF.t * 1000);
  };
  try {
    window.performance.now = function () {
      flag("performance.now");
      return VVF.t * 1000;
    };
  } catch (e) { /* только чтение — линтер всё равно не пустит */ }
  window.setTimeout = function () { flag("setTimeout"); return 0; };
  window.setInterval = function () { flag("setInterval"); return 0; };
  window.requestAnimationFrame = function () { flag("requestAnimationFrame"); return 0; };
  window.fetch = function () { flag("fetch"); return Promise.reject(new Error("сеть закрыта")); };
  window.XMLHttpRequest = function () { flag("XMLHttpRequest"); throw new Error("сеть закрыта"); };
  window.WebSocket = function () { flag("WebSocket"); throw new Error("сеть закрыта"); };

  function seekCss(t) {
    var list = document.getAnimations ? document.getAnimations() : [];
    for (var i = 0; i < list.length; i++) {
      try {
        list[i].pause();
        list[i].currentTime = t * 1000;
      } catch (e) { /* анимация без времени */ }
    }
  }
  function draw(t) {
    t = Math.max(0, Number(t) || 0);
    VVF.t = t;
    VVF.frame = Math.round(t * FPS);
    frameRandom = rng(1 + VVF.frame);
    var f = window.render;
    if (typeof f !== "function") throw new Error("страница не объявила render(t)");
    var out = f(t, VVF.props, VVF);
    seekCss(t);
    return out;
  }
  var ready = null;
  function setup() {
    if (!ready) {
      ready = Promise.resolve()
        .then(function () { return typeof window.setup === "function" ? window.setup(VVF.props, VVF) : null; })
        .then(function () { return document.fonts && document.fonts.ready ? document.fonts.ready : null; })
        .then(function () { return { render: typeof window.render === "function" }; });
    }
    return ready;
  }
  function paint() {
    return new Promise(function (r) {
      if (nativeRaf) nativeRaf(function () { r(true); });
      else r(true);
    });
  }
  window.__vvfCode = {
    ready: setup,
    seek: function (t) {
      return setup().then(function () { return draw(t); }).then(paint);
    },
    violations: function () { return violations.slice(); },
  };
  // Превью редактора: родитель шлёт {vvf: "code", t, props?}; ошибку страница отдаёт ему же.
  function report(err) {
    try {
      window.parent.postMessage({ vvf: "code-error", id: VVF.id, message: String((err && err.message) || err) }, "*");
    } catch (e) { /* родителя нет */ }
  }
  window.addEventListener("message", function (e) {
    var d = e.data;
    if (!d || d.vvf !== "code") return;
    if (d.props && typeof d.props === "object") {
      VVF.props = d.props;
      ready = null;
    }
    setup()
      .then(function () {
        if (typeof d.t === "number") draw(d.t);
        if (violations.length) report(new Error("запрещено в код-слое: " + violations.join(", ")));
      })
      .catch(report);
  });
})();
