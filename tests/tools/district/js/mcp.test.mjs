/** Tests for the MCP dashboard's view model and page driver. */
import assert from "node:assert/strict";
import test from "node:test";
import {
	McpModel
} from "../../../../frontend/monitor/web/js/mcp/model.js";
import {
	McpPage
} from "../../../../frontend/monitor/web/js/mcp/mcp.js";
import {
	FakeDocument
} from "./sandbox-dom.mjs";
/** A snapshot like the one the server sends. */
const snapshot = {
	calls: 4,
	errors: 1,
	clients: {
		"claude-code": 3,
		codex: 1
	},
	tools: {
		district_exec: {
			calls: 3,
			errors: 1,
			p50_seconds: 0.01,
			p95_seconds: 1.4,
			p99_seconds: 2.5
		},
		district_sessions: {
			calls: 1,
			errors: 0,
			p50_seconds: 0.0004,
			p95_seconds: 0.005,
			p99_seconds: 0.005
		}
	},
	recent: [
		{
			timestamp: "2026-11-01T10:00:00.000+00:00",
			tool: "district_exec",
			method: "tools/call",
			outcome: "tool_error",
			seconds: 0.42,
			client: "claude-code",
			transport: "http"
		},
		{
			timestamp: "2026-11-01T10:00:01.000+00:00",
			tool: "",
			method: "ping",
			outcome: "weird",
			seconds: 0,
			client: "",
			transport: "stdio"
		}
	]
};
test("durations read naturally across magnitudes", () => {
	assert.equal(McpModel.duration(0), "0 ms");
	assert.equal(McpModel.duration(Number.NaN), "0 ms");
	assert.equal(McpModel.duration(0.0004), "<1 ms");
	assert.equal(McpModel.duration(0.042), "42 ms");
	assert.equal(McpModel.duration(1.44), "1.4 s");
	assert.equal(McpModel.duration(125), "2 min");
});
test("the view orders tools by calls and reports the slowest p95", () => {
	const view = McpModel.view(snapshot);
	assert.deepEqual(view.tools.map(tool => tool.name), ["district_exec", "district_sessions"]);
	assert.equal(view.slowest, "≤ 1.4 s");
	assert.equal(view.clients, 2);
	assert.equal(view.empty, false);
	const firstTool = view.tools[0];
	assert.ok(firstTool);
	assert.equal(firstTool.p99, "≤ 2.5 s");
	assert.equal(McpModel.bound(0), "-");
});
test("recent calls name the tool, fall back to the method and word the outcome", () => {
	const recent = McpModel.view(snapshot).recent;
	const first = recent[0];
	const second = recent[1];
	assert.ok(first);
	assert.ok(second);
	assert.equal(first.call, "district_exec");
	assert.equal(first.label, "tool error");
	assert.equal(first.client, "claude-code");
	assert.equal(second.call, "ping");
	assert.equal(second.label, "weird");
	assert.equal(second.client, "unknown");
});
test("junk input yields an empty, safe view", () => {
	for (const junk of [null, undefined, 7, "x", [], {
		tools: 3,
		recent: "no",
		clients: 5
	}]) {
		const view = McpModel.view(junk);
		assert.equal(view.empty, true);
		assert.deepEqual(view.tools, []);
		assert.deepEqual(view.recent, []);
		assert.equal(view.slowest, "-");
	}
});
test("clock falls back to the raw text for an unreadable stamp", () => {
	assert.equal(McpModel.clock("not a time"), "not a time");
});
test("CPU, origin and details preserve metadata without rendering markup", () => {
	const view = McpModel.view({recent: [{timestamp: "bad", cpu_seconds: 0.125,
		origin_kind: "lan", peer: "10.0.0.1", arguments: "command", trace_id: "trace",
		detail: "<script>danger</script>"}]});
	assert.equal(view.recent[0]?.cpu, "125 ms");
	assert.equal(view.recent[0]?.origin, "lan · 10.0.0.1");
	assert.match(view.recent[0]?.detail ?? "", /trace/u);
	assert.equal(JSON.parse(view.recent[0]?.detail ?? "{}").command, "");
	assert.deepEqual(McpModel.buckets(view.recent), []);
});
test("timeline counts only available records by minute", () => {
	const buckets = McpModel.buckets(McpModel.view(snapshot).recent);
	assert.equal(buckets.length, 1);
	assert.equal(buckets[0]?.count, 2);
	assert.equal(buckets[0]?.since, "2026-11-01T10:00:00.000Z");
	assert.equal(buckets[0]?.until, "2026-11-01T10:01:00.000Z");
});
/** Element ids the dashboard document must hold. */
const ids = ["mcp-status", "mcp-calls", "mcp-slowest", "mcp-clients", "mcp-empty", "mcp-tools-panel", "mcp-recent-panel", "mcp-tools", "mcp-recent", "mcp-endpoint", "mcp-inspector"];
/**
 * Build a fake document holding every element the page needs.
 * @returns {{doc: Document, raw: FakeDocument, byId: Record<string, import("./sandbox-dom.mjs").FakeElement>, stat: import("./sandbox-dom.mjs").FakeElement, buttons: import("./sandbox-dom.mjs").FakeElement[]}} The double.
 */
