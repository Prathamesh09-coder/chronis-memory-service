"use strict";
const $ = id => document.getElementById(id);
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
let token, mode = "login", devices = [], queue = [], job, timer, sequence = 0, retryBatch, lastCopyMessage = "";
const copyTimers = new WeakMap();
const keys = new Map();
const selected = () => devices.find(d => d.id === $("deviceList").value);
const dateText = date => new Date(date).toLocaleString(undefined, {dateStyle:"medium", timeStyle:"medium"});
const short = str => str.slice(0, 8);
function notify(message, error = false) {
  clearTimeout(timer);
  $("toast").textContent = message;
  $("toast").hidden = false;
  $("toast").classList.toggle("error", error);
  timer = setTimeout(() => $("toast").hidden = true, error ? 7000 : 3800);
}
async function request(path, method="GET", data, secret, download=false) {
  const headers = {};
  if (token) headers.Authorization = "Bearer " + token;
  if (secret) headers["X-Device-Secret"] = secret;
  if (data) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch("/api" + path, {method, headers, body:data ? JSON.stringify(data) : undefined,
      signal:AbortSignal.timeout(25000)});
  } catch {
    throw Error("No response. Check your connection and try again.");
  }
  if (!res.ok) {
    const problem = await res.json().catch(() => ({}));
    if (res.status === 401 && token) {
      location.replace("/?expired=1");
      return new Promise(() => {});
    }
    throw Error(problem.detail || "This action could not be completed.");
  }
  if (res.status === 204) return;
  return download ? res.blob() : res.json();
}
async function run(button, task) {
  if (button.disabled) return;
  const saved = Array.from(button.childNodes);
  button.disabled = true;
  button.setAttribute("aria-busy","true");
  button.textContent = "Working…";
  $("modalError").textContent = "";
  try { await task(); }
  catch (error) {
    if ($("modal").open) $("modalError").textContent = error.message;
    else notify(error.message, true);
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
    button.replaceChildren(...saved);
    if (button === $("send")) renderQueue();
    if (button === $("power")) deviceState();
  }
}
function click(id, task) {
  $(id).onclick = () => run($(id), task);
}
function dialog(title, ...body) {
  $("modalTitle").textContent = title;
  $("modalBody").replaceChildren(...body);
  $("modalError").textContent = "";
  if (!$("modal").open) $("modal").showModal();
}
$("close").onclick = () => $("modal").close();
$("modal").onclose = () => $("modalBody").replaceChildren();
function confirmAction(title, body, label, task) {
  const btn = el("button",label,"danger");
  btn.onclick = () => run(btn, async () => {await task(); $("modal").close();});
  dialog(title,el("p",body),btn);
}
function choose(tab) {
  mode = tab;
  const login = tab === "login";
  $("loginTab").setAttribute("aria-pressed",login);
  $("signupTab").setAttribute("aria-pressed",!login);
  $("accessTitle").textContent = login ? "Welcome back" : "Create your account";
  $("password").autocomplete = login ? "current-password" : "new-password";
  $("enter").replaceChildren(login ? "Sign in" : "Create account",el("span","→"));
}
$("loginTab").onclick = () => choose("login");
$("signupTab").onclick = () => choose("signup");
function page(id) {
  $("toast").hidden=true;
  for (const button of document.querySelectorAll("nav button")) {
    const active = button.dataset.page === id;
    $(button.dataset.page).hidden = !active;
    if (active) button.setAttribute("aria-current","page");
    else button.removeAttribute("aria-current");
  }
  if (id === "capture") deviceState();
  window.scrollTo(0,0);
}
document.querySelectorAll("nav button").forEach(b => b.onclick=()=>page(b.dataset.page));
function reset() {
  // A new document also clears answers, cached device secrets and pending UI state.
  location.replace("/");
}
$("access").onsubmit = event => {
  event.preventDefault();
  run($("enter"),async () => {
    const session = await request("/"+mode,"POST",{email:$("email").value.trim(),password:$("password").value});
    token = session.token;
    $("password").value = "";
    $("avatar").textContent = session.email[0].toUpperCase();
    $("avatar").title = session.email;
    $("auth").hidden = true;
    $("workspace").hidden = false;
    page("capture");
    await refresh();
  });
};
click("logout", async () => {await request("/logout","POST"); reset();});
$("day").textContent = new Date().toLocaleDateString(undefined,{weekday:"long",month:"long",day:"numeric"});

