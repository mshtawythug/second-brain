/* Construct notices from safe text only. */
import * as M from "/static/graph_model.js";
import { icon } from "/static/js/icons.js";
import { el } from "/static/js/dom.js";

/* A sentence with `code` spans, from ["text", {code: "brain vault sync"}, …]. */
export function sentence(parts, className = "graph-notice-line") {
  const p = el("p", className);
  for (const part of parts) p.append(typeof part === "string" ? document.createTextNode(part) : el("code", "", part.code));
  return p;
}

export function payloadNotices(graph, plain) {
  const lines = [];
  const meta = graph.meta;
  if (!meta.corpusLinked) {
    lines.push(sentence(["Nothing in this brain is linked yet. Wiki links appear when vault notes are synced (",
      { code: "brain vault sync" }, "); derived links come from ", { code: "brain vault relink-derived" }, "."]));
  } else if (!meta.derivedBuilt && !plain) {
    /* Plain draws no derived styling, so the notice would explain nothing there. */
    lines.push(sentence(["Derived links have not been built (", { code: "brain vault relink-derived" }, ")."]));
  }
  return lines;
}

export function errorNotice(error) {
  if (error && error.status === 403 && error.code === "graph_withheld") {
    return [[sentence(["The graph is hidden for confidential notes on this server."])], {}];
  }
  if (error && error.status === 403 && error.code === "graph_draft") {
    return [[sentence(["Drafts are not in the graph until published."])], {}];
  }
  if (error && error.status === 503) {
    return [[sentence(["The graph could not be loaded: the database is unavailable."])], { retry: true }];
  }
  if (error instanceof M.MalformedGraphError) {
    return [[sentence(["The graph could not be drawn."])], { retry: true }];
  }
  return [[sentence(["The graph could not be loaded."])], { retry: true }];
}

export function iconButton(name, label, onClick, id) {
  const button = el("button", "icon-btn graph-tool");
  button.type = "button";
  if (id) button.id = id;
  button.setAttribute("aria-label", label);
  button.title = label;
  button.append(icon(name));
  button.addEventListener("click", onClick);
  return button;
}

/* -------------------------------------------------------------- notices --- */
export function renderNotice(ui, session, load, applyFilters, lines, { retry = false, reset = false } = {}) {
  ui.notice.replaceChildren(...lines);
  if (retry) {
    const button = el("button", "ghost-btn graph-retry", "Retry");
    button.type = "button";
    button.addEventListener("click", () => load({ force: true }));
    ui.notice.append(button);
  }
  if (reset) {
    const button = el("button", "ghost-btn graph-reset", "Reset filters");
    button.type = "button";
    button.addEventListener("click", () => {
      session.tiers.clear(); session.sources.clear(); ui.when.reset();
      session.unconnected.set(session.mode, true);
      applyFilters();
    });
    ui.notice.append(button);
  }
}
