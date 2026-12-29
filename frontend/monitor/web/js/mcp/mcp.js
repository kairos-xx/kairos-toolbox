/**
 * The MCP dashboard page: polls the statistics endpoint while the tab is
 * visible and renders what comes back. A failed refresh keeps the figures
 * already on screen and says so, instead of blanking the page.
 */
import {
	McpModel
} from "./model.js";
import {InspectorSheet} from "../inspector-sheet.js";
import {EntityLinks} from "../entity-links.js";
import {ObservationMetrics} from "../metrics.js";
import {MetricsPanel} from "../metrics-panel.js";
import {HistoryTimeline} from "../timeline.js";
import {HistorySelection} from "../selection.js";
import {MonitorFonts} from "../fonts.js";
import {MetadataInspector} from "../metadata.js";

/** Drives the MCP dashboard document. */
class McpPage {
	/** Metadata grouped by the question it answers. @type {[string,string[]][]} */
	static groups = [
		["Overview", ["seconds", "client", "transport", "timestamp", "server", "outcome"]],
		["Request", ["timestamp", "server", "method", "tool", "request_id", "trace_id", "arguments", "arguments_bytes", "request_bytes", "target", "command", "command_digest"]],
		["Response", ["outcome", "code", "seconds", "response_bytes", "detail"]],
		["Origin", ["client", "session", "transport", "origin_kind", "peer", "forwarded_for", "user_agent"]],
		["Process", ["pid", "ppid", "cpu_seconds", "children_cpu_seconds", "rss_bytes"]]
	];
	/** Human-readable names for retained fields. */
	static labels = {
		timestamp: "Recorded at", server: "Server", method: "Method", tool: "Tool",
		request_id: "Request ID", trace_id: "Trace ID", arguments: "Argument names",
		arguments_bytes: "Argument size", request_bytes: "Request size",
		target: "Target", command: "Redacted preview", command_digest: "Command digest",
		outcome: "Outcome", code: "Protocol code", seconds: "Duration",
		response_bytes: "Response size", detail: "Error detail", client: "Client",
		session: "Conversation", transport: "Transport", origin_kind: "Origin",
		peer: "Peer", forwarded_for: "Forwarded address (unverified)", user_agent: "User agent",
		pid: "Process ID", ppid: "Parent process ID", cpu_seconds: "Processor time",
		children_cpu_seconds: "Child processor time (approximate)", rss_bytes: "Resident memory"
	};

