// The page "Make a promo kit": send an event, read the four drafts, make one draft again.
//
// Three rules run through the whole file:
//
//   1. Nothing from the API is ever assigned as markup into this document. Text goes in via
//      `textContent`; generated `bodyHtml` goes into a sandboxed iframe with no `allow-scripts`.
//   2. Limits are read from `GET /api/config`, never hardcoded — they are the EV-2 numbers and
//      they live in the service, not here.
//   3. The names that go to the API are the API names (`imageUrl`, `eventDate`, `tweakHint`).
//      Only the words that a person reads are different. The maps below hold those words.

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

// --- words for people ---------------------------------------------------------------------------
//
// The keys are the names of the API. The values are what the page shows. `compare.js` imports
// `ASSET_LABELS`, so a draft has the same name on the two pages.

export const ASSET_LABELS = {
  social: "Social posts",
  poster: "Poster",
  landing: "Web page",
  email: "Email",
};

const ASSET_FAILED = {
  social: "The social posts were not made.",
  poster: "The poster was not made.",
  landing: "The web page was not made.",
  email: "The email was not made.",
};

const ASSET_IN_PROGRESS = {
  kit: "The drafts are being made.",
  social: "The social posts are being made again.",
  poster: "The poster is being made again.",
  landing: "The web page is being made again.",
  email: "The email is being made again.",
};

const ASSET_MADE_AGAIN = {
  social: "Social posts made again",
  poster: "Poster made again",
  landing: "Web page made again",
  email: "Email made again",
};

const PLATFORM_LABELS = { instagram: "Instagram", x: "X" };

const VARIANT_LABELS = { announce: "Announcement", mid: "Reminder", lastcall: "Last call" };

const FIELD_LABELS = {
  title: "Event name",
  description: "Description",
  imageUrl: "Image",
  category: "Category",
  eventDate: "Date and time",
  venue: "Venue",
  price: "Price",
  platforms: "Write posts for",
  brandVoiceExamples: "Examples of your style",
  tweakHint: "What must change?",
  metaTitle: "Title for search engines",
  metaDescription: "Description for search engines",
  subject: "Subject",
};

const COUNT_WORDS = {
  chars: { one: "character", many: "characters", over: "Too long." },
  hashtags: { one: "hashtag", many: "hashtags", over: "Too many." },
};

const NUMBER = new Intl.NumberFormat("en-GB");
const MADRID = "Europe/Madrid";

const state = {
  config: { base_url: "", platform_limits: {}, typical_seconds: {} },
  golden: new Map(),
};

/**
 * An error with a message for the tester. `technical` is the detail for a fault report: it goes
 * in a closed "Technical details" section below the message.
 */
class ConsoleError extends Error {
  constructor(message, technical) {
    super(message);
    this.technical = technical;
  }
}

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

/** A closed "Technical details" section. It holds what a builder needs for a fault report. */
export function technicalDetails(...nodes) {
  const details = el("details", "tech");
  details.appendChild(el("summary", null, "Technical details"));
  for (const node of nodes) details.appendChild(node);
  return details;
}

/** "1 second", "0.3 seconds", "48 seconds". */
function seconds(value) {
  const shown = value >= 10 ? String(Math.round(value)) : value.toFixed(1).replace(/\.0$/, "");
  return `${shown} ${shown === "1" ? "second" : "seconds"}`;
}

