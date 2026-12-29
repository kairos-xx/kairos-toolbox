/** Adapt hook-backed session snapshots to the shared monitor inspector. */
import {EntityLinks} from "../entity-links.js";
import {ResourceSamples} from "../resource-samples.js";
import {MetricsPanel} from "../metrics-panel.js";
import {MetadataInspector} from "../metadata.js";
import {HistorySelection} from "../selection.js";
/** Hook-specific projection; shared presentation never reads host snapshots. */
class HookPanel {
	/** Fields approved for inspection; unrelated snapshot data stays excluded. */
	static fields = ["id", "agent", "agentSession", "agentState", "state", "command", "cwd", "surface", "editor", "backend", "workspace", "lastActivityAt", "ageSeconds", "processCount", "cpuPercent", "rssBytes", "readBytes", "writeBytes", "networkBytesSupported", "partialResources", "cpuHistory", "rssHistory"];
	/**
	 * @param {Document} doc Host document.
	 */
	constructor(doc) {
		this.doc = doc;
		this.selection = new HistorySelection();
		this.links = new EntityLinks();
		/** @type {{key:string,title:string,metadata:Record<string,unknown>}[]} */
		this.records = [];
		this.inspector = new MetadataInspector(doc, {
			host: "hook-inspector", titleId: "hook-inspector-title",
			groups: [["Hook", ["id", "agent", "agentSession", "agentState", "state", "lastActivityAt", "ageSeconds"]], ["Context", ["command", "cwd", "workspace", "surface", "editor", "backend"]], ["Resources", ["processCount", "cpuPercent", "rssBytes", "readBytes", "writeBytes", "networkBytesSupported", "partialResources"]]],
			labels: {id: "Session", agent: "Agent", agentSession: "Agent conversation", agentState: "Agent state", state: "State", lastActivityAt: "Last activity", ageSeconds: "Age (seconds)", command: "Current command", cwd: "Directory", workspace: "Workspace", surface: "Surface", editor: "Editor", backend: "Backend", processCount: "Processes", cpuPercent: "Processor usage (%)", rssBytes: "Resident memory (bytes)", readBytes: "Read (bytes)", writeBytes: "Written (bytes)", networkBytesSupported: "Network measurement supported", partialResources: "Partial measurements"},
			format: (key, value) => {
				if (key === "lastActivityAt" && typeof value === "string") {
					const date = new Date(value);
					if (Number.isFinite(date.getTime())) return date.toLocaleString([], {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false});
				}
				return typeof value === "object" ? JSON.stringify(value) : String(value);
			},
			link: (key,value) => this.links.field(key,value),
			notice: "Hook request bodies are not stored.",
			emptyMessage: "Select a connected hook to inspect its session."
		});
	}
	/**
	 * Project only approved fields from host data.
	 * @param {unknown} value Candidate hook session.
	 * @returns {{key:string,title:string,metadata:Record<string,unknown>}|null} Safe projection.
	 */
	static project = value => {
		if (!value || typeof value !== "object") return null;
		const record = /** @type {Record<string,unknown>} */ (value);
		const {id, agent, backend} = record;
		if (typeof id !== "string" || !id || backend !== "hook") return null;
		return {key: id, title: `${typeof agent === "string" && agent ? agent : "Hook"} · ${id}`, metadata: Object.fromEntries(HookPanel.fields.filter(key => Object.hasOwn(record, key)).map(key => [key, record[key]]))};
	};
	/**
	 * Follow host refreshes while preserving the selected hook.
	 * @param {unknown[]} sessions Current authenticated host snapshots.
	 * @param {unknown[]} commands Available command history.
	 * @returns {void} Updates the shared inspector.
	 */
	render(sessions, commands = []) {
		this.links.update({sessions});
		this.records = sessions.map(HookPanel.project).filter(record => record !== null);
		const host = this.doc.getElementById("hook-metrics");
		if (host && !this.doc.activeElement?.closest("#hook-metrics")) {
			const panel = new MetricsPanel(this.doc, this.doc.getElementById("hook-metrics-summary") ?? host);
			/** @param {string} field Reported resource field. @returns {number|null} Sum, or null when no measurement exists. */
			const sum = field => {
				const values = this.records.flatMap(row => {const value = row.metadata[field]; return typeof value === "number" && Number.isFinite(value) && value >= 0 ? [value] : [];});
				return values.length ? values.reduce((total, value) => total + value, 0) : null;
			};
			const cpu = sum("cpuPercent");
			const memory = sum("rssBytes");
			const processes = sum("processCount");
			panel.summary([["Sessions", String(this.records.length), "neutral", "terminal"], ["Agents", String(new Set(this.records.map(({metadata: {agent}}) => agent).filter(value => typeof value === "string" && value)).size)], ["CPU reported", cpu === null ? "Not reported" : `${cpu.toFixed(1)}%`, "cpu", "cpu"], ["Memory reported", memory === null ? "Not reported" : `${(memory / 1048576).toFixed(1)} MiB`, "memory", "memory"], ["Processes reported", processes === null ? "Not reported" : String(processes)]]);
			const records = this.records.map(row => ({dimensions: Object.fromEntries(["agent", "state", "editor"].map(field => [field, typeof row.metadata[field] === "string" ? row.metadata[field] : ""]))}));
			const grid = panel.node("div", "", "monitor-breakdown-grid");
			host.replaceChildren(grid);
			const groups = new MetricsPanel(this.doc, grid);
			groups.breakdown("Agents", records, "agent");
			groups.breakdown("Session states", records, "state");
		}
		const feed = this.doc.getElementById("hook-command-feed");
		if (feed) {
			const ids = new Set(this.records.map(row => row.key));
			const runs = commands.flatMap(value => {
				if (!value || typeof value !== "object") return [];
				const record = /** @type {Record<string,unknown>} */ (value);
				const {session_id, started_at, command, exit_code} = record;
				return typeof session_id === "string" && ids.has(session_id) && typeof command === "string" ? [{session: session_id, stamp: typeof started_at === "string" ? started_at : "", command, code: exit_code}] : [];
			}).sort((a,b) => (Date.parse(b.stamp) || 0) - (Date.parse(a.stamp) || 0)).slice(0,8);
			const panel = new MetricsPanel(this.doc, feed);
			feed.replaceChildren(...runs.map(run => {
				const row = panel.node("li", "", "monitor-log-row");
				const stamp = new Date(run.stamp);
				const time = panel.node("time", Number.isFinite(stamp.getTime()) ? stamp.toLocaleTimeString([], {hour12: false}) : "—");
				if (Number.isFinite(stamp.getTime())) time.setAttribute("datetime", stamp.toISOString());
				const status = run.code === null ? "running" : typeof run.code === "number" ? `exit ${run.code}` : "not recorded";
				row.setAttribute("data-outcome", run.code === 0 ? "ok" : typeof run.code === "number" ? "error" : "unknown");
				row.append(time, panel.node("span", run.session), panel.node("code", run.command), panel.node("span", status));
				return row;
			}));
			if (!runs.length) feed.append(panel.node("li", "No command runs recorded for these hooks.", "monitor-note"));
		}
		const selected = this.selection.reconcile(this.records);
		if (!selected || !this.doc.activeElement?.closest("#hook-inspector")) this.inspector.render(selected);
		this.renderResources(selected);
	}
	/**
	 * Show only the selected hook's reported resource history.
	 * @param {{metadata:Record<string,unknown>}|null} selected Selected safe projection.
	 * @returns {void} Updates bounded, untimed sample widgets.
	 */
	renderResources(selected) {
		const host = this.doc.getElementById("hook-resource-history");
		if (!host) return;
		host.replaceChildren();
		if (!selected) return;
		const {cpuHistory, rssHistory} = selected.metadata;
		ResourceSamples.render(this.doc, host, "CPU usage", cpuHistory, value => `${value.toFixed(1)}%`);
		ResourceSamples.render(this.doc, host, "Resident memory", rssHistory, value => `${(value / 1048576).toFixed(1)} MiB`);
		const panel = new MetricsPanel(this.doc, host);
		host.append(panel.node("p", "Recent reported samples · timing unavailable. Change compares first and last samples; gaps are preserved.", "monitor-note"));
	}
	/**
	 * Inspect a hook without changing or ending its session.
	 * @param {string} id Selected hook session.
	 * @returns {void} Updates the selected record when still present.
	 */
	select(id) {
		if (!this.records.some(record => record.key === id)) return;
		this.selection.choose(id);
		const selected = this.selection.reconcile(this.records);
		this.inspector.render(selected);
		this.renderResources(selected);
	}
}
export {HookPanel};
