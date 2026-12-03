/* Room page: video upload, frame picking, camera pose, segment measurement and
   the collected room dimensions. Math runs on the server. */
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
  const board = () => ({ cols: +$("cols").value, rows: +$("rows").value, square_mm: +$("square").value });

  async function uploadVideo(file) {
    const fd = new FormData(); fd.append("video", file);
    return api("api/video", { method: "POST", body: fd });
  }

  /* ------------------------------------------------------ 1. calibration */
  let calib = null;
  function renderCalib() {
    const el = $("calibStatus");
    if (!calib) return;
    el.className = "status";
    const cells = [
      ["Video size", `${calib.image_width} × ${calib.image_height}`],
      ["Focal length fx, fy", `${fmt(calib.fx, 1)}, ${fmt(calib.fy, 1)} px`],
      ["Reprojection error", calib.rms_reprojection_error_px != null ? `${fmt(calib.rms_reprojection_error_px, 3)} px` : "–"],
      ["Frames used", calib.used_images ? calib.used_images.length : "–"],
    ];
    el.innerHTML = cells.map(([k, v]) => `<div><span class="k">${k}</span><span class="v">${v}</span></div>`).join("");
    if (calib.pattern_size_inner_corners) [$("cols").value, $("rows").value] = calib.pattern_size_inner_corners;
    if (calib.square_size_mm) $("square").value = calib.square_size_mm;
  }
  $("calBtn").addEventListener("click", async () => {
    const f = $("calVideo").files[0], m = $("calMsg");
    if (!f) return msg(m, "Choose the checkerboard video first.", "error");
    busy($("calBtn"), true); msg(m, "Uploading and finding corners. This can take a few minutes.");
    try {
      const v = await uploadVideo(f);
      calib = (await postJSON("api/calibrate", { video_id: v.id, ...board() })).calibration;
      renderCalib();
      const high = calib.rms_reprojection_error_px > 1;
      msg(m, high ? "Reprojection error is above 1 px. Re-film more slowly with a flat board." : "Calibrated.", high ? "warn" : "info");
    } catch (err) { msg(m, err.message, "error"); }
    busy($("calBtn"), false);
  });
  $("calLoadBtn").addEventListener("click", () => $("calJson").click());
  $("calJson").addEventListener("change", async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    try { calib = (await api("api/calibration", { method: "POST", body: fd })).calibration; renderCalib(); msg($("calMsg"), `Loaded ${f.name}.`); }
    catch (err) { msg($("calMsg"), err.message, "error"); }
    e.target.value = "";
  });

  /* --------------------------------------------------------- 2. frames */
  let rig = null, last = null;
  const videos = { L: null, R: null };

  const S = StereoPicker({
    limit: () => 2,
    joined: () => true,
    onChange: () => { $("result").hidden = true; last = null; updateUI(); },
    curves: async (points) => {
      if (!rig) return [];
      try { return (await postJSON("api/epipolar", { rig, points })).curves; }
      catch (err) { msg($("mMsg"), err.message, "error"); return []; }
    },
  });

  const source = (key) => videos[key] || (key === "R" ? videos.L : null);

  async function grab(key) {
    const v = source(key), m = $("frameMsg");
    if (!v) return;
    msg(m, "Reading frame…");
    try {
      const r = await postJSON("api/frame", { video_id: v.id, time_s: +$(`time${key}`).value });
      await S.setImage(key, `../../module2/${r.url}`, r.id);
      msg(m, "");
    } catch (err) { msg(m, err.message, "error"); }
  }

  function setDuration(key) {
    const v = source(key);
    if (!v) return;
    $(`slider${key}`).max = $(`time${key}`).max = Math.floor(v.duration_s * 10) / 10;
    $(`dur${key}`).textContent = `of ${fmt(v.duration_s, 1)} (${v.width} × ${v.height})`;
  }

  // a "scene-features" pose belongs to one specific frame pair
  function framesChanged() {
    if (rig && rig.method === "scene features") { rig = null; renderPose(); }
  }

  ["L", "R"].forEach((key) => {
    $(`video${key}`).addEventListener("change", async (e) => {
      const f = e.target.files[0]; if (!f) return;
      msg($("frameMsg"), `Uploading ${f.name}…`);
      try {
        videos[key] = await uploadVideo(f);
        framesChanged(); setDuration("L"); setDuration("R");
        await grab(key);
        if (key === "L" && !videos.R) await grab("R");
      } catch (err) { msg($("frameMsg"), err.message, "error"); }
    });
    $(`slider${key}`).addEventListener("input", (e) => { $(`time${key}`).value = e.target.value; });
    const pick = () => { $(`slider${key}`).value = $(`time${key}`).value; framesChanged(); grab(key); };
    $(`slider${key}`).addEventListener("change", pick);
    $(`time${key}`).addEventListener("change", pick);
  });

  async function loadExample(btn) {
    const m = $("exampleMsg");
    busy(btn, true); msg(m, "Loading the example…");
    try {
      const r = await api(`api/example/${btn.dataset.example}`, { method: "POST" });
      calib = r.calibration; renderCalib();
      videos.L = r.video; videos.R = null;
      $("videoL").value = $("videoR").value = "";
      rig = null; last = null; $("result").hidden = true; renderPose(); msg($("poseMsg"), "");
      setDuration("L"); setDuration("R");
      $("timeL").value = $("sliderL").value = r.t_left;
      $("timeR").value = $("sliderR").value = r.t_right;
      $("baseline").value = r.baseline_cm;
      $("noTurn").checked = r.no_turn;
      await grab("L"); await grab("R");
      msg(m, "Loaded. Scroll down and press Estimate from the room.");
    } catch (err) { msg(m, err.message, "error"); }
    busy(btn, false);
  }
  document.querySelectorAll("[data-example]").forEach((b) => b.addEventListener("click", () => loadExample(b)));

  /* ----------------------------------------------------------- 3. pose */
  function renderPose() {
    const el = $("poseInfo");
    if (!rig) { el.textContent = "No pose yet."; updateUI(); return; }
    const lines = [`Method: ${rig.method}${rig.no_turn ? " (no turning)" : ""}`, `Baseline: ${fmt(rig.baseline_m * 100, 1)} cm`,
      `Rotation: ${fmt(rig.rotation_deg)}°`, `RMS error: ${fmt(rig.rms_px)} px`];
    if (rig.inliers) lines.push(`Matches used: ${rig.inliers} of ${rig.matches}`, `Parallax: ${fmt(rig.median_parallax_deg, 1)}°`);
    el.innerHTML = lines.join("<br>");
    updateUI();
  }

  async function estimatePose(method, btn) {
    const m = $("poseMsg");
    if (!S.L.img || !S.R.img) return msg(m, "Pick both frames first.", "error");
    busy(btn, true); msg(m, "Estimating the pose…");
    try {
      rig = (await postJSON("api/pose", { method, left_id: S.L.id, right_id: S.R.id, baseline_m: +$("baseline").value / 100, no_turn: $("noTurn").checked, ...board() })).rig;
      renderPose(); S.refreshCurves(); $("result").hidden = true;
      msg(m, rig.warnings.join(" "), "warn");
    } catch (err) { msg(m, err.message, "error"); }
    busy(btn, false);
  }
  $("poseSceneBtn").addEventListener("click", (e) => estimatePose("scene", e.currentTarget));
  $("poseBoardBtn").addEventListener("click", (e) => estimatePose("board", e.currentTarget));

  /* -------------------------------------------------------- 4. measure */
  function updateUI() {
    const nl = S.L.pts.length, nr = S.R.pts.length;
    $("measureBtn").disabled = !(rig && nl === 2 && nr === 2);
    $("clickHint").textContent = !(S.L.img && S.R.img) ? "Pick both frames."
      : !rig ? "Set the camera pose, then click the two ends of a dimension in both frames."
        : `Click the two ends in both frames (left ${nl}/2, right ${nr}/2). On the right, follow the dashed lines.`;
  }

  async function runMeasure() {
    const r = await postJSON("api/measure", { rig, left: S.L.pts, right: S.R.pts });
    last = { cm: r.dimensions[0].cm, sigma: r.dimensions[0].sigma_cm };
    $("resValue").innerHTML = `${fmt(last.cm, 1)} <span class="pm">± ${fmt(last.sigma, 1)} cm</span>`;
    $("resDetail").textContent = `Depth of the ends: ${r.depths_m.map((z) => fmt(z) + " m").join(" and ")}. `
      + `Reprojection error ${fmt(r.max_reprojection_error_px)} px. ± covers 2 px click noise only.`;
    $("result").hidden = false;
    msg($("mMsg"), r.max_reprojection_error_px > 8 ? "Large reprojection error: check that the left and right points match." : "", "warn");
  }
  $("measureBtn").addEventListener("click", async () => {
    busy($("measureBtn"), true);
    try { await runMeasure(); } catch (err) { msg($("mMsg"), err.message, "error"); }
    busy($("measureBtn"), false); updateUI();
  });
  $("refBtn").addEventListener("click", async () => {
    const known = +$("refLen").value;
    if (!last || !(known > 0)) return;
    const k = known / last.cm;
    rig.t = rig.t.map((v) => v * k); rig.baseline_m *= k;
    renderPose();
    try { await runMeasure(); msg($("mMsg"), `Scale multiplied by ${fmt(k, 4)}. Do not also save this reference as a validation measurement.`); }
    catch (err) { msg($("mMsg"), err.message, "error"); }
  });

  /* ------------------------------------------------------ room summary */
  const KEY = "a7-room";
  let rows = JSON.parse(localStorage.getItem(KEY) || "[]");
  const errorPct = (r) => (r.tape ? ((r.cm - r.tape) / r.tape) * 100 : null);
  const mean = (name) => {
    const v = rows.filter((r) => r.name === name).map((r) => r.cm);
    return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
  };

  function renderRoom() {
    localStorage.setItem(KEY, JSON.stringify(rows));
    const L = mean("Length"), W = mean("Width"), H = mean("Height");
    const m = (v) => (v === null ? "–" : `${fmt(v / 100)} <small>m</small>`);
    const cells = [["Length (mean)", m(L)], ["Width (mean)", m(W)], ["Height (mean)", m(H)],
      ["Floor area", L && W ? `${fmt((L * W) / 1e4)} <small>m²</small>` : "–"],
      ["Volume", L && W && H ? `${fmt((L * W * H) / 1e6)} <small>m³</small>` : "–"]];
    $("roomSummary").innerHTML = cells.map(([k, v]) => `<div><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
    $("roomRows").innerHTML = rows.map((r, i) => `<tr><td>${r.name}</td><td class="num">${fmt(r.cm, 1)}</td>
      <td class="num">${r.tape ? fmt(r.tape, 1) : "–"}</td><td class="num">${r.tape ? fmt(errorPct(r)) : "–"}</td>
      <td><button class="x" data-i="${i}" aria-label="Delete row ${i + 1}">×</button></td></tr>`).join("")
      || `<tr><td colspan="5" class="hint">Nothing saved yet.</td></tr>`;
  }
  $("saveBtn").addEventListener("click", () => {
    if (!last) return;
    rows.push({ name: $("dimName").value, cm: last.cm, tape: +$("dimTrue").value || null });
    $("dimTrue").value = ""; renderRoom();
  });
  $("roomRows").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-i]"); if (!b) return;
    rows.splice(+b.dataset.i, 1); renderRoom();
  });
  $("roomClear").addEventListener("click", () => { if (confirm("Delete all room measurements?")) { rows = []; renderRoom(); } });
  $("csvBtn").addEventListener("click", () => {
    const csv = ["dimension,measured_cm,tape_cm,error_pct", ...rows.map((r) =>
      [r.name, fmt(r.cm, 2), r.tape ?? "", r.tape ? fmt(errorPct(r)) : ""].join(","))].join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" })); a.download = "room_dimensions.csv"; a.click();
  });

  api("api/calibration").then((r) => { calib = r.calibration; renderCalib(); }).catch((err) => msg($("calMsg"), err.message, "error"));
  renderRoom(); updateUI();
})();
