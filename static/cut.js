const el = id => document.getElementById(id);
const state = {project:null, settings:null, side:"left", left:null, right:null, details:{}, point:null, edit:[], savedEdit:null, witness:null,
  cueAnalysis:null, cueLock:null, cueExercise:null, cueLocks:[]};
const sideNames = {left:"Outgoing", right:"Incoming"};
const kindNames = {actor:"Actor", eyeline:"Eyeline", gesture:"Gesture", prop:"Prop", effect:"Effect", landmark:"Landmark"};

function node(tag, label, className) {
  const element = document.createElement(tag);
  if (label != null) element.textContent = label;
  if (className) element.className = className;
  return element;
}
function button(label, action, className="quiet small") {
  const element = node("button", label, className);
  element.type = "button";
  element.addEventListener("click", run(action));
  return element;
}
function link(label, target) {
  const item = node("a", label);
  item.href = target;
  return item;
}
function run(handler) {
  return async event => {
    try { await handler(event); }
    catch (error) { showStatus(error.message || String(error), true); }
  };
}
function showStatus(message, error=false) {
  el("status").textContent = message;
  el("status").classList.toggle("status-error", error);
}
async function call(path, {method="GET",data,form}={}) {
  const response = await fetch(path, {method, headers:data == null ? {} : {"Content-Type":"application/json"}, body:form || (data == null ? null : JSON.stringify(data))});
  const value = await response.json().catch(() => null);
  if (!response.ok) throw Error(value?.error || `The workbench returned ${response.status}.`);
  return value;
}
const opening = () => `/api/film/scenes/${state.project.scene.id}`;
const sceneBy = id => state.project?.takes.find(take => take.id === id);
const currentTake = side => sceneBy(state[side]?.take);
const currentFrame = side => currentTake(side)?.frames[state[side].index];
const frameURL = (frame, mask=false) => `/api/captures/${frame.capture_id}/view.png?view=${mask ? "support" : "original"}`;

