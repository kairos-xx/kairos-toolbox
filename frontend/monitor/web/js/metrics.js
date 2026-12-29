/** Aggregate bounded observations without implying unobserved traffic. */
/** One adapter-approved observation. @typedef {{dimensions:Record<string,string>,seconds?:unknown,failed?:boolean|undefined}} Observation */
/** Shared deterministic statistics for MCP and hook adapters. */
class ObservationMetrics {
	/**
	 * Extract measured nonnegative durations, preserving actual zero values.
	 * @param {Observation[]} records Loaded observations.
	 * @returns {number[]} Sorted measured seconds.
	 */
	static durations = records => records.flatMap(row => typeof row.seconds === "number" && Number.isFinite(row.seconds) && row.seconds >= 0 ? [row.seconds] : []).sort((a, b) => a - b);
	/**
	 * Select a nearest-rank percentile from sorted measurements.
	 * @param {number[]} values Sorted measurements.
	 * @param {number} fraction Quantile between zero and one.
	 * @returns {number|null} Measurement, or null when unavailable.
	 */
	static percentile = (values, fraction) => values.length ? values[Math.max(0, Math.min(values.length - 1, Math.ceil(values.length * fraction) - 1))] ?? null : null;
	/**
	 * Summarize only loaded observations and explicitly classified outcomes.
	 * @param {Observation[]} records Loaded observations.
	 * @returns {{count:number,errors:number,classified:number,successRate:number|null,measured:number,p50:number|null,p95:number|null,p99:number|null}} Measured summary.
	 */
	static summary = records => {
		const durations = ObservationMetrics.durations(records);
		const classified = records.filter(row => typeof row.failed === "boolean");
		const errors = classified.filter(row => row.failed).length;
		return {count: records.length, errors, classified: classified.length, successRate: classified.length ? (classified.length - errors) / classified.length : null, measured: durations.length, p50: ObservationMetrics.percentile(durations, 0.5), p95: ObservationMetrics.percentile(durations, 0.95), p99: ObservationMetrics.percentile(durations, 0.99)};
	};
	/**
	 * Rank dimension values by observed frequency, retaining missing attribution.
	 * @param {Observation[]} records Loaded observations.
	 * @param {string} dimension Adapter-approved dimension.
	 * @returns {{name:string,count:number,errors:number,p95:number|null}[]} Stable ranked rows.
	 */
	static groups = (records, dimension) => {
		/** @type {Map<string,Observation[]>} */
		const groups = new Map();
		for (const row of records) {
			const name = row.dimensions[dimension] || "";
			const group = groups.get(name) ?? [];
			group.push(row);
			groups.set(name, group);
		}
		return [...groups].map(([name, rows]) => ({name, count: rows.length, errors: rows.filter(row => row.failed === true).length, p95: ObservationMetrics.percentile(ObservationMetrics.durations(rows), 0.95)})).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
	};
	/**
	 * Count measured durations into disjoint bounded intervals.
	 * @param {Observation[]} records Loaded observations.
	 * @returns {{label:string,count:number}[]} Duration distribution.
	 */
	static distribution = records => {
		const values = ObservationMetrics.durations(records);
		const bounds = [0.01, 0.1, 1, 10, Infinity];
		const labels = ["0–10 ms", ">10–100 ms", ">100 ms–1 s", ">1–10 s", ">10 s"];
		return bounds.map((bound, index) => ({label: labels[index] ?? "", count: values.filter(value => value <= bound && (index === 0 || value > (bounds[index - 1] ?? 0))).length}));
	};
}
export {ObservationMetrics};
