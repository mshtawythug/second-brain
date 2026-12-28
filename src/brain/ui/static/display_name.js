/* Display names (spec U2-05(d), U2-10): the pure functions every surface uses to
 * show a note title or a folder name.
 *
 * DISPLAY ONLY. Stored titles are never rewritten (U2-18: no data change without
 * an owner command); this only decides how a stored title reads on screen.
 *
 * Pure and DOM-free, and kept outside js/ for the same reason as tree_nav.js:
 * tests/test_ui_display_name.py imports and executes it under node.
 */

/* The extensions a caller-supplied title tends to keep ("Kickoff (1).docx"). A
   dot followed by anything else ("Version 1.2", "archive.tar.gz") is text. */
const DOCUMENT_EXTENSION = /\.(?:md|txt|pdf|docx|doc|pptx|xlsx|csv|png|jpg|jpeg|gif|webp|heic)$/i;

/* "10300?size=medium": a URL's query string left in a title by an importer. */
const TRAILING_QUERY = /\?[^?\s]*$/;

/* A slug is one token joined by "-" or "_", with no spaces. */
const SLUG = /^[^\s]*[-_][^\s]*$/;

/* Digits and separators only ("2026-12-09", a daily note): a date, not a slug,
   so it keeps its hyphens. */
const DATE_LIKE = /^[\d_-]+$/;

/* Remove `pattern` from `text`, unless that would leave nothing to show. */
function strip(text, pattern) {
  const stripped = text.replace(pattern, "");
  return stripped ? stripped : text;
}

/* The file name of `vaultPath` without its directory or extension, or "". */
function fileStem(vaultPath) {
  if (typeof vaultPath !== "string" || !vaultPath) return "";
  const name = vaultPath.slice(vaultPath.lastIndexOf("/") + 1);
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(0, dot) : name;
}

/* `title` as it should read: no trailing ?query, no known document extension,
   and a slug that is exactly its file's stem read as words
   ("q3-planning-notes" -> "q3 planning notes"); a date-like stem ("2026-12-09")
   stays as written. A non-string title is "". */
export function displayTitle(title, vaultPath) {
  if (typeof title !== "string") return "";
  let shown = title.trim();
  if (!shown) return "";
  shown = strip(shown, TRAILING_QUERY);
  shown = strip(shown, DOCUMENT_EXTENSION);
  if (SLUG.test(shown) && !DATE_LIKE.test(shown) && shown === fileStem(vaultPath)) {
    shown = shown.replace(/[-_]+/g, " ").trim() || shown;
  }
  return shown;
}

/* A folder's label: the stored name, minus ONE leading "_" (`_ingested` ->
   "ingested"), with no other change of case or spelling (U2-10 ruling). The
   path, and so every key and link, is unchanged. A non-string name is "". */
export function folderLabel(name) {
  if (typeof name !== "string") return "";
  return name.length > 1 && name.startsWith("_") ? name.slice(1) : name;
}

/* A folder path as it reads on screen: each segment through `folderLabel`,
   joined by " / " (`_ingested/gmail` -> "ingested / gmail"), so a heading names
   the folder exactly as the tree's rows do. A non-string path is "". */
export function folderPathLabel(path) {
  if (typeof path !== "string") return "";
  return path.split("/").filter(Boolean).map(folderLabel).join(" / ");
}