function fillSelect(element, entries, preferred) {
  element.replaceChildren(...entries.map(([value,text]) => {
    const item = node("option", text);
    item.value = value;
    return item;
  }));
  if (entries.some(([value]) => String(value) === String(preferred))) element.value = preferred;
}
function setTab(name) {
  for (const tab of document.querySelectorAll("[data-page]")) {
    const active = tab.dataset.page === name;
    tab.classList.toggle("on", active);
    tab.setAttribute("aria-current", active ? "page" : "false");
    el(tab.dataset.page).hidden = !active;
  }
  if (name === "edit") renderTimeline();
  if (name === "subtitles") renderCuePage();
}
async function chooseScene(id, reset=true) {
  const data = await call(`/api/film/scenes/${id}`);
  state.project = data;
  localStorage.setItem("cutledger-scene", id);
  if (reset) {
    state.left = data.takes[0] ? {take:data.takes[0].id, index:0} : null;
    state.right = data.takes[1] ? {take:data.takes[1].id, index:0} : null;
    state.edit = [];
    state.savedEdit = null;
    state.side = "left";
    state.details = {};
    state.point = null;
    el("screenResult").replaceChildren(node("p","Run a check on the selected source frames.","dim"));
    el("editResult").replaceChildren();
    setDownloads(null);
  }
  el("currentTitle").textContent = data.scene.title;
  el("demoNote").textContent = data.takes.some(take => take.synthetic) ? "Procedural exercise stills · source support is shown separately." : "Sources retain their own frame numbers and support.";
  fillSelect(el("editTake"), data.takes.map(take => [take.id,`${take.slate} · ${take.title}`]), el("editTake").value);
  updateClipOptions();
  fillSelect(el("cueEdit"), data.takes.length ? data.edits.map(row => [row.id, row.title]) : [], el("cueEdit").value);
  renderCueLocks(data.scene.id);
  renderReview();
  renderSaved();
  renderTimeline();
  await Promise.all([readCurrent("left"), readCurrent("right")]);
  showStatus(`${data.takes.length} takes open`);
}
async function demo() {
  showStatus("Opening the procedural continuity exercise…");
  const scene = await call("/api/film/demo", {method:"POST",data:{}});
  await chooseScene(scene.id);
}
function renderLibrary() {
  const takes = state.project?.takes || [];
  el("takeCount").textContent = takes.length;
  el("takes").replaceChildren(...takes.map(take => {
    const item = button(null, () => setFrame(state.side, take.id, 0), "take");
    item.classList.toggle("active", take.id === state[state.side]?.take);
    const cover = node("img");
    cover.src = frameURL(take.frames[0]);
    cover.alt = "";
    const names = node("span");
    names.append(node("b", take.title), node("small", `${take.slate} · ${take.frames.length} frames`));
    item.append(cover, names);
    return item;
  }));
}
function dimensions(monitor, frame) {
  const box = monitor.getBoundingClientRect();
  const scale = Math.min(box.width / frame.width, box.height / frame.height);
  return {x:(box.width - frame.width * scale) / 2, y:(box.height - frame.height * scale) / 2, scale, box};
}
function drawPins(side) {
  const monitor = el(`${side}Image`);
  const marks = monitor.querySelector(".marks");
  const frame = currentFrame(side);
  marks.replaceChildren();
  if (!frame || !el("showMarks").checked) return;
  const area = dimensions(monitor, frame);
  const xy = point => [area.x + (point[0] + .5) * area.scale, area.y + (point[1] + .5) * area.scale];
  for (const item of state.details[frame.capture_id]?.witnesses || []) {
    const [x,y] = xy(item.point);
    const pin = node("span", null, `pin ${item.kind}${item.usable ? "" : " missing"}`);
    pin.style.left = `${x}px`;
    pin.style.top = `${y}px`;
    marks.append(pin);
    if (item.target && item.usable) {
      const [tx,ty] = xy(item.target);
      const line = node("span", null, "sight");
      line.style.width = `${Math.hypot(tx-x,ty-y)}px`;
      line.style.left = `${x}px`;
      line.style.top = `${y}px`;
      line.style.transform = `rotate(${Math.atan2(ty-y,tx-x)}rad)`;
      marks.append(line);
    }
  }
}
function renderView(side) {
  const frame = currentFrame(side);
  const take = currentTake(side);
  const image = el(`${side}Image`).querySelector("img");
  if (!frame) image.removeAttribute("src");
  if (frame && image.getAttribute("src") !== frameURL(frame, el("showMask").checked)) image.src = frameURL(frame, el("showMask").checked);
  el(`${side}Take`).textContent = take?.slate || "—";
  el(`${side}Time`).textContent = frame?.timecode || "—";
  el(`${side}Support`).textContent = frame ? `${(100 * frame.valid_count / (frame.width * frame.height)).toFixed(1)}% support` : "No frame";
  drawPins(side);
}
function renderStrip() {
  const side = state.side;
  const take = currentTake(side);
  el("stripTitle").textContent = `${sideNames[side]} source frames`;
  el("filmstrip").replaceChildren(...(take?.frames || []).map((frame, index) => {
    const item = button(null, () => setFrame(side,take.id,index), index === state[side].index ? "active" : "");
    const thumb = node("img");
    thumb.src = frameURL(frame);
    thumb.alt = "";
    item.append(thumb, node("span", frame.timecode));
    item.setAttribute("aria-label", `Choose source frame ${index + 1} at ${frame.timecode}`);
    return item;
  }));
}
function renderWitnesses() {
  const frame = currentFrame(state.side);
  const witnesses = frame ? state.details[frame.capture_id]?.witnesses || [] : [];
  const rows = witnesses.map(mark => {
    const box = node("div", null, "witness-row");
    box.append(node("b", mark.label), node("span", `${kindNames[mark.kind]} · ${mark.usable ? mark.point.join(", ") : "native support missing"}`, "dim"), button("Edit", () => openWitness(mark)));
    return box;
  });
  el("witnessRows").replaceChildren(...rows);
  el("newWitness").disabled = !frame;
}
function renderReview() {
  el("selectLeft").classList.toggle("on", state.side === "left");
  el("selectRight").classList.toggle("on", state.side === "right");
  renderLibrary();
  renderView("left");
  renderView("right");
  renderStrip();
  renderWitnesses();
}
async function readCurrent(side,refresh=false) {
  const frame = currentFrame(side);
  if (!frame) return;
  const key = frame.capture_id;
  if (!state.details[key] || refresh) state.details[key] = await call(`${opening()}/frames/${key}`);
  if (currentFrame(side)?.capture_id === key) {
    drawPins(side);
    if (side === state.side) renderWitnesses();
  }
}
function focusSide(side) {
  state.side = side;
  state.point = null;
  el("pointRead").textContent = "Click a frame for its native pixel.";
  renderReview();
}
async function setFrame(side,take,index) {
  state[side] = {take,index};
  if (side === state.side) state.point = null;
  renderReview();
  await readCurrent(side);
}
async function selectPoint(event,side) {
  const frame = currentFrame(side);
  if (!frame) return;
  const area = dimensions(el(`${side}Image`),frame);
  const x = Math.floor((event.clientX-area.box.left-area.x)/area.scale);
  const y = Math.floor((event.clientY-area.box.top-area.y)/area.scale);
  if (x < 0 || x >= frame.width || y < 0 || y >= frame.height) return;
  state.side = side;
  state.point = [x,y];
  renderReview();
  const values = await call(`/api/captures/${frame.capture_id}/read?x=${x}&y=${y}&radius=0`);
  if (currentFrame(side)?.capture_id !== frame.capture_id || state.point?.[0] !== x || state.point?.[1] !== y) return;
  el("pointRead").textContent = values.centre_rgb == null ? `${sideNames[side]} (${x}, ${y}) · original pixel missing` : `${sideNames[side]} (${x}, ${y}) · RGB ${values.centre_rgb.join(" / ")}`;
}
function toggleEyeline() {
  const form = el("witnessForm");
  const wanted = form.elements.kind.value === "eyeline";
  el("eyelineFields").hidden = !wanted;
  for (const field of ["tx","ty"]) form.elements[field].required = wanted;
}
function openWitness(mark=null) {
  const frame = currentFrame(state.side);
  if (!frame) throw Error("Choose a source frame first.");
  state.witness = {key:frame.capture_id, side:state.side, mark};
  const form = el("witnessForm");
  form.reset();
  const point = mark?.point || state.point || [Math.floor(frame.width/2),Math.floor(frame.height/2)];
  form.elements.kind.value = mark?.kind || "actor";
  form.elements.label.value = mark?.label || "";
  form.elements.note.value = mark?.note || "";
  [form.elements.x.value,form.elements.y.value] = point;
  if (mark?.target) [form.elements.tx.value,form.elements.ty.value] = mark.target;
  toggleEyeline();
  el("witnessDialog").showModal();
}
async function submitWitness(event) {
  event.preventDefault();
  const holder = state.witness;
  const data = Object.fromEntries(new FormData(event.currentTarget));
  const body = {kind:data.kind,label:data.label,note:data.note,point:[Number(data.x),Number(data.y)]};
  if (data.kind === "eyeline") body.target = [Number(data.tx),Number(data.ty)];
  const base = `${opening()}/frames/${holder.key}/witnesses`;
  if (holder.mark) {
    body.version = holder.mark.version;
    await call(`${base}/${holder.mark.id}`,{method:"PUT",data:body});
  } else await call(base,{method:"POST",data:body});
  el("witnessDialog").close();
  await readCurrent(holder.side,true);
  showStatus("Frame witness saved");
}

