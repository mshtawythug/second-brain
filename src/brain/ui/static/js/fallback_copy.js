/* The words for a text-only retrieval, one table per surface, one lookup (U2-24).
 *
 * The server sends a content-free `fallback_code` ("transient" or "permanent",
 * ui/fallback_payload.py) on /api/search and on an ask result, never a sentence.
 * This is the only place that words it: the Notes ledger (ledger_status.js) and
 * the Agent turn (ask_view.js) both read these tables through `fallbackCopy`, so
 * the two surfaces cannot drift apart. tests/test_ui_fallback_copy.py fails the
 * build if either defines its own.
 *
 * PURE: no DOM, no imports, no state, so it runs under node. A backticked span
 * is a command; the Agent turn renders it as <code> (inline_code.js) and the
 * ledger, which sets textContent, has none.
 */

export const SEARCH_FALLBACK = Object.freeze({
  transient: "Showing keyword matches — the local embedding model isn't running, "
    + "so meaning-based ranking is off.",
  permanent: "Showing keyword matches — meaning-based ranking is off for this search. "
    + "Run brain doctor to see why.",
});

export const ASK_FALLBACK = Object.freeze({
  transient: "Answered from keyword matches only\u00a0— the local embedding model "
    + "isn't running, so meaning-based retrieval was off.",
  permanent: "Answered from keyword matches only\u00a0— meaning-based retrieval is "
    + "off for this ask. Run `brain doctor` to see why.",
});

/* `table`'s copy for `code`. An unknown code (or a prototype key such as
   "toString") reads as the transient case: the server only ever sends the two. */
export function fallbackCopy(table, code) {
  return Object.hasOwn(table, code) ? table[code] : table.transient;
}
