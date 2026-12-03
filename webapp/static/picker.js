/* Shared by the two Assignment 7 pages: a pair of image canvases with matched
   point picking, a magnifier and epipolar guide curves. */
window.StereoPicker = (opts) => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const COLORS = ["#e0482b", "#ffd23f", "#3ee08f", "#4fc3f7", "#ff7bd5", "#ffffff", "#ff9f1c", "#b794f6"];
  const side = (key) => ({ key, cv: $(`cv${key}`), loupe: $(`loupe${key}`), img: null, id: null, pts: [], drag: -1, mouse: null });
  const S = { L: side("L"), R: side("R") };
  let curves = [], ticket = 0;

  const scaleOf = (s) => s.img.width / s.cv.getBoundingClientRect().width;  // image px per CSS px

  function draw(s) {
    const g = s.cv.getContext("2d");
    if (!s.img) return;
    g.drawImage(s.img, 0, 0);
    const k = scaleOf(s) || 1;
    if (s.key === "R") curves.forEach((c, i) => {
      if (c.length < 2 || i < s.pts.length) return;   // hide guides already matched
      g.save(); g.setLineDash([8 * k, 6 * k]); g.lineWidth = 1.2 * k; g.strokeStyle = COLORS[i % COLORS.length];
      g.beginPath(); c.forEach(([x, y], j) => (j ? g.lineTo(x, y) : g.moveTo(x, y))); g.stroke(); g.restore();
    });
    if (opts.joined() && s.pts.length > 1) {
      g.lineWidth = 1.5 * k; g.strokeStyle = "#3ee08f";
      g.beginPath(); s.pts.forEach(([x, y], j) => (j ? g.lineTo(x, y) : g.moveTo(x, y)));
      if (s.pts.length > 2) g.closePath();
      g.stroke();
    }
    s.pts.forEach(([x, y], i) => {
      g.lineWidth = 1.5 * k; g.strokeStyle = COLORS[i % COLORS.length];
      g.beginPath(); g.arc(x, y, 5 * k, 0, 2 * Math.PI);
      g.moveTo(x - 9 * k, y); g.lineTo(x + 9 * k, y); g.moveTo(x, y - 9 * k); g.lineTo(x, y + 9 * k); g.stroke();
      g.font = `600 ${13 * k}px sans-serif`;
      g.lineWidth = 3 * k; g.strokeStyle = "#000"; g.strokeText(i + 1, x + 7 * k, y - 7 * k);
      g.fillStyle = "#fff"; g.fillText(i + 1, x + 7 * k, y - 7 * k);
    });
  }

  function drawLoupe(s) {
    if (!s.img || !s.mouse) { s.loupe.style.display = "none"; return; }
    const [mx, my] = s.mouse, size = s.loupe.width, half = size / 8, g = s.loupe.getContext("2d");
    g.imageSmoothingEnabled = false;
    g.fillStyle = "#000"; g.fillRect(0, 0, size, size);
    // copy from the annotated canvas so the epipolar guide is visible in the magnifier
    g.drawImage(s.cv, mx - half, my - half, 2 * half, 2 * half, 0, 0, size, size);
    g.strokeStyle = "rgba(255,255,255,.9)"; g.lineWidth = 1;
    g.beginPath(); g.moveTo(size / 2, size / 2 - 18); g.lineTo(size / 2, size / 2 + 18);
    g.moveTo(size / 2 - 18, size / 2); g.lineTo(size / 2 + 18, size / 2); g.stroke();
    const onRight = mx > s.img.width / 2 && my < s.img.height / 2;
    s.loupe.style.left = onRight ? "10px" : "auto"; s.loupe.style.right = onRight ? "auto" : "10px";
    s.loupe.style.display = "block";
  }

  const redraw = () => { draw(S.L); draw(S.R); };

  async function refreshCurves() {
    const mine = ++ticket;
    let next = [];
    if (S.L.img && S.R.img && S.L.pts.length) next = await opts.curves(S.L.pts);
    if (mine !== ticket) return;
    curves = next; redraw();
  }

  function changed(s) {
    if (s.key === "L") refreshCurves(); else redraw();
    opts.onChange();
  }

  function setImage(key, url, id) {
    return new Promise((resolve, reject) => {
      const img = new Image(), s = S[key];
      img.onload = () => {
        Object.assign(s, { img, id, pts: [] });
        s.cv.width = img.width; s.cv.height = img.height;
        redraw(); changed(s); resolve();
      };
      img.onerror = () => reject(new Error("Could not load the image."));
      img.src = url;
    });
  }

  Object.values(S).forEach((s) => {
    const toImage = (e) => {
      const r = s.cv.getBoundingClientRect(), k = scaleOf(s);
      return [Math.min(s.img.width, Math.max(0, (e.clientX - r.left) * k)), Math.min(s.img.height, Math.max(0, (e.clientY - r.top) * k))];
    };
    s.cv.addEventListener("pointerdown", (e) => {
      if (!s.img) return;
      const p = toImage(e), k = scaleOf(s);
      const hit = s.pts.findIndex(([x, y]) => Math.hypot(x - p[0], y - p[1]) < 10 * k);
      if (hit >= 0) s.drag = hit;
      else if (s.pts.length < opts.limit()) { s.pts.push(p); s.drag = s.pts.length - 1; }
      s.cv.setPointerCapture(e.pointerId);
      s.mouse = p; draw(s); drawLoupe(s); opts.onChange();
    });
    s.cv.addEventListener("pointermove", (e) => {
      if (!s.img) return;
      s.mouse = toImage(e);
      if (s.drag >= 0) s.pts[s.drag] = s.mouse;
      draw(s); drawLoupe(s);
    });
    s.cv.addEventListener("pointerup", () => { if (s.drag >= 0) { s.drag = -1; changed(s); } });
    s.cv.addEventListener("pointerleave", () => { if (s.drag < 0) { s.mouse = null; drawLoupe(s); } });
    $(`undo${s.key}`).addEventListener("click", () => { s.pts.pop(); changed(s); });
  });

  const clear = () => { S.L.pts = []; S.R.pts = []; curves = []; redraw(); changed(S.L); };
  $("clearPts").addEventListener("click", clear);
  window.addEventListener("resize", redraw);

  return { L: S.L, R: S.R, setImage, clear, refreshCurves };
};
