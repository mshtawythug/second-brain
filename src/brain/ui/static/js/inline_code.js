/* Backticked spans in a server sentence, drawn as `<code>` (spec U2-30).
 *
 * The server's fixed sentences mark a command with backticks
 * (`brain.ask_errors.OLLAMA_UNAVAILABLE`: "Start it (for example `brew services
 * start ollama`) and retry."). The page shows the command in the machine face
 * and never a literal backtick, so a sentence is split into parts: text, code,
 * text, ... A backtick without a partner is dropped and its text stays text; an
 * empty span makes no node.
 *
 * TEXT ONLY. Every part becomes a text node or a `<code>` whose `textContent` is
 * the part: no HTML is parsed, so a hostile message is still characters.
 *
 * `codeParts` and `firstCode` are pure (tests/test_ui_inline_code.py runs them
 * under node); only `codeNodes` touches the DOM, and only when called.
 */

/* [{code, text}] for `message`; [] for anything that is not a non-empty string. */
export function codeParts(message) {
  if (typeof message !== "string" || message === "") return [];
  const pieces = message.split("`");
  /* An odd count of backticks leaves the last one unpaired: its text rejoins the
     text before it, so the piece list always alternates text, code, text. */
  if (pieces.length % 2 === 0) {
    const tail = pieces.pop();
    pieces[pieces.length - 1] += tail;
  }
  const parts = [];
  pieces.forEach((text, index) => {
    if (!text) return;
    const code = index % 2 === 1;
    const last = parts[parts.length - 1];
    if (!code && last && !last.code) last.text += text;
    else parts.push({ code, text });
  });
  return parts;
}

/* The first code span's text, or "". */
export function firstCode(message) {
  const span = codeParts(message).find((part) => part.code);
  return span ? span.text : "";
}

/* `message` as nodes: text nodes and `<code>` elements, ready to append. */
export function codeNodes(message) {
  return codeParts(message).map((part) => {
    if (!part.code) return document.createTextNode(part.text);
    const node = document.createElement("code");
    node.textContent = part.text;
    return node;
  });
}
