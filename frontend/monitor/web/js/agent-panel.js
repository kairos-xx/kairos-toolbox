/** Agent resource workbench composed from shared metric and sample widgets. */
import {MetricsPanel} from "./metrics-panel.js";
import {ResourceSamples} from "./resource-samples.js";
import {StateBadge} from "./state-badge.js";
/** Keep an agent's resource selection stable across snapshot refreshes. */
class AgentPanel {
	/** @param {Document} doc Host document. */
	constructor(doc) {
		this.doc = doc;
		this.selected = "";
	}
	/**
	 * Render agent-scoped totals and the selected session's reported samples.
	 * @param {unknown[]} sessions Authenticated host snapshots scoped to this agent.
	 * @returns {void} Updates the optional agent workbench regions.
	 */
	render(sessions) {
		const host = this.doc.getElementById("agent-metrics");
		const detail = this.doc.getElementById("agent-resources");
		const chooser = this.doc.getElementById("agent-resource-session");
		if (!host || !detail || !(chooser instanceof HTMLSelectElement)) return;
		const rows = sessions.flatMap(value => {
			if (!value || typeof value !== "object") return [];
			const {id, command, cpuPercent, rssBytes, processCount, state, cpuHistory, rssHistory} = /** @type {Record<string,unknown>} */ (value);
			return typeof id === "string" ? [{id, command, cpuPercent, rssBytes, processCount, state, cpuHistory, rssHistory}] : [];
		});
		/** @param {unknown} value Reported measurement. @returns {number} Measured number for aggregation. */
		const measured = value => typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : 0;
		const panel = new MetricsPanel(this.doc, host);
		panel.summary([["Sessions",String(rows.length),"neutral","terminal"],["Executing",String(rows.filter(row => row.state === "EXECUTING").length)],["CPU reported",`${rows.reduce((sum,row) => sum + measured(row.cpuPercent),0).toFixed(1)}%`,"cpu","cpu"],["Memory reported",`${(rows.reduce((sum,row) => sum + measured(row.rssBytes),0)/1048576).toFixed(1)} MiB`,"memory","memory"],["Processes",String(rows.reduce((sum,row) => sum + measured(row.processCount),0))]]);
		const table = this.doc.getElementById("agent-sessions");
		if (table && !this.doc.activeElement?.closest("#agent-sessions")) table.replaceChildren(...rows.map(row => {
			const tr = panel.node("tr", "");
			const name = panel.node("td", "");
			const link = panel.node("a", row.id);
			link.setAttribute("href", `#/session/${encodeURIComponent(row.id)}`);
			name.append(link);
			const state = panel.node("td", "");
			const badge = StateBadge.render(this.doc,row.state);
			state.append(badge);
			tr.append(name, panel.node("td", typeof row.command === "string" ? row.command : "Not recorded"), panel.node("td", typeof row.cpuPercent === "number" ? `${row.cpuPercent.toFixed(1)}%` : "—"), panel.node("td", typeof row.rssBytes === "number" ? `${(row.rssBytes/1048576).toFixed(1)} MiB` : "—"), state);
			return tr;
		}));
		if (!rows.some(row => row.id === this.selected)) this.selected = rows[0]?.id ?? "";
		chooser.replaceChildren(...rows.map(row => {
			const option = this.doc.createElement("option");
			option.value = row.id;
			option.textContent = row.id;
			return option;
		}));
		chooser.value = this.selected;
		chooser.onchange = () => {this.selected = chooser.value; this.render(sessions);};
		const row = rows.find(item => item.id === this.selected);
		detail.replaceChildren();
		if (!row) {detail.append(panel.node("p", "No sessions match this agent.", "monitor-note")); return;}
		ResourceSamples.render(this.doc,detail,"CPU usage",row.cpuHistory,value => `${value.toFixed(1)}%`);
		ResourceSamples.render(this.doc,detail,"Resident memory",row.rssHistory,value => `${(value/1048576).toFixed(1)} MiB`);
		detail.append(panel.node("p", "Recent reported samples · timing unavailable. Change compares first and last samples.", "monitor-note"));
	}
}
export {AgentPanel};
