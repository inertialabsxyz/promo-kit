// The page "Compare and vote": two versions of one asset, side by side, and which one a human
// prefers. The page calls a preference a "vote". The API and the stored record call it a label.
//
// Three rules run through the file:
//
//   1. The page never learns which candidate is `a`. The server hands over `first`/`second`
//      already in presentation order and the answer goes back as a *position*; undoing the swap is
//      the server's job (`server.winner_for`), exactly as `judge.parse_verdict` does it for the
//      judge. A page that could tell which side was the new output would leak that to the human.
//   2. The renderers come from `app.js`. The compare view is the same asset shown twice, and a
//      second renderer that drifted from the inspect page's would mean the human was comparing
//      rendering differences rather than copy.
//   3. Nothing from the API is assigned as markup. Text goes in via `textContent`; the email's
//      generated `bodyHtml` goes into a sandboxed iframe with no `allow-scripts`.

import {
  ASSET_LABELS,
  clear,
  el,
  htmlField,
  showTester,
  technicalDetails,
  textField,
} from "/static/app.js";

// `quality.generate.render_email` flattens the asset as `Subject: <subject>\n\n<bodyHtml>`. The
// human reads that exact string, so the page splits it back apart rather than re-flattening.
const EMAIL_SUBJECT_PREFIX = "Subject: ";

const state = {
  runId: null,
  other: null,
  pairs: [],
  current: null,
};

/** An error with a message for the tester. `technical` goes in "Technical details". */
class ConsoleError extends Error {
  constructor(message, technical) {
    super(message);
    this.technical = technical;
  }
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
    throw new ConsoleError(
      "The console did not answer. Your vote is not recorded. Try again in a minute.",
      `POST ${path} got no response.`,
    );
  }
  if (response.status === 401) return toLogin();
  if (!response.ok) {
    throw new ConsoleError(
      "The console could not record your vote. Try again.",
      `POST ${path} returned ${response.status}.`,
    );
  }
  return response.json();
}

// A 401 from the console's own API means the session lapsed (logins are only on when hosted).
function toLogin() {
  window.location.assign("/login");
  return new Promise(() => {});
}

function showAlert(message, technical) {
  const alert = document.getElementById("alert");
  clear(alert);
  alert.appendChild(el("p", "notice-title", message));
  if (technical) alert.appendChild(technicalDetails(el("p", "tech-body", technical)));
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
    if (error instanceof ConsoleError) showAlert(error.message, error.technical);
    else showAlert("The page has a fault. Load the page again.", String(error));
  }
}

// --- rendering a candidate ----------------------------------------------------------------------

/**
 * One side of the pair, rendered from the same flattened text the judge is given.
 *
 * Email arrives as a subject line and generated HTML, so it gets the inspect page's field
 * renderers — which is where the sandboxed iframe lives. Social arrives as the harness's grouped
 * text and is shown verbatim: re-parsing it into panes could only introduce a difference between
 * what the human read and what the judge read.
 */
function renderCandidate(container, asset, text) {
  clear(container);
  if (asset === "email") {
    const split = splitEmail(text);
    if (split) {
      container.appendChild(textField("subject", split.subject));
      container.appendChild(htmlField("bodyHtml", split.bodyHtml, "Email"));
      return;
    }
  }
  container.appendChild(el("pre", "candidate-text", text));
}

function splitEmail(text) {
  const break_ = text.indexOf("\n\n");
  if (!text.startsWith(EMAIL_SUBJECT_PREFIX) || break_ === -1) return null;
  return {
    subject: text.slice(EMAIL_SUBJECT_PREFIX.length, break_),
    bodyHtml: text.slice(break_ + 2),
  };
}

// --- the pair under judgement ---------------------------------------------------------------