const documentDouble = () => {
	const raw = new FakeDocument();
	raw.location = {
		origin: "https://host.example"
	};
	/** @type {Record<string, import("./sandbox-dom.mjs").FakeElement>} */
	const byId = {};
	for (const id of ids) {
		const node = raw.createElement("div");
		node.id = id;
		byId[id] = node;
		raw.body.append(node);
	}
	const stat = raw.createElement("div");
	stat.className = "monitor-counter";
	stat.id = "mcp-error-counter";
	raw.body.append(stat);
	const errors = raw.createElement("div");
	errors.id = "mcp-errors";
	stat.append(errors);
	byId["mcp-errors"] = errors;
	const buttons = ["all", "process"].map(scope => {
		const button = raw.createElement("button");
		button.className = "mcp-choice";
		button.setAttribute("data-scope", scope);
		raw.body.append(button);
		return button;
	});
	return {
		doc: /** @type {Document} */ ( /** @type {unknown} */ (raw)),
		raw,
		byId,
		stat,
		buttons
	};
};
/**
 * Return an element the document double must hold.
 * @param {Record<string, import("./sandbox-dom.mjs").FakeElement>} byId Elements by id.
 * @param {string} id Element id.
 * @returns {import("./sandbox-dom.mjs").FakeElement} The element.
 */
const must = (byId, id) => {
	const found = byId[id];
	assert.ok(found, `missing #${id}`);
	return found;
};
/**
 * Answer every request with one JSON body.
 * @param {number} status HTTP status.
 * @param {unknown} body Body to send.
 * @returns {{fetcher: typeof fetch, urls: string[]}} The fake and its log.
 */
const serving = (status, body) => {
	/** @type {string[]} */
	const urls = [];
	/**
	 * Answer one request with the canned body.
	 * @param {RequestInfo|URL} url Requested URL.
	 * @returns {Promise<Response>} The canned response.
	 */
	const fetcher = async url => {
		urls.push(String(url));
		return /** @type {Response} */ ( /** @type {unknown} */ ({
			ok: status < 400,
			status,
			json: async () => String(url).includes("/history")
				? {calls: body && typeof body === "object" && "recent" in body ? body.recent : []} : body
		}));
	};
	return {
		urls,
		fetcher: /** @type {typeof fetch} */ (fetcher)
	};
};
/**
 * Record the delays the page schedules instead of waiting.
 * @returns {{later: typeof setTimeout, scheduled: number[]}} The fake and its log.
 */