function deviceState() {
  const device = selected();
  const on = Boolean(device?.is_on);
  $("power").disabled = !device;
  $("power").setAttribute("aria-checked",on);
  $("power").title = on ? "Turn off" : "Turn on";
  $("switchState").textContent = device ? (on ? "●  Capture on" : "○  Capture off") : "Register a device to begin";
  $("history").hidden = !device;
  $("pairForm").hidden = !device || keys.has(device.id);
  $("secret").value = "";
  drawWave(on);
}
function switchList(preferred) {
  const list = $("deviceList");
  list.replaceChildren(...devices.map(d => new Option(d.name,d.id)));
  if (devices.some(d=>d.id === preferred)) list.value = preferred;
  if (!devices.length) list.add(new Option("No device yet",""));
  list.disabled = !devices.length;
  deviceState();
}
$("deviceList").onchange = () => {
  queue = [];
  retryBatch = null;
  renderQueue();
  deviceState();
};
$("pairForm").onsubmit = e => {
  e.preventDefault();
  keys.set(selected().id,$("secret").value.trim());
  deviceState();
  notify("Secret saved for this tab. It will be checked on your next device action.");
};
function current() {
  const d = selected();
  if (!d) throw Error("Register a device first.");
  if (!keys.has(d.id)) throw Error("Enter the device secret first.");
  return d;
}
async function postDevice(d, action, body) {
  try { return await request("/devices/"+d.id+"/"+action,"POST",body,keys.get(d.id)); }
  catch (err) {
    if (err.message === "Device unavailable.") {
      keys.delete(d.id);
      deviceState();
    }
    throw err;
  }
}
function legacyCopy(text) {
  const previousFocus = document.activeElement;
  const field = el("textarea");
  field.value = text;
  field.setAttribute("readonly", "");
  field.style.cssText = "position:fixed;inset-block-start:0;opacity:0";
  document.body.append(field);
  field.select();
  try {
    return document.execCommand("copy");
  } finally {
    field.remove();
    previousFocus?.focus({preventScroll: true});
  }
}
function reportCopy(button, tip, ok) {
  clearTimeout(copyTimers.get(button));
  button.removeAttribute("data-copied");
  button.removeAttribute("data-failed");
  let message = ok ? "Copied" : "Copy failed";
  if (message === lastCopyMessage) message += "\u00A0";
  lastCopyMessage = message;
  tip.textContent = "";
  void button.offsetWidth;
  button.setAttribute(ok ? "data-copied" : "data-failed", "");
  requestAnimationFrame(() => { tip.textContent = message; });
  copyTimers.set(button, setTimeout(() => {
    button.removeAttribute("data-copied");
    button.removeAttribute("data-failed");
    tip.textContent = "";
  }, 2000));
}
async function copyField(button, tip, field) {
  const text = field.value;
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    reportCopy(button, tip, true);
  } catch {
    reportCopy(button, tip, legacyCopy(text));
  }
}
$("addDevice").onclick = () => {
  const form = el("form"), label = el("label","Device name"), name = el("input");
  name.required = true;
  name.maxLength = 80;
  name.placeholder = "My locket";
  const button = el("button","Register","primary");
  label.append(name);
  form.append(label,button);
  form.onsubmit = e => {
    e.preventDefault();
    run(button,async () => {
      const d = await request("/devices","POST",{name:name.value});
      keys.set(d.id,d.secret);
      delete d.secret;
      devices.push(d);
      queue = [];
      retryBatch = null;
      renderQueue();
      switchList(d.id);
      const field = el("input");
      field.id = "deviceSecretField";
      field.readOnly = true;
      field.value = keys.get(d.id);
      field.setAttribute("aria-label","Device secret");
      field.onclick = () => field.select();
      const copyBtn = el("button","Copy secret","secondary copy-button");
      copyBtn.type = "button";
      copyBtn.setAttribute("aria-label","Copy secret for "+d.name);
      const copyTip = el("span",null,"copy-tip");
      copyTip.setAttribute("role","status");
      copyBtn.onclick = () => copyField(copyBtn,copyTip,field);
      const copyRow = el("div",null,"copy-row");
      const done = el("button","Done","primary");
      done.type = "button";
      done.onclick = () => $("modal").close();
      copyRow.append(copyBtn,copyTip,done);
      dialog("Device registered",el("p","Save this secret privately. You’ll need it again after signing out. It is only shown once."),field,
        el("p","Capture starts off. Turn it on when you’re ready."),copyRow);
    });
  };
  dialog("Register device",form);
  name.focus();
};
click("power",async () => {
  const d = current();
  const updated = await postDevice(d,"switch",{report_id:crypto.randomUUID(),is_on:!d.is_on});
  Object.assign(d,updated);
  deviceState();
  notify(d.is_on ? "Capture enabled." : "Capture disabled.");
});
$("history").onclick = () => dialog("Switch history",...selected().history.map(
  row => el("p",(row.is_on?"On":"Off")+" · "+dateText(row.reported_at))));
