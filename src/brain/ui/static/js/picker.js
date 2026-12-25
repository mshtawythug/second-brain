/* The designed picker (spec §0.3 gate 3, U2-08): one component for every choice
 * list in the app, progressive enhancement of a real `<select>`.
 *
 * `upgradeSelect(select, config?)` hides the select and draws, right after it:
 *
 *   <div class="picker">
 *     <button class="picker-trigger" aria-haspopup="listbox" aria-expanded>value ⌄</button>
 *     <div class="picker-popover" hidden>
 *       <input class="picker-filter" role="combobox" …>   (long lists; always on a filter picker)
 *       <ul class="picker-list" role="listbox">…options, sections, "Show N more"…</ul>
 *       <p class="picker-empty">No matches</p>
 *       <div class="picker-footer"></div>                (the footer slot)
 *     </div>
 *   </div>
 *
 * THE SELECT STAYS THE VALUE HOLDER. Choosing writes `select.value` and fires the
 * select's own `input` and `change` events, so form code, the URL round-trip
 * (main.js FILTERS) and every existing listener keep working untouched. The other
 * direction is kept too: options added later (facets loading, ingest config) are
 * seen through a MutationObserver, `disabled` through the same observer, and a
 * script setting `select.value` / `selectedIndex` through an own-property
 * accessor on that one element which calls the native setter and then redraws
 * the trigger. Nothing on the prototype is touched.
 *
 * KEYBOARD (APG combobox + listbox). Focus is on the trigger while closed. Down,
 * Enter or Space opens on the chosen option; Up and End open on the last, Home on
 * the first; a printable key opens and is typed into the filter (or, with no
 * filter, moves to the first option with that initial). Open, the filter field
 * (a combobox) or the listbox itself holds focus and points at the active option
 * with aria-activedescendant: Down, Up, Home and End move, Enter chooses, Escape closes,
 * and focus returns to the trigger either way. Tab closes and moves on from the
 * trigger, so the popup never traps focus. The decisions are js/picker_core.js's.
 *
 * CONFIG (all optional; a second `upgradeSelect` call re-configures):
 *   filter: "auto" | true | false   the filter field ("auto": over FILTER_AUTO options)
 *   filterLabel, emptyText          the field's name/placeholder; the no-match line
 *   sort: "none" | "count" | "label" | fn,  sectionOrder: [labels]
 *   section(option) → label,  minor(option) → bool,  count(option) → number|null
 *   moreLabel(n) → text,  footer(node)  fills the footer slot (called once per config)
 * An option's count defaults to its `data-count`; its section to its <optgroup>'s
 * label; `minor` to its `data-minor`.
 *
 * A FILTER PICKER is declared in the markup: `data-filter-noun="tags"` on the
 * select. Its filter field is always shown, whatever the list length and whatever
 * `config.filter` says, with "Filter tags…" and "No tags match" (owner request,
 * 2026-12-24: the Source, Type and Tag pickers are each searchable). Declared on
 * the select rather than in a call, so the rule moves with the markup and no
 * later configuration can switch it off.
 */

import { el } from "/static/js/dom.js";
import { icon } from "/static/js/icons.js";
import {
  buildRows, filterPlaceholder, indexOfValue, isNavigable, keyAction, moveActive, typeahead,
} from "/static/js/picker_core.js";

/* Lists longer than this get the filter field under "auto". */
const FILTER_AUTO = 8;
/* Typed letters within this many ms form one type-ahead word (APG). */
const TYPEAHEAD_MS = 500;
/* Gap between the trigger and the popup, and the popup and the window edge, in px. */
const GAP_PX = 4;
const EDGE_PX = 8;

const pickers = new WeakMap();
let serial = 0;

const nativeValue = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
const nativeIndex = Object.getOwnPropertyDescriptor(
  HTMLSelectElement.prototype, "selectedIndex",
);

/* The picker drawn for `select`, or null. */
export function pickerFor(select) {
  return pickers.get(select) || null;
}

/* Upgrade every `select[data-upgrade="picker"]` under `root` not yet upgraded. */
export function upgradeAll(root = document) {
  for (const select of root.querySelectorAll('select[data-upgrade="picker"]')) {
    if (!pickers.has(select)) upgradeSelect(select);
  }
}

