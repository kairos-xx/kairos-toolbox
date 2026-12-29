/** @typedef {import("./model.js").ActivityMetric} ActivityMetric */
/** @typedef {import("./model.js").ActivityStatusFilter} ActivityStatusFilter */
/** @typedef {import("./model.js").TimelineSelection} TimelineSelection */
/** @typedef {import("./model.js").ActivityWindow} ActivityWindow */
/** @typedef {{metric:ActivityMetric,status:ActivityStatusFilter,query:string,session:string|null,selectedKey:string|null,timeline:TimelineSelection,window:ActivityWindow,detail:"panels"|"overlay"}} ActivityStateValue */
/** Manage immutable Activity state and URL-addressable transitions. */
class ActivityState extends EventTarget {
	/** @param {number} now Current timestamp in milliseconds. */
	constructor(now = Date.now()) {
		super();
		/** @type {ActivityStateValue} */
		this.value = Object.freeze({metric: "memory", status: "all", query: "", session: null, selectedKey: null, timeline: Object.freeze({kind: "cursor", at: now}), window: Object.freeze({from: now - 3600000, to: now, live: true}), detail: "panels"});
	}
	/**
	 * Merge fields into the current activity state and publish the change.
	 *
	 * @param {Partial<ActivityStateValue>} change Fields to merge into state.
	 */
	update(change) {
		this.value = Object.freeze({...this.value, ...change});
		this.dispatchEvent(new CustomEvent("change", {detail: this.value}));
	}
	/**
	 * Restore URL-addressable fields from query parameters.
	 *
	 * @param {URLSearchParams} params Parsed query string parameters.
	 */
	fromUrl(params) {
		const metric = params.get("metric");
		const session = params.get("session");
		const selectedKey = params.get("process");
		const at = Number(params.get("at"));
		const from = Number(params.get("from"));
		const to = Number(params.get("to"));
		const span = Number.isFinite(from) && Number.isFinite(to) && from >= 0 && to >= from;
		const cursor = Number.isFinite(at) && at >= 0;
		this.update({
			metric: metric === "cpu" || metric === "memory" || metric === "disk" || metric === "network" ? metric : this.value.metric,
			session,
			selectedKey,
			window: span ? Object.freeze({from, to, live: false}) : this.value.window,
			timeline: span ? Object.freeze({kind: "span", from, to}) : cursor ? Object.freeze({kind: "cursor", at}) : this.value.timeline
		});
	}
	/**
	 * Serialize URL-addressable state into query parameters.
	 *
	 * @returns {URLSearchParams} Query string parameters for the state.
	 */
	toUrl() {
		const params = new URLSearchParams();
		params.set("metric", this.value.metric);
		if (this.value.session !== null) params.set("session", this.value.session);
		if (this.value.selectedKey !== null) params.set("process", this.value.selectedKey);
		if (!this.value.window.live) {
			params.set("from", String(this.value.window.from));
			params.set("to", String(this.value.window.to));
		} else if (this.value.timeline.kind === "cursor") params.set("at", String(this.value.timeline.at));
		return params;
	}
}
export {ActivityState};