function field(caption,name,value,wide=false) {
  const label = node("label", caption, wide ? "wide" : null);
  const input = node("input");
  input.name = name;
  input.value = value;
  label.append(input);
  return label;
}
function optionsFor() {
  const tool = el("operation").value;
  const f = (caption,name,value,wide) => field(caption,name,value,wide);
  const listed = {staging:[f("Margin (px)","margin",4)],compare:[f("Margin (px)","margin",4)],
    motion:[f("Witness name","label","Mira",true),f("Witness type","kind","actor",true)],
    patch:[f("Outgoing left, top, right, bottom","first","",true),f("Incoming left, top, right, bottom","second","",true)],
    scopes:[f("Low code","low",16),f("High code","high",235)],matte:[f("Inset (%)","inset_pct",10,true)],
    marker:[f("Original R, G, B","sample","232, 137, 86",true),f("Tolerance","tolerance",15),f("Minimum pixels","minimum",9)]};
  el("screenOptions").replaceChildren(...(listed[tool] || []),f("Saved check name","title","",true));
}
function screenInput(save) {
  const operation = el("operation").value;
  const opts = Object.fromEntries(new FormData(el("screenForm")));
  const options = {};
  for (const key of ["margin","inset_pct","tolerance","minimum"]) if (opts[key] !== undefined) options[key] = Number(opts[key]);
  for (const key of ["label","kind"]) if (opts[key]) options[key] = opts[key];
  for (const key of ["sample","first","second"]) if (opts[key]?.trim()) options[key] = opts[key].split(",").map(Number);
  if (opts.low !== undefined) options.legal = [Number(opts.low),Number(opts.high)];
  const left = currentFrame("left"), right = currentFrame("right"), active = currentFrame(state.side);
  let frames = [active];
  if (["compare","patch","action"].includes(operation)) frames = [left,right];
  if (operation === "motion") frames = currentTake(state.side)?.frames || [];
  if (operation === "contact") frames = [...new Map([...(currentTake("left")?.frames || []),...(currentTake("right")?.frames || [])].map(x => [x.capture_id,x])).values()].slice(0,24);
  if (!frames.length || frames.some(x => !x)) throw Error("Choose the required source frames first.");
  const title = opts.title || state.settings.screenings.find(tool => tool.id === operation).title;
  return {operation,frames:frames.map(x => x.capture_id),options,save:save || operation === "contact",title};
}
function resultRow(name,value) {
  const box = node("div",null,"result-row");
  box.append(node("span",name),node("b",value == null ? "–" : String(value)));
  return box;
}
function paintScopes(parsed) {
  const canvas = node("canvas", null, "bar-display");
  canvas.width=340; canvas.height=120;
  canvas.setAttribute("aria-label","Original RGB histogram");
  const ctx = canvas.getContext("2d");
  const peak = Math.max(1,...parsed.histograms.flat());
  for (const [i,rgba] of ["#ed825f","#9ad293","#7da8ee"].entries()) {
    ctx.beginPath(); ctx.strokeStyle=rgba; ctx.lineWidth=2;
    for (const [x,value] of parsed.histograms[i].entries()) {
      const xx=4+x*5.2, yy=113-Math.sqrt(value/peak)*102;
      if (x===0) ctx.moveTo(xx,yy); else ctx.lineTo(xx,yy);
    }
    ctx.stroke();
  }
  return canvas;
}
function showScreen(item) {
  const r = item.result;
  const output = [];
  if (item.operation === "staging") {
    output.push(resultRow("Left to right",r.screen_order?.join(" → ") ?? "Order unresolved"));
    for (const look of r.eyelines) output.push(resultRow(look.actor,look.direction));
  } else if (item.operation === "compare") {
    output.push(node("p",r.observed_order,"split-note"));
    for (const mark of r.compared_actors) output.push(resultRow(mark.actor, `${mark.outgoing_xy?.join(", ") || "—"} → ${mark.incoming_xy?.join(", ") || "—"}`));
  } else if (item.operation === "action") {
    for (const row of r.compared) output.push(resultRow(row.label,row.status));
  } else if (item.operation === "motion") {
    output.push(resultRow("Supported frames",r.supported_frames), resultRow("Path",`${r.measured_path_px} px`), resultRow("Peak",r.peak_speed_px_sec == null ? null : `${r.peak_speed_px_sec} px/s`));
    for (const row of r.samples) output.push(resultRow(row.timecode,row.point?.join(", ")));
  } else if (item.operation === "patch") {
    output.push(resultRow("Median colour difference",r.median_cie76),resultRow("Both patches fully seen",r.fully_supported ? "Yes" : "No"));
  } else if (item.operation === "scopes") {
    output.push(paintScopes(r),resultRow("Below range",r.below_range),resultRow("Above range",r.above_range));
  } else if (item.operation === "matte") {
    output.push(resultRow("Safe area support",`${r.counts.safe_supported} / ${r.counts.safe_pixels}`));
    for (const mark of r.marks) output.push(resultRow(mark.label,mark.position));
  } else if (item.operation === "marker") {
    output.push(resultRow("Connected candidates",r.candidate_count));
    for (const mark of r.markers) output.push(resultRow(mark.box.join(", "),`${mark.pixels} px`));
  } else if (item.operation === "contact") {
    const url = `${opening()}/screenings/${item.id}/contact.png`;
    output.push(resultRow("Source frames",r.frames.length),link("Download PNG contact sheet",url));
  }
  const details = node("details");
  details.append(node("summary","Original readings"),node("pre",JSON.stringify(r,null,2)));
  output.push(details);
  if (item.id) {
    if (item.basis.sources.length <= 2) output.push(link("Download frame witnesses",`${opening()}/screenings/${item.id}/witnesses.png`));
    const feedback = node("p",null,"dim");
    output.push(button("Replay exact evidence",async () => {
      const rr = await call(`${opening()}/screenings/${item.id}/replay`,{method:"POST",data:{}});
      feedback.textContent = rr.match ? "Saved source evidence reproduced." : "Source replay differs.";
      showStatus(feedback.textContent,!rr.match);
    }), feedback);
  }
  el("screenResult").replaceChildren(...output);
}
async function screen(save) {
  const item = await call(`${opening()}/screen`,{method:"POST",data:screenInput(save)});
  showScreen(item);
  if (item.id) {
    state.project.screenings.unshift(item);
    renderSaved();
  }
  showStatus(item.id ? "Screening saved" : "Original-frame check ready");
}

