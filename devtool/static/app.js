// The inspect page: submit an event, read all four assets, re-roll one with a steering hint.
//
// Two rules run through the whole file:
//
//   1. Nothing from the API is ever assigned as markup into this document. Text goes in via
//      `textContent`; generated `bodyHtml` goes into a sandboxed iframe with no `allow-scripts`.
//   2. Limits are read from `GET /api/config`, never hardcoded — they are the EV-2 numbers and
//      they live in the service, not here.

const ASSETS = ["social", "poster", "landing", "email"];
const VARIANT_ORDER = ["announce", "mid", "lastcall"];
const EVENT_FIELDS = [
  "title",
  "description",
  "imageUrl",
  "category",
  "eventDate",
  "venue",
  "price",
];
const HASHTAG = /#[^\s#]+/g;

const state = {
  config: { base_url: "", platform_limits: {}, typical_seconds: {} },
  golden: new Map(),
};

/** An error with a message written for the developer reading the page. */
class ConsoleError extends Error {}

// --- tiny DOM helpers -------------------------------------------------------------------------
//
// These and the field renderers below are exported for `compare.js`. The compare view is the same
// asset shown twice, so it imports them rather than growing a second renderer that could drift —
// and then the human would be comparing rendering differences instead of copy.

export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function paneFor(asset) {
  return document.getElementById(`pane-${asset}`);
}

function tabFor(asset) {
  return document.getElementById(`tab-${asset}`);
}

function partOf(asset, role) {
  return paneFor(asset).querySelector(`[data-role="${role}"]`);
}

// --- the asset tabs ---------------------------------------------------------------------------

/**
 * One asset fills the results column at a time. The status of the other three is not hidden with
 * them: it stays on their tab, so a fail-soft error (FR-9) is readable without opening the pane.
 */
function selectAsset(asset) {
  for (const name of ASSETS) {
    const selected = name === asset;
    tabFor(name).setAttribute("aria-selected", String(selected));
    paneFor(name).hidden = !selected;
  }
}

function selectedAsset() {
  return ASSETS.find((name) => tabFor(name).getAttribute("aria-selected") === "true") ?? ASSETS[0];
}

// --- HTTP -------------------------------------------------------------------------------------

async function getJson(path) {
  let response;
  try {
    response = await fetch(path);
  } catch {
    throw new ConsoleError(`the console itself is unreachable — GET ${path} failed`);
  }
  if (response.status === 401) return toLogin();
  if (!response.ok) throw new ConsoleError(`GET ${path} returned ${response.status}`);
  return response.json();
}

async function postJson(path, body) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ConsoleError(serviceUnreachable());
  }
  // The console proxies the call, so a non-2xx here is the call never completing — most often
  // because there is nothing listening at the base URL.
  if (response.status === 401) return toLogin();
  // The console's own refusal — the daily run limit — carries its reason; say it as given.
  if (response.status === 429) throw new ConsoleError((await response.json()).detail);
  if (!response.ok) {
    throw new ConsoleError(`${serviceUnreachable()} (the console replied ${response.status})`);
  }
  return response.json();
}

// A 401 from the console's own API means the session lapsed (logins are only on when hosted).
// The promise never settles: the page is leaving, so there is nothing for the caller to render.
function toLogin() {
  window.location.assign("/login");
  return new Promise(() => {});
}

function serviceUnreachable() {
  return (
    `could not reach the promo-kit service at ${state.config.base_url} — start it ` +
    "(uvicorn promokit.app:app --port 8000) or point PROMOKIT_CONSOLE_BASE_URL somewhere else"
  );
}

// --- the form ---------------------------------------------------------------------------------

function readEvent() {
  const event = {};
  for (const name of EVENT_FIELDS) {
    const value = document.getElementById(name).value.trim();
    // Optional fields are omitted rather than sent empty; title and description always go, so a
    // blank one is the service's decision to make, not the page's.
    if (value || name === "title" || name === "description") event[name] = value;
  }
  return event;
}