/* Hide `select` and draw the picker bound to it; idempotent (re-configures). */
export function upgradeSelect(select, config = {}) {
  const existing = pickers.get(select);
  if (existing) {
    existing.configure(config);
    return existing;
  }
  const picker = new Picker(select, config);
  pickers.set(select, picker);
  return picker;
}

function readOptions(select, config) {
  return [...select.options].map((node) => {
    const group = node.parentElement && node.parentElement.tagName === "OPTGROUP"
      ? node.parentElement.label : "";
    const raw = node.dataset.count;
    const option = {
      value: node.value,
      label: node.textContent.trim(),
      count: raw !== undefined && raw !== "" && Number.isFinite(Number(raw)) ? Number(raw) : null,
      section: group,
      minor: node.dataset.minor === "true",
      disabled: node.disabled || Boolean(group && node.parentElement.disabled),
    };
    if (config.count) option.count = config.count(option);
    if (config.section) option.section = config.section(option) || "";
    if (config.minor) option.minor = Boolean(config.minor(option));
    return option;
  });
}

class Picker {
  constructor(select, config) {
    this.select = select;
    this.config = {};
    this.id = `picker-${++serial}`;
    this.open = false;
    this.active = -1;
    this.rows = [];
    this.expanded = new Set();
    this.typed = "";
    this.typedAt = 0;
    this.build();
    this.bindSelect();
    this.configure(config);
  }

  /* ------------------------------------------------------------ building -- */

  build() {
    const select = this.select;
    this.root = el("div", "picker");
    this.trigger = el("button", "picker-trigger");
    this.trigger.type = "button";
    if (select.id) this.trigger.id = `${select.id}-picker`;
    this.trigger.setAttribute("aria-haspopup", "listbox");
    this.trigger.setAttribute("aria-expanded", "false");
    this.valueText = el("span", "picker-value");
    this.valueText.id = `${this.id}-value`;
    this.trigger.append(this.valueText, icon("chevron-down", { className: "picker-chevron" }));

    this.popover = el("div", "picker-popover");
    this.popover.id = `${this.id}-popup`;
    this.trigger.setAttribute("aria-controls", this.popover.id);
    this.filter = el("input", "picker-filter");
    this.filter.type = "text";
    this.filter.autocomplete = "off";
    this.filter.spellcheck = false;
    this.filter.setAttribute("role", "combobox");
    this.filter.setAttribute("aria-autocomplete", "list");
    this.filter.setAttribute("aria-expanded", "true");
    this.list = el("ul", "picker-list");
    this.list.id = `${this.id}-list`;
    this.list.setAttribute("role", "listbox");
    this.list.tabIndex = -1;
    this.filter.setAttribute("aria-controls", this.list.id);
    this.empty = el("p", "picker-empty");
    this.footer = el("div", "picker-footer");
    this.popover.append(this.filter, this.list, this.empty, this.footer);
    this.root.append(this.trigger, this.popover);
    /* Every `hidden` toggle on a part reaches it by its class through
       querySelectorAll (one match each), the shape the hidden-toggle guard in
       tests/test_ui_static_behaviour.py resolves to a selector, so it can check
       the part's `[hidden]` rule in controls.css beats its `display`. */
    for (const popover of this.root.querySelectorAll(".picker-popover")) popover.hidden = true;
    for (const emptyLine of this.root.querySelectorAll(".picker-empty")) emptyLine.hidden = true;
    for (const footer of this.root.querySelectorAll(".picker-footer")) footer.hidden = true;
    this.name();
    /* The select is hidden by class (`display: none`), not by `hidden`, which
       stays whatever the page's own code makes it. */
    select.classList.add("picker-native");
    select.after(this.root);
    this.wire();
  }

  /* The trigger's name: the select's label (or aria-label), then its value. */
  name() {
    const select = this.select;
    const label = select.id ? document.querySelector(`label[for="${CSS.escape(select.id)}"]`)
      : null;
    let nameId;
    if (label) {
      if (!label.id) label.id = `${this.id}-label`;
      nameId = label.id;
      label.addEventListener("click", (event) => {
        event.preventDefault();
        if (!this.trigger.disabled) this.trigger.focus();
      });
    } else {
      /* Not displayed (`.picker-name`), still read by aria-labelledby. */
      const name = el("span", "picker-name", select.getAttribute("aria-label") || "Choose");
      name.id = `${this.id}-name`;
      this.root.append(name);
      nameId = name.id;
    }
    this.nameText = (label ? label.textContent : select.getAttribute("aria-label") || "")
      .trim();
    this.trigger.setAttribute("aria-labelledby", `${nameId} ${this.valueText.id}`);
    this.list.setAttribute("aria-labelledby", nameId);
    const described = select.getAttribute("aria-describedby");
    if (described) this.trigger.setAttribute("aria-describedby", described);
  }

