/** Preserve a history selection across refreshed, filtered or reordered data. */
class HistorySelection {
	constructor() {
		this.key = "";
	}
	/**
	 * Select a retained record by its stable adapter-supplied identity.
	 * @param {string} key Identity to preserve.
	 * @returns {void} Updates the selected identity.
	 */
	choose(key) {
		this.key = key;
	}
	/**
	 * Keep selection when present, otherwise select the first available row.
	 * @template {{key:string}} T
	 * @param {T[]} records Latest visible records.
	 * @returns {T|null} Selected row, or null for empty history.
	 */
	reconcile(records) {
		const selected = records.find(record => record.key === this.key) ?? records[0] ?? null;
		this.key = selected?.key ?? "";
		return selected;
	}
}
export {HistorySelection};
