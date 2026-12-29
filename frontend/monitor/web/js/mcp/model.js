/**
 * The MCP dashboard's view model: turns the server's statistics snapshot
 * into the figures and rows the page shows. It touches no DOM, so it can be
 * tested on its own.
 */
/** A tool's row in the tools table. @typedef {{name:string,calls:number,errors:number,p50:string,p95:string,p99:string}} ToolRow */
/** A row in the recent-calls table. @typedef {{time:string,call:string,outcome:string,label:string,took:string,client:string,via:string,cpu:string,origin:string,detail:string,timestamp:string,key:string,metadata:Record<string, unknown>}} CallRow */
/** Everything the page renders. @typedef {{calls:number,errors:number,slowest:string,clients:number,tools:ToolRow[],recent:CallRow[],empty:boolean}} McpView */
/** The statistics body the page reads. @typedef {{tools?:Record<string, unknown>,recent?:unknown[],clients?:Record<string, unknown>}} StatsSnapshot */
/** Format figures and rows for display. */
class McpModel {
	/** Words shown for each outcome the server records. */
	static labels = {
		ok: "ok",
		tool_error: "tool error",
		rpc_error: "protocol error"
	};
	/** Seconds in a minute. */
	static minute = 60;
	/**
	 * Format a latency for people.
	 * @param {number} seconds Latency in seconds.
	 * @returns {string} For example "<1 ms", "42 ms", "1.4 s".
	 */
	static duration = seconds => {
		if (!Number.isFinite(seconds) || seconds <= 0) return "0 ms";
		if (seconds < 0.001) return "<1 ms";
		if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
		if (seconds < McpModel.minute) return `${seconds.toFixed(1)} s`;
		return `${Math.round(seconds / McpModel.minute)} min`;
	};
	/**
	 * Format a latency that is a histogram bucket's upper bound.
	 * @param {number} seconds Upper bound in seconds.
	 * @returns {string} The duration prefixed with "≤", or "-" when nothing was measured.
	 */
	static bound = seconds => seconds > 0 ? `${seconds < 0.001 ? "" : "≤ "}${McpModel.duration(seconds)}` : "-";
	/**
	 * Format the time of day of a stored timestamp.
	 * @param {string} stamp ISO-8601 timestamp.
	 * @returns {string} Local time, or the raw text when it cannot be read.
	 */
	static clock = stamp => {
		const when = new Date(stamp);
		return Number.isNaN(when.getTime())
			? stamp
			: when.toLocaleTimeString([], {
				hour12: false
			});
	};
	/**
	 * Format retained metadata without changing the source record.
	 * @param {string} key Retained field name.
	 * @param {unknown} value Actual retained value.
	 * @returns {string} Readable value, preserving missing and zero semantics.
	 */
	static field = (key, value) => {
		if (key === "timestamp" && typeof value === "string") {
			const date = new Date(value);
			return Number.isFinite(date.getTime()) ? date.toLocaleString([], {hour12: false}) : value;
		}
		if (key === "transport" && typeof value === "string") return value.toUpperCase();
		if (["seconds", "cpu_seconds", "children_cpu_seconds"].includes(key) && typeof value === "number") return McpModel.duration(value);
		if (key.endsWith("_bytes") && typeof value === "number" && Number.isFinite(value) && value >= 0) {
			const units = ["B", "KiB", "MiB", "GiB"];
			const power = Math.min(units.length - 1, value > 0 ? Math.max(0, Math.floor(Math.log(value) / Math.log(1024))) : 0);
			return `${(value / 1024 ** power).toLocaleString([], {maximumFractionDigits: 1})} ${units[power]}`;
		}
		return typeof value === "object" ? JSON.stringify(value) : String(value);
	};
	/**
	 * Read an object field as a number.
	 * @param {unknown} row Object that may hold the field.
	 * @param {string} key Field name.
	 * @returns {number} The number, or 0.
	 */
	static number = (row, key) => {
		const value = row && typeof row === "object" ? /** @type {Record<string, unknown>} */ (row)[key] : 0;
		return typeof value === "number" && Number.isFinite(value) ? value : 0;
	};
	/**
	 * Format a measured duration without inventing missing measurements.
	 * @param {unknown} row Record that may contain the measurement.
	 * @param {string} key Measurement field name.
	 * @returns {string} Measured duration, or a missing-value marker.
	 */
	static measuredDuration = (row, key) => {
		const value = row && typeof row === "object" ? /** @type {Record<string, unknown>} */ (row)[key] : undefined;
		return typeof value === "number" && Number.isFinite(value) && value >= 0
			? McpModel.duration(value) : "-";
	};
	/**
	 * Read an object field as text.
	 * @param {unknown} row Object that may hold the field.
	 * @param {string} key Field name.
	 * @returns {string} The text, or an empty string.
	 */
	static text = (row, key) => {
		const value = row && typeof row === "object" ? /** @type {Record<string, unknown>} */ (row)[key] : "";
		return typeof value === "string" ? value : "";
	};
	/**
	 * Group the available calls into minute buckets.
	 * @param {CallRow[]} calls Calls in the bounded history window.
	 * @returns {{since:string,until:string,count:number}[]} Chronological buckets.
	 */
	static buckets = calls => {
		/** @type {Map<number, number>} */
		const counts = new Map();
		for (const call of calls) {
			const stamp = Date.parse(call.timestamp);
			if (!Number.isFinite(stamp)) continue;
			const minute = Math.floor(stamp / 60000) * 60000;
			counts.set(minute, (counts.get(minute) ?? 0) + 1);
		}
		return [...counts.entries()].sort(([a], [b]) => a - b).map(([stamp, count]) => ({
			since: new Date(stamp).toISOString(),
			until: new Date(stamp + 60000).toISOString(),
			count
		}));
	};
	/**
	 * Build the view of a statistics snapshot.
	 * @param {unknown} snapshot Body of `/api/mcp/stats`.
	 * @returns {McpView} What to render.
	 */
	static view = snapshot => {
		/** @type {StatsSnapshot} */
		const root = snapshot && typeof snapshot === "object" ? /** @type {StatsSnapshot} */ (snapshot) : {};
		const series = Object.entries(root.tools && typeof root.tools === "object" ? root.tools : {});
		const tools = series
			.map(([name, row]) => ({
				name,
				calls: McpModel.number(row, "calls"),
				errors: McpModel.number(row, "errors"),
				p50: McpModel.bound(McpModel.number(row, "p50_seconds")),
				p95: McpModel.bound(McpModel.number(row, "p95_seconds")),
				p99: McpModel.bound(McpModel.number(row, "p99_seconds"))
			}))
			.sort((a, b) => b.calls - a.calls || a.name.localeCompare(b.name));
		const recent = (Array.isArray(root.recent) ? root.recent : []).map(record => {
			const outcome = McpModel.text(record, "outcome");
			const metadata = record && typeof record === "object" ? /** @type {Record<string, unknown>} */ (record) : {};
			return {
				metadata,
				key: JSON.stringify(["timestamp", "server", "pid", "request_id", "trace_id", "method", "tool", "client", "session", "transport"].map(key => metadata[key])),
				timestamp: McpModel.text(record, "timestamp"),
				time: McpModel.clock(McpModel.text(record, "timestamp")),
				call: McpModel.text(record, "tool") || McpModel.text(record, "method"),
				outcome,
				label: McpModel.labels[/** @type {keyof typeof McpModel.labels} */ (outcome)] ?? outcome,
				took: McpModel.duration(McpModel.number(record, "seconds")),
				client: McpModel.text(record, "client") || "unknown",
				via: McpModel.text(record, "transport"),
				cpu: McpModel.measuredDuration(record, "cpu_seconds"),
				origin: [McpModel.text(record, "origin_kind"), McpModel.text(record, "peer")].filter(Boolean).join(" · ") || "unknown",
				detail: JSON.stringify(Object.fromEntries([
					"arguments", "arguments_bytes", "target", "command_digest", "command",
					"cpu_seconds", "children_cpu_seconds", "rss_bytes", "origin_kind",
					"peer", "forwarded_for", "user_agent", "trace_id", "detail", "session"
				].map(key => [key, record && typeof record === "object" ? /** @type {Record<string, unknown>} */ (record)[key] ?? "" : ""])), null, 2)
			};
		});
		const calls = McpModel.number(root, "calls");
		return {
			calls,
			errors: McpModel.number(root, "errors"),
			slowest: McpModel.bound(Math.max(0, ...series.map(([, row]) => McpModel.number(row, "p95_seconds")))),
			clients: Object.keys(root.clients && typeof root.clients === "object" ? root.clients : {}).length,
			tools,
			recent,
			empty: calls === 0
		};
	};
}
export {
	McpModel
};