function updateClipOptions() {
  const take = sceneBy(el("editTake").value);
  const items = take?.frames.map((frame,index) => [index,frame.timecode]) || [];
  fillSelect(el("clipFirst"),items,0);
  fillSelect(el("clipLast"),items,Math.max(0,items.length-1));
}
function renderSaved() {
  el("savedScreens").replaceChildren(...state.project.screenings.map(row => button(row.title, async () => {
    const saved = await call(`${opening()}/screenings/${row.id}`);
    showScreen(saved);
    showStatus("Saved screening reopened");
  },"record-link")));
  for (const id of ["savedEdits","deliveryEdits"]) {
    el(id).replaceChildren(...state.project.edits.map(row => button(row.title, async () => openEdit(row.id),"record-link")));
  }
}
function clearSavedFocus() {
  state.savedEdit = null;
  setDownloads(null);
  el("editResult").replaceChildren();
}
function renderTimeline() {
  const clips = state.edit;
  el("editCount").textContent = `${clips.reduce((n,clip) => n + clip.last - clip.first + 1,0)} frames`;
  if (!clips.length) {
    el("timeline").replaceChildren(node("p","Choose an original frame range to start the cut list.","dim"));
    return;
  }
  el("timeline").replaceChildren(...clips.map((clip,i) => {
    const take = sceneBy(clip.take_id);
    const row = node("article",null,"timeline-row");
    row.append(node("span",String(i+1).padStart(2,"0"),"count"));
    const takeInfo = node("div");
    takeInfo.append(node("b",`${take.slate} · ${take.title}`),node("small",`${take.frames[clip.first].timecode} – ${take.frames[clip.last].timecode}`));
    const still = node("img");
    still.src = frameURL(take.frames[clip.first]);
    still.alt = `${take.slate} first frame`;
    const tools = node("div",null,"row-tools");
    const up = button("↑",() => moveClip(i,-1)); up.disabled = i === 0; up.setAttribute("aria-label","Move clip earlier");
    const down = button("↓",() => moveClip(i,1)); down.disabled = i === clips.length-1; down.setAttribute("aria-label","Move clip later");
    const remove = button("×",() => {state.edit.splice(i,1); clearSavedFocus(); renderTimeline();}); remove.setAttribute("aria-label","Remove clip");
    tools.append(up,down,remove);
    row.append(takeInfo,still,tools);
    return row;
  }));
}
function moveClip(i,delta) {
  const [clip]=state.edit.splice(i,1);
  state.edit.splice(i+delta,0,clip);
  clearSavedFocus(); renderTimeline();
}
function newEdit() {
  state.edit = [];
  el("editTitle").value = "Scene assembly";
  clearSavedFocus(); renderTimeline();
}
function showEditResult(container,item) {
  const cards = (item.timeline || item.spans || []).map(row => resultRow(row.slate,row.match === undefined ? `${row.source_in} → ${row.source_out_exclusive}` : row.match ? "Originals agree" : "Source changed"));
  if (item.match !== undefined) cards.unshift(node("p",item.match ? "All saved source ranges verified." : "Some source ranges differ.","split-note"));
  if (item.total_frames) cards.unshift(resultRow("Frames in edit",item.total_frames));
  container.replaceChildren(...cards);
}
function setDownloads(saved) {
  const containers = [el("editDownloads"),el("deliveryDownloads")];
  for (const container of containers) {
    if (!saved) {container.replaceChildren(); continue;}
    const path = `${opening()}/edits/${saved.id}`;
    const actions = [link("Download EDL",`${path}/edit.edl`),link("Download shot list",`${path}/shots.csv`),link("Download source contact sheet",`${path}/contact.png`),link("Download original evidence ZIP",`${path}/evidence.zip`),link("Open portable cut list",`${path}/edit.json`),button("Verify saved originals",async () => {
      const result = await call(`${path}/verify`,{method:"POST",data:{}});
      showEditResult(el("editResult"),result);
      showEditResult(el("deliveryResult"),result);
      showStatus(result.match ? "Saved originals verified" : "Saved original ranges differ",!result.match);
    })];
    container.replaceChildren(...actions);
  }
}
function editData() {
  if (!state.edit.length) throw Error("Add at least one original clip.");
  return {title:el("editTitle").value,rate:sceneBy(state.edit[0].take_id).rate,clips:state.edit};
}
async function openEdit(id) {
  const saved = await call(`${opening()}/edits/${id}`);
  state.edit = saved.timeline.map(({take_id,first,last}) => ({take_id,first,last}));
  state.savedEdit = saved;
  el("editTitle").value = saved.title;
  setDownloads(saved);
  renderTimeline();
  showEditResult(el("editResult"),saved);
  showStatus("Saved edit reopened");
}
async function openScenes() {
  const data = await call("/api/film/scenes");
  el("sceneChoices").replaceChildren(...data.scenes.map(scene => button(scene.title, async () => {
    el("sceneDialog").close();
    await chooseScene(scene.id);
  }, "record-link")));
  el("sceneDialog").showModal();
}

