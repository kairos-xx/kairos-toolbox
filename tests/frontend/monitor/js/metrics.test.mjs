/** Measured summaries preserve scope, missing values and truthful distributions. */
import assert from "node:assert/strict";
import test from "node:test";
import {ObservationMetrics} from "../../../../frontend/monitor/web/js/metrics.js";
import {MetricsPanel} from "../../../../frontend/monitor/web/js/metrics-panel.js";
import {FakeDocument} from "../../../tools/district/js/sandbox-dom.mjs";

test("quantiles exclude missing and invalid durations but retain measured zero", () => {
	const records = [0, 0.01, 0.1, 1, 10, 20, null, -1, NaN, Infinity, "2"].map(seconds => ({dimensions: {}, seconds}));
	const summary = ObservationMetrics.summary(records);
	assert.equal(summary.count, 11);
	assert.equal(summary.measured, 6);
	assert.equal(summary.p50, 0.1);
	assert.equal(summary.p95, 20);
	assert.equal(summary.successRate, null);
	assert.equal(ObservationMetrics.percentile([], 0.95), null);
	assert.deepEqual(ObservationMetrics.distribution(records).map(row => row.count), [2, 1, 1, 1, 1]);
	assert.equal(ObservationMetrics.distribution(records).reduce((sum,row) => sum + row.count, 0), 6);
});
test("success uses only classified outcomes; groups preserve missing attribution", () => {
	const rows = [{dimensions: {client: "codex"}, failed: false}, {dimensions: {client: "codex"}, failed: true}, {dimensions: {}}, {dimensions: {client: "cursor"}, failed: false}];
	assert.equal(ObservationMetrics.summary(rows).successRate, 2 / 3);
	assert.equal(ObservationMetrics.summary(rows).classified, 3);
	assert.deepEqual(ObservationMetrics.groups(rows,"client").map(row => [row.name,row.count]), [["codex",2],["",1],["cursor",1]]);
	assert.equal(ObservationMetrics.summary([]).p95, null);
});
test("breakdown labels stay inert, actions drill to actual values, and empty states explain scope", () => {
	const raw = new FakeDocument();
	const host = raw.createElement("div");
	raw.body.append(host);
	const panel = new MetricsPanel(/** @type {Document} */ (/** @type {unknown} */ (raw)), /** @type {HTMLElement} */ (/** @type {unknown} */ (host)));
	panel.summary([["Loaded calls", "1"]]);
	let chosen = "";
	panel.breakdown("Clients", [{dimensions: {client: "<script>not markup</script>"}}], "client", name => {chosen=name;});
	assert.equal(host.querySelectorAll("script").length, 0);
	host.querySelector("button")?.dispatchEvent(new Event("click"));
	assert.equal(chosen, "<script>not markup</script>");
	panel.breakdown("Empty", [], "client");
	assert.ok(host.textContent.includes("No observations"));
});


test("resource samples retain gaps and never invent change across missing endpoints", async () => {
	const {ResourceSamples} = await import("../../../../frontend/monitor/web/js/resource-samples.js");
	const values = ResourceSamples.summarize([0,10,null,20,30]);
	assert.equal(values.count,4);
	assert.equal(values.peak,30);
	assert.equal(values.average,15);
	assert.equal(values.change,30);
	assert.equal(ResourceSamples.summarize([null,10,20]).change,null);
	assert.equal(ResourceSamples.summarize([10,20,null]).current,null);
	assert.equal(ResourceSamples.summarize([]).average,null);
	assert.equal(ResourceSamples.summarize(Array.from({length:150},(_,i)=>i)).points.length,120);
});

test("entity links correlate only explicit session and conversation identities", async () => {
	const {EntityLinks} = await import("../../../../frontend/monitor/web/js/entity-links.js");
	const links = new EntityLinks();
	assert.equal(links.field("session", "unknown"), null);
	links.update({sessions:[{id:"district/one",agent:"codex",agentSession:"conversation-one"}]});
	assert.equal(links.field("session","conversation-one"),"/#/session/district%2Fone");
	assert.equal(links.field("client","codex"),"/#/agent/codex");
	assert.equal(links.field("trace_id","a&b"),"/mcp/dashboard?text=a%26b");
	assert.equal(links.field("tool","https://outside.example"),"/mcp/dashboard?tool=https%3A%2F%2Foutside.example");
	links.update({sessions:[]});
	assert.equal(links.field("session","conversation-one"),null);
});
