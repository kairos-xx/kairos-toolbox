/** Shared monitor behavior remains independent of any tool or MCP server. */
import assert from "node:assert/strict";
import test from "node:test";
import {HistorySelection} from "../../../../frontend/monitor/web/js/selection.js";
import {MetadataInspector} from "../../../../frontend/monitor/web/js/metadata.js";
import {FakeDocument} from "../../../tools/district/js/sandbox-dom.mjs";

test("selection survives reorder and follows visible records after filtering", () => {
	const state = new HistorySelection();
	const rows = [{key: "a"}, {key: "b"}];
	const first = rows[0];
	assert.ok(first);
	assert.equal(state.reconcile(rows), rows[0]);
	state.choose("b");
	assert.equal(state.reconcile([...rows].reverse()), rows[1]);
	assert.equal(state.reconcile([first]), rows[0]);
	assert.equal(state.reconcile([]), null);
	assert.equal(state.key, "");
});
test("a hook adapter supplies its own fields and inspector sections", () => {
	const raw = new FakeDocument();
	const host = raw.createElement("aside");
	host.id = "hook-detail";
	raw.body.append(host);
	const inspector = new MetadataInspector(/** @type {Document} */ (/** @type {unknown} */ (raw)), {
		host: "hook-detail", titleId: "hook-title", groups: [["Event", ["event", "payload_bytes"]], ["Result", ["exit_code"]]],
		labels: {event: "Event", payload_bytes: "Payload (bytes)", exit_code: "Exit code"}, notice: "Redacted hook metadata.", emptyMessage: "Select a hook event."
	});
	inspector.render({title: "Before command", metadata: {event: "<script>unsafe</script>", payload_bytes: 0}});
	assert.equal(host.querySelector("h2")?.textContent, "Before command");
	assert.equal(host.querySelector("dd")?.textContent, "<script>unsafe</script>");
	assert.equal(host.querySelectorAll("script").length, 0);
	const controls = host.querySelectorAll("button");
	assert.equal(controls.length, 2);
	controls[1]?.dispatchEvent(new Event("click"));
	assert.equal(inspector.activeGroup, "Result");
	inspector.render({title: "After command", metadata: {exit_code: 0}});
	assert.equal(inspector.activeGroup, "Result");
	assert.equal(host.querySelectorAll(".monitor-metadata-group")[0]?.hidden, true);
	assert.equal(host.querySelectorAll(".monitor-metadata-group")[1]?.hidden, false);
	inspector.render(null);
	assert.equal(host.querySelectorAll(".monitor-metadata-group").length, 0);
});

test("the hook adapter projects approved fields and preserves independent selection", async () => {
	const {HookPanel} = await import("../../../../frontend/monitor/web/js/hooks/panel.js");
	const raw = new FakeDocument();
	const host = raw.createElement("aside");
	host.id = "hook-inspector";
	raw.body.append(host);
	const panel = new HookPanel(/** @type {Document} */ (/** @type {unknown} */ (raw)));
	const first = {id: "one", agent: "codex", backend: "hook", state: "IDLE", payloadToken: "private-unknown-field", cpuPercent: 0};
	const second = {id: "two", agent: "claude-code", backend: "hook", state: "EXECUTING"};
	panel.render([null, {}, {id: "other", backend: "tmux"}, first, second]);
	assert.equal(panel.records.length, 2);
	assert.equal(panel.selection.key, "one");
	assert.equal(JSON.stringify(panel.records).includes("private-unknown-field"), false);
	panel.select("two");
	assert.equal(host.querySelector("h2")?.textContent, "claude-code · two");
	panel.render([second, first]);
	assert.equal(panel.selection.key, "two");
	panel.select("missing");
	assert.equal(panel.selection.key, "two");
	panel.render([]);
	assert.equal(panel.selection.key, "");
	assert.equal(host.querySelectorAll(".monitor-metadata-group").length, 0);
});
