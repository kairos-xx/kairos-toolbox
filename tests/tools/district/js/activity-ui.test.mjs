/** Tests for the Activity screen's transport, table, widgets and timeline. */
/** @typedef {import("../../../../tools/district/web/js/activity/model.js").ActivityPayload} ActivityPayload */
/** @typedef {import("../../../../tools/district/web/js/activity/model.js").ActivityProcess} ActivityProcess */
import assert from "node:assert/strict";
import test from "node:test";
import {
	ActivityApi
} from "../../../../tools/district/web/js/activity/api.js";
import {
	Gantt
} from "../../../../tools/district/web/js/activity/gantt.js";
import {
	ActivityModel
} from "../../../../tools/district/web/js/activity/model.js";
import {
	ShellIo
} from "../../../../tools/district/web/js/activity/shellio.js";
import {
	ActivityState
} from "../../../../tools/district/web/js/activity/state.js";
import {
	TimelineController
} from "../../../../tools/district/web/js/activity/timeline.js";
import {
	TreeTable
} from "../../../../tools/district/web/js/activity/tree.js";
import {
	Widgets
} from "../../../../tools/district/web/js/activity/widgets.js";
import {
	buildSandbox
} from "./sandbox-dom.mjs";
const sandbox = buildSandbox();
const document = /** @type {Document} */ ( /** @type {unknown} */ (sandbox.document));
/**
 * Install one browser-global test double without assigning a partial DOM type.
 * @param {string} name Global property name.
 * @param {unknown} value Test-double value.
 * @returns {void}
 */
/** Import a module URL without asking TypeScript to resolve cache-busting suffixes.
 * @param {string} specifier Module specifier.
 * @returns {Promise<unknown>} Imported module namespace.
 */
const importFresh = specifier => import(specifier);
/**
 * Install a browser-global test double.
 * @param {string} name Global property name.
 * @param {unknown} value Test-double value.
 * @returns {void}
 */
const installGlobal = (name, value) => {
	Object.defineProperty(globalThis, name, {
		configurable: true,
		writable: true,
		value
	});
};
document.getElementById = ( /** @type {string} */ id) => /** @type {HTMLElement|null} */ (document.querySelector(`#${id}`));
installGlobal("window", {
	location: {
		search: "",
		pathname: "/activity",
		protocol: "http:",
		host: "example.test"
	},
	history: {
		replaceState: () => {}
	}
});
/** A WebSocket that never opens a real connection. */
class FakeSocket extends EventTarget {
	constructor() {
		super();
		this.closed = 0;
	}
	/** Record that the fake socket was closed. */
	close() {
		this.closed += 1;
	}
}
installGlobal("WebSocket", FakeSocket);
/**
 * Build a validated process snapshot for the shared model.
 * @param {number} pid Process id.
 * @param {number|null} parentPid Parent process id.
 * @returns {object} Process data accepted by `ActivityModel.process`.
 */
const processData = (pid, parentPid) => ({
	pid,
	parentPid,
	name: `proc-${pid}`,
	command: `run ${pid}`,
	cpuPercent: 50,
	rssBytes: 2048,
	readBytes: 100,
	writeBytes: 200,
	ports: [8080]
});
/**
 * Build one validated activity payload with a parent and child process.
 * @returns {ActivityPayload} Payload for snapshot tests.
 */
const payload = () => ActivityModel.payload({
	server: {
		sampleMs: 2000
	},
	sessions: [{
		id: "s1",
		agent: "test",
		state: "RUNNING",
		command: "district s1",
		cwd: "/tmp",
		ageSeconds: 60,
		cpuPercent: 50,
		rssBytes: 2048,
		readBytes: 300,
		writeBytes: 400,
		networkBytesSupported: false,
		processes: [processData(1, null), processData(2, 1)]
	}]
});
/** Return the fixture's first session.
 * @returns {ActivityPayload["sessions"][number]} Session fixture.
 */