for (const tab of document.querySelectorAll("[data-page]")) tab.addEventListener("click",run(()=>setTab(tab.dataset.page)));
for (const close of document.querySelectorAll("[data-close]")) close.addEventListener("click",()=>el(close.dataset.close).close());
for (const item of document.querySelectorAll("[data-step]")) item.addEventListener("click",run(() => {
  const [name, step] = item.dataset.step.split(":");
  const take = currentTake(name);
  if (take) return setFrame(name,take.id,Math.min(take.frames.length-1,Math.max(0,state[name].index + Number(step))));
}));
for (const [name,control] of [["left","selectLeft"],["right","selectRight"]]) {
  el(control).addEventListener("click",()=>focusSide(name));
  el(`${name}Image`).addEventListener("click",run(event=>selectPoint(event,name)));
  new ResizeObserver(()=>drawPins(name)).observe(el(`${name}Image`));
}
el("showMarks").addEventListener("change",renderReview);
el("showMask").addEventListener("change",renderReview);
el("newWitness").addEventListener("click",run(()=>openWitness()));
el("witnessForm").elements.kind.addEventListener("change",toggleEyeline);
el("witnessForm").addEventListener("submit",run(submitWitness));
el("scenesBtn").addEventListener("click",run(openScenes));
el("openDemo").addEventListener("click",run(async()=>{el("sceneDialog").close();await demo();}));
el("sceneForm").addEventListener("submit",run(async event => {
  event.preventDefault();
  const scene = await call("/api/film/scenes",{method:"POST",data:Object.fromEntries(new FormData(event.currentTarget))});
  event.currentTarget.reset();
  el("sceneDialog").close();
  await chooseScene(scene.id);
}));
el("importBtn").addEventListener("click",run(()=>{
  if (!state.project) throw Error("Open a scene first.");
  el("takeDialog").showModal();
}));
el("takeForm").addEventListener("submit",run(async event => {
  event.preventDefault();
  const form = event.currentTarget, data = new FormData(form);
  for (const name of ["photos","supports"]) {
    data.delete(name);
    const files = Array.from(form.elements[name].files).sort((a,b)=>a.name.localeCompare(b.name,"en",{numeric:true}));
    for (const file of files) data.append(name,file,file.name);
  }
  const take = await call(`${opening()}/takes`,{method:"POST",form:data});
  el("takeDialog").close();
  form.reset();
  el("intakeRate").value = "24";
  await chooseScene(state.project.scene.id,false);
  await setFrame(state.side,take.id,0);
  showStatus(`${take.slate} imported with ${take.frames.length} source frames`);
}));
el("operation").addEventListener("change",optionsFor);
el("screenForm").addEventListener("submit",run(event=>{event.preventDefault();return screen(false);}));
el("saveScreen").addEventListener("click",run(()=>screen(true)));
el("newEdit").addEventListener("click",newEdit);
el("editTake").addEventListener("change",updateClipOptions);
el("clipForm").addEventListener("submit",run(event => {
  event.preventDefault();
  const take = sceneBy(el("editTake").value);
  if (!take) throw Error("Import a take first.");
  const first=Number(el("clipFirst").value), last=Number(el("clipLast").value);
  if (first>last) throw Error("Choose an ending frame at or after the first frame.");
  if (state.edit.length>=16) throw Error("A paper edit holds up to sixteen clips.");
  state.edit.push({take_id:take.id,first,last}); clearSavedFocus(); renderTimeline();
}));
el("checkEdit").addEventListener("click",run(async () => {
  const checked = await call(`${opening()}/edits/preview`,{method:"POST",data:editData()});
  showEditResult(el("editResult"),checked); showStatus("Source ranges ready");
}));
el("saveEdit").addEventListener("click",run(async () => {
  const saved = await call(`${opening()}/edits`,{method:"POST",data:editData()});
  state.project.edits.unshift(saved); renderSaved(); await openEdit(saved.id);
  showStatus("Paper edit saved with original frame identities");
}));
el("deliveryForm").addEventListener("submit",run(async event => {
  event.preventDefault();
  const result = await call("/api/film/delivery/verify",{method:"POST",form:new FormData(event.currentTarget)});
  el("deliveryResult").replaceChildren(node("p","Delivery sources verified.","split-note"),resultRow("Title",result.title),resultRow("Frames",result.frame_count),resultRow("Unique originals",result.unique_originals),resultRow("Fingerprint",result.fingerprint));
  showStatus("Source package verified");
}));