function readOptions() {
  const platforms = Array.from(
    document.querySelectorAll('input[name="platform"]:checked'),
    (box) => box.value,
  );
  const examples = document
    .getElementById("brandVoiceExamples")
    .value.split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  const options = { platforms };
  if (examples.length) options.brandVoiceExamples = examples;
  return options;
}

function fillForm(event, options) {
  for (const name of EVENT_FIELDS) {
    document.getElementById(name).value = event?.[name] ?? "";
  }
  const platforms = options?.platforms ?? ["instagram", "x"];
  for (const box of document.querySelectorAll('input[name="platform"]')) {
    box.checked = platforms.includes(box.value);
  }
  document.getElementById("brandVoiceExamples").value = (
    options?.brandVoiceExamples ?? []
  ).join("\n");
}

function selectedEventId() {
  return document.getElementById("preset").value || null;
}

// --- rendering: the run header and the alert band ----------------------------------------------

function renderRunHeader(record) {
  document.getElementById("run-id").textContent = record.run_id;
  document.getElementById("correlation-id").textContent = record.correlation_id;
  document.getElementById("compare-link").href = `/compare?run_id=${record.run_id}`;
  const status = document.getElementById("status-code");
  status.textContent = String(record.status_code);
  status.classList.toggle("bad", record.status_code >= 400);
  document.getElementById("duration").textContent = `${record.duration_seconds.toFixed(2)}s`;
  document.getElementById("run-header").hidden = false;
}

function showAlert(...nodes) {
  const alert = document.getElementById("alert");
  clear(alert);
  for (const node of nodes) alert.appendChild(node);
  alert.hidden = false;
}

function clearAlert() {
  const alert = document.getElementById("alert");
  clear(alert);
  alert.hidden = true;
}

/** Run an action, putting any failure on the page instead of only in the browser console. */
async function reporting(action) {
  try {
    await action();
  } catch (error) {
    showAlert(el("p", "alert-title", error instanceof ConsoleError ? error.message : String(error)));
  }
}

// --- the in-flight band -------------------------------------------------------------------------

/**
 * The console proxies one blocking call, so it never learns how far along a run is — the elapsed
 * clock is the only honest number on this band. The bar is a projection against what a call of this
 * shape usually costs (`typical_seconds` from /api/config, measured in docs/latency-baseline.md).
 * Past that it stops pretending: it pins full and says so, and past the service's own per-asset
 * budget it says the call should already have failed soft — which is the "slow" versus "something
 * is wrong" distinction the developer is actually waiting on.
 */
const progress = { handle: null, startedAt: 0, typical: 0 };

function startProgress(what) {
  stopProgress();
  progress.typical = state.config.typical_seconds?.[what] ?? 0;
  progress.startedAt = performance.now();
  document.getElementById("progress-label").textContent =
    what === "kit" ? "generating the kit" : `regenerating ${what}`;
  document.getElementById("progress").hidden = false;
  setBusy(true);
  tickProgress();
  progress.handle = setInterval(tickProgress, 100);
}

function stopProgress() {
  if (progress.handle !== null) clearInterval(progress.handle);
  progress.handle = null;
  document.getElementById("progress").hidden = true;
  setBusy(false);
}

function tickProgress() {
  const band = document.getElementById("progress");
  const elapsed = (performance.now() - progress.startedAt) / 1000;
  document.getElementById("progress-elapsed").textContent = `${elapsed.toFixed(1)}s`;

  if (!progress.typical) {
    band.dataset.state = "unknown";
    document.getElementById("progress-note").textContent = "";
    return;
  }

  const timeout = state.config.asset_timeout_seconds ?? 0;
  let note;
  if (timeout && elapsed > timeout) {
    band.dataset.state = "overdue";
    note = `past the service's ${timeout}s per-asset budget — it should have failed soft by now`;
  } else if (elapsed > progress.typical) {
    band.dataset.state = "slow";
    note = `longer than the usual ~${progress.typical}s`;
  } else {
    band.dataset.state = "running";
    note = `~${progress.typical}s typical`;
  }
  document.getElementById("progress-note").textContent = note;

  const percent = Math.min(elapsed / progress.typical, 1) * 100;
  const fill = document.getElementById("progress-fill");
  fill.style.width = `${percent.toFixed(1)}%`;
  const track = band.querySelector(".progress-track");
  track.setAttribute("aria-valuenow", String(Math.round(percent)));
  track.setAttribute("aria-valuetext", `${elapsed.toFixed(1)}s — ${note}`);
}

