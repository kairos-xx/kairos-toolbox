import {ActivityApi} from "./api.js";
import {ActivityModel} from "./model.js";
import {ActivityState} from "./state.js";
import {TimelineController} from "./timeline.js";
import {TreeTable, metricKeys} from "./tree.js";
import {Widgets} from "./widgets.js";
import {ShellIo} from "./shellio.js";
import {Kit} from "../kit.js";
/** @typedef {import("./model.js").ActivityMetric} ActivityMetric */
/** @typedef {import("./model.js").ActivityPayload} ActivityPayload */
/** @typedef {import("./model.js").ActivityProcess} ActivityProcess */
/** Production Activity screen composed from shared model, state and transport APIs. */
class ActivityView {
	constructor({api = new ActivityApi(), state = new ActivityState()} = {}) {
		this.api = api;
		this.state = state;
		/** @type {ActivityPayload|null} */
		this.payload = null;
		/** @type {ActivityProcess[]} */
		this.processes = [];
		/** @type {TimelineController|null} */
		this.timeline = null;
		/** @type {TreeTable|null} */
		this.tree = null;
		/** @type {Widgets|null} */
		this.widgets = null;
		/** @type {ShellIo|null} */
		this.shellIo = null;
		/** @type {AbortController|null} */
		this.ioController = null;
		this.ioLoadedAt = 0;
	}
	/** @param {string} id @returns {HTMLElement} */
	static required = id => {
		const element = document.getElementById(id);
		if (!(element instanceof HTMLElement)) throw new Error(`Missing Activity element #${id}`);
		return element;
	};
	/** @param {string|null} value Candidate metric. @returns {value is ActivityMetric} */
	static isMetric = value => value !== null && metricKeys.includes(/** @type {ActivityMetric} */ (value));
	mount() {
		this.tree = new TreeTable(ActivityView.required("mon-rows"));
		this.widgets = new Widgets(ActivityView.required("mon-detail"));
		this.shellIo = new ShellIo(ActivityView.required("mon-term-body"));
		ActivityView.renderNavigation();
		this.state.fromUrl(new URLSearchParams(window.location.search));
		this.bindControls();
		this.state.addEventListener("change", () => {
			window.history.replaceState(null, "", `${window.location.pathname}?${this.state.toUrl()}`);
			this.render();
		});
		this.api.addEventListener("snapshot", event => {
			if (!(event instanceof CustomEvent)) return;
			this.payload = /** @type {ActivityPayload} */ (event.detail);
			this.rebuildModel();
			this.render();
		});
		this.api.addEventListener("offline", () => ActivityView.setConnection("Offline", false));
		this.api.addEventListener("error", event => {
			const detail = event instanceof CustomEvent ? event.detail : null;
			ActivityView.setConnection(detail instanceof Error ? detail.message : "Invalid activity data", false);
		});
		this.api.connect();
		ActivityView.setConnection("Connecting", false);
	}
	/**
	 * Rebuild the process tree from the latest server snapshot.
	 */
	rebuildModel() {
		if (this.payload === null) return;
		const now = Date.now();
		this.processes = this.payload.sessions.flatMap(session => ActivityModel.tree(session, now));
		if (this.state.value.selectedKey === null) {
			const flat = ActivityView.flatten(this.processes);
			const first = flat.find(process => process.sessionId === this.state.value.session) ?? flat[0];
			if (first !== undefined) this.state.update({selectedKey: first.key});
		}
		ActivityView.setConnection(`Live · sampling ${Math.max(1, Math.round(this.payload.sampleMs / 1000))}s`, true);
	}
	/**
	 * Flatten a process tree into depth-first row order.
	 * @param {readonly ActivityProcess[]} roots Root process rows.
	 * @returns {ActivityProcess[]} Depth-first flattened rows.
	 */
	static flatten = roots => roots.flatMap(row => [row, ...ActivityView.flatten(row.children)]);
	/**
	 * Update the live-connection indicator.
	 * @param {string} label Status text to display.
	 * @param {boolean} connected Whether the transport is live.
	 */
	static setConnection = (label, connected) => {
		const target = document.querySelector(".mon-live");
		if (target instanceof HTMLElement) {
			target.replaceChildren(Kit.el("i", "mon-live-dot"), document.createTextNode(label));
			target.setAttribute("data-connected", String(connected));
		}
	};
	/**
	 * Render the navigation bar and mobile tab strip.
	 * @returns {void}
	 */
	static renderNavigation = () => {
		/** @type {readonly (readonly [string, string])[]} */
		const destinations = [["Home", "/"], ["Shells", "/#/sessions"], ["Activity", "/activity"], ["Hooks", "/#/hooks"], ["Shares", "/#/shares"], ["Devices", "/#/devices"]];
		const nav = ActivityView.required("mon-nav");
		const brand = Kit.link("District", "/", "mon-brand");
		nav.replaceChildren(brand, ...destinations.map(([label, href]) => {
			const link = Kit.link(label, href, `mon-nav-item${label === "Activity" ? " on" : ""}`);
			if (label === "Activity") link.setAttribute("aria-current", "page");
			return link;
		}));
		const tabs = ActivityView.required("mon-tabs");
		tabs.replaceChildren(...destinations.slice(0, 4).map(([label, href]) => Kit.link(label, href, `mon-tab-item${label === "Activity" ? " on" : ""}`)), Kit.link("More", "/", "mon-tab-item"));
};
	/**
	 * Bind search, filter, view and timeline controls to state updates.
	 */
	bindControls() {
		const search = /** @type {HTMLInputElement} */ (ActivityView.required("mon-search"));
		search.addEventListener("input", () => this.state.update({query: search.value}));
		ActivityView.required("mon-state").addEventListener("click", event => {
			const button = event.target instanceof Element ? event.target.closest("button[data-state]") : null;
			const value = button?.getAttribute("data-state");
			if (value !== null && value !== undefined) this.state.update({status: value === "run" ? "running" : value === "exit" ? "exited" : "all"});
		});
		ActivityView.required("mon-view").addEventListener("click", event => {
			const button = event.target instanceof Element ? event.target.closest("button[data-view]") : null;
			const value = button?.getAttribute("data-view");
			if (value === "panels" || value === "overlay") this.state.update({detail: value});
		});
		const card = ActivityView.required("mon-card");
		this.timeline = new TimelineController(card, this.state.value.window);
		this.timeline.addEventListener("timeline-change", event => {
			if (event instanceof CustomEvent) this.state.update({timeline: event.detail});
		});
		this.timeline.mount();
		ActivityView.required("mon-rows").addEventListener("click", event => {
			const row = event.target instanceof Element ? event.target.closest("[data-process-key]") : null;
			const key = row?.getAttribute("data-process-key");
			if (key !== null && key !== undefined) this.state.update({selectedKey: key});
			const metric = event.target instanceof Element ? event.target.closest("[data-activity-metric]")?.getAttribute("data-activity-metric") ?? null : null;
			if (ActivityView.isMetric(metric)) this.state.update({metric});
		});
	}
	render() {
		if (this.payload === null) return;
		const flat = ActivityView.flatten(this.processes);
		const query = this.state.value.query.trim().toLowerCase();
		const visible = flat.filter(process => (this.state.value.status === "all" || process.state === this.state.value.status) && (query === "" || `${process.name} ${process.command} ${process.pid}`.toLowerCase().includes(query)));
		ActivityView.required("mon-count-procs").textContent = String(flat.length);
		ActivityView.required("mon-count-shells").textContent = String(this.payload.sessions.length);
		ActivityView.required("mon-count-run").textContent = String(flat.filter(process => process.state === "running").length);
		this.renderRows(visible);
		this.renderDetail(flat.find(process => process.key === this.state.value.selectedKey) ?? visible[0] ?? null);
		ActivityView.required("mon-phone-sub").textContent = `${this.payload.sessions.length} shells · ${flat.length} processes`;
	}
	/**
	 * Render the visible process rows into the treegrid.
	 * @param {ActivityProcess[]} rows Processes matching the current filters.
	 */
	renderRows(rows) {
		this.tree?.render(rows, this.state.value);
	}
	/**
	 * Render the selected process detail widgets and shell output.
	 * @param {ActivityProcess|null} process Selected process, or null when empty.
	 */
	renderDetail(process) {
		this.widgets?.render(process, this.state.value.metric);
		if (process !== null && Date.now() - this.ioLoadedAt >= 2_000) this.loadIo(process.sessionId).catch(error => ActivityView.setConnection(error instanceof Error ? error.message : "Shell I/O unavailable", false));
	}
	/**
	 * Load timestamped shell output for the selected session.
	 * @param {string} sessionId Session whose output to fetch.
	 * @returns {Promise<void>} Resolves when the output is rendered.
	 */
	async loadIo(sessionId) {
		this.ioController?.abort();
		this.ioController = new AbortController();
		this.ioLoadedAt = Date.now();
		try {
			const rows = await this.api.io(sessionId, this.state.value.window, this.ioController.signal);
			this.shellIo?.render(rows);
			ActivityView.required("mon-term-shell").textContent = sessionId;
		} catch (error) {
			if (error instanceof DOMException && error.name === "AbortError") return;
			ActivityView.setConnection(error instanceof Error ? error.message : "Shell I/O unavailable", false);
		}
	}
}
new ActivityView().mount();
export {ActivityView};