const cueOpening = () => `/api/film/scenes/${state.project.scene.id}`;

function renderCuePage() {
  if (!state.project) return;
  const data = state.project;
  fillSelect(el("cueEdit"), data.edits.map(row => [row.id, row.title]), el("cueEdit").value);
  el("cueMeta").textContent = state.cueAnalysis ? `${state.cueAnalysis.frame_count} cut frames · ${state.cueAnalysis.rate} fps · min ${state.cueAnalysis.minimum_frames} frames` : `${data.takes.reduce((n,t)=>n+t.frames.length,0)} source frames available`;
}
async function renderCueLocks(sceneId) {
  const editId = el("cueEdit").value;
  if (!editId) { el("cueLocks").replaceChildren(); return; }
  const data = await call(`${cueOpening()}/edits/${editId}/cue-locks`);
  state.cueLocks = data.locks;
  el("cueLocks").replaceChildren(...data.locks.map(row => button(`${row.title} · ${row.adopted_mode}`, async () => openCueLock(row.id), "record-link")));
}
async function openCueExercise() {
  showStatus("Opening the cue-card lock exercise…");
  const boot = await call(`${cueOpening()}/cue-exercise`, {method:"POST", data:{}});
  state.cueExercise = boot;
  await chooseScene(boot.scene_id);
  el("cueEdit").value = boot.edit_id;
  el("cueMinimum").value = boot.minimum_frames;
  el("cueSheet").value = JSON.stringify(boot.field_sheet, null, 2);
  renderCueLocks(boot.scene_id);
  renderCuePage();
  showStatus("Ten-frame 25 fps cue-card lock ready.");
}
function cuePayload() {
  let sheet;
  try { sheet = JSON.parse(el("cueSheet").value); }
  catch (error) { throw Error("The field sheet must be valid JSON."); }
  const editId = el("cueEdit").value;
  if (!editId) throw Error("Choose the locked paper edit.");
  return {editId, sheet: {...sheet, minimum_frames: Number(el("cueMinimum").value)}};
}
function evidenceRows(evidence) {
  return evidence.map(row => {
    const box = node("div", null, "cue-event");
    const head = node("b", `${row.actor} #${row.board_number}: ${row.board_word}`);
    const detail = node("span", `raised on frames ${row.observed_frames.join(", ") || "—"} · `
      + `mismatch ${row.mismatch_frames.join(", ") || "—"} · origin missing ${row.missing_origin_frames.join(", ") || "—"}`, "dim");
    box.append(head, detail);
    if (!row.determined) box.classList.add("undetermined");
    return box;
  });
}
function blockCard(block) {
  const card = node("article", null, "cue-block");
  card.append(node("b", block.text),
    node("span", `cut frames ${block.first_frame}–${block.last_frame} (end frame ${block.last_frame + 1} excluded) · ${block.mode}`, "dim"));
  return card;
}
function scheduleCard(title, report, mode) {
  const card = node("article", null, "cue-schedule");
  card.classList.toggle("not-issuable", !report.issuable);
  card.append(node("h3", `${title} · ${report.issuable ? "issuable" : "not issuable"}`));
  card.append(...report.blocks.map(blockCard));
  if (report.dropped_events.length) {
    card.append(node("p", "Dropped from this option:", "dim"));
    card.append(...report.dropped_events.map(item => node("p", `${item.actor} #${item.board_number}: ${item.board_word} — ${item.reason}`, "cue-drop")));
  }
  if (report.issuable) card.append(button(`Adopt ${mode} track`, () => adoptCue(mode), "accent small"));
  return card;
}
async function runCueAnalysis(event) {
  event.preventDefault();
  const {editId, sheet} = cuePayload();
  state.cueAnalysis = await call(`${cueOpening()}/edits/${editId}/cue-analysis`, {method:"POST", data:sheet});
  el("cueEvidence").replaceChildren(node("h3", "Performer raises verified on the actual locked frames"), ...evidenceRows(state.cueAnalysis.evidence));
  el("cueSchedules").replaceChildren(
    scheduleCard("Option A · separate single signatures", state.cueAnalysis.schedules.single, "single"),
    scheduleCard("Option B · one joint signature on the seen overlap", state.cueAnalysis.schedules.joint, "joint"));
  el("cueAdoptResult").replaceChildren();
  renderCuePage();
  showStatus("Cue evidence read from the locked cut frames.");
}
async function adoptCue(mode) {
  const {editId, sheet} = cuePayload();
  const saved = await call(`${cueOpening()}/edits/${editId}/cue-locks`, {method:"POST", data:{...sheet, mode}});
  state.cueLock = saved;
  await renderCueLocks(state.project.scene.id);
  const path = `${cueOpening()}/cue-locks/${saved.id}`;
  el("cueAdoptResult").replaceChildren(
    node("p", `Adopted the ${saved.adopted_mode} track on one subtitle rail. The other option is retained in this lock record.`, "split-note"),
    ...saved.blocks.map(blockCard),
    link("Download WebVTT", `${path}/subtitles.vtt`));
  el("cueDownloads").replaceChildren(link("Download adopted WebVTT", `${path}/subtitles.vtt`));
  showStatus(`Cue lock saved with ${saved.blocks.length} subtitle block(s).`);
}
async function openCueLock(lockId) {
  const saved = await call(`${cueOpening()}/cue-locks/${lockId}`);
  state.cueLock = saved;
  el("cueMinimum").value = saved.minimum_frames;
  el("cueSheet").value = JSON.stringify(saved.field_sheet, null, 2);
  const path = `${cueOpening()}/cue-locks/${lockId}`;
  const basis = saved.basis.map(line => {
    const box = node("div", null, "cue-event");
    box.append(node("b", line.text), node("span",
      `backed by real cut frames ${line.first_frame}–${line.last_frame}; per-frame native colour checks stored for each signature`, "dim"));
    return box;
  });
  el("cueAdoptResult").replaceChildren(
    node("p", `Reopened ${saved.adopted_mode} lock · fingerprint ${saved.fingerprint.slice(0, 12)}…`, "split-note"),
    ...saved.blocks.map(blockCard), ...basis, link("Download WebVTT", `${path}/subtitles.vtt`));
  el("cueDownloads").replaceChildren(link("Download adopted WebVTT", `${path}/subtitles.vtt`));
  showStatus("Cue lock reopened with its real-frame basis.");
}
function findingList(findings) {
  const groups = Object.entries(findings).filter(([, items]) => items.length);
  if (!groups.length) return [node("p", "Every cue obeys the observed raises, one block per frame, one signature per event and the reading minimum.", "split-note")];
  return groups.flatMap(([kind, items]) => [node("h4", kind.replace(/_/g, " ")), ...items.map(text => node("p", text, "cue-drop"))]);
}
async function verifyCueDelivery(event) {
  event.preventDefault();
  const editId = el("cueEdit").value;
  if (!editId) throw Error("Choose the locked paper edit.");
  const form = new FormData(event.currentTarget);
  const result = await call(`${cueOpening()}/edits/${editId}/cue-delivery`, {method:"POST", form});
  const head = node("p", result.valid ? "Returned subtitles verified against the real locked frames." : "Returned subtitles fail the locked-frame rules.",
    result.valid ? "split-note" : "status-error");
  const picture = result.picture ? node("p", `Picture package: ${result.picture.frame_count} frames, ${result.picture.unique_originals} unique originals, fingerprints agree.`, "dim")
    : node("p", "Subtitle-only delivery: no picture members to re-verify.", "dim");
  el("cueDeliveryResult").replaceChildren(head, picture,
    node("span", `permission window cut frames ${result.permission_window[0]}–${result.permission_window[1]} · minimum ${result.minimum_frames}`, "dim"),
    ...findingList(result.findings));
  showStatus(result.valid ? "Returned delivery accepted." : "Returned delivery rejected.");
}

el("cueExerciseBtn").addEventListener("click", run(openCueExercise));
el("cueSetup").addEventListener("submit", run(runCueAnalysis));
el("cueLoadSheet").addEventListener("click", run(() => {
  if (state.cueExercise) el("cueSheet").value = JSON.stringify(state.cueExercise.field_sheet, null, 2);
  else showStatus("Open the cue-card exercise first, or paste this scene's field sheet JSON.");
}));
el("cueEdit").addEventListener("change", run(() => renderCueLocks(state.project.scene.id)));
el("cueDeliveryForm").addEventListener("submit", run(verifyCueDelivery));

run(async () => {
  state.settings = await call("/api/film/settings");
  fillSelect(el("operation"), state.settings.screenings.map(tool=>[tool.id,tool.title]),"compare");
  fillSelect(el("intakeRate"), state.settings.rates.map(rate=>[rate,rate]),"24");
  optionsFor();
  const id = localStorage.getItem("cutledger-scene");
  if (id) {
    try {await chooseScene(id); return;}
    catch (_) {localStorage.removeItem("cutledger-scene");}
  }
  await demo();
})();