/** No second run may be started on top of one in flight — the panes can only show one. */
function setBusy(busy) {
  document.getElementById("run").disabled = busy;
  for (const asset of ASSETS) partOf(asset, "regen-button").disabled = busy;
}

// --- rendering: a stored run --------------------------------------------------------------------

function renderRecord(record) {
  renderRunHeader(record);
  clearAlert();
  const touched = record.asset ? [record.asset] : ASSETS;
  if (record.status_code !== 200) {
    renderServiceError(record, touched);
    return;
  }
  if (record.asset) {
    renderAsset(record.asset, record.response);
    selectAsset(record.asset);
    return;
  }
  const assets = record.response?.assets ?? {};
  for (const name of ASSETS) renderAsset(name, assets[name]);

  // Tabs mean three of the four assets are off screen, so a fail-soft error would otherwise be a
  // badge the developer has to notice. If anything failed, open the first failure instead.
  const failed = ASSETS.filter((name) => paneFor(name).classList.contains("failed"));
  if (failed.length && !failed.includes(selectedAsset())) selectAsset(failed[0]);
}

/** A 400/401/anything-else from the service, explained rather than thrown. */
function renderServiceError(record, touched) {
  const body = record.response ?? {};
  const nodes = [];
  if (record.status_code === 401) {
    nodes.push(
      el(
        "p",
        "alert-title",
        "401 — the API key the console presented was missing or rejected. Set PROMOKIT_API_KEY " +
          "in the console's own environment and restart it; the page never holds a key.",
      ),
    );
  } else if (record.status_code === 400) {
    nodes.push(el("p", "alert-title", `400 ${body.error ?? "validation_error"}`));
    nodes.push(detailList(body.details));
  } else {
    nodes.push(el("p", "alert-title", `${record.status_code} from the service`));
    nodes.push(el("pre", "alert-body", JSON.stringify(body, null, 2)));
  }
  showAlert(...nodes);
  for (const name of touched) resetPane(name);
}

function detailList(details) {
  const list = el("ul", "details");
  for (const detail of Array.isArray(details) ? details : [details]) {
    if (detail && typeof detail === "object" && Array.isArray(detail.loc)) {
      list.appendChild(el("li", null, `${detail.loc.join(".")} — ${detail.msg ?? ""}`));
    } else {
      list.appendChild(el("li", null, typeof detail === "string" ? detail : JSON.stringify(detail)));
    }
  }
  return list;
}

function statusOf(asset) {
  return tabFor(asset).querySelector('[data-role="status"]');
}

function resetPane(asset) {
  const status = statusOf(asset);
  status.textContent = "—";
  delete status.dataset.status;
  const message = partOf(asset, "message");
  message.textContent = "";
  message.hidden = true;
  clear(partOf(asset, "body"));
  markFailed(asset, false);
}

function markFailed(asset, failed) {
  paneFor(asset).classList.toggle("failed", failed);
  tabFor(asset).classList.toggle("failed", failed);
}

// --- rendering: one asset -----------------------------------------------------------------------

function renderAsset(name, asset) {
  const value = asset ?? {
    status: "error",
    message: `the response carried no ${name} asset`,
  };
  const status = statusOf(name);
  status.textContent = value.status ?? "—";
  status.dataset.status = value.status ?? "";
  markFailed(name, value.status === "error");

  const message = partOf(name, "message");
  message.textContent = value.message ?? "";
  message.hidden = !value.message;

  const body = partOf(name, "body");
  clear(body);
  if (value.status === "ok") RENDERERS[name](body, value);
}