const scheduling = () => {
	/** @type {number[]} */
	const scheduled = [];
	/**
	 * Record one scheduled tick.
	 * @param {TimerHandler} _fn Scheduled callback.
	 * @param {number|undefined} ms Delay in milliseconds.
	 * @returns {number} A fake timer id.
	 */
	const later = (_fn, ms) => {
		scheduled.push(ms ?? 0);
		return 7;
	};
	return {
		later: /** @type {typeof setTimeout} */ ( /** @type {unknown} */ (later)),
		scheduled
	};
};
test("a refresh renders figures, tables and the live status", async () => {
	const {
		doc,
		byId,
		stat
	} = documentDouble();
	const {
		fetcher,
		urls
	} = serving(200, snapshot);
	const page = new McpPage(doc, fetcher);
	await page.refresh();
	assert.equal(urls[0], "/api/mcp/stats?scope=all");
	assert.equal(must(byId, "mcp-calls").textContent, "4");
	assert.equal(must(byId, "mcp-slowest").textContent, "≤ 1.4 s");
	assert.equal(must(byId, "mcp-empty").hidden, true);
	assert.equal(must(byId, "mcp-tools-panel").hidden, true);
	assert.equal(must(byId, "mcp-tools").children.length, 2);
	assert.equal(must(byId, "mcp-recent").children.length, 2);
	assert.equal(stat.attributes["data-bad"], "true");
	assert.equal(must(byId, "mcp-endpoint").textContent, "https://host.example/mcp");
	assert.equal(must(byId, "mcp-status").getAttribute("data-state"), "live");
	const row = must(byId, "mcp-recent").children[0];
	assert.ok(row);
	const result = row.children[2];
	assert.ok(result);
	const badge = result.children[0];
	assert.ok(badge);
	assert.equal(badge.textContent, "tool error");
	assert.equal( /** @type {import("./sandbox-dom.mjs").FakeElement} */ (badge).getAttribute("data-outcome"), "tool_error");
});
test("no calls shows the first-use explanation and hides the tables", async () => {
	const {
		doc,
		byId
	} = documentDouble();
	await new McpPage(doc, serving(200, {
		calls: 0
	}).fetcher).refresh();
	assert.equal(must(byId, "mcp-empty").hidden, false);
	assert.equal(must(byId, "mcp-tools-panel").hidden, true);
	assert.equal(must(byId, "mcp-recent-panel").hidden, true);
});
test("a failed refresh keeps the last figures and says so", async () => {
	const {
		doc,
		byId
	} = documentDouble();
	const page = new McpPage(doc, serving(200, snapshot).fetcher);
	await page.refresh();
	page.fetcher = serving(500, {}).fetcher;
	await page.refresh();
	assert.equal(must(byId, "mcp-calls").textContent, "4");
	assert.equal(must(byId, "mcp-status").getAttribute("data-state"), "stale");
	assert.match(must(byId, "mcp-status").textContent, /500.*last figures/u);
});
test("an unpaired browser is told to pair, and a dead network is reported", async () => {
	const {
		doc,
		byId
	} = documentDouble();
	await new McpPage(doc, serving(401, {}).fetcher).refresh();
	assert.match(must(byId, "mcp-status").textContent, /Pair this device/u);
	const broken = /** @type {typeof fetch} */ (async () => {
		throw new Error("offline");
	});
	await new McpPage(doc, broken).refresh();
	assert.match(must(byId, "mcp-status").textContent, /offline/u);
});
test("choosing a scope refetches with it and marks the pressed button", async () => {
	const {
		doc,
		buttons
	} = documentDouble();
	const {
		fetcher,
		urls
	} = serving(200, snapshot);
	const page = new McpPage(doc, fetcher);
	await page.choose("process");
	assert.ok(urls.includes("/api/mcp/stats?scope=process"));
	assert.match(urls.at(-1) ?? "", /history.*scope=process/u);
	assert.deepEqual(buttons.map(button => button.attributes["aria-pressed"]), ["false", "true"]);
	await page.choose("galaxy");
	assert.equal(urls.length, 2);
});
test("polling skips hidden tabs and schedules the next tick", async () => {
	const {
		doc,
		raw
	} = documentDouble();
	const {
		fetcher,
		urls
	} = serving(200, snapshot);
	const {
		later,
		scheduled
	} = scheduling();
	const page = new McpPage(doc, fetcher, later);
	raw.visibilityState = "hidden";
	await page.tick();
	assert.equal(urls.length, 0);
	raw.visibilityState = "visible";
	await page.tick();
	assert.equal(urls.length, 2);
	assert.deepEqual(scheduled, [McpPage.interval, McpPage.interval]);
});
test("start wires the scope buttons", async () => {
	const {
		doc,
		buttons
	} = documentDouble();
	const {
		fetcher,
		urls
	} = serving(200, snapshot);
	const {
		later
	} = scheduling();
	const page = new McpPage(doc, fetcher, later);
	await page.start();
	const process = buttons[1];
	assert.ok(process);
	process.dispatchEvent(new Event("click"));
	await new Promise(resolve => {
		setImmediate(resolve);
	});
	assert.ok(urls.includes("/api/mcp/stats?scope=process"));
	assert.match(urls.at(-1) ?? "", /history.*scope=process/u);
});
test("a document missing a required element fails loudly", () => {
	const {
		doc,
		raw
	} = documentDouble();
	raw.getElementById = () => null;
	assert.throws(() => {
		new McpPage(doc, serving(200, {}).fetcher).element("mcp-calls");
	}, /missing #mcp-calls/u);
});
test("history search encodes filters and renders returned calls", async () => {
	const {doc, byId} = documentDouble();
	/** @type {string[]} */
	const urls = [];
	/**
	 * Return controlled history and statistics responses.
	 * @param {RequestInfo | URL} url Requested endpoint.
	 * @returns {Promise<Response>} Controlled response.
	 */
	const fetcher = async url => {
		urls.push(String(url));
		return new Response(JSON.stringify(String(url).includes("/history")
			? {calls: [snapshot.recent[0]]} : snapshot));
	};
	const page = new McpPage(doc, fetcher);
	page.filters.set("text", "a & b");
	await page.refresh();
	assert.equal(urls[1], "/api/mcp/history?text=a+%26+b&limit=1000&scope=all");
	assert.equal(must(byId, "mcp-recent").children.length, 1);
});
test("the native fetch default keeps its global receiver", async context => {
	/**
	 * Emulate a browser fetch implementation that checks its receiver.
	 * @this {typeof globalThis}
	 * @returns {Promise<Response>} The statistics response.
	 */
	const nativeFetch = async function () {
		assert.equal(this, globalThis);
		return new Response(JSON.stringify(snapshot));
	};
	context.mock.method(globalThis, "fetch", nativeFetch);
	const {doc, byId} = documentDouble();
	await new McpPage(doc).refresh();
	assert.equal(must(byId, "mcp-calls").textContent, "4");
});

test("missing processor measurements stay unknown", () => {
    const view = McpModel.view(snapshot);
    assert.equal(view.recent[0]?.cpu, "-");
});

test("retained history loads by default and the inspector preserves selection", async () => {
	const {doc, byId} = documentDouble();
	const {fetcher, urls} = serving(200, snapshot);
	const page = new McpPage(doc, fetcher);
	await page.refresh();
	assert.ok(urls.some(url => url.startsWith("/api/mcp/history?")));
	const firstKey = page.selection.key;
	assert.ok(firstKey);
	const rows = must(byId, "mcp-recent");
	const button = rows.querySelectorAll(".mcp-call-open")[1];
	assert.ok(button);
	button.dispatchEvent(new Event("click"));
	const selected = page.selection.key;
	assert.notEqual(selected, firstKey);
	assert.equal(must(byId, "mcp-inspector").querySelector("h2")?.textContent, "ping");
	await page.refresh();
	assert.equal(page.selection.key, selected);
	assert.equal(must(byId, "mcp-inspector").querySelector("h2")?.textContent, "ping");
});
test("retained history remains visible after counters reset", async () => {
	const {doc, byId} = documentDouble();
	await new McpPage(doc, serving(200, {...snapshot, calls: 0}).fetcher).refresh();
	assert.equal(must(byId, "mcp-recent-panel").hidden, false);
	assert.equal(must(byId, "mcp-empty").hidden, true);
});
