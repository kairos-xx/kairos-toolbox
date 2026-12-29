import {ActivityModel} from "./model.js";
/** Authenticated live transport for the shared Activity model. */
class ActivityApi extends EventTarget {
	/** @param {(url:string)=>WebSocket} socketFactory @param {typeof fetch} fetcher */
	constructor(socketFactory = url => new WebSocket(url), fetcher = fetch) {
		super();
		this.socketFactory = socketFactory;
		this.fetcher = fetcher;
		this.socket = null;
	}
	/**
	 * Open the activity WebSocket and fan out validated snapshots.
	 * @param {Location} location Page location used to build the socket URL.
	 */
	connect(location = window.location) {
		this.close();
		const protocol = location.protocol === "https:" ? "wss:" : "ws:";
		this.socket = this.socketFactory(`${protocol}//${location.host}/ws/activity`);
		this.socket.addEventListener("message", event => {
			try {
				const payload = ActivityModel.payload(JSON.parse(String(event.data)));
				this.dispatchEvent(new CustomEvent("snapshot", {detail: payload}));
			} catch (error) {
				this.dispatchEvent(new CustomEvent("error", {detail: error}));
			}
		});
		this.socket.addEventListener("close", () => this.dispatchEvent(new Event("offline")));
	}
	/**
	 * Close the activity WebSocket if one is open.
	 */
	close() {
		if (this.socket !== null) this.socket.close();
		this.socket = null;
	}
	/**
	 * Fetch one page of timestamped shell output.
	 * @param {string} session Session whose output to fetch.
	 * @param {{from:number,to:number}} window Time window in milliseconds.
	 * @param {AbortSignal} signal Signal that cancels the request.
	 * @returns {Promise<readonly import("./shellio.js").ShellIoRow[]>} Validated shell I/O rows.
	 * @throws {Error} If the request fails.
	 * @throws {TypeError} If the response payload is malformed.
	 */
	async io(session, window, signal) {
		const parameters = new URLSearchParams({json: "", view: "io", from: String(window.from), to: String(window.to), limit: "500"});
		const response = await this.fetcher(`/district/session/v1/${encodeURIComponent(session)}/metrics?${parameters}`, {signal, headers: {Accept: "application/json"}});
		if (!response.ok) throw new Error(`Shell I/O request failed (${response.status}).`);
		const {data: rawData} = ActivityModel.record(await response.json());
		const {rows} = ActivityModel.record(rawData);
		if (!Array.isArray(rows)) throw new TypeError("Shell I/O rows must be a list.");
		return Object.freeze(rows.map(value => {
			const {seq, t, pid, stream, data} = ActivityModel.record(value);
			if (typeof t !== "number" || typeof stream !== "string" || typeof data !== "string") throw new TypeError("Invalid shell I/O row.");
			return Object.freeze({seq: Number(seq), t, pid: Number(pid), stream, data});
		}));
	}
}
export {ActivityApi};
