/* Assignment 7 front end: stereo calibration upload, matched point picking with
   epipolar guides, and display of depth / dimensions. Math runs on the server. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const fmt = (v, d = 2) => (+v).toFixed(d);

  async function api(url, opts) {
    const r = await fetch(url, opts);
    let body = null;
    try { body = await r.json(); } catch (_) { /* non-JSON */ }
    if (!r.ok) throw new Error((body && body.error) || `Request failed (${r.status})`);
    return body;
  }
  const postJSON = (url, data) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
  const msg = (el, text, type = "info") => { el.className = `msg ${type}` + (text ? " show" : ""); el.textContent = text || ""; };
  const busy = (btn, on) => { btn.disabled = on; btn.classList.toggle("busy", on); };

  /* ----------------------------------------------------------- stereo rig */
  let rig = null;
  function renderRig() {
    const el = $("rigStatus");
    if (!rig) return;
    el.className = "status";
    const cells = [
      ["Baseline", `${fmt(rig.baseline_m * 100)} cm`],
      ["Rotation between views", `${fmt(rig.rotation_deg ?? 0)}°`],
      ["Stereo RMS error", `${fmt(rig.rms_px, 3)} px`],
      ["Pairs used", rig.used_pairs ? rig.used_pairs.length : "–"],
    ];
    if (rig.check_square_mm_mean)
      cells.push(["Square check (true)", `${fmt(rig.check_square_mm_mean)} mm (${rig.square_size_mm})`]);
    el.innerHTML = cells.map(([k, v]) => `<div><span class="k">${k}</span><span class="v">${v}</span></div>`).join("");
  }

  $("rigForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const L = $("calL").files, R = $("calR").files, m = $("rigMsg");
    if (!L.length || L.length !== R.length) return msg(m, "Choose the same number of left and right photos.", "error");
    const fd = new FormData();
    Array.from(L).forEach((f) => fd.append("left", f, f.name));
    Array.from(R).forEach((f) => fd.append("right", f, f.name));
    fd.append("cols", $("cols").value); fd.append("rows", $("rows").value); fd.append("square_mm", $("square").value);
    busy($("rigBtn"), true); msg(m, "Finding corners…");
    try {
      rig = (await api("api/calibrate", { method: "POST", body: fd })).rig;
      renderRig();
      const skipped = rig.rejected_pairs.length ? ` Skipped: ${rig.rejected_pairs.join("; ")}` : "";
      msg(m, `Calibrated from ${rig.used_pairs.length} pair(s).${skipped}`, rig.rms_px > 2 || skipped ? "warn" : "info");
      refreshCurves();
    } catch (err) { msg(m, err.message, "error"); }
    busy($("rigBtn"), false);
  });
  $("rigLoadBtn").addEventListener("click", () => $("rigJson").click());
  $("rigJson").addEventListener("change", async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    try { rig = (await api("api/rig/upload", { method: "POST", body: fd })).rig; renderRig(); msg($("rigMsg"), `Loaded ${f.name}.`); refreshCurves(); }
    catch (err) { msg($("rigMsg"), err.message, "error"); }
    e.target.value = "";
  });

  /* -------------------------------------------------------- point picking */
  const shape = () => $("shape").value;
  const HINTS = {
    rect: "Click the 4 corners in BOTH photos in the same order: top-left, top-right, bottom-right, bottom-left.",
    circle: "Click at least 5 rim points on the left, then where each dashed line of the same colour crosses the rim on the right. Prefer points where the line crosses the rim steeply, not where it only grazes it.",
    polygon: "Click the polygon's vertices in order, the same order in both photos. Two points measure a single length.",
  };
  const S = StereoPicker({
    limit: () => (shape() === "rect" ? 4 : 40),
    joined: () => shape() !== "circle",
    onChange: () => { $("result").hidden = true; updateUI(); },
    curves: async (points) => {
      if (!rig) return [];
      try { return (await postJSON("api/epipolar", { left_id: S.L.id, right_id: S.R.id, points })).curves; }
      catch (err) { msg($("mMsg"), err.message, "error"); return []; }
    },
  });
  const refreshCurves = () => S.refreshCurves();

  function updateUI() {
    const nl = S.L.pts.length, nr = S.R.pts.length;
    const enough = shape() === "rect" ? nl === 4 : shape() === "circle" ? nl >= 5 : nl >= 2;
    $("measureBtn").disabled = !(S.L.img && S.R.img && enough && nl === nr);
    $("clickHint").textContent = !(S.L.img && S.R.img) ? "Upload both photos." : `Points placed: left ${nl}, right ${nr}.`;
    $("shapeHint").textContent = HINTS[shape()];
  }

  async function uploadPhoto(key, f) {
    const fd = new FormData(); fd.append("image", f);
    // the Module 2 upload endpoint applies the EXIF rotation for us
    const r = await api("../module2/api/image", { method: "POST", body: fd });
    await S.setImage(key, `../module2/${r.url}`, r.id);
  }
  ["L", "R"].forEach((key) => $(`file${key}`).addEventListener("change", async (e) => {
    const f = e.target.files[0]; if (!f) return;
    msg($("mMsg"), `Uploading ${f.name}…`);
    try {
      await uploadPhoto(key, f);
      msg($("mMsg"), "");
    } catch (err) { msg($("mMsg"), err.message, "error"); }
  }));
  $("shape").addEventListener("change", () => S.clear());
  $("exampleBtn").addEventListener("click", async () => {
    const btn = $("exampleBtn"), m = $("exampleMsg");
    busy(btn, true); msg(m, "Loading the example…");
    try {
      rig = (await api("api/example", { method: "POST" })).rig;
      renderRig();
      $("shape").value = "rect"; S.clear();
      for (const [key, name] of [["L", "keychain_left.jpeg"], ["R", "keychain_right.jpeg"]]) {
        const res = await fetch(`../media/${name}`);
        if (!res.ok) throw new Error(`Could not load ${name}.`);
        await uploadPhoto(key, new File([await res.blob()], name, { type: "image/jpeg" }));
      }
      msg(m, "Loaded. Click the 4 keychain corners in both photos below.");
    } catch (err) { msg(m, err.message, "error"); }
    busy(btn, false);
  });

  /* -------------------------------------------------------------- measure */
  $("measureBtn").addEventListener("click", async () => {
    const btn = $("measureBtn"); busy(btn, true);
    try {
      const r = await postJSON("api/measure", { left_id: S.L.id, right_id: S.R.id, left: S.L.pts, right: S.R.pts, shape: shape() });
      render(r);
      msg($("mMsg"), r.max_reprojection_error_px > 8
        ? `Largest reprojection error is ${fmt(r.max_reprojection_error_px, 1)} px. The left and right points may not match, or a camera position moved since calibration.`
        : "", "warn");
    } catch (err) { msg($("mMsg"), err.message, "error"); }
    busy(btn, false); updateUI();
  });

  function render(r) {
    const el = $("result");
    const big = r.dimensions.map((d) =>
      `<div><div class="k">${d.name}</div><div class="v">${fmt(d.cm)} <span class="pm">± ${fmt(d.sigma_cm)} cm</span></div></div>`).join("");
    const rows = r.points_3d_m.map((p, i) =>
      `<tr><td>${i + 1}</td><td class="num">${fmt(p[0], 3)}</td><td class="num">${fmt(p[1], 3)}</td><td class="num">${fmt(p[2], 3)}</td><td class="num">${fmt(r.reprojection_error_px[i])}</td></tr>`).join("");
    const circle = r.circle
      ? `<p class="hint">Circle fit residuals: ${fmt(r.circle.radial_rms_cm)} cm radial, ${fmt(r.circle.plane_rms_cm)} cm out of plane.</p>` : "";
    el.innerHTML = `<h2>Result</h2>
      <p>Mean depth <strong>Z = ${fmt(r.mean_depth_m, 3)} m</strong> (baseline ${fmt(r.baseline_m * 100)} cm)</p>
      <div class="result-big">${big}</div>${circle}
      <div class="table-scroll"><table class="data"><thead><tr><th>Point</th><th class="num">X (m)</th><th class="num">Y (m)</th>
      <th class="num">Z (m)</th><th class="num">Reprojection (px)</th></tr></thead><tbody>${rows}</tbody></table></div>
      <p class="hint">Coordinates are in the left camera frame. ± is one standard deviation for 2 px click noise; it does not include calibration error.</p>`;
    el.hidden = false;
  }

  api("api/rig").then((r) => {
    rig = r.rig; renderRig();
    const c = r.intrinsics;
    // default to the checkerboard that was used for the intrinsic calibration
    if (c && c.pattern_size_inner_corners) [$("cols").value, $("rows").value] = c.pattern_size_inner_corners;
    if (c && c.square_size_mm) $("square").value = c.square_size_mm;
    $("intrInfo").innerHTML = c
      ? `Intrinsics from Module 2: ${c.image_width} × ${c.image_height}, fx ${fmt(c.fx, 0)} px, RMS ${fmt(c.rms_reprojection_error_px, 2)} px. <a href="../module2/#calibrate">Recalibrate</a>`
      : `No camera calibration. <a href="../module2/#calibrate">Calibrate the camera first</a>.`;
  }).catch((err) => msg($("rigMsg"), err.message, "error"));
  updateUI();
})();