	/** Milliseconds between two refreshes while the tab is visible. */
	static interval = 5000;
	/** Where the statistics are served. */
	static endpoint = "/api/mcp/stats";
	/**
	 * @param {Document} doc The page to drive.
	 * @param {typeof fetch} fetcher How to send a request; injected so tests need no network.
	 * @param {typeof setTimeout} later How to schedule the next refresh.
	 */
	constructor(doc, fetcher = fetch.bind(globalThis), later = setTimeout) {
		this.doc = doc;
		this.fetcher = fetcher;
		this.later = later;
		this.scope = "all";
		this.timer = 0;
		this.searchTimer = 0;
		this.shown = false;
		this.filters = new URLSearchParams();
		this.generation = 0;
		this.paused = false;
		this.activeView = "history";
		this.links = new EntityLinks();
		this.lastEmpty = true;
		this.sheet = new InspectorSheet(doc, {dialog: "monitor-detail-sheet", content: "monitor-sheet-content", slot: "mcp-inspector-slot", host: "mcp-inspector"});
		this.selection = new HistorySelection();
		this.inspector = new MetadataInspector(doc, {host: "mcp-inspector", titleId: "mcp-inspector-title", groups: McpPage.groups, labels: McpPage.labels, notice: "Request and response bodies are not stored.", emptyMessage: "Select a call to inspect its request, result and origin.", format: McpModel.field, link: (key,value) => this.links.field(key,value)});
	}
	/**
	 * Find an element the document must contain.
	 * @param {string} id Element id.
	 * @returns {HTMLElement} The element.
	 * @throws {Error} When the document lacks it.
	 */
	element(id) {
		const found = this.doc.getElementById(id);
		if (!found) throw new Error(`missing #${id}`);
		return found;
	}
	/**
	 * Say how the last refresh went.
	 * @param {string} text What to show.
	 * @param {"live"|"stale"} state Whether the figures on screen are current.
	 */
	say(text, state) {
		const status = this.element("mcp-status");
		status.textContent = text;
		status.setAttribute("data-state", state);
		status.setAttribute("aria-live", state === "stale" ? "polite" : "off");
		const live = this.doc.getElementById("mcp-live");
		if (live) {
			live.textContent = state === "stale" ? "Stale" : this.paused ? "Paused" : "Live";
			live.setAttribute("data-state", state);
		}
	}
	/**
	 * Build a table cell.
	 * @param {string} text Cell text.
	 * @param {string} kind Alignment class.
	 * @returns {HTMLTableCellElement} The cell.
	 */
	cell(text, kind) {
		const cell = this.doc.createElement("td");
		cell.className = kind;
		cell.textContent = text;
		return cell;
	}
	/**
	 * Render the tools table.
	 * @param {import("./model.js").ToolRow[]} tools Rows to show.
	 * @returns {void}
	 */
	renderTools(tools) {
		this.element("mcp-tools").replaceChildren(...tools.map(tool => {
			const row = this.doc.createElement("tr");
			row.append(
				this.cell(tool.name, "mcp-text"),
				this.cell(String(tool.calls), "mcp-number"),
				this.cell(String(tool.errors), "mcp-number"),
				this.cell(tool.p50, "mcp-number"),
				this.cell(tool.p95, "mcp-number"),
				this.cell(tool.p99, "mcp-number")
			);
			return row;
		}));
	}
	/**
	 * Summarize the loaded history without mixing it with lifetime counters.
	 * @param {import("./model.js").CallRow[]} calls Loaded call records.
	 * @returns {void} Updates the optional analytics region.
	 */
	renderMetrics(calls) {
		const host = this.doc.getElementById("mcp-metrics-content");
		if (!host || this.doc.activeElement?.closest("#mcp-metrics-content")) return;
		const records = calls.map(call => {
			const {tool, client, transport, seconds} = call.metadata;
			return {dimensions: {tool: typeof tool === "string" ? tool : "", client: typeof client === "string" ? client : "", outcome: call.outcome, transport: typeof transport === "string" ? transport : ""}, seconds, failed: call.outcome === "ok" ? false : ["tool_error", "rpc_error"].includes(call.outcome) ? true : undefined};
		});
		const stats = ObservationMetrics.summary(records);
		/** @param {number|null} value Measured seconds. @returns {string} Duration label. */
		const duration = value => value === null ? "Not measured" : McpModel.duration(value);
		const panel = new MetricsPanel(this.doc, host);
		panel.summary([["Loaded calls", String(stats.count)], ["Success rate", stats.successRate === null ? "Not classified" : `${(stats.successRate * 100).toFixed(1)}%`], ["Errors", String(stats.errors)], ["Median", duration(stats.p50)], ["p95", duration(stats.p95)], ["p99", duration(stats.p99)]]);
		host.append(panel.node("p", `${stats.measured} duration measurements · ${stats.classified} classified outcomes. Percentiles use nearest rank over loaded calls only.`, "monitor-note"));
		const grid = panel.node("div", "", "monitor-breakdown-grid");
		host.append(grid);
		const breakdown = new MetricsPanel(this.doc, grid);
		/** @type {[string,string][]} */
		const dimensions = [["Tools", "tool"], ["Clients", "client"], ["Outcomes", "outcome"], ["Transports", "transport"]];
		for (const [title, field] of dimensions) breakdown.breakdown(title, records, field, ["tool", "client", "outcome"].includes(field) ? name => this.drill(field, name) : null);
		const distribution = panel.node("section", "", "monitor-breakdown");
		distribution.append(panel.node("h3", "Duration distribution"));
		const buckets = new MetricsPanel(this.doc, distribution);
		const values = panel.node("dl", "", "monitor-metric-summary");
		for (const bucket of ObservationMetrics.distribution(records)) {
			const pair = buckets.node("div", "");
			pair.append(buckets.node("dt", bucket.label), buckets.node("dd", String(bucket.count)));
			values.append(pair);
		}
		distribution.append(values);
		host.append(distribution);
	}
	/**
	 * Open matching history while preserving the other active constraints.
	 * @param {string} field Supported history filter.
	 * @param {string} value Recorded dimension value.
	 * @returns {void} Refreshes the history and its visible filter field.
	 */
	drill(field, value) {
		if (!["tool", "client", "outcome"].includes(field)) return;
		this.filters.set(field, value);
		const input = this.doc.querySelector(`#mcp-filters [name="${field}"]`);
		if (input instanceof HTMLInputElement || input instanceof HTMLSelectElement) input.value = value;
		this.chooseView("history");
		this.doc.getElementById("mcp-show-filters")?.focus();
		this.refresh().catch(() => undefined);
	}
	/**
	 * Render the recent calls table. The result is written as words and
	 * styled by a data attribute, so colour is never the only signal.
	 * @param {import("./model.js").CallRow[]} calls Rows to show.
	 * @returns {void}
	 */
	renderRecent(calls) {
		const selected = this.selection.reconcile(calls);
		this.inspector.render(selected ? {title: selected.call, metadata: selected.metadata} : null);
		this.element("mcp-recent").replaceChildren(...calls.map(call => {
			const row = this.doc.createElement("tr");
			row.setAttribute("data-call-key", call.key);
			row.setAttribute("data-selected", String(call.key === this.selection.key));
			const name = this.doc.createElement("td");
			name.className = "mcp-name";
			const open = this.doc.createElement("button");
			open.type = "button";
			open.className = "mcp-call-open";
			open.textContent = call.call;
			open.title = call.call;
			open.setAttribute("aria-label", `Inspect ${call.call} at ${call.time}`);
			open.setAttribute("aria-pressed", String(call.key === this.selection.key));
			open.addEventListener("click", () => {
				this.selection.choose(call.key);
				for (const item of this.doc.querySelectorAll(".mcp-call-open")) {
					item.setAttribute("aria-pressed", String(item === open));
					item.closest("tr")?.setAttribute("data-selected", String(item === open));
				}
				this.inspector.render({title: call.call, metadata: call.metadata});
				this.sheet.show();
			});
			name.append(open);
			const result = this.doc.createElement("td");
			result.className = "mcp-outcome";
			const badge = this.doc.createElement("span");
			badge.className = "monitor-result";
			badge.setAttribute("data-outcome", call.outcome);
			badge.textContent = call.label;
			result.append(badge);
			row.append(this.cell(call.time, "mcp-time"), name, result, this.cell(call.took, "mcp-duration"), this.cell(call.client, "mcp-client"));
			return row;
		}));
		const empty = this.doc.getElementById("mcp-no-matches");
		if (empty) empty.hidden = calls.length > 0;
	}
	/**
	 * Render selectable minute buckets without inventing missing history.
	 * @param {import("./model.js").CallRow[]} calls Available calls.
	 * @returns {void} Updates the available timeline element.
	 */
	renderTimeline(calls) {
		const timeline = this.doc.getElementById("mcp-timeline");
		if (!timeline) return;
		const capacity = Math.min(24, Math.max(1, Math.floor((timeline.clientWidth || 264) / 44)));
		const bins = HistoryTimeline.series(calls.map(call => call.timestamp), capacity);
		const maximum = Math.max(1, ...bins.map(bucket => bucket.count));
		const start = this.doc.getElementById("mcp-range-start");
		const end = this.doc.getElementById("mcp-range-end");
		if (start) start.textContent = bins[0] ? McpModel.clock(bins[0].since).slice(0, 5) : "—";
		const latest = bins.at(-1);
		if (end) end.textContent = latest ? McpModel.clock(latest.until).slice(0, 5) : "—";
		timeline.setAttribute("aria-label", "Loaded call activity; select a populated interval to filter");
		timeline.replaceChildren(...bins.map(bucket => {
			const button = this.doc.createElement("button");
			button.type = "button";
			button.className = "monitor-bin";
			button.disabled = bucket.count === 0;
			button.title = `${new Date(bucket.since).toLocaleString()} – ${McpModel.clock(bucket.until)}: ${bucket.count} loaded calls`;
			button.setAttribute("aria-label", button.title);
			button.setAttribute("aria-pressed", String(this.filters.get("until") === bucket.until));
			button.style.setProperty("--dynamic-monitor-activity-level", String(bucket.count / maximum));
			const bar = this.doc.createElement("span");
			bar.className = "monitor-bin-bar";
			button.append(bar);
			button.addEventListener("click", () => {
				const since = new Date(Date.parse(bucket.since) - 1).toISOString();
				this.filters.set("since", since);
				this.filters.set("until", bucket.until);
				for (const field of this.doc.querySelectorAll("#mcp-filters input")) {
					if (!(field instanceof HTMLInputElement) || !["since", "until"].includes(field.name)) continue;
					const stamp = new Date(field.name === "since" ? since : bucket.until);
					field.value = new Date(stamp.getTime() - stamp.getTimezoneOffset() * 60000).toISOString().replace(/Z$/u, "");
				}
				this.refresh().catch(() => undefined);
			});
			return button;
		}));
	}
	/**
	 * Show a view, or the first-use explanation when nothing was recorded.
	 * @param {import("./model.js").McpView} view What to render.
	 */
	render(view) {
		this.element("mcp-calls").textContent = String(view.calls);
		this.element("mcp-errors").textContent = String(view.errors);
		this.element("mcp-slowest").textContent = view.slowest;
		this.element("mcp-clients").textContent = String(view.clients);
		this.element("mcp-empty").hidden = !view.empty;
		this.lastEmpty = view.empty;
		this.chooseView(this.activeView);
		this.doc.getElementById("mcp-error-counter")?.setAttribute("data-bad", String(view.errors > 0));
		this.element("mcp-endpoint").textContent = `${this.doc.location.origin}/mcp`;
		if (!view.empty) {
			this.renderMetrics(view.recent);
			this.renderTools(view.tools);
			this.renderRecent(view.recent);
		}
	}
	/**
	 * Fetch the statistics once and render them.
	 * @returns {Promise<void>} Resolves when the page shows the outcome.
	 * @throws {Error} For a non-2xx answer; it is caught and shown as the stale status.
	 */
	async refresh() {
		const generation = ++this.generation;
		try {
			const response = await this.fetcher(`${McpPage.endpoint}?scope=${this.scope}`, {
				credentials: "same-origin",
				headers: {
					accept: "application/json"
				}
			});
			if (!response.ok) throw new Error(response.status === 401 || response.status === 403 ? "Pair this device to see MCP statistics." : `The server answered ${response.status}.`);
			const view = McpModel.view(await response.json());
			if (generation !== this.generation) return;
			{
				const query = new URLSearchParams(this.filters);
				query.set("limit", "1000");
				query.set("scope", this.scope);
				const history = await this.fetcher(`/api/mcp/history?${query}`, {credentials: "same-origin"});
				if (!history.ok) throw new Error(`History request failed (${history.status}).`);
				const body = await history.json();
				if (generation !== this.generation) return;
				view.recent = McpModel.view({recent: body.calls}).recent;
			}
			view.empty = view.calls === 0 && view.recent.length === 0;
			this.render(view);
			this.renderTimeline(view.recent);
			const clear = this.doc.getElementById("mcp-clear-filters");
			if (clear) {clear.hidden = this.filters.size === 0; clear.textContent = `Clear filters (${this.filters.size})`;}
			const scope = this.doc.getElementById("mcp-metrics-scope");
			if (scope) scope.textContent = `${view.recent.length} loaded calls · ${this.scope === "all" ? "all servers" : "this server"}${this.filters.size ? " · filtered" : ""}. Up to 1,000 matching records from retained history; not lifetime totals.`;
			const historyStatus = this.doc.getElementById("mcp-history-status");
			if (historyStatus) historyStatus.textContent = this.filters.size
				? `${view.recent.length} matching calls · up to 1,000 of the newest 5,000`
				: `${view.recent.length} retained calls · up to 1,000 of the latest 5,000`;
			this.shown = true;
			this.say(`Updated ${new Date().toLocaleTimeString([], {
				hour12: false
			})}`, "live");
		} catch (failure) {
			if (generation !== this.generation) return;
			const reason = failure instanceof Error ? failure.message : "The server could not be reached.";
			this.say(this.shown ? `${reason} Showing the last figures.` : reason, "stale");
		}
	}
	/**
	 * Refresh now and keep refreshing while the tab is visible.
	 * @returns {Promise<void>} Resolves after the first refresh.
	 */
	async tick() {
		if (this.doc.visibilityState !== "hidden" && !this.paused && !(this.activeView === "history" && this.doc.querySelector("#mcp-inspector details[open]")) && !this.doc.activeElement?.closest("#mcp-recent, #mcp-timeline, #mcp-inspector")) await this.refresh();
		this.timer = Number(this.later(() => this.tick(), McpPage.interval));
	}
	/**
	 * Switch between this server's counters and every server's.
	 * @param {string} scope `process` or `all`.
	 * @returns {Promise<void>} Resolves when the new figures are shown.
	 */
	async choose(scope) {
		if (!["process", "all"].includes(scope)) return;
		this.scope = scope;
		for (const button of this.doc.querySelectorAll(".mcp-choice")) {
			if (button.getAttribute("data-scope") === null) continue;
			button.setAttribute("aria-pressed", String(button.getAttribute("data-scope") === scope));
		}
		await this.refresh();
	}
	/**
	 * Switch between retained calls and tool statistics without another fetch.
	 * @param {string} view Requested view.
	 * @returns {void} Updates only presentation state.
	 */
	chooseView(view) {
		if (!["history", "tools", "metrics"].includes(view)) return;
		this.activeView = view;
		const metrics = this.doc.getElementById("mcp-metrics-panel");
		if (metrics) metrics.hidden = this.lastEmpty || view !== "metrics";
		this.element("mcp-tools-panel").hidden = this.lastEmpty || view !== "tools";
		this.element("mcp-recent-panel").hidden = this.lastEmpty || view !== "history";
		for (const button of this.doc.querySelectorAll(".monitor-view")) button.setAttribute("aria-pressed", String(button.getAttribute("data-monitor-view") === view));
	}
	/**
	 * Wire the controls and begin refreshing.
	 * @returns {Promise<void>} Resolves after the first refresh.
	 */
	async start() {
		const params = new URLSearchParams(this.doc.location.search);
		for (const key of ["tool","client","outcome","text","session","since","until"]) {
			const value = params.get(key);
			if (!value) continue;
			this.filters.set(key,value);
			const field = this.doc.querySelector(`#mcp-filters [name="${key}"]`);
			if (field instanceof HTMLInputElement || field instanceof HTMLSelectElement) field.value = value;
		}
		if (typeof WebSocket !== "undefined" && this.doc.defaultView) {
			const socket = new WebSocket(`${this.doc.location.protocol === "https:" ? "wss:" : "ws:"}//${this.doc.location.host}/ws`);
			socket.addEventListener("message",event => {
				try {this.links.update(JSON.parse(String(event.data)));} catch {this.say("Identity correlation unavailable.","stale");}
			});
			this.doc.defaultView?.addEventListener("pagehide",() => socket.close(),{once:true});
		}

		this.doc.getElementById("mcp-clear-filters")?.addEventListener("click", () => {
			this.filters = new URLSearchParams();
			for (const field of this.doc.querySelectorAll("#mcp-filters input, #mcp-filters select")) if (field instanceof HTMLInputElement || field instanceof HTMLSelectElement) field.value = "";
			this.refresh().catch(() => undefined);
		});
		this.doc.getElementById("mcp-pause")?.addEventListener("click", () => {
			this.paused = !this.paused;
			if (this.paused) this.generation += 1;
			const control = this.element("mcp-pause");
			control.setAttribute("aria-pressed", String(this.paused));
			control.setAttribute("aria-label", this.paused ? "Resume updates" : "Pause updates");
			this.doc.getElementById("mcp-pause-use")?.setAttribute("href", `/monitor-assets/resources/icons.svg#${this.paused ? "play" : "pause"}`);
			const live = this.doc.getElementById("mcp-live");
			if (live) live.textContent = this.paused ? "Paused" : "Live";
		});
		const formNode = this.doc.getElementById("mcp-filters");
		const form = formNode && typeof HTMLFormElement !== "undefined" && formNode instanceof HTMLFormElement ? formNode : null;
		const candidate = this.doc.getElementById("mcp-filter-dialog");
		const dialog = typeof HTMLDialogElement !== "undefined" && candidate instanceof HTMLDialogElement ? candidate : null;
		/** @type {Map<HTMLInputElement|HTMLSelectElement,string>} */
		const draft = new Map();
		this.doc.getElementById("mcp-show-filters")?.addEventListener("click", () => {
			draft.clear();
			for (const field of dialog?.querySelectorAll("input,select") ?? [])
				if (field instanceof HTMLInputElement || field instanceof HTMLSelectElement) draft.set(field, field.value);
			dialog?.showModal();
		});
		const restoreDraft = () => {
			for (const [field, value] of draft) field.value = value;
		};
		dialog?.addEventListener("cancel", restoreDraft);
		this.doc.getElementById("mcp-close-filters")?.addEventListener("click", () => {
			restoreDraft();
			dialog?.close();
		});
		dialog?.addEventListener("close", () => {
			if (dialog.returnValue !== "apply") for (const [field, value] of draft) field.value = value;
			dialog.returnValue = "";
		});
		this.doc.getElementById("mcp-scope")?.addEventListener("change", event => {
			const select = event.target;
			if (select instanceof HTMLSelectElement) this.choose(select.value).catch(() => undefined);
		});
		for (const button of this.doc.querySelectorAll(".monitor-view")) button.addEventListener("click", () => this.chooseView(button.getAttribute("data-monitor-view") ?? "history"));
		form?.querySelector("input[name='text']")?.addEventListener("input", () => {
			clearTimeout(this.searchTimer);
			this.searchTimer = Number(this.later(() => form.requestSubmit(), 250));
		});
		form?.querySelector("select[name='outcome']")?.addEventListener("change", () => form.requestSubmit());
		form?.addEventListener("submit", event => {
			event.preventDefault();
			clearTimeout(this.searchTimer);
			this.filters = new URLSearchParams();
			for (const field of form.querySelectorAll("input, select")) {
				if (!(field instanceof HTMLInputElement || field instanceof HTMLSelectElement)) continue;
				if (!field.value) continue;
				this.filters.set(field.name, ["since", "until"].includes(field.name) ? new Date(field.value).toISOString() : field.value);
			}
			dialog?.close("apply");
			this.refresh().catch(() => undefined);
		});
		form?.addEventListener("reset", () => {
			dialog?.close("apply");
			clearTimeout(this.searchTimer);
			this.filters = new URLSearchParams();
			this.refresh().catch(() => undefined);
		});
		for (const button of this.doc.querySelectorAll(".mcp-choice")) {
			if (button.getAttribute("data-scope") === null) continue;
			button.addEventListener("click", () => {
			this.choose(button.getAttribute("data-scope") ?? "").catch(() => undefined);
			});
		}
		await this.tick();
	}
}
if (typeof document !== "undefined") {
	MonitorFonts.install("/monitor-assets/fonts/");

	new McpPage(document).start().catch(() => undefined);
}
export {
	McpPage
};