  configure(config) {
    this.config = { ...this.config, ...config };
    const noun = this.filterNoun();
    const placeholder = noun ? `Filter ${noun}…`
      : this.config.filterLabel || filterPlaceholder(this.nameText);
    this.filter.placeholder = placeholder;
    this.filter.setAttribute("aria-label", placeholder);
    this.empty.textContent = noun ? `No ${noun} match` : this.config.emptyText || "No matches";
    if (typeof config.footer === "function") {
      this.footer.replaceChildren();
      config.footer(this.footer);
      for (const footer of this.root.querySelectorAll(".picker-footer")) {
        footer.hidden = !footer.childNodes.length;
      }
    }
    this.refresh();
  }

  /* --------------------------------------------------------- the select -- */

  bindSelect() {
    const select = this.select;
    const redraw = () => this.refresh();
    Object.defineProperty(select, "value", {
      configurable: true,
      get() { return nativeValue.get.call(this); },
      set(value) { nativeValue.set.call(this, value); redraw(); },
    });
    Object.defineProperty(select, "selectedIndex", {
      configurable: true,
      get() { return nativeIndex.get.call(this); },
      set(value) { nativeIndex.set.call(this, value); redraw(); },
    });
    select.addEventListener("change", redraw);
    new MutationObserver(redraw).observe(select, {
      childList: true, subtree: true, characterData: true,
      attributes: true, attributeFilter: ["disabled", "label", "value", "data-count"],
    });
  }

  options() { return readOptions(this.select, this.config); }

  /* The noun a filter picker filters ("tags"), or "" for any other picker. */
  filterNoun() { return (this.select.dataset.filterNoun || "").trim(); }

  hasFilter() {
    if (this.filterNoun()) return true;
    const want = this.config.filter ?? "auto";
    if (want === "auto") return this.select.options.length > FILTER_AUTO;
    return Boolean(want);
  }

  /* Redraw the trigger (and the list, while open) from the select. */
  refresh() {
    const select = this.select;
    const chosen = select.selectedIndex >= 0 ? select.options[select.selectedIndex] : null;
    this.valueText.textContent = chosen ? chosen.textContent.trim() : this.nameText;
    this.trigger.disabled = select.disabled;
    this.trigger.classList.toggle("is-set", Boolean(chosen && chosen.value !== ""));
    if (select.disabled && this.open) this.close(false);
    if (this.open) this.render(false);
  }

  /* ---------------------------------------------------------- the popup -- */

  render(resetActive) {
    const keepValue = this.active >= 0 && this.rows[this.active]
      && this.rows[this.active].type === "option" ? this.rows[this.active].option.value : null;
    this.rows = buildRows(this.options(), {
      query: this.filter.hidden ? "" : this.filter.value,
      expanded: this.expanded,
      sort: this.config.sort || "none",
      sectionOrder: this.config.sectionOrder || null,
    });
    this.list.replaceChildren(...this.drawRows());
    /* While searching, the reset row (value "") is kept but is not a match. */
    const searching = !this.filter.hidden && this.filter.value.trim() !== "";
    const anyOption = this.rows.some((row) => row.type !== "section"
      && !(searching && row.type === "option" && row.option.value === ""));
    for (const emptyLine of this.root.querySelectorAll(".picker-empty")) emptyLine.hidden = anyOption;
    if (resetActive) return;
    const again = keepValue === null ? -1 : indexOfValue(this.rows, keepValue);
    this.setActive(again >= 0 ? again : moveActive(this.rows, this.active, "next"));
  }

  /* Where the active row goes after typing: with a query, the first real match,
     never the pinned reset row (so "kri" then Enter chooses krisp); with no
     query, or no match, the first navigable row. */
  firstMatch() {
    const first = moveActive(this.rows, -1, "first");
    if (this.filter.hidden || !this.filter.value.trim()) return first;
    const match = this.rows.findIndex((row) => isNavigable(row)
      && !(row.type === "option" && row.option.value === ""));
    return match >= 0 ? match : first;
  }

