/** Browserless behavioral and security tests for the operator dashboard. */
import {
	strict as assert
} from "node:assert";
import {
	readFileSync
} from "node:fs";
import {
	join
} from "node:path";
import {
	test
} from "node:test";
import {
	setImmediate
} from "node:timers";
import {
	runInNewContext
} from "node:vm";
/** @type {string} */
const script = join(import.meta.dirname, "../../../../../tools/charter/multitunnel/web/code.js");
/** Represent the subset of the DOM used by the dashboard. */
class Element {
	/** Create a fake DOM element with registered event listeners. */
	constructor() {
		/** @type {Record<string, (event: {preventDefault: () => void}) => void | Promise<void>>} */
		this.events = {};
		/** @type {string} */
		this.textContent = "";
		/** @type {string} */
		this.className = "";
		/** @type {{tab: string}} */
		this.dataset = {
			tab: ""
		};
		/** @type {string} */
		this.value = "";
	}
	/**
	 * Read the supported test attribute.
	 * @param {string} name - Attribute name.
	 * @returns {string | null} Attribute value or null.
	 */
	getAttribute = name => name === "data-tab" ? this.dataset.tab : null;
	/**
	 * Register a dashboard event handler.
	 * @param {string} name - Event name.
	 * @param {(event: {preventDefault: () => void}) => void | Promise<void>} handler - Event callback.
	 */
	addEventListener = (name, handler) => {
		this.events[name] = handler;
	};
	/**
	 * Dispatch an event to the registered handler.
	 * @param {string} name - Event name.
	 * @returns {Promise<void>} Callback completion.
	 * @throws {Error} When an event is not registered.
	 */
	async dispatch(name) {
		const handler = this.events[name];
		if (!handler) throw new Error(`Unregistered dashboard event: ${name}`);
		await handler({
			preventDefault: () => undefined
		});
	}
}
/** @typedef {{ok:boolean, status:number, text:()=>Promise<string>, json:()=>Promise<unknown>}} Reply */
/**
 * @typedef {{auth:Element,message:Element,results:Element,token:Element,signout:Element,"section-title":Element,refresh:Element,command:Element,operation:Element,machine:Element,service:Element}} DashboardElements
 */
/**
 * Start the dashboard using a deterministic DOM and injectable responses.
 * @param {(path:string, init:RequestInit)=>Promise<Reply>} fetcher - Local fetch implementation.
 * @param {string} [missingId] - Simulate a missing required DOM element.
 * @returns {{elements:DashboardElements, tab:Element, calls:Array<{path:string,init:RequestInit}>}} Fixture state.
 */
const setup = (fetcher, missingId = "") => {
	const elements = {
		auth: new Element(),
		message: new Element(),
		results: new Element(),
		token: new Element(),
		signout: new Element(),
		"section-title": new Element(),
		refresh: new Element(),
		command: new Element(),
		operation: new Element(),
		machine: new Element(),
		service: new Element(),
	};
	const tab = new Element();
	tab.dataset.tab = "events";
	tab.textContent = "Events";
	/** @type {Array<{path:string,init:RequestInit}>} */
	const calls = [];
	const context = {
		document: {
			getElementById: ( /** @type {string} */ id) => id === missingId ? null : /** @type {Record<string,Element>} */ (elements)[id] ?? null,
			querySelectorAll: () => [tab],
		},
		HTMLElement: Element,
		HTMLInputElement: Element,
		HTMLSelectElement: Element,
		Headers,
		fetch: async ( /** @type {string} */ path, /** @type {RequestInit} */ init) => {
			calls.push({
				path,
				init
			});
			return fetcher(path, init);
		},
	};
	runInNewContext(readFileSync(script, "utf8"), context, {
		filename: script
	});
	return {
		elements,
		tab,
		calls
	};
};
/**
 * Build a deterministic HTTP-like reply.
 * @param {unknown} data - Structured response content.
 * @param {number} [status] - Response status code.
 * @returns {Reply} A serializable response stub.
 */
const reply = (data, status = 200) => ({
	ok: status < 400,
	status,
	text: async () => JSON.stringify(data),
	json: async () => data,
});
/**
 * Flush pending microtasks and I/O callbacks.
 * @returns {Promise<void>} Awaitable completion.
 */
const settle = async () => {
	await new Promise(resolve => {
		setImmediate(resolve);
	});
};
/**
 * Read a request from the captured call list, rejecting an absent entry.
 * @param {Array<{path:string,init:RequestInit}>} calls - Captured requests.
 * @param {number} index - Zero-based call position.
 * @returns {{path:string,init:RequestInit}} Existing request.
 * @throws {Error} When the requested call was not captured.
 */