function renderSocial(body, asset) {
  const variants = asset.variants ?? [];
  if (!variants.length) {
    body.appendChild(el("p", "empty", "no variants returned"));
    return;
  }
  const byPlatform = new Map();
  for (const variant of variants) {
    if (!byPlatform.has(variant.platform)) byPlatform.set(variant.platform, []);
    byPlatform.get(variant.platform).push(variant);
  }
  for (const [platform, group] of byPlatform) {
    const section = el("section", "platform");
    section.dataset.platform = platform;
    section.appendChild(el("h3", "platform-name", platform));
    group.sort((a, b) => VARIANT_ORDER.indexOf(a.variant) - VARIANT_ORDER.indexOf(b.variant));
    for (const variant of group) section.appendChild(renderVariant(platform, variant));
    body.appendChild(section);
  }
}

/** One caption, with its length against the platform's limit — the page's main debugging tool. */
function renderVariant(platform, variant) {
  const limits = state.config.platform_limits?.[platform] ?? {};
  const text = variant.text ?? "";
  const item = el("article", "variant");
  item.dataset.platform = platform;
  item.dataset.variant = variant.variant;
  item.appendChild(el("h4", "variant-name", variant.variant));
  item.appendChild(el("p", "variant-text", text));

  const counts = el("p", "counts");
  counts.appendChild(counter("chars", text.length, limits.chars));
  if (limits.hashtags !== undefined) {
    counts.appendChild(counter("hashtags", (text.match(HASHTAG) ?? []).length, limits.hashtags));
  }
  item.appendChild(counts);
  return item;
}

function counter(label, value, limit) {
  const over = limit !== undefined && value > limit;
  const node = el("span", "count", limit === undefined ? `${value} ${label}` : `${value}/${limit} ${label}`);
  node.dataset.count = label;
  if (over) {
    node.classList.add("over");
    node.dataset.over = "true";
  }
  return node;
}

function renderPoster(body, asset) {
  const meta = el("p", "meta");
  meta.appendChild(el("span", "template", `template ${asset.templateId ?? "—"}`));
  // The rendered size, read back off the loaded image: EV-5 asserts the declared dimensions, and a
  // poster that quietly came back at the wrong size should be visible here.
  const dimensions = el("span", "dimensions", "measuring…");
  dimensions.dataset.role = "dimensions";
  meta.appendChild(dimensions);
  body.appendChild(meta);

  if (!asset.imageUrl) {
    dimensions.textContent = "no imageUrl returned";
    return;
  }
  const image = el("img", "poster-image");
  image.alt = "generated poster";
  image.addEventListener("load", () => {
    dimensions.textContent = `${image.naturalWidth}×${image.naturalHeight}px`;
  });
  image.addEventListener("error", () => {
    dimensions.textContent = "the image did not load";
  });
  image.src = asset.imageUrl;
  body.appendChild(image);
}

function renderLanding(body, asset) {
  body.appendChild(textField("metaTitle", asset.metaTitle ?? ""));
  body.appendChild(textField("metaDescription", asset.metaDescription ?? ""));
  body.appendChild(htmlField("bodyHtml", asset.bodyHtml ?? ""));

  const jsonLd = el("div", "field-block");
  jsonLd.dataset.field = "jsonLd";
  jsonLd.appendChild(el("h3", "field-label", "jsonLd"));
  jsonLd.appendChild(el("pre", "json-ld", JSON.stringify(asset.jsonLd ?? null, null, 2)));
  body.appendChild(jsonLd);
}

function renderEmail(body, asset) {
  body.appendChild(textField("subject", asset.subject ?? ""));
  body.appendChild(htmlField("bodyHtml", asset.bodyHtml ?? ""));
}

const RENDERERS = {
  social: renderSocial,
  poster: renderPoster,
  landing: renderLanding,
  email: renderEmail,
};

export function textField(label, text) {
  const block = el("div", "field-block");
  block.dataset.field = label;
  const head = el("h3", "field-label", label);
  head.appendChild(counter("chars", text.length, undefined));
  block.appendChild(head);
  block.appendChild(el("p", "field-value", text));
  return block;
}