/** A date for a person, in the time zone of the venue: "Today, 11:42" or "Friday 16 October, 20:30". */
export function formatWhen(iso, now = new Date()) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const day = new Intl.DateTimeFormat("en-GB", { timeZone: MADRID, dateStyle: "short" });
  const time = new Intl.DateTimeFormat("en-GB", {
    timeZone: MADRID,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(date);
  if (day.format(date) === day.format(now)) return `Today, ${time}`;
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: MADRID,
    weekday: "long",
    day: "numeric",
    month: "long",
  }).formatToParts(date);
  const part = (type) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("weekday")} ${part("day")} ${part("month")}, ${time}`;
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
 * Only the selected tab is a stop of the Tab key. The arrow keys move between the tabs.
 */
function selectAsset(asset) {
  for (const name of ASSETS) {
    const selected = name === asset;
    tabFor(name).setAttribute("aria-selected", String(selected));
    tabFor(name).tabIndex = selected ? 0 : -1;
    paneFor(name).hidden = !selected;
  }
}

function selectedAsset() {
  return ASSETS.find((name) => tabFor(name).getAttribute("aria-selected") === "true") ?? ASSETS[0];
}

function onTabKey(event) {
  const index = ASSETS.indexOf(selectedAsset());
  const last = ASSETS.length - 1;
  const target = {
    ArrowRight: index === last ? 0 : index + 1,
    ArrowLeft: index === 0 ? last : index - 1,
    Home: 0,
    End: last,
  }[event.key];
  if (target === undefined) return;
  event.preventDefault();
  selectAsset(ASSETS[target]);
  tabFor(ASSETS[target]).focus();
}

// --- HTTP -------------------------------------------------------------------------------------

async function getJson(path) {
  let response;
  try {
    response = await fetch(path);
  } catch {
    throw new ConsoleError(
      "The console did not answer. Try again in a minute.",
      `GET ${path} got no response.`,
    );
  }
  if (response.status === 401) return toLogin();
  if (!response.ok) {
    throw new ConsoleError(
      "The console could not load this page fully. Load the page again.",
      `GET ${path} returned ${response.status}.`,
    );
  }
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
    throw serviceUnreachable(`POST ${path} got no response.`);
  }
  // The console proxies the call, so a non-2xx here is the call never completing — most often
  // because there is nothing listening at the base URL.
  if (response.status === 401) return toLogin();
  // The console's own refusal — the daily run limit — carries its reason; say it as given.
  if (response.status === 429) throw new ConsoleError((await response.json()).detail);
  if (!response.ok) throw serviceUnreachable(`The console replied ${response.status}.`);
  return response.json();
}

// A 401 from the console's own API means the session lapsed (logins are only on when hosted).
// The promise never settles: the page is leaving, so there is nothing for the caller to render.
function toLogin() {
  window.location.assign("/login");
  return new Promise(() => {});
}

function serviceUnreachable(what) {
  return new ConsoleError(
    "The console could not reach the service that makes the drafts. Try again in a minute.",
    `${what} The address of the service is ${state.config.base_url}. On your own computer, start ` +
      "the service (uvicorn promokit.app:app --port 8000) or set PROMOKIT_CONSOLE_BASE_URL.",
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

/**
 * What the tester reads is the time that the run took. The run ID, the correlation ID and the
 * status code are for a fault report, thus they go in "Technical details". The service does not
 * send a correlation ID back, so that section is the only link from the page to the service log.
 */
function renderRunHeader(record) {
  document.getElementById("run-id").textContent = record.run_id;
  document.getElementById("correlation-id").textContent = record.correlation_id;
  document.getElementById("compare-link").href = `/compare?run_id=${record.run_id}`;
  const status = document.getElementById("status-code");
  status.textContent = String(record.status_code);
  status.classList.toggle("bad", record.status_code >= 400);
  const took = seconds(record.duration_seconds);
  document.getElementById("duration").textContent =
    record.status_code === 200 ? `Made in ${took}` : `Stopped after ${took}`;
  document.getElementById("run-header").hidden = false;
  document.getElementById("result-foot").hidden = false;
  document.getElementById("no-result").hidden = true;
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
    if (error instanceof ConsoleError) {
      const nodes = [el("p", "notice-title", error.message)];
      if (error.technical) nodes.push(technicalDetails(el("p", "tech-body", error.technical)));
      showAlert(...nodes);
    } else {
      showAlert(
        el("p", "notice-title", "The page has a fault. Load the page again."),
        technicalDetails(el("p", "tech-body", String(error))),
      );
    }
  }
}

// --- the in-flight band -------------------------------------------------------------------------

/**
 * The console proxies one blocking call, so it never learns how far along a run is — the elapsed
 * clock is the only honest number on this band. Next to it the band says what a call of this shape
 * usually costs (`typical_seconds` from /api/config, measured in docs/latency-baseline.md). It
 * shows no bar and no percentage, because the console does not know one. Past the usual time it
 * says so, and past the service's own per-asset budget it says that the call should already have
 * failed soft — which is the "slow" versus "something is wrong" distinction the tester waits on.
 */
const progress = { handle: null, startedAt: 0, typical: 0 };

function startProgress(what) {
  stopProgress();
  progress.typical = state.config.typical_seconds?.[what] ?? 0;
  progress.startedAt = performance.now();
  document.getElementById("progress-label").textContent = ASSET_IN_PROGRESS[what];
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
  document.getElementById("progress-elapsed").textContent = `${elapsed.toFixed(1)} seconds`;

  if (!progress.typical) {
    band.dataset.state = "unknown";
    document.getElementById("progress-note").textContent = "";
    return;
  }

  const timeout = state.config.asset_timeout_seconds ?? 0;
  let note;
  if (timeout && elapsed > timeout) {
    band.dataset.state = "overdue";
    note =
      `This is too long. The service stops a draft after ${seconds(timeout)}, and it did not ` +
      "stop this one. If no result shows, load the page again.";
  } else if (elapsed > progress.typical) {
    band.dataset.state = "slow";
    note = `This is longer than the usual ${seconds(progress.typical)}. Wait for the result.`;
  } else {
    band.dataset.state = "running";
    note = `This usually takes about ${seconds(progress.typical)}.`;
  }
  document.getElementById("progress-note").textContent = note;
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

/**
 * A 400/401/anything-else from the service, explained rather than thrown. The tester reads what
 * is wrong and what to do. The status code and the raw answer go in "Technical details".
 */
function renderServiceError(record, touched) {
  const body = record.response ?? {};
  const nodes = [];
  if (record.status_code === 401) {
    nodes.push(el("p", "notice-title", "The service did not accept the key of the console."));
    nodes.push(el("p", null, "You cannot correct this. Tell the person who operates the console."));
    nodes.push(
      technicalDetails(
        el(
          "p",
          "tech-body",
          "401. The API key that the console sent was missing or wrong. Set PROMOKIT_API_KEY " +
            "in the environment of the console, then start the console again. The page never " +
            "holds a key.",
        ),
      ),
    );
  } else if (record.status_code === 400) {
    nodes.push(el("p", "notice-title", "The service did not accept the event. Correct it, then try again."));
    nodes.push(detailList(body.details));
    nodes.push(
      technicalDetails(
        el("p", "tech-body", `400 ${body.error ?? "validation_error"}`),
        el("pre", "tech-body", JSON.stringify(body.details ?? null, null, 2)),
      ),
    );
  } else {
    nodes.push(el("p", "notice-title", "The service has a fault. Try again in a minute."));
    nodes.push(
      technicalDetails(
        el("p", "tech-body", `${record.status_code} from the service`),
        el("pre", "tech-body", JSON.stringify(body, null, 2)),
      ),
    );
  }
  showAlert(...nodes);
  for (const name of touched) resetPane(name);
}

/** One line for each problem: the label of the field as the form shows it, then the message. */
function detailList(details) {
  const list = el("ul", "details");
  for (const detail of Array.isArray(details) ? details : [details]) {
    if (detail && typeof detail === "object" && Array.isArray(detail.loc)) {
      const name = detail.loc[detail.loc.length - 1];
      const label = FIELD_LABELS[name] ?? detail.loc.join(".");
      list.appendChild(el("li", null, `${label}: ${detail.msg ?? ""}`));
    } else {
      list.appendChild(el("li", null, typeof detail === "string" ? detail : JSON.stringify(detail)));
    }
  }
  return list;
}

function statusOf(asset) {
  return tabFor(asset).querySelector('[data-role="status"]');
}

/**
 * The status of a draft, on its tab. `data-status` keeps the value of the API. What the tester
 * reads is a word: the mark for "ok" has the name "Ready", and a failure shows the word "Failed"
 * in a status label. The colour is never the only sign.
 */
function setStatus(asset, value) {
  const status = statusOf(asset);
  status.className = "status";
  status.textContent = "";
  status.removeAttribute("role");
  status.removeAttribute("aria-label");
  status.removeAttribute("title");
  if (value === undefined) {
    delete status.dataset.status;
    return;
  }
  status.dataset.status = value ?? "";
  if (value === "ok") {
    status.className = "status ready";
    status.textContent = "✓";
    status.setAttribute("role", "img");
    status.setAttribute("aria-label", "Ready");
    status.title = "Ready";
  } else if (value === "error") {
    status.className = "status pill bad";
    status.textContent = "Failed";
  } else if (value) {
    status.className = "status pill";
    status.textContent = value;
  }
}

function setNotice(asset, failed, text) {
  const notice = partOf(asset, "notice");
  notice.className = failed ? "notice bad" : "notice";
  partOf(asset, "notice-title").textContent = failed
    ? `${ASSET_FAILED[asset]} The other drafts are not affected.`
    : "A note from the service:";
  partOf(asset, "message").textContent = text ?? "";
  notice.hidden = !failed && !text;
}

function resetPane(asset) {
  setStatus(asset, undefined);
  setNotice(asset, false, "");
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
    message: "The answer of the service had no draft of this type.",
  };
  const failed = value.status === "error";
  setStatus(name, value.status ?? null);
  markFailed(name, failed);
  setNotice(name, failed, value.message);

  const body = partOf(name, "body");
  clear(body);
  if (value.status === "ok") RENDERERS[name](body, value);
}

function renderSocial(body, asset) {
  const variants = asset.variants ?? [];
  if (!variants.length) {
    body.appendChild(el("p", "empty", "The service sent no social posts."));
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
    section.appendChild(el("h3", "platform-name", PLATFORM_LABELS[platform] ?? platform));
    group.sort((a, b) => VARIANT_ORDER.indexOf(a.variant) - VARIANT_ORDER.indexOf(b.variant));
    for (const variant of group) section.appendChild(renderVariant(platform, variant));
    body.appendChild(section);
  }
}

/** One post, with its length against the limit of the platform — the main check of the page. */
function renderVariant(platform, variant) {
  const limits = state.config.platform_limits?.[platform] ?? {};
  const text = variant.text ?? "";
  const item = el("article", "variant post");
  item.dataset.platform = platform;
  item.dataset.variant = variant.variant;

  const head = el("div", "post-head");
  head.appendChild(el("h4", "variant-name", VARIANT_LABELS[variant.variant] ?? variant.variant));
  const counts = el("p", "counts");
  counts.appendChild(counter("chars", text.length, limits.chars));
  if (limits.hashtags !== undefined) {
    counts.appendChild(counter("hashtags", (text.match(HASHTAG) ?? []).length, limits.hashtags));
  }
  head.appendChild(counts);
  item.appendChild(head);
  item.appendChild(el("p", "variant-text", text));
  return item;
}

/**
 * A count for a person. With a limit, it shows the limit, and it says in words when the value is
 * over the limit: "294 of 280 characters. Too long." A value that is equal to the limit is not
 * over the limit. With no limit, it shows only the value: "53 characters".
 */
export function counter(kind, value, limit) {
  const words = COUNT_WORDS[kind];
  let node;
  if (limit === undefined) {
    node = el("span", "count soft small", `${NUMBER.format(value)} ${value === 1 ? words.one : words.many}`);
  } else {
    const over = value > limit;
    const text = `${NUMBER.format(value)} of ${NUMBER.format(limit)} ${words.many}`;
    node = el("span", "count pill", over ? `${text}. ${words.over}` : text);
    node.classList.add(over ? "bad" : "ok");
    if (over) {
      node.classList.add("over");
      node.dataset.over = "true";
    }
  }
  node.dataset.count = kind;
  return node;
}

function renderPoster(body, asset) {
  // The rendered size, read back off the loaded image: EV-5 asserts the declared dimensions, and a
  // poster that quietly came back at the wrong size should be visible here.
  const meta = el("p", "meta");
  const dimensions = el("span", "dimensions num", "The size is not known yet.");
  dimensions.dataset.role = "dimensions";
  meta.appendChild(dimensions);
  body.appendChild(meta);
  // The ID of the template is for a builder, thus it goes in "Technical details", after the image.
  const template = technicalDetails(
    el("p", "tech-body template", `Template: ${asset.templateId ?? "not known"}`),
  );

  if (!asset.imageUrl) {
    dimensions.textContent = "The service sent no image.";
    body.appendChild(template);
    return;
  }
  const image = el("img", "poster-image");
  image.alt = "The poster that the service made";
  image.addEventListener("load", () => {
    dimensions.textContent = `${image.naturalWidth} × ${image.naturalHeight} pixels`;
  });
  image.addEventListener("error", () => {
    dimensions.textContent = "The image did not load.";
  });
  image.src = asset.imageUrl;
  body.appendChild(image);
  body.appendChild(template);
}

function renderLanding(body, asset) {
  body.appendChild(textField("metaTitle", asset.metaTitle ?? ""));
  body.appendChild(textField("metaDescription", asset.metaDescription ?? ""));
  body.appendChild(htmlField("bodyHtml", asset.bodyHtml ?? "", "Web page"));

  // Raw JSON is for a builder, thus it goes in "Technical details".
  const jsonLd = el("div", "field-block");
  jsonLd.dataset.field = "jsonLd";
  jsonLd.appendChild(el("p", "field-label", "Structured data for search engines (JSON-LD)"));
  jsonLd.appendChild(el("pre", "json-ld", JSON.stringify(asset.jsonLd ?? null, null, 2)));
  body.appendChild(technicalDetails(jsonLd));
}

function renderEmail(body, asset) {
  body.appendChild(textField("subject", asset.subject ?? ""));
  body.appendChild(htmlField("bodyHtml", asset.bodyHtml ?? "", "Email"));
}

const RENDERERS = {
  social: renderSocial,
  poster: renderPoster,
  landing: renderLanding,
  email: renderEmail,
};

/** A text of a draft. `field` is the name in the API. The heading is the label for a person. */
export function textField(field, text) {
  const block = el("div", "field-block");
  block.dataset.field = field;
  const head = el("h3", "field-label", FIELD_LABELS[field] ?? field);
  head.appendChild(counter("chars", text.length, undefined));
  block.appendChild(head);
  block.appendChild(el("p", "field-value", text));
  return block;
}

/**
 * Generated HTML, shown two ways: rendered inside a sandboxed iframe with no `allow-scripts`, and
 * as escaped source text. `bodyHtml` is LLM output — it never touches this document as markup.
 * The frame is not themed: the tester sees the content as the recipient sees it.
 */
export function htmlField(field, html, label) {
  const block = el("div", "html-block");
  block.dataset.field = field;

  const head = el("h3", "field-label", label);
  const toggle = el("button", "toggle btn quiet compact", "Show the HTML code");
  toggle.type = "button";
  head.appendChild(toggle);
  block.appendChild(head);

  const frame = document.createElement("iframe");
  frame.className = "rendered-html";
  frame.setAttribute("sandbox", "");
  frame.setAttribute("title", `${label}, as the recipient sees it`);
  frame.setAttribute("srcdoc", html);
  block.appendChild(frame);

  const raw = el("pre", "raw-source", html);
  raw.hidden = true;
  block.appendChild(raw);

  toggle.addEventListener("click", () => {
    const showRaw = raw.hidden;
    raw.hidden = !showRaw;
    frame.hidden = showRaw;
    toggle.textContent = showRaw ? "Show the preview" : "Show the HTML code";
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

/**
 * The earlier results, newest first. A row says what was made and when, in words. The run ID is
 * the small text at the end: two rows of the same minute are different only by it.
 */
async function refreshHistory() {
  const summaries = await getJson("/api/runs");
  const list = document.getElementById("history-list");
  clear(list);
  for (const summary of summaries) {
    const item = el("li", "history-item");
    const button = el("button", "history-button");
    button.type = "button";
    button.dataset.runId = summary.run_id;
    button.appendChild(
      el("span", "history-what", summary.asset ? ASSET_MADE_AGAIN[summary.asset] : "Promo kit"),
    );
    button.appendChild(el("span", "history-detail", formatWhen(summary.created_at)));
    button.appendChild(el("code", "history-detail", summary.run_id));
    if (summary.status_code !== 200) button.appendChild(el("span", "pill bad", "Failed"));
    button.addEventListener("click", () => reporting(() => loadRun(summary.run_id)));
    item.appendChild(button);
    list.appendChild(item);
  }
  list.hidden = !summaries.length;
  document.getElementById("history-empty").hidden = Boolean(summaries.length);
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
    // The name of the event is what a person knows. The id stays the value.
    const option = el("option", null, record.event?.title || record.id);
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
  document.querySelector('[role="tablist"]').addEventListener("keydown", onTabKey);
  for (const asset of ASSETS) {
    tabFor(asset).addEventListener("click", () => selectAsset(asset));
    partOf(asset, "regen").addEventListener("submit", (event) => {
      event.preventDefault();
      reporting(() => regenerateAsset(asset));
    });
  }
}

/** The tester area of the shell: the name, and "Sign out" when the console has a login. */
export function showTester(config, nameId) {
  document.getElementById(nameId).textContent = config.labeller;
  document.getElementById("tester").hidden = false;
  document.getElementById("session").hidden = !config.login;
}

async function init() {
  wire();
  await reporting(async () => {
    state.config = await getJson("/api/config");
    document.getElementById("base-url").textContent = state.config.base_url;
    showTester(state.config, "who");
    await loadPresets();
    await refreshHistory();
  });
}

// `compare.js` imports the renderers above, which evaluates this module. Only the inspect page has
// a form to wire, so the page itself decides whether there is anything to start.
if (document.getElementById("event-form")) init();
