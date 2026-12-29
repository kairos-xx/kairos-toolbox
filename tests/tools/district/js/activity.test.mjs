import assert from "node:assert/strict";
import test from "node:test";
import {
	HeatScale
} from "../../../../tools/district/web/js/activity/heat.js";
import {
	ActivityModel
} from "../../../../tools/district/web/js/activity/model.js";
import {
	ActivityState
} from "../../../../tools/district/web/js/activity/state.js";
import {
	OverlayChart
} from "../../../../tools/district/web/js/activity/overlay.js";
test("heat scale clamps values to eight levels", () => {
	assert.equal(HeatScale.level(null, 10), 0);
	assert.equal(HeatScale.level(5, 10), 4);
	assert.equal(HeatScale.level(100, 10), 7);
});
test("activity model rejects malformed boundary data", () => {
	assert.throws(() => ActivityModel.payload({
		server: {
			sampleMs: 2_000
		},
		sessions: "bad"
	}), /sessions must be a list/);
});
test("overlay uses one normalized baseline", () => {
	assert.equal(OverlayChart.path([{
		t: 1,
		min: 2,
		max: 2
	}, {
		t: 2,
		min: 4,
		max: 4
	}]), "M0,50 L1,0");
});
test("canonical metrics parameters restore a session and time span", () => {
	const state = new ActivityState(10_000);
	state.fromUrl(new URLSearchParams("session=abc123&from=1000&to=5000&metric=cpu"));
	assert.equal(state.value.session, "abc123");
	assert.deepEqual(state.value.window, {
		from: 1000,
		to: 5000,
		live: false
	});
	assert.deepEqual(state.value.timeline, {
		kind: "span",
		from: 1000,
		to: 5000
	});
	assert.match(state.toUrl().toString(), /session=abc123/u);
});
test("activity model rejects non-records and non-finite fields", () => {
	assert.throws(() => ActivityModel.record(null), TypeError);
	assert.throws(() => ActivityModel.record("x"), TypeError);
	assert.throws(() => ActivityModel.record([]), TypeError);
	assert.throws(() => ActivityModel.string(7, "f"), /f must be text/u);
	assert.throws(() => ActivityModel.number("x", "f"), /f must be a finite number/u);
	assert.throws(() => ActivityModel.number(Number.NaN, "f"), TypeError);
	assert.equal(ActivityModel.string("ok", "f"), "ok");
	assert.equal(ActivityModel.number(2.5, "f"), 2.5);
	assert.deepEqual(ActivityModel.ports("nope"), []);
	assert.deepEqual(ActivityModel.ports([1, "x", 2.5, 3]), [1, 3], "only integer ports are kept");
});
test("activity model applies defaults to sparse process and session rows", () => {
	const process = ActivityModel.process({
		pid: 5,
		name: "p"
	});
	assert.equal(process.parentPid, null);
	assert.equal(process.command, "");
	assert.equal(process.cpuPercent, 0);
	assert.deepEqual(process.ports, []);
	const session = ActivityModel.session({
		id: "s1"
	});
	assert.equal(session.agent, "");
	assert.equal(session.state, "UNKNOWN");
	assert.equal(session.networkBytesSupported, false);
	assert.deepEqual(session.processes, []);
	assert.throws(() => ActivityModel.payload({
		server: "x",
		sessions: []
	}), TypeError);
});
test("activity tree nests children, isolates orphans and reports network support", () => {
	const session = ActivityModel.session({
		id: "s1",
		ageSeconds: 10,
		networkBytesSupported: true,
		processes: [{
			pid: 1,
			parentPid: null,
			name: "root",
			command: "r",
			cpuPercent: 1,
			rssBytes: 2,
			readBytes: 3,
			writeBytes: 4,
			ports: [80]
		}, {
			pid: 2,
			parentPid: 1,
			name: "child",
			command: "c"
		}, {
			pid: 3,
			parentPid: 99,
			name: "orphan",
			command: "o"
		}]
	});
	const roots = ActivityModel.tree(session, 100_000);
	assert.equal(roots.length, 2, "the orphan joins the roots");
	const [root, orphan] = roots;
	assert.ok(root);
	assert.ok(orphan);
	const [child] = root.children;
	assert.ok(child);
	assert.equal(root.children.length, 1);
	assert.equal(child.parentKey, root.key);
	assert.equal(orphan.parentPid, 99, "an orphan keeps its missing parent id");
	assert.equal(root.metrics.network, 0, "supported networks report a zero baseline");
	assert.equal(root.metrics.disk, 7);
	assert.equal(root.startedAt, 90_000);
	const cycled = ActivityModel.session({
		id: "s2",
		processes: [{
			pid: 1,
			parentPid: 2,
			name: "one",
			command: "o"
		}, {
			pid: 2,
			parentPid: 1,
			name: "two",
			command: "t"
		}]
	});
	const roots2 = ActivityModel.tree(cycled, 0);
	assert.deepEqual(roots2, [], "a parentless cycle produces no root rows");
});