function showPair(pair) {
  state.current = pair;
  clearAlert();
  document.getElementById("pair-asset").textContent = ASSET_LABELS[pair.asset] ?? pair.asset;
  document.getElementById("pair-facts").hidden = false;
  document.getElementById("pair-event").textContent = pair.event_id;
  renderCandidate(
    document.querySelector("#candidate-first [data-role='body']"),
    pair.asset,
    pair.first,
  );
  renderCandidate(
    document.querySelector("#candidate-second [data-role='body']"),
    pair.asset,
    pair.second,
  );
  document.getElementById("reason").value = "";
  document.getElementById("candidates").hidden = false;
  document.getElementById("verdict-form").hidden = false;
  document.getElementById("empty").hidden = true;
  renderPairList();
}

function showNothingToLabel(message) {
  state.current = null;
  document.getElementById("pair-facts").hidden = true;
  document.getElementById("candidates").hidden = true;
  document.getElementById("verdict-form").hidden = true;
  const empty = document.getElementById("empty");
  empty.textContent = message;
  empty.hidden = false;
  renderPairList();
}

function renderProgress() {
  const done = state.pairs.filter((pair) => pair.already_labelled).length;
  document.getElementById("progress-count").textContent = state.pairs.length
    ? `You voted on ${done} of ${state.pairs.length} pairs.`
    : "";
}

/**
 * Every pair, so an already-answered one can be reopened — a re-label supersedes cleanly. Each row
 * says in words if the tester voted on it: the status is never a mark or a colour only.
 */
function renderPairList() {
  const list = document.getElementById("pair-list");
  clear(list);
  for (const pair of state.pairs) {
    const item = el("li", "history-item");
    const button = el("button", "history-button");
    button.type = "button";
    button.dataset.comparisonId = pair.comparison_id;
    button.appendChild(el("span", "history-what", ASSET_LABELS[pair.asset] ?? pair.asset));
    button.appendChild(el("span", "history-detail", pair.event_id));
    button.appendChild(
      pair.already_labelled ? el("span", "pill ok", "Voted") : el("span", "pill", "No vote"),
    );
    if (state.current && pair.comparison_id === state.current.comparison_id) {
      button.classList.add("current");
      button.setAttribute("aria-current", "true");
    }
    button.addEventListener("click", () => showPair(pair));
    item.appendChild(button);
    list.appendChild(item);
  }
  renderProgress();
}

/** After each answer, move to the next pair nobody has judged yet. */
function advance() {
  const next = state.pairs.find((pair) => !pair.already_labelled);
  if (next) {
    showPair(next);
    return;
  }
  showNothingToLabel(
    `You voted on all ${state.pairs.length} pairs. To change a vote, select a pair in the list.`,
  );
}

async function submit(position) {
  const pair = state.current;
  if (!pair) return;
  await postJson("/api/labels", {
    comparison_id: pair.comparison_id,
    winner_position: position,
    reason: document.getElementById("reason").value.trim(),
    run_id: state.runId,
    other: state.other,
  });
  pair.already_labelled = true;
  advance();
}

// --- wiring ---------------------------------------------------------------------------------

function wire() {
  for (const position of ["first", "second", "tie"]) {
    document
      .getElementById(`choose-${position}`)
      .addEventListener("click", () => reporting(() => submit(position)));
  }
}

async function init() {
  wire();
  const params = new URLSearchParams(window.location.search);
  state.runId = params.get("run_id");
  state.other = params.get("other");

  await reporting(async () => {
    const config = await getJson("/api/config");
    showTester(config, "labeller");
    document.getElementById("run-id").textContent = state.runId ?? "none";
    document.getElementById("other-run").textContent = state.other ?? "the accepted baseline";
    document.getElementById("rubric").textContent = (await getJson("/api/rubric")).copy_quality;

    if (!state.runId) {
      showNothingToLabel(
        "No result is selected. Open “Make a promo kit”, make a promo kit or open an earlier " +
          "result, then select “Compare two versions and vote”.",
      );
      return;
    }
    const query = new URLSearchParams({ run_id: state.runId });
    if (state.other) query.set("other", state.other);
    state.pairs = await getJson(`/api/compare/pairs?${query}`);
    if (!state.pairs.length) {
      showNothingToLabel(
        "This result has no pairs to compare. Its social posts and its email are missing, " +
          "failed, or the same as the version that they are compared with.",
      );
      return;
    }
    advance();
  });
}

init();
