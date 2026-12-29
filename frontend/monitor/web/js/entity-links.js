/** Stable links between observed agents, District sessions and MCP records. */
class EntityLinks {
	constructor() {
		/** @type {Map<string,string>} */
		this.sessions = new Map();
		/** @type {Set<string>} */
		this.agents = new Set();
	}
	/**
	 * Index only explicit identifiers from authenticated session snapshots.
	 * @param {unknown} payload Host snapshot.
	 * @returns {void} Replaces stale correlation identities.
	 */
	update(payload) {
		if (!payload || typeof payload !== "object") return;
		const {sessions} = /** @type {Record<string,unknown>} */ (payload);
		if (!Array.isArray(sessions)) return;
		this.sessions.clear(); this.agents.clear();
		for (const value of sessions) {
			if (!value || typeof value !== "object") continue;
			const {id,agent,agentSession} = /** @type {Record<string,unknown>} */ (value);
			if (typeof id !== "string" || !id) continue;
			this.sessions.set(id,id);
			if (typeof agentSession === "string" && agentSession) this.sessions.set(agentSession,id);
			if (typeof agent === "string" && agent) this.agents.add(agent);
		}
	}
	/**
	 * Resolve known identities and searchable MCP metadata without external URLs.
	 * @param {string} key Adapter field.
	 * @param {unknown} value Retained value.
	 * @returns {string|null} Same-origin destination, or null when uncorrelated.
	 */
	field(key,value) {
		if (typeof value !== "string" || !value) return null;
		if (["id","session","agentSession"].includes(key)) {
			const id = this.sessions.get(value);
			return id ? `/#/session/${encodeURIComponent(id)}` : null;
		}
		if (["agent","client"].includes(key) && this.agents.has(value)) return `/#/agent/${encodeURIComponent(value)}`;
		if (["tool","trace_id","request_id","client"].includes(key)) return `/mcp/dashboard?${new URLSearchParams({[key === "tool" || key === "client" ? key : "text"]: value})}`;
		return null;
	}
}
export {EntityLinks};
