"use strict";
/* Motion UI browser slice (see MOTION_UI.md). Mirrors
   kevoroom/motion_ui.py -- tests fail if tokens drift. Motion is a
   layer over finished state: data commits first, input never waits,
   transform + opacity only, no blur, and success needs verification.
   Device feel UNVERIFIED until real hardware. */
(function () {
  const TOKENS = {press_ms: 80, exit_ms: 150, fade_ms: 160, crossfade_ms: 180,
    enter_ms: 220, reflow_ms: 240, check_hold_ms: 300, morph_shrink_ms: 280,
    morph_expand_ms: 320, roll_ms: 350, roll_min_ms: 250, roll_max_ms: 500,
    beat_ms: 400, hero_ms: 400, hero_back_ms: 300, stagger_ms: 40,
    stagger_max_items: 8, stagger_total_ms: 600, morph_after_ms: 600,
    cancel_after_ms: 3000, readable_within_ms: 400, rise_px: 6, min_hit_px: 44,
    press_scale: 0.97, exit_scale: 0.97, spring_stiffness: 400, spring_zeta: 0.7,
    spring_zeta_serious: 1.0, spring_zeta_small: 0.85};
  const NEVER_ROLL = ["clock", "playback", "streaming", "live_metric",
                      "token_counter", "reading_position", "alarm"];
  const mq = typeof window !== "undefined" && window.matchMedia
    ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;

  /* OS first; low power reuses the same path; an override may only
     add reduction, never cancel a declared OS preference. */
  function reduced(opts) {
    opts = opts || {};
    if (mq && mq.matches) return true;
    if (opts.lowPower || (typeof document !== "undefined" &&
        document.documentElement.dataset.lowPower === "true")) return true;
    return opts.override === true;
  }

  /* Honest busy marker for ops whose outcome is reported elsewhere
     (e.g. Refresh): aria-busy + duplicate block, no success claim. */
  function markBusy(button) {
    if (!button || button.dataset.anfBusy === "true") return null;
    button.dataset.anfBusy = "true";
    button.setAttribute("aria-busy", "true");
    button.classList.add("anf-busy");
    return function done() {
      delete button.dataset.anfBusy;
      button.removeAttribute("aria-busy");
      button.classList.remove("anf-busy");
    };
  }

  function resultSlot(button) {
    let slot = button.parentElement &&
      button.parentElement.querySelector(":scope > .anf-result");
    if (!slot) {
      slot = document.createElement("p");
      slot.className = "anf-result";
      slot.setAttribute("aria-live", "polite");
      button.after(slot); /* reserved in CSS, so success shifts nothing */
    }
    return slot;
  }

  /* run() resolves {verified:true, outcome:"words", detail} or throws.
     Unverified is shown as not verified -- never a check, never green.
     The label stays; the hit area never shrinks; morph polish (a
     spinner settling beside the words) only after 600ms of real work;
     cancel only past 3s and only when the op can really cancel. */
  async function runAsync(button, run, opts) {
    opts = opts || {};
    const done = markBusy(button);
    if (!done) return {state: "duplicate-blocked"};
    const slot = resultSlot(button);
    const label = button.textContent.trim();
    const controller = opts.cancellable ? new AbortController() : null;
    let cancelBtn = null, state = "busy";
    const timers = [];
    if (opts.variant === "morph" && !reduced(opts)) {
      timers.push(setTimeout(() => button.classList.add("anf-morphed"),
                             TOKENS.morph_after_ms + 1));
    }
    if (controller) {
      timers.push(setTimeout(() => {
        cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "anf-cancel";
        cancelBtn.textContent = "Cancel " + label.toLowerCase();
        cancelBtn.addEventListener("click", () => controller.abort());
        slot.after(cancelBtn);
      }, TOKENS.cancel_after_ms + 1));
    }
    let work = null;
    try {
      work = run(controller ? controller.signal : undefined);
      const result = opts.timeoutMs
        ? await Promise.race([work, new Promise((_, no) =>
            setTimeout(() => no(Object.assign(new Error("timed out"),
                                               {anfTimeout: true})), opts.timeoutMs))])
        : await work;
      if (!result || result.verified !== true || !result.outcome) {
        state = "error";
        slot.textContent = "Not verified, so not done: " +
          ((result && result.outcome) || "no verified result came back.");
      } else {
        state = "success";
        slot.textContent = "\u2713 " + result.outcome +
          (result.detail ? " \u00b7 " + result.detail : "");
      }
    } catch (e) {
      state = e && e.anfTimeout ? "timeout"
        : e && e.name === "AbortError" ? "cancelled" : "error";
      slot.textContent = state === "timeout"
        ? label + " timed out; nothing was confirmed. Try again."
        : state === "cancelled" ? label + " cancelled."
        : label + " failed: " + (e && e.message ? e.message : "unknown error");
    } finally {
      timers.forEach(clearTimeout);
      if (cancelBtn) cancelBtn.remove();
      button.classList.remove("anf-morphed");
      button.dataset.anfState = state;
      slot.dataset.anfState = state;
      /* A timeout confirms nothing and the op may still be running:
         stay busy (duplicates blocked) until it really settles. */
      if (state === "timeout" && work) work.then(done, done);
      else done();
    }
    return {state: state, words: slot.textContent};
  }

  /* Changed digits only; direction = sign; final announced once. */
  function rollSpec(oldV, newV, opts) {
    opts = opts || {};
    if (NEVER_ROLL.includes(opts.kind)) throw new Error(opts.kind + " never rolls");
    const fmt = (v) => Math.abs(v).toLocaleString("en-US",
      {minimumFractionDigits: opts.decimals || 0,
       maximumFractionDigits: opts.decimals || 0});
    const final = (opts.prefix || "") + (newV < 0 ? "-" : "") + fmt(newV) +
                  (opts.suffix || "");
    if (opts.reset) return {treatment: "fade", duration_ms: TOKENS.fade_ms, final};
    if (reduced(opts) || oldV === newV || (opts.updatesPerSec || 0) > 1 ||
        (oldV < 0) !== (newV < 0))
      return {treatment: "instant", duration_ms: 0, final};
    if (opts.lossSensitive && newV < oldV)
      return {treatment: "fade", duration_ms: TOKENS.fade_ms, final};
    const up = newV > oldV;
    let a = fmt(oldV), b = fmt(newV);
    const width = Math.max(a.length, b.length);
    a = a.padStart(width); b = b.padStart(width);
    let maxSteps = 0;
    const digits = [...b].map((cb, i) => {
      const ca = a[i];
      if (ca === cb || (!/\d/.test(ca) && !/\d/.test(cb)))
        return {glyph: cb.trim() ? cb : ca, changed: false};
      const start = /\d/.test(ca) ? +ca : 0, end = /\d/.test(cb) ? +cb : 0;
      const wheel = [start]; let d = start;
      while (d !== end) { d = up ? (d + 1) % 10 : (d + 9) % 10; wheel.push(d); }
      maxSteps = Math.max(maxSteps, wheel.length - 1);
      return {glyph: cb, changed: true, wheel};
    });
    return {treatment: "roll", direction: up ? "up" : "down", digits, final,
      duration_ms: Math.min(TOKENS.roll_max_ms,
                            Math.max(TOKENS.roll_min_ms, 250 + 30 * maxSteps))};
  }

  function rollingNumber(el, oldV, newV, opts) {
    const spec = rollSpec(oldV, newV, opts);
    el.setAttribute("aria-label", spec.final); /* committed instantly */
    if (spec.treatment !== "roll" || !el.animate) {
      el.textContent = spec.final;
      if (spec.treatment === "fade" && el.animate)
        el.animate([{opacity: 0.35}, {opacity: 1}], {duration: spec.duration_ms});
      return spec;
    }
    el.textContent = "";
    el.classList.add("anf-roll");
    const wheels = [];
    const add = (text) => { const s = document.createElement("span");
      s.textContent = text; s.setAttribute("aria-hidden", "true"); el.append(s); };
    if (opts && opts.prefix) add(opts.prefix);
    spec.digits.forEach((d) => {
      if (!d.changed) { add(d.glyph); return; }
      const clip = document.createElement("span");
      clip.className = "anf-digit"; clip.setAttribute("aria-hidden", "true");
      const wheel = document.createElement("span");
      wheel.className = "anf-wheel";
      /* Down-roll: stack reversed so travel is the other way. */
      const seq = spec.direction === "up" ? d.wheel : [...d.wheel].reverse();
      seq.forEach((n) => { const s = document.createElement("span");
        s.textContent = n; wheel.append(s); });
      clip.append(wheel); el.append(clip);
      const travel = (d.wheel.length - 1);
      wheels.push(spec.direction === "up"
        ? [wheel, 0, -travel] : [wheel, -travel, 0]);
    });
    if (opts && opts.suffix) add(opts.suffix);
    wheels.forEach(([wheel, from, to]) => wheel.animate(
      [{transform: "translateY(" + from + "em)"},
       {transform: "translateY(" + to + "em)"}],
      {duration: spec.duration_ms, easing: "cubic-bezier(.2,.7,.2,1)",
       fill: "forwards"}));
    const stamp = String(Date.now()) + spec.final;
    el.dataset.anfRoll = stamp;
    setTimeout(() => { if (el.dataset.anfRoll === stamp) el.textContent = spec.final; },
               spec.duration_ms + 40);
    return spec;
  }

  /* 40ms apart, first 8, first paint only, interactive immediately. */
  function stagger(container, opts) {
    if (!container || container.dataset.anfPainted) return 0;
    container.dataset.anfPainted = "true";
    if (reduced(opts) || (opts && opts.reason && opts.reason !== "first_paint"))
      return 0;
    const rows = [...container.children].slice(0, TOKENS.stagger_max_items);
    rows.forEach((row, i) => {
      if (!row.animate) return;
      row.animate([{opacity: 0, transform: "translateY(" + TOKENS.rise_px + "px)"},
                   {opacity: 1, transform: "none"}],
                  {duration: TOKENS.enter_ms, delay: i * TOKENS.stagger_ms,
                   easing: "ease-out", fill: "backwards"});
    });
    return rows.length ? (rows.length - 1) * TOKENS.stagger_ms + TOKENS.enter_ms : 0;
  }

  /* FLIP make-room: measure visible rows, mutate (data first, counts
     included by the caller in the same beat), invert, play. */
  function makeRoom(container, mutate, opts) {
    const before = new Map();
    if (!reduced(opts)) [...container.children].forEach((n) => {
      if (n.dataset.id) before.set(n.dataset.id, n.getBoundingClientRect().top);
    });
    mutate();
    before.forEach((top, id) => {
      const n = container.querySelector('[data-id="' + CSS.escape(id) + '"]');
      if (!n || !n.animate) return;
      const dy = top - n.getBoundingClientRect().top;
      if (dy) n.animate([{transform: "translateY(" + dy + "px)"}, {transform: "none"}],
                        {duration: TOKENS.reflow_ms, easing: "ease-out"});
    });
  }

  /* Exit: committed at the click, dead UI unclickable, focus home,
     interruptible from the current opacity. Errors leave instantly. */
  function exit(el, opts) {
    opts = opts || {};
    el.style.pointerEvents = "none";
    el.setAttribute("aria-hidden", "true");
    el.querySelectorAll("button,a,input,[tabindex]").forEach((n) => n.tabIndex = -1);
    if (opts.invoker) opts.invoker.focus();
    if (opts.reason === "error" || opts.reason === "shutdown" || !el.animate) {
      el.hidden = true; return Promise.resolve("closed");
    }
    const anim = el.animate(
      [{opacity: 1, transform: "none"},
       {opacity: 0, transform: reduced(opts) ? "none" : "scale(" + TOKENS.exit_scale + ")"}],
      {duration: TOKENS.exit_ms, easing: "ease-in", fill: "forwards"});
    el._anfExit = anim;
    return anim.finished.then(() => { el.hidden = true; return "closed"; })
                        .catch(() => "interrupted");
  }
  function reopen(el) {
    if (el._anfExit) { el._anfExit.cancel(); el._anfExit = null; }
    el.hidden = false; el.style.pointerEvents = "";
    el.removeAttribute("aria-hidden");
    el.querySelectorAll("[tabindex='-1']").forEach((n) => n.removeAttribute("tabindex"));
    if (el.animate) el.animate([{opacity: 0}, {opacity: 1}],
                               {duration: TOKENS.enter_ms, easing: "ease-out"});
  }

  /* Spring settle: velocity-aware, interruptible, zeta >= 1 for
     serious controls. Returns a handle; retarget keeps x and v. */
  function spring(opts) {
    const serious = ["wake", "alarm", "release", "repair", "spend"].includes(opts.kind);
    let zeta = opts.zeta != null ? opts.zeta
      : serious ? TOKENS.spring_zeta_serious
      : opts.smallControl ? TOKENS.spring_zeta_small : TOKENS.spring_zeta;
    if (serious && zeta < 1) throw new Error("serious controls get zeta >= 1");
    if (zeta < 0.5) throw new Error("zeta under 0.5 is a toy");
    const k = opts.stiffness || TOKENS.spring_stiffness;
    const c = 2 * zeta * Math.sqrt(k);
    let x = opts.from || 0, v = opts.velocity || 0, target = opts.to || 0;
    let raf = null, last = null;
    if (reduced(opts)) { opts.onUpdate(target); return {retarget() {}, stop() {}}; }
    function frame(t) {
      const dt = Math.min(last == null ? 16 : t - last, 50) / 1000; last = t;
      const steps = Math.max(1, Math.round(dt / 0.001)), h = dt / steps;
      for (let i = 0; i < steps; i++) {
        v += (-k * (x - target) - c * v) * h; x += v * h;
      }
      if (Math.abs(x - target) < 0.5 && Math.abs(v) < 5) {
        x = target; v = 0; opts.onUpdate(x); raf = null; return;
      }
      opts.onUpdate(x);
      raf = requestAnimationFrame(frame);
    }
    raf = requestAnimationFrame(frame);
    return {retarget(next) { target = next;
               if (!raf) { last = null; raf = requestAnimationFrame(frame); } },
            stop() { if (raf) cancelAnimationFrame(raf); raf = null; },
            get x() { return x; }, get velocity() { return v; }};
  }

  const api = {TOKENS, reduced, markBusy, runAsync, rollSpec, rollingNumber,
               stagger, makeRoom, exit, reopen, spring};
  if (typeof window !== "undefined") window.AnFMotion = api;
  if (typeof module !== "undefined") module.exports = api;
})();