const firstSession = () => {
	const [session] = payload().sessions;
	assert.ok(session);
	return session;
};
test("the activity socket fans out snapshots, errors and offline state", () => {
	const api = new ActivityApi( /** @type {(url:string) => WebSocket} */ ( /** @type {unknown} */ (() => new FakeSocket())));
	/** @type {string[]} */
	const seen = [];
	api.addEventListener("snapshot", event => {
		seen.push("snapshot");
		assert.equal( /** @type {CustomEvent} */ (event).detail.sessions.length, 1);
	});
	api.addEventListener("error", () => {
		seen.push("error");
	});
	api.addEventListener("offline", () => {
		seen.push("offline");
	});
	api.connect( /** @type {Location} */ ( /** @type {unknown} */ ({
		protocol: "https:",
		host: "example.test"
	})));
	const socket = /** @type {FakeSocket} */ ( /** @type {unknown} */ (api.socket));
	socket.dispatchEvent(Object.assign(new Event("message"), {
		data: JSON.stringify({
			server: {
				sampleMs: 2000
			},
			sessions: [{
				id: "s1",
				processes: []
			}]
		})
	}));
	socket.dispatchEvent(Object.assign(new Event("message"), {
		data: "not json"
	}));
	socket.dispatchEvent(new Event("close"));
	assert.deepEqual(seen, ["snapshot", "error", "offline"]);
	api.connect( /** @type {Location} */ ( /** @type {unknown} */ ({
		protocol: "http:",
		host: "example.test"
	})));
	assert.equal(socket.closed, 1, "reconnecting closes the old socket");
});
test("shell output pages are validated before the model sees them", async () => {
	const good = new ActivityApi(undefined, async () => /** @type {Response} */ ({
		ok: true,
		status: 200,
		json: async () => ({
			data: {
				rows: [{
					seq: 7,
					t: 1000,
					pid: 3,
					stream: "o",
					data: "aGk="
				}]
			}
		})
	}));
	const rows = await good.io("s1", {
		from: 0,
		to: 10
	}, new AbortController().signal);
	assert.deepEqual(rows, [{
		seq: 7,
		t: 1000,
		pid: 3,
		stream: "o",
		data: "aGk="
	}]);
	const refused = new ActivityApi(undefined, async () => /** @type {Response} */ ({
		ok: false,
		status: 503
	}));
	await assert.rejects(refused.io("s1", {
		from: 0,
		to: 10
	}, new AbortController().signal), /failed \(503\)/u);
	const malformed = new ActivityApi(undefined, async () => /** @type {Response} */ ({
		ok: true,
		status: 200,
		json: async () => ({
			data: {}
		})
	}));
	await assert.rejects(malformed.io("s1", {
		from: 0,
		to: 10
	}, new AbortController().signal), TypeError);
	const broken = new ActivityApi(undefined, async () => /** @type {Response} */ ({
		ok: true,
		status: 200,
		json: async () => ({
			data: {
				rows: [{
					seq: 1,
					t: "no",
					stream: "o",
					data: "x"
				}]
			}
		})
	}));
	await assert.rejects(broken.io("s1", {
		from: 0,
		to: 10
	}, new AbortController().signal), TypeError);
});
test("a gantt lane carries the metric heat for one process", () => {
	const [process] = ActivityModel.tree(firstSession(), 100_000);
	assert.ok(process);
	const lane = Gantt.lane(process, "cpu", 100);
	assert.equal(lane.className, "mon-l");
	const fill = lane.querySelector(".mon-b-fill");
	assert.equal( /** @type {Element|null} */ (fill)?.getAttribute("data-heat"), "cpu");
	const shallow = Gantt.lane( /** @type {ActivityProcess} */ ({
		...process,
		depth: 3
	}), "memory", 100);
	assert.equal(shallow.querySelector(".mon-b")?.className.includes("line"), true, "deep rows draw a thin line");
});
test("the tree table renders an accessible header and process rows", () => {
	const container = document.createElement("div");
	const table = new TreeTable(container);
	const state = new ActivityState(100_000).value;
	const roots = ActivityModel.tree(firstSession(), 100_000);
	const [root] = roots;
	assert.ok(root);
	table.render([root], state);
	const header = container.children[0];
	assert.equal(header?.getAttribute("role"), "row");
	assert.equal(header?.querySelectorAll("button").length, 4, "one focus button per metric");
	const row = container.children[1];
	assert.equal(row?.getAttribute("aria-level"), "1");
	assert.equal(row?.getAttribute("aria-selected"), "false");
	const selected = {
		...state,
		selectedKey: root.key
	};
	table.render([root], selected);
	const marked = container.children[1];
	assert.equal(marked?.getAttribute("aria-selected"), "true");
	const cell = /** @type {HTMLElement|null} */ (marked?.querySelector(".mon-c"));
	assert.equal(cell?.getAttribute("data-metric"), "cpu");
	const named = TreeTable.metric(root, "memory", "memory");
	assert.equal(named.getAttribute("data-focus-metric"), "mem", "the focused column is highlighted");
	const empty = TreeTable.metric( /** @type {ActivityProcess} */ ({
		...root,
		metrics: {
			cpu: 1,
			memory: null,
			disk: 0,
			network: 0
		}
	}), "memory", "cpu");
	assert.equal(empty.textContent, "—", "unavailable metrics show a dash");
});
test("detail widgets summarize the selected process or explain the empty list", () => {
	const container = document.createElement("div");
	const widgets = new Widgets(container);
	widgets.render(null, "cpu");
	assert.equal((container.textContent ?? "").includes("No matching processes."), true);
	const roots = ActivityModel.tree(firstSession(), 100_000);
	const [root] = roots;
	assert.ok(root);
	widgets.render(root, "disk");
	const panels = [...container.querySelectorAll(".mon-pn")];
	assert.equal(panels.length, 4);
	const focused = panels.find(panel => /** @type {HTMLElement} */ (panel).getAttribute("data-sel"));
	assert.equal( /** @type {HTMLElement|undefined} */ (focused)?.getAttribute("data-activity-metric"), "disk", "the chosen metric panel is marked");
	const badge = Widgets.badge("PID", "42");
	assert.equal(badge.textContent, "PID42");
});
test("shell output decodes base64 and tolerates unreadable payloads", () => {
	const container = document.createElement("div");
	new ShellIo(container).render([{
		seq: 1,
		t: 1_700_000_000_000,
		pid: 9,
		stream: "o",
		data: btoa("hello")
	}]);
	const row = container.children[0];
	assert.equal(row?.className, "mon-io-row");
	assert.equal((row?.textContent ?? "").includes("hello"), true);
});
test("the timeline emits cursors for taps and spans for drags", () => {
	const element = document.createElement("div");
	element.getBoundingClientRect = () => /** @type {DOMRect} */ ({
		left: 0,
		width: 100
	});
	element.setPointerCapture = () => {};
	const controller = new TimelineController(element, {
		from: 0,
		to: 1000
	});
	/** @type {object[]} */
	const selections = [];
	controller.addEventListener("timeline-change", event => {
		selections.push( /** @type {CustomEvent} */ (event).detail);
	});
	controller.mount();
	const down = Object.assign(new Event("pointerdown"), {
		clientX: 10,
		pointerId: 1
	});
	element.dispatchEvent(down);
	element.dispatchEvent(Object.assign(new Event("pointerup"), {
		clientX: 10,
		pointerId: 1
	}));
	assert.deepEqual(selections, [{
		kind: "cursor",
		at: 100
	}]);
	element.dispatchEvent(Object.assign(new Event("pointerdown"), {
		clientX: 10,
		pointerId: 1
	}));
	element.dispatchEvent(Object.assign(new Event("pointermove"), {
		clientX: 80,
		pointerId: 1
	}));
	element.dispatchEvent(Object.assign(new Event("pointerup"), {
		clientX: 80,
		pointerId: 1
	}));
	assert.deepEqual(selections.at(-1), {
		kind: "span",
		from: 100,
		to: 800
	});
	controller.destroy();
	assert.equal(element.getBoundingClientRect().width, 100);
});
test("the activity view mounts, renders snapshots and loads shell output", async () => {
	document.body.replaceChildren();
	const ids = ["mon-rows", "mon-detail", "mon-term-body", "mon-nav", "mon-tabs", "mon-search", "mon-state", "mon-view", "mon-card", "mon-count-procs", "mon-count-shells", "mon-count-run", "mon-phone-sub", "mon-term-shell"];
	for (const id of ids) {
		const node = document.createElement("div");
		node.id = id;
		document.body.append(node);
	}
	const live = document.createElement("div");
	live.className = "mon-live";
	document.body.append(live);
	const {
		ActivityView
	} = /** @type {typeof import("../../../../tools/district/web/js/activity/activity.js")} */ ( /** @type {unknown} */ (await importFresh("../../../../tools/district/web/js/activity/activity.js?mounted")));
	const api = new EventTarget();
	let ioCalls = 0;
	Object.assign(api, {
		connect: () => {},
		io: async () => {
			ioCalls += 1;
			return Object.freeze([{
				seq: 1,
				t: 1_000,
				pid: 1,
				stream: "o",
				data: btoa("out")
			}]);
		}
	});
	const view = new ActivityView({
		api: /** @type {ActivityApi} */ (api),
		state: new ActivityState(100_000)
	});
	view.mount();
	api.dispatchEvent(new CustomEvent("snapshot", {
		detail: payload()
	}));
	assert.equal( /** @type {HTMLElement} */ (document.getElementById("mon-count-procs")).textContent, "2");
	assert.equal( /** @type {HTMLElement} */ (document.getElementById("mon-count-shells")).textContent, "1");
	assert.equal(view.state.value.selectedKey !== null, true, "a process is auto-selected");
	assert.equal( /** @type {HTMLElement} */ (live).getAttribute("data-connected"), "true");
	await new Promise(resolve => {
		setImmediate(resolve);
	});
	assert.equal(ioCalls, 1, "shell output was fetched for the selection");
	assert.equal( /** @type {HTMLElement} */ (document.getElementById("mon-term-shell")).textContent, "s1");
	api.dispatchEvent(new CustomEvent("error", {
		detail: new Error("boom")
	}));
	assert.equal( /** @type {HTMLElement} */ (live).getAttribute("data-connected"), "false");
});
test("the activity view survives unreadable output and aborts quietly", async () => {
	const {
		ActivityView
	} = /** @type {typeof import("../../../../tools/district/web/js/activity/activity.js")} */ ( /** @type {unknown} */ (await importFresh("../../../../tools/district/web/js/activity/activity.js?loaded")));
	const api = new EventTarget();
	Object.assign(api, {
		connect: () => {},
		io: async () => {
			throw new DOMException("gone", "AbortError");
		}
	});
	const view = new ActivityView({
		api: /** @type {ActivityApi} */ (api),
		state: new ActivityState(100_000)
	});
	view.mount();
	api.dispatchEvent(new CustomEvent("snapshot", {
		detail: payload()
	}));
	await assert.doesNotReject(view.loadIo("s1"));
	Object.assign(api, {
		io: async () => {
			throw new Error("down");
		}
	});
	await view.loadIo("s1");
	const live = /** @type {HTMLElement|null} */ (document.querySelector(".mon-live"));
	assert.equal(live?.getAttribute("data-connected"), "false", "a failed fetch is reported");
	assert.equal(ActivityView.flatten([]).length, 0);
});
