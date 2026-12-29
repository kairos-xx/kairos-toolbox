/** Aggregate only loaded timestamps into a bounded, shared activity strip. */
class HistoryTimeline {
	/** Minimum visible period and timestamp alignment. */
	static hour = 3600000;
	/** Milliseconds in one minute. */
	static minute = 60000;
	/**
	 * Count retained observations without filling gaps with synthetic records.
	 * @param {string[]} timestamps Loaded observation timestamps.
	 * @param {number} capacity Maximum visual bins supported by the container.
	 * @returns {{since:string,until:string,count:number}[]} Uniform chronological bins.
	 */
	static series = (timestamps, capacity) => {
		const values = timestamps.map(Date.parse).filter(Number.isFinite).sort((a, b) => a - b);
		const first = values[0];
		const last = values.at(-1);
		if (first === undefined || last === undefined) return [];
		const count = Math.min(128, Math.max(1, Math.floor(Number.isFinite(capacity) ? capacity : 1)));
		const end = (Math.floor(last / HistoryTimeline.minute) + 1) * HistoryTimeline.minute;
		const start = Math.min(first, end - HistoryTimeline.hour);
		const width = (end - start) / count;
		const bins = Array.from({length: count}, (_, index) => ({since: new Date(start + index * width).toISOString(), until: new Date(start + (index + 1) * width).toISOString(), count: 0}));
		for (const value of values) {
			const bin = bins[Math.min(count - 1, Math.floor((value - start) / width))];
			if (bin) bin.count += 1;
		}
		return bins;
	};
}
export {HistoryTimeline};
