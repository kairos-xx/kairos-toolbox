/** Verify loaded-observation integrity and readable retained metadata. */
import assert from "node:assert/strict";
import test from "node:test";
import {HistoryTimeline} from "../../../../frontend/monitor/web/js/timeline.js";
import {McpModel} from "../../../../frontend/monitor/web/js/mcp/model.js";
import {MonitorIcons} from "../../../../frontend/monitor/web/js/icons.js";
import {FakeDocument} from "../../../tools/district/js/sandbox-dom.mjs";

test("activity bins conserve loaded observations across real gaps", () => {
	const observations = ["2026-11-02T10:00:00Z", "2026-11-02T10:00:01Z", "2026-11-02T09:10:00Z", "invalid"];
	const bins = HistoryTimeline.series(observations, 12);
	assert.equal(bins.length, 12);
	assert.equal(bins.reduce((total, bin) => total + bin.count, 0), 3);
	assert.ok(bins.some(bin => bin.count === 0));
	assert.ok(bins.some(bin => bin.count === 2));
	for (const [index, bin] of bins.entries()) {
		assert.ok(Date.parse(bin.until) > Date.parse(bin.since));
		if (index > 0) assert.equal(bin.since, bins[index - 1]?.until);
	}
	assert.deepEqual(HistoryTimeline.series(["invalid"], 10), []);
	assert.equal(HistoryTimeline.series(observations, Number.NaN).length, 1);
	assert.equal(HistoryTimeline.series(observations, 10000).length, 128);
});
test("metadata formatting preserves zero, precision bounds and raw strings", () => {
	assert.equal(McpModel.bound(0.0004), "<1 ms");
	assert.equal(McpModel.field("seconds", 0), "0 ms");
	assert.equal(McpModel.field("rss_bytes", 2048), "2 KiB");
	assert.equal(McpModel.field("request_bytes", 0.5), "0.5 B");
	assert.equal(McpModel.field("transport", "http"), "HTTP");
	assert.equal(McpModel.field("timestamp", "invalid"), "invalid");
	assert.match(McpModel.field("timestamp", "2026-11-02T10:00:00Z"), /2026/u);
	assert.equal(McpModel.field("flag", false), "false");
	assert.equal(McpModel.field("record", {a: 1}), '{"a":1}');
});
test("shared vector icons use local symbols and remain decorative", () => {
	const doc = /** @type {Document} */ (/** @type {unknown} */ (new FakeDocument()));
	const icon = MonitorIcons.create(doc, "search");
	assert.equal(icon.namespaceURI, "http://www.w3.org/2000/svg");
	assert.equal(icon.getAttribute("aria-hidden"), "true");
	assert.equal(icon.getAttribute("focusable"), "false");
	assert.equal(icon.querySelector("use")?.getAttribute("href"), "/monitor-assets/resources/icons.svg#search");
	assert.equal(MonitorIcons.create(doc, "close", "/local/icons.svg").querySelector("use")?.getAttribute("href"), "/local/icons.svg#close");
});