  drawRows() {
    const nodes = [];
    let group = null;
    this.rows.forEach((row, index) => {
      if (row.type === "section") {
        const wrap = el("li", "picker-section");
        wrap.setAttribute("role", "presentation");
        const heading = el("div", "picker-section-label", row.label);
        heading.id = `${this.id}-section-${index}`;
        group = el("ul", "picker-group");
        group.setAttribute("role", "group");
        group.setAttribute("aria-labelledby", heading.id);
        wrap.append(heading, group);
        nodes.push(wrap);
        return;
      }
      const item = row.type === "more" ? this.drawMore(row, index) : this.drawOption(row, index);
      if (group) group.append(item);
      else nodes.push(item);
    });
    return nodes;
  }

  drawOption(row, index) {
    const { option } = row;
    const item = el("li", "picker-option");
    item.id = `${this.id}-row-${index}`;
    item.setAttribute("role", "option");
    item.dataset.index = String(index);
    const chosen = option.value === this.select.value;
    item.setAttribute("aria-selected", chosen ? "true" : "false");
    if (option.disabled) item.setAttribute("aria-disabled", "true");
    item.append(el("span", "picker-option-label", option.label));
    if (option.count !== null && option.count !== undefined) {
      item.append(el("span", "picker-count", String(option.count)));
    }
    return item;
  }

  drawMore(row, index) {
    const label = this.config.moreLabel ? this.config.moreLabel(row.count, row.section)
      : `Show ${row.count} more`;
    const item = el("li", "picker-more", label);
    item.id = `${this.id}-row-${index}`;
    item.setAttribute("role", "option");
    item.setAttribute("aria-selected", "false");
    item.dataset.index = String(index);
    return item;
  }

  focusTarget() { return this.filter.hidden ? this.list : this.filter; }

  setActive(index) {
    this.active = isNavigable(this.rows[index]) ? index : -1;
    for (const node of this.list.querySelectorAll(".is-active")) {
      node.classList.remove("is-active");
    }
    const target = this.focusTarget();
    if (this.active < 0) {
      target.removeAttribute("aria-activedescendant");
      return;
    }
    const node = this.list.querySelector(`[data-index="${this.active}"]`);
    node.classList.add("is-active");
    target.setAttribute("aria-activedescendant", node.id);
    node.scrollIntoView({ block: "nearest" });
  }

  openPopup(movement, typed = "") {
    if (this.open || this.trigger.disabled) return;
    this.open = true;
    this.expanded = new Set();
    for (const field of this.root.querySelectorAll(".picker-filter")) field.hidden = !this.hasFilter();
    this.filter.value = this.filter.hidden ? "" : typed;
    for (const popover of this.root.querySelectorAll(".picker-popover")) popover.hidden = false;
    this.trigger.setAttribute("aria-expanded", "true");
    this.root.classList.add("is-open");
    this.render(true);
    const chosen = indexOfValue(this.rows, this.select.value);
    let start = chosen;
    if (movement === "first" || movement === "last" || chosen < 0 || typed) {
      start = moveActive(this.rows, -1, movement === "last" ? "last" : "first");
    }
    if (typed && !this.filter.hidden) start = this.firstMatch();
    if (typed && this.filter.hidden) {
      const hit = typeahead(this.rows, typed, -1);
      if (hit >= 0) start = hit;
      this.remember(typed);
    }
    this.place();
    this.focusTarget().focus();
    this.setActive(start);
    document.addEventListener("pointerdown", this.onOutside, true);
    window.addEventListener("resize", this.onReflow);
    document.addEventListener("scroll", this.onReflow, true);
  }

  close(refocus = true) {
    if (!this.open) return;
    this.open = false;
    for (const popover of this.root.querySelectorAll(".picker-popover")) popover.hidden = true;
    this.trigger.setAttribute("aria-expanded", "false");
    this.root.classList.remove("is-open");
    this.filter.removeAttribute("aria-activedescendant");
    this.list.removeAttribute("aria-activedescendant");
    document.removeEventListener("pointerdown", this.onOutside, true);
    window.removeEventListener("resize", this.onReflow);
    document.removeEventListener("scroll", this.onReflow, true);
    if (refocus) this.trigger.focus();
  }

