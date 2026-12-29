"use strict";
import test from "node:test";
import assert from "node:assert/strict";
import {
	install,
	byIdMap,
	makeEl
} from "./dom-harness.mjs";
install();
const {
	MonitorApp,
	MonitorData,
	MonitorIcons
} = await import("../../../../frontend/monitor/web/js/monitor.js");
test("esc escapes HTML metacharacters", () => {
	assert.equal(MonitorApp.esc('<a & "b">'), '&lt;a &amp; "b"&gt;');
	assert.equal(MonitorApp.esc(42), "42");
});
test("clamp bounds values", () => {
	assert.equal(MonitorApp.clamp(5, 0, 3), 3);
	assert.equal(MonitorApp.clamp(-1, 0, 3), 0);
	assert.equal(MonitorApp.clamp(2, 0, 3), 2);
});
test("formatAnsiLine escapes then annotates tokens", () => {
	const out = MonitorApp.formatAnsiLine("$ ls\nerror! [ok]");
	assert.ok(out.includes("mon-ansi-token"));
	assert.ok(!out.includes("<script"));
});
test("icon helpers emit svg markup", () => {
	assert.ok(MonitorIcons.metric("cpu", "x").includes("mon-ic-cpu"));
	assert.ok(MonitorIcons.nav("missing", "x").includes("svg"));
	assert.ok(MonitorIcons.sortArrow(true, 1).includes("svg"));
	assert.ok(MonitorIcons.marker("y").includes("mon-mk-svg"));
});
test("static tables expose the expected keys", () => {
	assert.deepEqual(Object.keys(MonitorData.titles), ["cpu", "mem", "dsk", "net"]);
	assert.deepEqual(Object.keys(MonitorData.dropdowns), ["cpu", "mem", "dsk", "net"]);
	for (const k of ["cpuT", "mem", "ioR", "netI"]) assert.ok(Object.hasOwn(MonitorData.paths, k));
	assert.ok(MonitorData.widgetLevels.cpu.length > 0);
	assert.ok(MonitorData.overlayLevels.length > 0);
});
test("mount + interactions cover render paths", () => {
	const app = new MonitorApp();
	assert.doesNotThrow(() => app.mount());
	app.syncLayoutGeometry();
	for (const m of /** @type {const} */ (["cpu", "mem", "dsk", "net"])) {
		app.metric = m;
		app.view = "overlay";
		app.mount();
	}
	for (const f of /** @type {const} */ (["all", "run", "exit"])) {
		app.filter = f;
		app.mount();
	}
	for (const tab of /** @type {const} */ (["io", "files", "conn", "env"])) {
		app.termTab = tab;
		app.mount();
	}
	app.renderAll();
	app.renderPhone();
	app.renderTerm();
	app.bindTimelineGestures();
	app.bindEvents();
	app.setTimeline({
		kind: "cursor",
		at: 50
	});
	app.setTimeline({
		kind: "span",
		from: 20,
		to: 80
	});
	app.setZoom(2, 100);
	app.setZoom(1, 0);
	const cell = makeEl();
	Reflect.set(cell, "dataset", {
		"data-col": "0",
		"data-metric": "cpu",
		"data-id": "p1"
	});
	Reflect.set(cell, "closest", /** @param {string} sel */ sel => (sel.includes("data-col") ? cell : makeEl()));
	const row = makeEl();
	Reflect.set(row, "dataset", {
		"data-id": "p1"
	});
	const richTarget = makeEl();
	Reflect.set(richTarget, "closest", /** @param {string} sel */ sel => {
		if (sel.includes("data-col")) return cell;
		if (sel.includes("data-id")) return row;
		return makeEl();
	});
	for (const el of byIdMap.values())
		for (const t of Object.keys(el.listeners)) el.dispatch(t, {
			clientX: 50,
			clientY: 10,
			target: richTarget,
			key: "Escape",
			wheelDeltaY: -120,
			deltaY: -120,
			ctrlKey: true
		});
});
