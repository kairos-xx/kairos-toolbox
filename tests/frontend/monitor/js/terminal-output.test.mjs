/** Retained shell text stays intact and inert while status hierarchy is added. */
import assert from "node:assert/strict";
import test from "node:test";
import {TerminalOutput} from "../../../../frontend/monitor/web/js/terminal-output.js";
import {FakeDocument} from "../../../tools/district/js/sandbox-dom.mjs";

test("terminal output retains exact content and treats markup as literal text", () => {
  const raw = new FakeDocument();
  const text = '12:00:01    $ echo <script>alert("unsafe")</script>\n12:00:02  <img src=x onerror=alert(1)>\n';
  const terminal = TerminalOutput.render(/** @type {Document} */ (/** @type {unknown} */ (raw)), text);
  assert.equal(terminal.textContent, text);
  assert.equal(terminal.querySelectorAll("script").length, 0);
  assert.equal(terminal.querySelectorAll("img").length, 0);
  assert.equal(terminal.querySelectorAll(".shipyard-terminal-line").length, 3);
});

test("outcome tokens retain words and timestamps without turning output into controls", () => {
  const raw = new FakeDocument();
  const text = '12:00:01  $ pytest\n12:00:02  PASSED FAILED ERROR SKIPPED\n12:00:03  126 passed, 2 skipped';
  const terminal = TerminalOutput.render(/** @type {Document} */ (/** @type {unknown} */ (raw)), text);
  assert.equal(terminal.textContent, text);
  const spans = [...terminal.querySelectorAll("span")];
  assert.equal(spans.filter(span => span.getAttribute("data-command") === "true").length, 1);
  assert.equal(spans.filter(span => span.getAttribute("data-tone") === "success").length, 2);
  assert.equal(spans.filter(span => span.getAttribute("data-tone") === "error").length, 2);
  assert.equal(spans.filter(span => span.getAttribute("data-tone") === "warning").length, 2);
  assert.equal(terminal.querySelectorAll("button").length, 0);
});