  /* Fixed to the window, under the trigger (above it when there is no room),
     clamped inside the window: never clipped by a scrolling column, never
     widening the page. */
  place() {
    const pop = this.popover;
    const box = this.trigger.getBoundingClientRect();
    pop.style.minWidth = `${Math.round(box.width)}px`;
    const width = pop.offsetWidth;
    const height = pop.offsetHeight;
    const left = Math.max(EDGE_PX, Math.min(box.left, window.innerWidth - width - EDGE_PX));
    const below = box.bottom + GAP_PX;
    const fitsBelow = below + height <= window.innerHeight - EDGE_PX;
    const above = box.top - GAP_PX - height;
    const top = fitsBelow || above < EDGE_PX ? below : above;
    pop.style.left = `${Math.round(left)}px`;
    pop.style.top = `${Math.round(top)}px`;
  }

  /* Choose the option at row `index` (or open the fold it is). */
  choose(index) {
    const row = this.rows[index];
    if (!isNavigable(row)) return;
    if (row.type === "more") {
      this.expanded.add(row.section);
      this.render(true);
      this.setActive(moveActive(this.rows, index - 1, "next"));
      this.focusTarget().focus();
      return;
    }
    const { value } = row.option;
    const select = this.select;
    if (nativeValue.get.call(select) !== value) {
      nativeValue.set.call(select, value);
      select.dispatchEvent(new Event("input", { bubbles: true }));
      select.dispatchEvent(new Event("change", { bubbles: true }));
    }
    this.close();
    this.refresh();
  }

  remember(key) {
    const now = Date.now();
    this.typed = now - this.typedAt > TYPEAHEAD_MS ? key : this.typed + key;
    this.typedAt = now;
    return this.typed;
  }

  /* ------------------------------------------------------------- events -- */

  wire() {
    this.onOutside = (event) => {
      if (!this.root.contains(event.target)) this.close(false);
    };
    this.onReflow = () => { if (this.open) this.place(); };
    this.trigger.addEventListener("click", () => {
      if (this.open) this.close();
      else this.openPopup("chosen");
    });
    this.trigger.addEventListener("keydown", (event) => this.onTriggerKey(event));
    this.filter.addEventListener("keydown", (event) => this.onPopupKey(event));
    this.list.addEventListener("keydown", (event) => this.onPopupKey(event));
    this.filter.addEventListener("input", () => {
      this.render(true);
      this.setActive(this.firstMatch());
    });
    /* A press keeps focus where it is (the field or the list), then the click chooses. */
    this.list.addEventListener("mousedown", (event) => event.preventDefault());
    this.list.addEventListener("click", (event) => {
      const row = event.target.closest("[data-index]");
      if (row) this.choose(Number(row.dataset.index));
    });
    this.root.addEventListener("focusout", (event) => {
      if (this.open && event.relatedTarget && !this.root.contains(event.relatedTarget)) {
        this.close(false);
      }
    });
  }

  onTriggerKey(event) {
    const action = keyAction(event.key, { open: false }, event);
    if (!action) return;
    /* A key the picker consumes is not also a global bind (keys.js: "/" focuses
       the search, Escape blurs). */
    event.preventDefault();
    event.stopPropagation();
    if (action === "open") this.openPopup("chosen");
    else if (action === "open-first") this.openPopup("first");
    else if (action === "open-last") this.openPopup("last");
    else if (action === "open-type") this.openPopup("first", event.key);
  }

  onPopupKey(event) {
    const filter = !this.filter.hidden;
    const action = keyAction(event.key, {
      open: true, filter, filterEmpty: this.filter.value === "",
    }, event);
    if (!action) return;
    if (action === "tab") {
      /* Close and hand Tab to the browser from the trigger: the next stop is
         whatever follows the picker, so the popup is never a trap. */
      this.close();
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    if (action === "close") this.close();
    else if (action === "choose") this.choose(this.active);
    else if (action === "type") {
      const hit = typeahead(this.rows, this.remember(event.key), this.active);
      if (hit >= 0) this.setActive(hit);
    } else this.setActive(moveActive(this.rows, this.active, action));
  }
}