/**
 * Generated HTML, shown two ways: rendered inside a sandboxed iframe with no `allow-scripts`, and
 * as escaped source text. `bodyHtml` is LLM output — it never touches this document as markup.
 */
export function htmlField(label, html) {
  const block = el("div", "html-block");
  block.dataset.field = label;

  const head = el("h3", "field-label", label);
  const toggle = el("button", "toggle", "show raw source");
  toggle.type = "button";
  head.appendChild(toggle);
  block.appendChild(head);

  const frame = document.createElement("iframe");
  frame.className = "rendered-html";
  frame.setAttribute("sandbox", "");
  frame.setAttribute("title", `${label} preview`);
  frame.setAttribute("srcdoc", html);
  block.appendChild(frame);

  const raw = el("pre", "raw-source", html);
  raw.hidden = true;
  block.appendChild(raw);

  toggle.addEventListener("click", () => {
    const showRaw = raw.hidden;
    raw.hidden = !showRaw;
    frame.hidden = showRaw;
    toggle.textContent = showRaw ? "show rendered" : "show raw source";
  });
  return block;
}

// --- driving the service ------------------------------------------------------------------------

async function submitRun() {
  startProgress("kit");
  let record;
  try {
    record = await postJson("/api/run", {
      event: readEvent(),
      options: readOptions(),
      event_id: selectedEventId(),
    });
  } finally {
    stopProgress();
  }
  renderRecord(record);
  await refreshHistory();
}

/** The FR-7 steering loop: one asset, one hint, one click, one pane replaced. */
async function regenerateAsset(asset) {
  const hint = partOf(asset, "hint").value.trim();
  const options = readOptions();
  if (hint) options.tweakHint = hint;
  startProgress(asset);
  let record;
  try {
    record = await postJson("/api/regenerate", {
      asset,
      event: readEvent(),
      options,
      event_id: selectedEventId(),
    });
  } finally {
    stopProgress();
  }
  renderRecord(record);
  await refreshHistory();
}

async function refreshHistory() {
  const summaries = await getJson("/api/runs");
  const list = document.getElementById("history-list");
  clear(list);
  for (const summary of summaries) {
    const item = el("li", "history-item");
    const button = el(
      "button",
      "history-button",
      `${summary.run_id} · ${summary.asset ?? "kit"} · ${summary.status_code}`,
    );
    button.type = "button";
    button.dataset.runId = summary.run_id;
    button.addEventListener("click", () => reporting(() => loadRun(summary.run_id)));
    item.appendChild(button);
    list.appendChild(item);
  }
}

async function loadRun(runId) {
  const record = await getJson(`/api/runs/${runId}`);
  fillForm(record.event, record.options);
  renderRecord(record);
}

// --- wiring -------------------------------------------------------------------------------------

async function loadPresets() {
  const select = document.getElementById("preset");
  for (const record of await getJson("/api/golden")) {
    state.golden.set(record.id, record);
    const option = el("option", null, record.id);
    option.value = record.id;
    select.appendChild(option);
  }
  select.addEventListener("change", () => {
    const record = state.golden.get(select.value);
    if (record) fillForm(record.event, record.options);
  });
}

function wire() {
  document.getElementById("event-form").addEventListener("submit", (event) => {
    event.preventDefault();
    reporting(submitRun);
  });
  for (const asset of ASSETS) {
    tabFor(asset).addEventListener("click", () => selectAsset(asset));
    partOf(asset, "regen").addEventListener("submit", (event) => {
      event.preventDefault();
      reporting(() => regenerateAsset(asset));
    });
  }
}

async function init() {
  wire();
  await reporting(async () => {
    state.config = await getJson("/api/config");
    document.getElementById("base-url").textContent = state.config.base_url;
    if (state.config.login) {
      document.getElementById("who").textContent = state.config.labeller;
      document.getElementById("session").hidden = false;
    }
    await loadPresets();
    await refreshHistory();
  });
}

// `compare.js` imports the renderers above, which evaluates this module. Only the inspect page has
// a form to wire, so the page itself decides whether there is anything to start.
if (document.getElementById("event-form")) init();