async function refresh() {
  const rows = $("eventRows");
  rows.setAttribute("aria-busy","true");
  try {
    const [all,events] = await Promise.all([request("/devices"),request("/events")]);
    const old = $("deviceList").value;
    devices = all;
    switchList(old);
    rows.replaceChildren();
    if (!events.length) {
      const empty=el("div",null,"empty"), logo=el("img");
      logo.src="/assets/mark.svg";
      logo.alt="";
      empty.append(logo,el("h3","No events yet"),el("p","Your first capture will appear here, ordered by the time it happened."));
      rows.append(empty);
    }
    for (const event of events.reverse()) {
      const row = el("article",null,"event"), info=el("div"), line=el("div",null,"line");
      const del=el("button","Remove");
      del.type="button";
      del.setAttribute("aria-label","Remove event "+event.event_id);
      del.onclick = () => confirmAction("Remove event?","Dependent memories will be recalculated. Existing exports remain snapshots.","Remove event",async ()=>{
        await request("/events/"+event.id,"DELETE");
        $("answer").replaceChildren();
        await refresh();
      });
      const device = devices.find(d=>d.id===event.device_id);
      line.append(el("small",dateText(event.captured_at)),del);
      info.append(line,el("p",event.text),el("small",(device?.name || "Device")+" · "+event.event_id));
      row.append(info);
      rows.append(row);
    }
  } finally {
    rows.removeAttribute("aria-busy");
  }
}
click("refresh",refresh);
function draft() {
  const text=$("transcript").value;
  if (!text.trim()) throw Error("Write a transcript first.");
  const date=$("captured").value ? new Date($("captured").value) : new Date();
  if (Number.isNaN(date.getTime())) throw Error("Enter a valid capture date and time.");
  const offset = -date.getTimezoneOffset();
  const local = new Date(date.getTime()+offset*60000).toISOString().slice(0,-1);
  const pad = n => String(Math.floor(n)).padStart(2,"0");
  return {text,event_id:$("eventId").value.trim()||crypto.randomUUID(),sequence:++sequence,
    captured_at:local+(offset<0?"-":"+")+pad(Math.abs(offset)/60)+":"+pad(Math.abs(offset)%60)};
}
function clearDraft() {
  $("compose").reset();
  $("bytes").textContent = "0 / 4096 bytes";
  $("bytes").classList.remove("over-limit");
  $("transcript").removeAttribute("aria-invalid");
}
function renderQueue() {
  $("queued").replaceChildren();
  $("transcript").required=!queue.length;
  if (!$("send").disabled) $("send").textContent = queue.length ? "Send batch →" : "Send event →";
  queue.forEach((item,index) => {
    const line=el("div",null,"line"), del=el("button","Remove");
    del.type="button";
    del.onclick=()=>{queue.splice(index,1);retryBatch=null;renderQueue();};
    line.append(el("span",item.text.slice(0,54)),del);
    $("queued").append(line);
  });
}
$("compose").oninput = () => {
  retryBatch=null;
  const count = new TextEncoder().encode($("transcript").value).length;
  $("bytes").textContent = count+" / 4096 bytes";
  $("bytes").classList.toggle("over-limit", count > 4096);
  if (count > 4096) $("transcript").setAttribute("aria-invalid","true");
  else $("transcript").removeAttribute("aria-invalid");
};
click("queue",async () => {
  current();
  queue.push(draft());
  retryBatch=null;
  clearDraft();
  renderQueue();
});
$("compose").onsubmit = e => {
  e.preventDefault();
  run($("send"),async () => {
    const d = current();
    retryBatch ??= $("transcript").value.trim() ? [...queue,draft()] : [...queue];
    if (!retryBatch.length) throw Error("Write a transcript first.");
    const res = await postDevice(d,"events",{events:retryBatch});
    retryBatch=null;
    queue=[];
    clearDraft();
    renderQueue();
    $("answer").replaceChildren();
    notify(res.inserted+" saved · "+res.duplicates+" duplicates");
    await refresh();
  });
};
$("ask").onsubmit = e => {
  e.preventDefault();
  run($("ask").querySelector("button"),async () => {
    $("answer").replaceChildren();
    const data=await request("/recall","POST",{question:$("question").value});
    const panel=el("article",null,"panel");
    panel.append(el("p",data.citations.length ? "Memory found" : "No match","eyebrow"),el("h2",data.answer));
    for (const memory of data.citations) {
      const card=el("div",null,"citation");
      card.append(el("small",memory.kind.toUpperCase()+" · Memory "+short(memory.memory_id)));
      for (const source of memory.sources) {
        const quote=el("blockquote");
        quote.append(el("p",source.quote));
        if (source.resolved && source.resolved !== source.quote) {
          quote.append(el("p","Resolved: "+source.resolved,"resolved"));
        }
        quote.append(el("small",source.captured_at+" · Event "+source.event_id+" · Device "+short(source.device_id)));
        card.append(quote);
      }
      panel.append(card);
    }
    $("answer").append(panel);
  });
};
$("suggestions").querySelectorAll("button").forEach(b => b.onclick=()=>{
  $("question").value=b.textContent;
  $("ask").requestSubmit();
});
function showJob(data) {
  job = data;
  $("job").hidden=false;
  $("jobStatus").textContent = "Export "+short(job.id)+" · "+job.status;
  $("download").hidden=job.status!=="ready";
}
click("startExport",async ()=>showJob(await request("/exports","POST")));
click("checkJob",async ()=>showJob(await request("/exports/"+job.id)));
click("download",async ()=>{
  const blob=await request("/exports/"+job.id+"/download","GET",null,null,true);
  const a=el("a");
  a.href=URL.createObjectURL(blob);
  a.download="chronis-"+short(job.id)+".json";
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),2000);
});
$("erase").onclick=()=>confirmAction("Permanently erase?","You will be signed out and your devices will stop working. This cannot be undone.","Erase permanently",async()=>{
  await request("/account","DELETE");
  reset();
});

