/** Safe, read-only terminal rendering shared by monitor consumers. */
class TerminalOutput {
  /**
   * Render retained output as safe text with timestamp and outcome hierarchy.
   * @param {Document} doc Host document.
   * @param {string} output Retained terminal output; never interpreted as HTML.
   * @param {boolean} highlightCommand Whether the adapter wants a default command highlight.
   * @returns {HTMLElement} Read-only terminal history.
   */
  static render = (doc, output, highlightCommand = true) => {
    /**
     * Create an inert text-bearing terminal element.
     * @param {string} tag Element name.
     * @param {string} text Literal content.
     * @param {string} kind CSS class.
     * @returns {HTMLElement} Created element.
     */
    const node = (tag, text = "", kind = "") => {
      const element = doc.createElement(tag);
      element.textContent = text;
      element.className = kind;
      return element;
    };
    const terminal = node("pre", "", "shipyard-code shipyard-terminal");
    const lines = output.split("\n");
    const commandIndex = lines.findIndex(line => /\$\s+\S/u.test(line));
    for (const [index, line] of lines.entries()) {
      const row = node("span", "", "shipyard-terminal-line");
      const timestamp = /^(\d{2}:\d{2}:\d{2})(\s+)(.*)$/u.exec(line);
      const content = timestamp?.[3] ?? line;
      if (highlightCommand && index === commandIndex)
        row.setAttribute("data-command", "true");
      if (timestamp)
        row.append(
          node(
            "span",
            `${timestamp[1]}${timestamp[2]}`,
            "shipyard-terminal-time",
          ),
        );
      for (const token of content.split(
        /(\bPASSED\b|\bFAILED\b|\bERROR\b|\bSKIPPED\b|\b\d+ passed\b|\b\d+ skipped\b|\$)/u,
      )) {
        const tone = /^(?:PASSED|\d+ passed)$/u.test(token)
          ? "success"
          : /^(?:FAILED|ERROR)$/u.test(token)
            ? "error"
            : /^(?:SKIPPED|\d+ skipped)$/u.test(token)
              ? "warning"
              : token === "$"
                ? "prompt"
                : "text";
        const span = node("span", token);
        span.setAttribute("data-tone", tone);
        row.append(span);
      }
      terminal.append(
        row,
        doc.createTextNode(index < lines.length - 1 ? "\n" : ""),
      );
    }
    return terminal;
  };
}
export { TerminalOutput };