const callAt = (calls, index) => {
	const call = calls[index];
	if (!call) throw new Error(`Missing captured request ${index}`);
	return call;
};
/**
 * Extract a JSON request body only when it is text.
 * @param {{path:string,init:RequestInit}} call - Captured request.
 * @returns {string} JSON source text.
 * @throws {TypeError} When the request body is not text.
 */
const requestBody = call => {
	if (typeof call.init.body !== "string") throw new TypeError("Expected a JSON request body");
	return call.init.body;
};
test("authentication sends the bearer token without exposing it in the page", async () => {
	const state = setup(async () => reply({
		machines: []
	}));
	state.elements.token.value = "test-token";
	await state.elements.auth.dispatch("submit");
	await settle();
	assert.equal(state.elements.token.value, "");
	assert.equal(callAt(state.calls, 0).path, "/v2/machines");
	assert.equal(new Headers(callAt(state.calls, 0).init.headers).get("authorization"), "Bearer test-token");
	assert.equal(state.elements.message.textContent, "Connected");
	assert.match(state.elements.results.textContent, /machines/);
});
test("unauthenticated refresh cannot submit a request", async () => {
	const state = setup(async () => reply({}));
	await state.elements.refresh.dispatch("click");
	await settle();
	assert.equal(state.calls.length, 0);
	assert.equal(state.elements.message.textContent, "Authenticate first");
	assert.equal(state.elements.message.className, "error");
});
test("event cursors advance monotonically and reset on signout", async () => {
	const state = setup(async path => reply(path.startsWith("/v2/events") ? {
		events: [{
			id: 4
		}]
	} : {}));
	state.elements.token.value = "t";
	await state.elements.auth.dispatch("submit");
	await settle();
	await state.tab.dispatch("click");
	await settle();
	await state.elements.refresh.dispatch("click");
	await settle();
	assert.deepEqual(state.calls.map(call => call.path), ["/v2/machines", "/v2/events?after=0", "/v2/events?after=4"]);
	await state.elements.signout.dispatch("click");
	assert.equal(state.elements.results.textContent, "Signed out");
	assert.equal(state.elements.message.textContent, "Token discarded");
});
test("pending responses cannot restore authenticated data after signout", async () => {
	/** @type {((value:Reply)=>void) | undefined} */
	let release;
	const state = setup(async () => new Promise(resolve => {
		release = resolve;
	}));
	state.elements.token.value = "t";
	await state.elements.auth.dispatch("submit");
	await settle();
	await state.elements.signout.dispatch("click");
	if (!release) throw new Error("Expected pending response resolver");
	release(reply({
		secret: "forbidden"
	}));
	await settle();
	assert.equal(state.elements.results.textContent, "Signed out");
});
test("commands use POST and safely report HTTP failures", async () => {
	const state = setup(async path => reply(path === "/v2/commands" ? {
		detail: "forbidden"
	} : {}, path === "/v2/commands" ? 403 : 200));
	state.elements.token.value = "t";
	await state.elements.auth.dispatch("submit");
	await settle();
	state.elements.operation.value = "restart";
	state.elements.machine.value = "machine-a";
	state.elements.service.value = "api";
	await state.elements.command.dispatch("submit");
	assert.equal(callAt(state.calls, 1).path, "/v2/commands");
	assert.equal(callAt(state.calls, 1).init.method, "POST");
	assert.deepEqual(JSON.parse(requestBody(callAt(state.calls, 1))), {
		machine: "machine-a",
		action: "restart",
		service: "api"
	});
	assert.match(state.elements.message.textContent, /HTTP 403/);
});
test("non-restart commands omit service names", async () => {
	const state = setup(async () => reply({
		queued: true
	}));
	state.elements.token.value = "t";
	await state.elements.auth.dispatch("submit");
	await settle();
	state.elements.operation.value = "status";
	await state.elements.command.dispatch("submit");
	assert.equal(JSON.parse(requestBody(callAt(state.calls, 1))).service, "");
	assert.match(state.elements.message.textContent, /Queued command/);
});
test("missing required elements fail closed before authentication", () => {
	assert.throws(() => setup(async () => reply({}), "auth"), /Missing dashboard element: auth/);
});
test("invalid navigation tabs never trigger a request", async () => {
	const state = setup(async () => reply({}));
	state.tab.dataset.tab = "../commands";
	await state.tab.dispatch("click");
	await settle();
	assert.equal(state.calls.length, 0);
});