// These are decorative signal lines. The client never opens a microphone.
function canvas(id) {
  const target=$(id), scale=Math.min(devicePixelRatio,2);
  const w=target.clientWidth,h=target.clientHeight;
  target.width=w*scale;
  target.height=h*scale;
  const ctx=target.getContext("2d");
  ctx.scale(scale,scale);
  return {ctx,w,h};
}
function drawWave(on) {
  const {ctx,w,h}=canvas("wave");
  ctx.lineCap="round";
  ctx.lineWidth=2.6;
  for (let x=2;x<w;x+=6) {
    const t=x/w;
    const a=on ? 3+Math.pow(Math.sin(t*11),2)*30*(.4+.6*Math.sin(t*249)**2) : 1+2*Math.sin(t*12)**2;
    ctx.strokeStyle=on?"#b0ffe5":"#c8c6fa";
    ctx.beginPath();
    ctx.moveTo(x,h/2-a);
    ctx.lineTo(x,h/2+a);
    ctx.stroke();
  }
}
function drawBrand() {
  const {ctx,w,h}=canvas("orb");
  for (let i=0;i<95;i++) {
    const f=i/94;
    ctx.beginPath();
    ctx.strokeStyle="rgba(220,235,255,"+(.16+.57*f)+")";
    ctx.lineWidth=.85;
    for (let j=0;j<=440;j++) {
      const t=j/440;
      const bend=Math.sin(t*7.4+f*3.1)*(.32+.12*Math.cos(t*5.5));
      const y=.51+.23*(f-.5)+bend*.68+.08*Math.sin(t*14-f*4);
      ctx.lineTo(t*w,y*h);
    }
    ctx.stroke();
  }
}
window.addEventListener("resize",()=>{drawBrand();drawWave(selected()?.is_on);});
drawBrand();
if (new URLSearchParams(location.search).get("expired") === "1") {
  history.replaceState(null,"","/");
  notify("Session expired. Sign in again.",true);
}
