(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  var C = { s1: "#3fae8c", s2: "#e76624", ink: "#e9efe9", muted: "#7f948a", hair: "#24302a",
    axis: "#3a4a42", accent: "#e24b4a", good: "#0aac23", critical: "#dc3c3d", panel: "#121815" };
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var renderers = [];
  var allTables = [];

  // DOM helpers: text only ever enters through textContent / createTextNode.
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }
  function sv(tag, attrs, text) {
    var node = document.createElementNS(NS, tag);
    var k;
    for (k in attrs) { if (Object.prototype.hasOwnProperty.call(attrs, k)) { node.setAttribute(k, String(attrs[k])); } }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }
  function put(parent, node) { parent.appendChild(node); return node; }
  function add(parent) { for (var i = 1; i < arguments.length; i++) { if (arguments[i]) { parent.appendChild(arguments[i]); } } return parent; }
  function num(x) { return typeof x === "number" && isFinite(x); }
  function pct(x, d) { return num(x) ? (100 * x).toFixed(d === undefined ? 1 : d) + "%" : "n/a"; }
  function pts(x) { return num(x) ? (x >= 0 ? "+" : "−") + Math.abs(100 * x).toFixed(1) : "n/a"; }
  function k2(x) { return num(x) ? x.toFixed(2) : "n/a"; }
  function usd(x) { return num(x) ? "$" + (x < 0.01 ? x.toFixed(5) : x.toFixed(3)) : "n/a"; }
  function ms(x) { return num(x) ? (x >= 1000 ? (x / 1000).toFixed(2) + " s" : Math.round(x) + " ms") : "n/a"; }
  function badge(kind) { return el("span", "badge", kind); }

  // Tooltip shared by pointer and keyboard focus.
  var tip = el("div", "tip"); tip.hidden = true; tip.setAttribute("role", "status");
  function showTip(lines, x, y) {
    while (tip.firstChild) { tip.removeChild(tip.firstChild); }
    lines.forEach(function (line, i) { add(tip, i === 0 ? el("b", null, line) : el("div", null, line)); });
    tip.hidden = false;
    var w = tip.offsetWidth, h = tip.offsetHeight;
    var left = Math.min(Math.max(8, x + 14), window.innerWidth - w - 8);
    var top = y + 14 + h > window.innerHeight ? y - h - 14 : y + 14;
    tip.style.left = left + "px"; tip.style.top = Math.max(8, top) + "px";
  }
  function hideTip() { tip.hidden = true; }
  function interactive(node, lines) {
    node.setAttribute("tabindex", "0");
    node.setAttribute("class", "mark");
    node.setAttribute("role", "img");
    node.setAttribute("aria-label", lines.join(", "));
    node.addEventListener("pointermove", function (e) { showTip(lines, e.clientX, e.clientY); });
    node.addEventListener("pointerleave", hideTip);
    node.addEventListener("focus", function () {
      var r = node.getBoundingClientRect(); showTip(lines, r.left + r.width / 2, r.top + r.height / 2);
    });
    node.addEventListener("blur", hideTip);
  }

  // Table view, one per chart, toggled by a native button.
  function tableView(captionText, headers, rows, numeric) {
    var wrap = el("div", "tablewrap"); wrap.hidden = true;
    var table = el("table"); add(table, el("caption", null, captionText));
    var thead = el("thead"), tr = el("tr");
    headers.forEach(function (h, i) {
      var th = el("th", numeric && numeric[i] ? "n" : null, h); th.setAttribute("scope", "col"); add(tr, th);
    });
    add(table, add(thead, tr));
    var tbody = el("tbody");
    rows.forEach(function (row) {
      var r = el("tr");
      row.forEach(function (cell, i) {
        var c = i === 0 ? el("th", null, cell) : el("td", numeric && numeric[i] ? "n" : null, cell);
        if (i === 0) { c.setAttribute("scope", "row"); }
        add(r, c);
      });
      add(tbody, r);
    });
    add(wrap, add(table, tbody));
    var button = el("button", "toggle", "Show table");
    button.setAttribute("type", "button"); button.setAttribute("aria-expanded", "false");
    function set(open) {
      wrap.hidden = !open; button.setAttribute("aria-expanded", String(open));
      button.textContent = open ? "Hide table" : "Show table";
    }
    button.addEventListener("click", function () { set(wrap.hidden); });
    allTables.push(set);
    var box = el("div"); add(box, button, wrap);
    return box;
  }

  // Charts re-render at their container's width so text stays at its real size.
  function chart(container, draw) {
    var holder = el("div", "chart"); add(container, holder);
    function render() {
      var w = Math.max(260, holder.clientWidth || 600);
      while (holder.firstChild) { holder.removeChild(holder.firstChild); }
      add(holder, draw(w));
    }
    renderers.push(render);
    return holder;
  }
  function svgRoot(w, h, label) {
    var s = sv("svg", { viewBox: "0 0 " + w + " " + h, width: w, height: h, role: "img", "aria-label": label });
    return s;
  }
  function scale(d0, d1, r0, r1) { return function (v) { return r0 + (v - d0) / (d1 - d0) * (r1 - r0); }; }

  // Interval plot: one row per item, CI line, point, optional tick and reference line.
  function intervalPlot(container, spec) {
    chart(container, function (w) {
      var narrow = w < 520;
      var labelW = narrow ? 0 : Math.min(240, w * 0.34);
      var rowH = narrow ? 52 : 34, top = 10, valueW = 64;
      var h = top + spec.rows.length * rowH + 30;
      var x = scale(spec.domain[0], spec.domain[1], labelW + 8, w - valueW);
      var s = svgRoot(w, h, spec.aria);
      var ticks = spec.ticks || [0, 0.25, 0.5, 0.75, 1];
      ticks.forEach(function (t) {
        add(s, sv("line", { x1: x(t), x2: x(t), y1: top - 4, y2: h - 24, stroke: C.hair, "stroke-width": 1 }));
        add(s, sv("text", { x: x(t), y: h - 8, fill: C.muted, "font-size": 11, "text-anchor": "middle", "font-family": "system-ui, sans-serif" }, spec.tickFormat ? spec.tickFormat(t) : pct(t, 0)));
      });
      if (spec.ref) {
        add(s, sv("line", { x1: x(spec.ref.value), x2: x(spec.ref.value), y1: top - 6, y2: h - 24, stroke: C.muted, "stroke-width": 1.5, "stroke-dasharray": "4 3" }));
        add(s, sv("text", { x: x(spec.ref.value) + 4, y: top + 2, fill: C.muted, "font-size": 11, "font-family": "system-ui, sans-serif" }, spec.ref.label));
      }
      spec.rows.forEach(function (row, i) {
        var cy = top + i * rowH + (narrow ? 34 : rowH / 2);
        var g = sv("g", {});
        if (narrow) {
          // A halo in the card colour keeps the label readable where grid lines cross it.
          add(g, sv("text", { x: 0, y: cy - 16, fill: C.ink, stroke: C.panel, "stroke-width": 4, "stroke-linejoin": "round", "paint-order": "stroke", "font-size": 12.5, "font-family": "system-ui, sans-serif" }, row.label));
        } else {
          add(g, sv("text", { x: labelW, y: cy + 4, fill: C.ink, "font-size": 13, "text-anchor": "end", "font-family": "system-ui, sans-serif" }, row.label));
        }
        add(g, sv("rect", { class: "hit", x: x(spec.domain[0]), y: cy - rowH / 2 + 3, width: x(spec.domain[1]) - x(spec.domain[0]), height: rowH - 6, fill: "transparent", rx: 6 }));
        if (num(row.low) && num(row.high)) {
          add(g, sv("line", { x1: x(row.low), x2: x(row.high), y1: cy, y2: cy, stroke: row.color, "stroke-width": 2, "stroke-linecap": "round" }));
        }
        if (num(row.tick)) {
          add(g, sv("line", { x1: x(row.tick), x2: x(row.tick), y1: cy - 7, y2: cy + 7, stroke: C.ink, "stroke-width": 2 }));
        }
        if (num(row.value)) {
          add(g, sv("circle", { cx: x(row.value), cy: cy, r: 5, fill: row.color, stroke: C.panel, "stroke-width": 2 }));
        }
        add(g, sv("text", { x: w - 2, y: cy + 4, fill: C.ink, "font-size": 12.5, "text-anchor": "end", "font-family": "system-ui, sans-serif", "font-variant-numeric": "tabular-nums" }, row.valueText));
        interactive(g, row.tip);
        add(s, g);
      });
      return s;
    });
  }

  // Line chart with markers, legend handled by the caller.
  function lineChart(container, spec) {
    chart(container, function (w) {
      var h = spec.height || 220, l = 44, r = 16, t = 12, b = 34;
      var x = scale(spec.x[0], spec.x[1], l, w - r), y = scale(spec.y[0], spec.y[1], h - b, t);
      var s = svgRoot(w, h, spec.aria);
      spec.yTicks.forEach(function (v) {
        add(s, sv("line", { x1: l, x2: w - r, y1: y(v), y2: y(v), stroke: C.hair }));
        add(s, sv("text", { x: l - 8, y: y(v) + 4, fill: C.muted, "font-size": 11, "text-anchor": "end", "font-family": "system-ui, sans-serif" }, spec.yFormat(v)));
      });
      spec.xTicks.forEach(function (v) {
        add(s, sv("text", { x: x(v), y: h - 12, fill: C.muted, "font-size": 11, "text-anchor": "middle", "font-family": "system-ui, sans-serif" }, spec.xFormat(v)));
      });
      add(s, sv("line", { x1: l, x2: w - r, y1: h - b, y2: h - b, stroke: C.axis }));
      if (spec.refY) {
        add(s, sv("line", { x1: l, x2: w - r, y1: y(spec.refY.value), y2: y(spec.refY.value), stroke: C.muted, "stroke-dasharray": "4 3" }));
        add(s, sv("text", { x: l + 6, y: y(spec.refY.value) - 6, fill: C.muted, "font-size": 11, "font-family": "system-ui, sans-serif" }, spec.refY.label));
      }
      if (spec.refX) {
        add(s, sv("line", { x1: x(spec.refX.value), x2: x(spec.refX.value), y1: t, y2: h - b, stroke: C.muted, "stroke-dasharray": "4 3" }));
        add(s, sv("text", { x: x(spec.refX.value) + 4, y: t + 10, fill: C.muted, "font-size": 11, "font-family": "system-ui, sans-serif" }, spec.refX.label));
      }
      spec.series.forEach(function (series) {
        var d = series.points.map(function (p, i) { return (i ? "L" : "M") + x(p.x).toFixed(1) + " " + y(p.y).toFixed(1); }).join(" ");
        add(s, sv("path", { d: d, fill: "none", stroke: series.color, "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round" }));
        series.points.forEach(function (p) {
          var g = sv("g", {});
          add(g, sv("circle", { class: "hit", cx: x(p.x), cy: y(p.y), r: 12, fill: "transparent" }));
          add(g, sv("circle", { cx: x(p.x), cy: y(p.y), r: 4.5, fill: series.color, stroke: C.panel, "stroke-width": 2 }));
          interactive(g, p.tip);
          add(s, g);
        });
      });
      return s;
    });
  }

  // Horizontal bars, one color per chart, value at the tip.
  function hbars(container, spec) {
    chart(container, function (w) {
      // On narrow screens each label sits on its own line above its bar, so long
      // labels never run past the card edge.
      var stacked = w < 420;
      var labelW = stacked ? 0 : Math.min(200, w * 0.45), rowH = stacked ? 48 : 30, valueW = 44;
      var h = spec.rows.length * rowH + 6;
      var max = Math.max.apply(null, spec.rows.map(function (r) { return r.value; }).concat([0])) || 1;
      var x = scale(0, max, 0, w - labelW - valueW - 12);
      var s = svgRoot(w, h, spec.aria);
      spec.rows.forEach(function (row, i) {
        var top = i * rowH, cy = stacked ? top + 34 : top + rowH / 2 + 2, g = sv("g", {});
        add(g, sv("rect", { class: "hit", x: 0, y: stacked ? top + 2 : cy - rowH / 2 + 2, width: w, height: rowH - 4, fill: "transparent", rx: 6 }));
        add(g, sv("text", stacked ? { x: 0, y: top + 16, fill: C.ink, "font-size": 12.5, "font-family": "system-ui, sans-serif" }
          : { x: labelW - 8, y: cy + 4, fill: C.ink, "font-size": 12.5, "text-anchor": "end", "font-family": "system-ui, sans-serif" }, row.label));
        var bw = Math.max(2, x(row.value));
        add(g, sv("path", { d: "M" + labelW + " " + (cy - 9) + " h" + Math.max(0, bw - 4) + " a4 4 0 0 1 4 4 v10 a4 4 0 0 1 -4 4 h" + (-Math.max(0, bw - 4)) + " z", fill: spec.color }));
        add(g, sv("text", { x: labelW + bw + 6, y: cy + 4, fill: C.ink, "font-size": 12.5, "font-family": "system-ui, sans-serif", "font-variant-numeric": "tabular-nums" }, row.valueText));
        interactive(g, row.tip);
        add(s, g);
      });
      return s;
    });
  }

  function legend(items) {
    var box = el("div", "legend");
    items.forEach(function (it) { var sp = el("span"); add(sp, el("b", it.cls), document.createTextNode(it.label)); add(box, sp); });
    return box;
  }
  function card(parent, title, note, cls) {
    var c = el("div", "card" + (cls ? " " + cls : ""));
    add(c, el("h3", null, title)); if (note) { add(c, el("p", "note", note)); }
    add(parent, c); return c;
  }
  function section(id, kicker, badges, title, italic, sub) {
    var s = el("section", "block"); s.id = id;
    var w = el("div", "wrap"), k = el("div", "kicker"); add(k, document.createTextNode(kicker));
    badges.forEach(function (b) { add(k, badge(b)); });
    var h = el("h2", null, title + " ");
    if (italic) { add(h, el("em", null, italic)); }
    add(w, k, h, sub ? el("p", "sub", sub) : null);
    add(s, w); add(document.getElementById("main"), s);
    return w;
  }
  function missing(parent, text) { add(parent, el("p", "missing", text)); }

  // Hero scene: 100 simulated runs' intervals against the planted truth.
  function hero(container, sim) {
    var runs = sim.runs, truth = sim.truth;
    var canvas = el("canvas"); canvas.setAttribute("role", "img");
    var misses = runs.filter(function (r) { return !r.covered; }).length;
    canvas.setAttribute("aria-label", runs.length + " simulated runs; " + (runs.length - misses) + " intervals contain the planted rate of " + truth.toFixed(2) + ", " + misses + " miss it.");
    var readout = el("div", "readout");
    var scene = el("div", "scene"); add(scene, canvas, readout); add(container, scene);
    var ctx = canvas.getContext("2d"), dpr = Math.min(2, window.devicePixelRatio || 1);
    var W = 0, H = 0, lo = 1, hi = 0, visible = true, mouse = null, t0 = performance.now(), flash = {};
    runs.forEach(function (r) { lo = Math.min(lo, r.low); hi = Math.max(hi, r.high); });
    lo = Math.max(0, lo - 0.03); hi = Math.min(1, hi + 0.03);
    function size() {
      var rect = canvas.getBoundingClientRect(); W = rect.width; H = rect.height;
      canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    function frame(now) {
      if (!W) { size(); }
      var padX = 18, padTop = 64, padBot = 26, x = scale(lo, hi, padX, W - padX);
      var rowH = (H - padTop - padBot) / runs.length;
      var t = (now - t0) / 1000;
      var scanY = reduced ? -1 : (mouse ? mouse.y : padTop + ((Math.sin(t * 0.35) + 1) / 2) * (H - padTop - padBot));
      ctx.fillStyle = C.panel; ctx.fillRect(0, 0, W, H);
      ctx.strokeStyle = C.hair; ctx.lineWidth = 1;
      for (var g = Math.ceil(lo * 20) / 20; g <= hi; g += 0.05) { ctx.beginPath(); ctx.moveTo(x(g), padTop - 8); ctx.lineTo(x(g), H - padBot + 4); ctx.stroke(); }
      ctx.fillStyle = C.muted; ctx.font = "11px ui-monospace, Menlo, monospace"; ctx.textAlign = "center";
      for (var g2 = Math.ceil(lo * 10) / 10; g2 <= hi + 1e-9; g2 += 0.1) { ctx.fillText(g2.toFixed(1), x(g2), H - 8); }
      var nearest = null, best = 1e9;
      runs.forEach(function (r, i) {
        var y = padTop + (i + 0.5) * rowH, d = Math.abs(y - scanY);
        if (d < best) { best = d; nearest = { r: r, y: y }; }
        var passed = !reduced && scanY > y;
        if (!r.covered && passed && flash[i] === undefined) { flash[i] = now; }
        var glow = !r.covered && flash[i] !== undefined ? Math.max(0, 1 - (now - flash[i]) / 900) : 0;
        ctx.globalAlpha = r.covered ? (reduced || passed ? 0.85 : 0.35) : 1;
        ctx.strokeStyle = r.covered ? C.s1 : C.critical;
        ctx.lineWidth = r.covered ? 1.5 : 2 + 2 * glow;
        ctx.beginPath(); ctx.moveTo(x(r.low), y); ctx.lineTo(x(r.high), y); ctx.stroke();
        ctx.globalAlpha = 1;
      });
      ctx.strokeStyle = C.ink; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(x(truth), padTop - 12); ctx.lineTo(x(truth), H - padBot + 6); ctx.stroke();
      ctx.fillStyle = C.ink; ctx.textAlign = "left"; ctx.fillText("planted truth " + truth.toFixed(2), x(truth) + 6, padTop - 14);
      if (!reduced && scanY >= 0) {
        ctx.strokeStyle = C.accent; ctx.lineWidth = 1.5; ctx.globalAlpha = 0.9;
        ctx.beginPath(); ctx.moveTo(0, scanY); ctx.lineTo(W, scanY); ctx.stroke(); ctx.globalAlpha = 1;
        if (nearest) {
          readout.textContent = "RUN " + String(nearest.r.run).padStart(3, "0") + "  " + pct(nearest.r.rate) + "  [" + pct(nearest.r.low) + ", " + pct(nearest.r.high) + "]  " + (nearest.r.covered ? "CONTAINS TRUTH" : "MISS");
        }
      } else {
        readout.textContent = runs.length + " RUNS  " + (runs.length - misses) + " CONTAIN TRUTH  " + misses + " MISS";
      }
    }
    function loop(now) { if (visible) { frame(now); } if (!reduced) { window.requestAnimationFrame(loop); } }
    if ("ResizeObserver" in window) { new ResizeObserver(function () { size(); frame(performance.now()); }).observe(canvas); }
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (entries) { visible = entries[0].isIntersecting; }).observe(canvas);
    }
    canvas.addEventListener("pointermove", function (e) { var r = canvas.getBoundingClientRect(); mouse = { y: e.clientY - r.top }; });
    canvas.addEventListener("pointerleave", function () { mouse = null; });
    size(); frame(performance.now());
    if (!reduced) { window.requestAnimationFrame(loop); }
  }

  // Sections ------------------------------------------------------------------------------
  var MODEL_NAMES = { "gpt-4o": "gpt-4o", "sonnet-35-new": "Claude 3.5 Sonnet" };
  function modelName(key) { return MODEL_NAMES[key] || key; }
  function modelColor(key, order) { return order.indexOf(key) === 0 ? C.s1 : C.s2; }

  function renderTau(R) {
    var w = section("real", "Real trajectories · tau-bench", ["REAL"], "Two real models,", "with honest intervals.",
      "Pass rates of gpt-4o and Claude 3.5 Sonnet on τ-bench, from trajectories the benchmark authors recorded. Each task is a cluster of trials, so repeated trials of one task do not count as independent evidence.");
    var tb = R.taubench;
    if (!tb || !tb.runs) { missing(w, "No τ-bench data in this report. Build the report with the reference analyses on."); return; }
    var order = tb.models ? Object.keys(tb.models) : ["gpt-4o", "sonnet-35-new"];
    var keys = Object.keys(tb.runs).sort(function (a, b) {
      var A = a.split("/"), B = b.split("/");
      return A[1] === B[1] ? order.indexOf(A[0]) - order.indexOf(B[0]) : (A[1] < B[1] ? 1 : -1);
    });
    var grid = put(w, el("div", "grid2"));
    var c1 = card(grid, "Pass rate with 95% interval", "Each row is one model on one domain. Trials per task: gpt-4o 4, Claude 3.5 Sonnet 8.", "wide");
    add(c1, legend([{ cls: "l1", label: modelName(order[0]) }, { cls: "l2", label: modelName(order[1]) }]));
    var rows = keys.map(function (k) {
      var run = tb.runs[k], e = run.estimate, mk = k.split("/")[0];
      return { label: modelName(mk) + ", " + run.domain, value: e.rate, low: e.low, high: e.high,
        color: modelColor(mk, order), valueText: pct(e.rate),
        tip: [modelName(mk) + ", " + run.domain, "Model id " + run.model, "Pass rate " + pct(e.rate), "95% CI " + pct(e.low) + " to " + pct(e.high), run.tasks + " tasks × " + run.trials_per_task + " trials"] };
    });
    intervalPlot(c1, { rows: rows, domain: [0, 1], aria: "Pass rates with 95% intervals for two models on two τ-bench domains", ticks: [0, 0.25, 0.5, 0.75, 1] });
    add(c1, tableView("τ-bench pass rates (REAL)", ["Model and domain", "Tasks", "Trials", "Pass rate", "95% CI", "Incomplete episodes"],
      keys.map(function (k) { var r = tb.runs[k]; return [modelName(k.split("/")[0]) + ", " + r.domain, r.tasks, r.trials_per_task, pct(r.estimate.rate), pct(r.estimate.low) + " to " + pct(r.estimate.high), r.incomplete_episodes]; }),
      [false, true, true, true, true, true]));

    ["retail", "airline"].forEach(function (domain) {
      var c = card(grid, "pass^k on " + domain, "Chance that all k trials of a task pass. Reliability falls as k grows.");
      add(c, legend([{ cls: "l1", label: modelName(order[0]) }, { cls: "l2", label: modelName(order[1]) }]));
      var series = [], tableRows = [], maxK = 1;
      order.forEach(function (m) {
        var run = tb.runs[m + "/" + domain]; if (!run) { return; }
        var ks = Object.keys(run.pass_hat_k).map(Number).sort(function (a, b) { return a - b; });
        maxK = Math.max(maxK, ks[ks.length - 1]);
        series.push({ color: modelColor(m, order), points: ks.map(function (kk) {
          var v = run.pass_hat_k[String(kk)];
          tableRows.push([modelName(m), kk, pct(v.mean), pct(v.low) + " to " + pct(v.high)]);
          return { x: kk, y: v.mean, tip: [modelName(m) + ", " + domain, "pass^" + kk + " " + pct(v.mean), "95% CI " + pct(v.low) + " to " + pct(v.high)] };
        }) });
      });
      var xt = []; for (var i = 1; i <= maxK; i++) { xt.push(i); }
      lineChart(c, { series: series, x: [1, maxK], y: [0, 1], xTicks: xt, yTicks: [0, 0.25, 0.5, 0.75, 1],
        xFormat: function (v) { return "k=" + v; }, yFormat: function (v) { return pct(v, 0); },
        aria: "pass^k by number of trials on " + domain + " for two models" });
      add(c, tableView("pass^k on " + domain + " (REAL)", ["Model", "k", "pass^k", "95% CI"], tableRows, [false, true, true, true]));
    });

    var tiles = put(w, el("div", "grid2"));
    Object.keys(tb.comparisons || {}).sort().reverse().forEach(function (domain) {
      var cmp = tb.comparisons[domain], d = cmp.difference;
      var tile = put(tiles, el("div", "tile"));
      var clear = d.low > 0 || d.high < 0;
      add(tile, el("div", "label", "Paired difference on " + domain + ": Claude 3.5 Sonnet minus gpt-4o"),
        el("div", "value", pts(d.mean) + " points"),
        el("div", "delta", "95% CI " + pts(d.low) + " to " + pts(d.high) + " over " + d.n_tasks + " shared tasks. " + (clear ? "The interval excludes zero." : "The interval includes zero, so this data cannot separate the two.")));
    });

    var ft = put(w, el("div", "grid2"));
    keys.forEach(function (k) {
      var run = tb.runs[k], mk = k.split("/")[0];
      var types = Object.keys(run.failure_types || {}).sort(function (a, b) { return run.failure_types[b] - run.failure_types[a] || (a < b ? -1 : 1); });
      var c = card(ft, "Failure types: " + modelName(mk) + ", " + run.domain, "Failed episodes, classified from the recorded actions against the expected ones.");
      var defs = R.tau_failure_type_definitions || {};
      hbars(c, { color: modelColor(mk, order), aria: "Failure type counts for " + modelName(mk) + " on " + run.domain,
        rows: types.map(function (t) { var n = run.failure_types[t]; return { label: t.replace(/_/g, " "), value: n, valueText: String(n), tip: [t.replace(/_/g, " "), n + " episodes", defs[t] || ""] }; }) });
      add(c, tableView("Failure types for " + modelName(mk) + ", " + run.domain + " (REAL)", ["Type", "Episodes", "Definition"],
        types.map(function (t) { return [t.replace(/_/g, " "), run.failure_types[t], defs[t] || ""]; }), [false, true, false]));
    });
  }

  function renderCalibration(R) {
    var w = section("calibration", "Calibration · fixtures", ["SIMULATED"], "Intervals against", "a planted truth.",
      "Three simulated agents with known per-task pass rates run through the real agent loop, tools and checkers. Each interval should contain its planted rate. They test the harness, not any model.");
    var fv = R.fixture_validation, order = R.agent_order || Object.keys(R.configs || {});
    if (!fv) { missing(w, "No fixture validation in this report. Run configs/fixtures.yaml."); return; }
    var grid = put(w, el("div", "grid2"));
    var c = card(grid, "Measured rate and 95% interval, with the planted rate", "The point is the measured pass rate, the line its interval, the white tick the planted rate.", "wide");
    add(c, legend([{ cls: "l1", label: "Measured rate and 95% interval" }, { cls: "tick", label: "Planted rate" }]));
    var rows = [], trows = [];
    order.forEach(function (name) {
      Object.keys(fv[name] || {}).sort().reverse().forEach(function (suite) {
        var v = fv[name][suite], prof = (R.configs[name] || {}).profile || name;
        rows.push({ label: prof + ", " + suite, value: v.measured, low: v.low, high: v.high, tick: v.planted, color: C.s1,
          valueText: (v.covered ? "✓ " : "✗ ") + pct(v.measured),
          tip: [prof + ", " + suite, "Measured " + pct(v.measured) + ", planted " + pct(v.planted), "95% CI " + pct(v.low) + " to " + pct(v.high), v.covered ? "Interval contains the planted rate" : "Interval misses the planted rate"] });
        trows.push([prof + ", " + suite, pct(v.planted), pct(v.measured), pct(v.low) + " to " + pct(v.high), v.covered ? "yes" : "no"]);
      });
    });
    intervalPlot(c, { rows: rows, domain: [0.4, 1], ticks: [0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1], aria: "Fixture intervals against planted rates; " + trows.filter(function (r) { return r[4] === "yes"; }).length + " of " + trows.length + " contain the planted rate" });
    add(c, tableView("Fixture intervals (SIMULATED)", ["Fixture and suite", "Planted", "Measured", "95% CI", "Contains planted"], trows, [false, true, true, true, false]));

    var sim = R.simulation || {};
    var reps = sim.coverage_grid && sim.coverage_grid.length ? sim.coverage_grid[0].reps : null;
    var c2 = card(grid, "Coverage across " + (reps ? reps.toLocaleString("en-US") + " " : "") + "simulated runs per cell", "Share of runs whose 95% interval contained the true rate. A naive interval that treats every attempt as independent falls short.");
    if (sim.coverage_grid) {
      var head = ["Tasks", "True rate", "Clustered interval", "Naive interval", "Mean width"];
      var tbl = tableView("Interval coverage by number of tasks and true rate (SIMULATED, 5 attempts per task)", head,
        sim.coverage_grid.map(function (r) { return [r.tasks, r.true_rate.toFixed(2), pct(r.coverage), pct(r.naive_wilson_coverage), r.mean_width.toFixed(3)]; }), [true, true, true, true, true]);
      add(c2, tbl);
      allTables[allTables.length - 1](true);
    } else { missing(c2, "No simulation in this report. Run agent-eval simulate."); }

    var c3 = card(grid, "End to end checks", null);
    var facts = el("dl", "facts");
    if (sim.harness_coverage) {
      var hc = sim.harness_coverage, hit = hc.runs.filter(function (r) { return r.covered_task_mean; }).length;
      add(facts, el("dt", null, "Full harness runs"), el("dd", null, hit + " of " + hc.runs.length + " intervals contained the planted mean (" + hc.tasks + " tasks, " + hc.attempts + " attempts, fresh plantings each run)"));
    }
    var tsc = R.taxonomy_self_consistency;
    if (tsc) { add(facts, el("dt", null, "Failure taxonomy"), el("dd", null, tsc.agree + " of " + tsc.total + " attempts classified as the fixture planted them. This checks consistency only, not accuracy on real traces.")); }
    var heroSim = sim.interval_runs;
    if (heroSim) { add(facts, el("dt", null, "Hero runs"), el("dd", null, heroSim.runs.filter(function (r) { return r.covered; }).length + " of " + heroSim.runs.length + " contained the planted " + heroSim.truth.toFixed(2))); }
    add(c3, facts);

    var c4 = card(grid, "Failure types found in the fixture run", "Counts per configuration, in the taxonomy's fixed order.", "wide");
    var defs = R.failure_type_definitions || {}, types = Object.keys(defs);
    var head2 = ["Failure type"].concat(order.map(function (n) { return (R.configs[n] || {}).profile || n; }));
    var body = types.map(function (t) { return [t.replace(/_/g, " ")].concat(order.map(function (n) { return ((R.configs[n] || {}).failure_types || {})[t] || 0; })); })
      .filter(function (r) { return r.slice(1).some(function (v) { return v > 0; }); });
    add(c4, tableView("Failure types by configuration (SIMULATED)", head2, body, [false].concat(order.map(function () { return true; }))));
    allTables[allTables.length - 1](true);
  }

  function verdictBadge(blocked) {
    var v = el("span", "verdict " + (blocked ? "block" : "pass"));
    var s = sv("svg", { viewBox: "0 0 14 14", "aria-hidden": "true" });
    if (blocked) { add(s, sv("path", { d: "M3 3 L11 11 M11 3 L3 11", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round" })); }
    else { add(s, sv("path", { d: "M2.5 7.5 L5.5 10.5 L11.5 3.5", stroke: "currentColor", "stroke-width": 2, fill: "none", "stroke-linecap": "round" })); }
    add(v, s, document.createTextNode(blocked ? "BLOCK" : "PASS"));
    return v;
  }

  function renderGate(R, G) {
    var w = section("gate", "Regression gate", ["SIMULATED"], "Block a real drop,", "leave a no-op alone.",
      "The gate compares a candidate with the baseline task by task. It blocks when the top of the 95% interval of the paired difference is below minus 2 points.");
    var names = Object.keys(G || {});
    if (!names.length) { missing(w, "No gate decisions were passed to the dashboard. Run agent-eval demo."); }
    var grid = put(w, el("div", "grid2"));
    names.forEach(function (name) {
      var d = G[name], blocked = d.exit_code === 1;
      var c = card(grid, "Candidate: " + name, null);
      add(c, verdictBadge(blocked));
      var suites = Object.keys(d.suites || {}).sort().reverse();
      var tol = suites.length ? d.suites[suites[0]].tolerance : 0.02;
      intervalPlot(c, { domain: [-0.2, 0.1], ticks: [-0.2, -0.1, 0, 0.1], tickFormat: function (t) { return pts(t); },
        ref: { value: -tol, label: "−" + (100 * tol).toFixed(0) + " pt" }, aria: "Paired difference by suite for " + name + ", verdict " + (blocked ? "block" : "pass"),
        rows: suites.map(function (s) {
          var x = d.suites[s], diff = x.difference;
          return { label: s, value: diff.mean, low: diff.low, high: diff.high, color: blocked ? C.critical : C.s1, valueText: pts(diff.mean),
            tip: [name + ", " + s, "Change " + pts(diff.mean) + " points", "95% CI " + pts(diff.low) + " to " + pts(diff.high), "Smallest drop it can see (80% power) " + pct(x.mde_80)] };
        }) });
      add(c, tableView("Gate decision for " + name + " (SIMULATED)", ["Suite", "Baseline", "Candidate", "Change", "95% CI", "MDE (80%)", "Blocked"],
        suites.map(function (s) { var x = d.suites[s], df = x.difference; return [s, pct(x.baseline_rate), pct(x.candidate_rate), pts(df.mean), pts(df.low) + " to " + pts(df.high), pct(x.mde_80), x.blocked ? "yes" : "no"]; }),
        [false, true, true, true, true, true, false]));
    });
    var gp = (R.simulation || {}).gate_power;
    var c = card(grid, "How often the gate blocks, by true drop", gp ? (gp.tasks + " tasks, " + gp.attempts + " attempts each, " + gp.reps + " simulated comparisons per point. Shared seeds keep tool faults identical in both runs, which only the offline harness can do.") : null, "wide");
    if (!gp) { missing(c, "No gate power simulation in this report."); return; }
    add(c, legend([{ cls: "l1", label: "Shared seeds (offline)" }, { cls: "l2", label: "Independent seeds (closer to a live API)" }]));
    var keys = ["common_random_numbers", "independent_seeds"], colors = [C.s1, C.s2], labels = ["Shared seeds", "Independent seeds"];
    var trows = [];
    var series = keys.map(function (k, i) {
      return { color: colors[i], points: gp.curves[k].map(function (p) {
        trows.push([labels[i], pts(-p.delta), pct(p.block_rate), pct(p.mean_mde)]);
        return { x: p.delta, y: p.block_rate, tip: [labels[i], "True drop " + (100 * p.delta).toFixed(0) + " points", "Blocked " + pct(p.block_rate) + " of comparisons", "Average MDE " + pct(p.mean_mde)] };
      }) };
    });
    lineChart(c, { series: series, x: [0, 0.15], y: [0, 1], height: 240, xTicks: [0, 0.05, 0.1, 0.15], yTicks: [0, 0.25, 0.5, 0.75, 1],
      xFormat: function (v) { return (100 * v).toFixed(0) + " pt drop"; }, yFormat: function (v) { return pct(v, 0); },
      refY: { value: 0.8, label: "80% power" }, refX: { value: gp.tolerance, label: "tolerance" },
      aria: "Gate block rate rises with the true drop; shared seeds detect smaller drops than independent seeds" });
    add(c, tableView("Gate power (SIMULATED)", ["Seeds", "True change", "Block rate", "Mean MDE"], trows, [false, true, true, true]));
  }

  function renderAgreement(R) {
    var w = section("judge", "Judge agreement · PandaLM", ["REAL"], "Can a judge", "stand in for people?",
      "On 999 human-labelled comparisons from PandaLM, the three annotators agree with each other at kappa 0.85 or more. The two recorded automatic judges land near 0.44 to 0.48, below the 0.6 bar.");
    var ag = R.agreement;
    if (!ag) { missing(w, "No agreement data in this report."); return; }
    var grid = put(w, el("div", "grid2"));
    var c = card(grid, "Cohen's kappa with 95% interval", "Labels: which of two responses is better, or a tie. Judges are compared with the majority of the three annotators.", "wide");
    var rows = [], trows = [];
    Object.keys(ag.inter_annotator).sort().forEach(function (k) {
      var v = ag.inter_annotator[k], label = k.replace(/_vs_/, " vs ").replace(/annotator/g, "Annotator ");
      rows.push({ label: label, value: v.kappa, low: v.low, high: v.high, color: C.s1, valueText: k2(v.kappa),
        tip: [label, "Kappa " + k2(v.kappa) + " (" + v.label + ")", "95% CI " + k2(v.low) + " to " + k2(v.high), "Raw agreement " + pct(v.observed)] });
      trows.push([label, k2(v.kappa), k2(v.low) + " to " + k2(v.high), pct(v.observed), v.label]);
    });
    Object.keys(ag.judges).forEach(function (k) {
      var v = ag.judges[k], label = v.name + " vs majority";
      rows.push({ label: label, value: v.kappa, low: v.low, high: v.high, color: C.s2, valueText: k2(v.kappa),
        tip: [label, "Kappa " + k2(v.kappa) + " (" + v.label + ")", "95% CI " + k2(v.low) + " to " + k2(v.high), "Raw agreement " + pct(v.observed), (v.passes_bar ? "Meets" : "Misses") + " the 0.6 bar"] });
      trows.push([label, k2(v.kappa), k2(v.low) + " to " + k2(v.high), pct(v.observed), v.label + (v.passes_bar ? ", meets 0.6" : ", misses 0.6")]);
    });
    add(c, legend([{ cls: "l1", label: "Human vs human" }, { cls: "l2", label: "Automatic judge vs human majority" }]));
    intervalPlot(c, { rows: rows, domain: [0, 1], ticks: [0, 0.2, 0.4, 0.6, 0.8, 1], tickFormat: k2, ref: { value: ag.threshold || 0.6, label: "bar 0.60" },
      aria: "Kappa of annotators and judges; annotators exceed 0.6, both judges fall below it" });
    add(c, tableView("Agreement on PandaLM human labels (REAL, " + ag.items + " items)", ["Pair", "Kappa", "95% CI", "Raw agreement", "Strength"], trows, [false, true, true, true, false]));
    var c2 = card(grid, "What this means for this harness", null, "wide");
    add(c2, el("p", null, "No automatic judge here has earned trust yet. Exact checkers grade every task in the bundled suites; the optional Claude judge fails closed and must reach kappa 0.6 on at least 100 human labels of this harness's own attempts before it grades anything. The labelling workflow is built (agent-eval label sample, then label import). No labels have been collected yet."));
  }

  function renderCost(R) {
    var w = section("cost", "Cost and latency", ["PROJECTED", "SIMULATED"], "What each setup", "would cost.",
      "Fixture token counts priced at the pinned Claude list prices. Nothing was billed. Latency is simulated by the fixtures, so compare shapes, not seconds.");
    var order = R.agent_order || Object.keys(R.configs || {});
    if (!order.length) { missing(w, "No configurations in this report."); return; }
    var grid = put(w, el("div", "grid2"));
    var c = card(grid, "Projected cost per successful attempt", "Lower is cheaper. Price table pinned 2026-12-07.");
    hbars(c, { color: C.s1, aria: "Projected cost per success by configuration",
      rows: order.map(function (n) { var cl = R.configs[n].cost_latency; return { label: R.configs[n].profile || n, value: cl.cost_per_success_usd || 0, valueText: usd(cl.cost_per_success_usd), tip: [R.configs[n].profile || n, "Cost per success " + usd(cl.cost_per_success_usd), "Cost per attempt " + usd(cl.cost_per_attempt_usd)] }; }) });
    var c2 = card(grid, "Per configuration", null);
    var head = ["Configuration", "Pass rate", "Cost per attempt", "Cost per success", "p50 latency", "p95 latency", "Steps"];
    var rows = order.map(function (n) {
      var cfg = R.configs[n], cl = cfg.cost_latency, o = cfg.overall || {};
      return [cfg.profile || n, pct(o.rate), usd(cl.cost_per_attempt_usd), usd(cl.cost_per_success_usd), ms(cl.latency_p50_ms), ms(cl.latency_p95_ms), num(cl.mean_steps) ? cl.mean_steps.toFixed(2) : "n/a"];
    });
    add(c2, tableView("Cost and latency (PROJECTED cost, SIMULATED latency)", head, rows, [false, true, true, true, true, true, true]));
    allTables[allTables.length - 1](true);
  }

  function renderProvenance(R) {
    var w = section("provenance", "Provenance", [], "Where every", "number comes from.", null);
    var grid = put(w, el("div", "grid2"));
    var run = R.run || {};
    var c = card(grid, "This report", null), facts = el("dl", "facts");
    [["Generated by", R.generated_by], ["Report schema", R.schema_version], ["Run", run.run_name], ["Git commit", run.git_commit || "not recorded"],
      ["Config hash", run.config_hash], ["Attempts", run.jobs], ["Python", run.python], ["Finished", run.finished_at], ["Spend", "$" + (run.spend_usd || 0)]]
      .forEach(function (p) { add(facts, el("dt", null, p[0]), add(el("dd"), el("code", null, p[1] === undefined || p[1] === null ? "n/a" : p[1]))); });
    Object.keys(run.suites || {}).sort().forEach(function (s) { add(facts, el("dt", null, "Suite " + s), add(el("dd"), el("code", null, run.suites[s].tasks + " tasks, sha256 " + run.suites[s].sha256))); });
    add(c, facts);
    var c2 = card(grid, "Data sources", null), f2 = el("dl", "facts");
    [["τ-bench", R.taubench && R.taubench.source], ["PandaLM", R.agreement && R.agreement.source]].forEach(function (p) {
      if (!p[1]) { return; }
      var src = p[1], text = typeof src === "string" ? src : [src.repo, src.commit ? "commit " + src.commit : "", src.license ? src.license + " license" : ""].filter(Boolean).join(", ");
      add(f2, el("dt", null, p[0]), add(el("dd"), el("code", null, text)));
    });
    add(f2, el("dt", null, "Full report"), el("dd", null, "report.md and report.json next to this file"));
    add(c2, f2);
  }

  function start() {
    var main = document.getElementById("main"), R, G;
    document.body.appendChild(tip);
    try {
      var payload = JSON.parse(document.getElementById("report-data").textContent);
      R = payload.report; G = payload.gates || {};
      if (!R || R.schema_version !== 1 || typeof R.configs !== "object") { throw new Error("schema"); }
    } catch (err) {
      document.getElementById("meta").textContent = "Report data unreadable";
      document.getElementById("all-tables").hidden = true;
      add(main, add(el("div", "wrap"), el("div", "banner", "The report data in this file could not be read, so no charts are shown. Open report.md next to this file instead.")));
      return;
    }
    var run = R.run || {};
    document.getElementById("meta").textContent = "Run " + (run.run_name || "n/a") + " · " + (run.finished_at || "").slice(0, 10) + " · schema v" + R.schema_version;
    var all = document.getElementById("all-tables"), open = false;
    all.addEventListener("click", function () { open = !open; allTables.forEach(function (f) { f(open); }); all.textContent = open ? "Hide all tables" : "Show all tables"; all.setAttribute("aria-pressed", String(open)); });

    var heroWrap = document.getElementById("hero-scene"), sim = (R.simulation || {}).interval_runs;
    var fig = document.getElementById("hero-figure");
    if (sim && sim.runs && sim.runs.length) {
      var hit = sim.runs.filter(function (r) { return r.covered; }).length;
      add(fig, add(el("div", "num", String(hit)), el("small", null, " / " + sim.runs.length)),
        el("p", null, "simulated runs whose 95% interval contained the planted pass rate. The target is about 95."));
      hero(heroWrap, sim);
      add(heroWrap, el("p", "caption", "Each line is one simulated run of the harness on a fixture with a planted " + sim.truth.toFixed(2) + " pass rate. Red lines missed the truth."));
    } else { missing(heroWrap, "No hero simulation in this report. Run agent-eval simulate and rebuild the report."); }

    renderTau(R); renderCalibration(R); renderGate(R, G); renderAgreement(R); renderCost(R); renderProvenance(R);
    renderers.forEach(function (f) { f(); });
    var pending = 0;
    window.addEventListener("resize", function () {
      if (pending) { window.cancelAnimationFrame(pending); }
      pending = window.requestAnimationFrame(function () { pending = 0; renderers.forEach(function (f) { f(); }); });
    });
  }
  start();
})();
