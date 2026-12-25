/* The one icon set (spec §0.3 gate 3, §2.9): inline SVG from the vendored Lucide subset.
 *
 * Every chrome icon in the app is built here, from `/static/vendor/lucide-icons.js`
 * (generated data, ISC; see vendor/SOURCE.txt), with `createElementNS`: no fetch,
 * no innerHTML, no markup string. index.html's static chrome carries empty
 * `<svg data-icon="…">` placeholders that `hydrateIcons` fills at boot, so the
 * path data exists in one place.
 *
 * THE ALLOWLIST IS ENFORCED HERE AS WELL AS BY THE GENERATOR. The spec requires
 * both: scripts/vendor_static.py refuses to write an element or attribute outside
 * the set below, and this module refuses to draw one, so an edited data file
 * cannot smuggle an `<image href>`, an event handler or a style into the page.
 * The set mirrors `ICON_ATTRS` in the generator and in tests/test_ui_vendor.py.
 *
 * ACCESSIBILITY. An icon beside a word is decoration: `aria-hidden="true"`. An
 * icon that is a control's only content is labelled instead (`role="img"`,
 * `aria-label`), or the control itself carries the name. Neither is ever a tab
 * stop (`focusable="false"`, for the SVG engines that still honour it).
 *
 * This is the one vendor module loaded at boot (tests/test_ui_browser_vendor.py).
 */

import { ICON_ROOT, ICONS } from "/static/vendor/lucide-icons.js";

const SVG_NS = "http://www.w3.org/2000/svg";

/* The only elements and attributes an icon may draw with. Nothing runs, links or loads. */
const ICON_ATTRS = Object.freeze({
  path: Object.freeze(["d"]),
  circle: Object.freeze(["cx", "cy", "r", "fill"]),
  rect: Object.freeze(["x", "y", "width", "height", "rx", "ry"]),
  line: Object.freeze(["x1", "y1", "x2", "y2"]),
  polyline: Object.freeze(["points"]),
  polygon: Object.freeze(["points"]),
  ellipse: Object.freeze(["cx", "cy", "rx", "ry"]),
});
/* Path data and numbers only: no parentheses, colons or letters outside the path commands. */
const GEOMETRY = /^[-+0-9.,eE \tMmLlHhVvCcSsQqTtAaZz]+$/;

/* One icon per source kind, replacing the two emoji tables results.js and
   discovery.js used to carry (spec §2.9 "Sources"). A plain object literal, frozen
   on the next line, because the per-kind source tests (tests/test_*_source.py)
   read the literal. */
const SOURCE_ICONS = {
  krisp: "mic", voice: "mic", slack: "message-square", gmail: "mail",
  calendar: "calendar", manual: "pen-line", vault: "sprout", jira: "ticket",
  github: "git-pull-request", applenotes: "sticky-note", notion: "notebook",
  screenshot: "camera", code: "code", web: "globe", social: "bookmark",
};
Object.freeze(SOURCE_ICONS);

/* A vault note has no source of its own, so its row shows what it is (U2-14). */
const CONTENT_TYPE_ICONS = {
  note: "file-text", daily: "calendar-days", meeting: "mic", person: "user",
};
Object.freeze(CONTENT_TYPE_ICONS);

/* A source kind this map does not know: a generic document, never a guess. */
export const FALLBACK_ICON = "file";

export { CONTENT_TYPE_ICONS, SOURCE_ICONS };

const own = (map, key) => typeof key === "string" && Object.hasOwn(map, key);

/* The icon for a source kind; `file` for one the map does not know. */
export function sourceIconName(kind) {
  return own(SOURCE_ICONS, kind) ? SOURCE_ICONS[kind] : FALLBACK_ICON;
}

/* The icon for a listing row. A vault note (no `sources` row: `source_kind` null,
   or the substituted "vault") shows its content type, falling back to the vault
   sprout; anything else shows its source. */
export function rowIconName(row) {
  const kind = row ? row.source_kind : null;
  if (kind == null || kind === "vault") {
    const type = row ? row.content_type : null;
    return own(CONTENT_TYPE_ICONS, type) ? CONTENT_TYPE_ICONS[type] : SOURCE_ICONS.vault;
  }
  return sourceIconName(kind);
}

/* Throw unless `parts` is a non-empty list of allowlisted, childless leaves. */
export function checkIconParts(parts) {
  if (!Array.isArray(parts) || parts.length === 0) {
    throw new Error("an icon must draw at least one element");
  }
  for (const part of parts) {
    if (!Array.isArray(part) || part.length !== 2) {
      throw new Error("an icon part is exactly [element, attributes]");
    }
    const [tag, attrs] = part;
    if (!own(ICON_ATTRS, tag)) throw new Error(`<${tag}> is not an allowed icon element`);
    for (const [key, value] of Object.entries(attrs)) {
      if (!ICON_ATTRS[tag].includes(key)) throw new Error(`<${tag} ${key}> is not allowed`);
      const ok = key === "fill" ? value === "currentColor" : GEOMETRY.test(String(value));
      if (!ok) throw new Error(`<${tag} ${key}=${JSON.stringify(value)}> is not allowed`);
    }
  }
  return parts;
}

function partsFor(name) {
  if (!own(ICONS, name)) throw new Error(`unknown icon: ${name}`);
  return checkIconParts(ICONS[name]);
}

/* Give `svg` the shared root attributes and the children of icon `name`. */
function draw(svg, name) {
  const parts = partsFor(name);
  for (const [key, value] of Object.entries(ICON_ROOT)) svg.setAttribute(key, value);
  svg.setAttribute("focusable", "false");
  svg.setAttribute("data-icon", name);
  svg.replaceChildren(...parts.map(([tag, attrs]) => {
    const child = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs)) child.setAttribute(key, value);
    return child;
  }));
  return svg;
}

/* An inline `<svg class="icon …">` for icon `name`. Decorative (aria-hidden)
   unless `label` is given, which makes it `role="img"` with that name. */
export function icon(name, { label = "", className = "" } = {}) {
  const svg = draw(document.createElementNS(SVG_NS, "svg"), name);
  svg.setAttribute("class", className ? `icon ${className}` : "icon");
  if (label) {
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", label);
  } else {
    svg.setAttribute("aria-hidden", "true");
  }
  return svg;
}

/* `node` with a decorative icon and its words: the icon leads, or trails when
   `trailing` is set ("Next" then a chevron). Returns `node`. */
export function withIcon(node, name, text, { trailing = false } = {}) {
  const glyph = icon(name, { className: trailing ? "icon-trailing" : "icon-leading" });
  const words = document.createTextNode(text);
  if (trailing) node.append(words, glyph);
  else node.append(glyph, words);
  return node;
}

/* Fill every static `<svg data-icon>` placeholder under `root` (index.html's
   chrome). Idempotent: drawing replaces the children. Keeps each placeholder's
   own class and aria attributes. */
export function hydrateIcons(root = document) {
  for (const svg of root.querySelectorAll("svg[data-icon]")) {
    draw(svg, svg.getAttribute("data-icon"));
  }
}
