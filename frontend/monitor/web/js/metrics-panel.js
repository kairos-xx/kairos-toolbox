/** Reusable, accessible metric summaries and ranked breakdowns. */
import {MonitorIcons} from "./icons.js";
import {ObservationMetrics} from "./metrics.js";
/** Render only adapter-provided measurements and labels. */
class MetricsPanel {
	/**
	 * @param {Document} doc Host document.
	 * @param {HTMLElement} host Existing metrics region.
	 */
	constructor(doc, host) {
		this.doc = doc;
		this.host = host;
	}
	/**
	 * Create a text-only node, keeping recorded labels inert.
	 * @param {string} tag Semantic element.
	 * @param {string} text Visible text.
	 * @param {string} kind Optional class.
	 * @returns {HTMLElement} Safe element.
	 */
	node(tag, text, kind = "") {
		const element = this.doc.createElement(tag);
		element.textContent = text;
		element.className = kind;
		return element;
	}
	/**
	 * Render a flat summary definition list.
	 * @param {[string,string,string?,string?][]} metrics Explicitly labeled values.
	 * @returns {void} Replaces the previous summary.
	 */
	summary(metrics) {
		const list = this.node("dl", "", "monitor-metric-summary");
		for (const [label, value, tone, icon] of metrics) {
			const pair = this.node("div", "");
			const caption = this.node("dt", "");
			if (icon) caption.append(MonitorIcons.create(this.doc, icon));
			caption.append(this.node("span", label));
			if (tone) pair.setAttribute("data-tone", tone);
			pair.append(caption, this.node("dd", value));
			list.append(pair);
		}
		this.host.replaceChildren(list);
	}
	/**
	 * Append a ranked dimension table with optional history drill-down.
	 * @param {string} title Region title.
	 * @param {import("./metrics.js").Observation[]} records Loaded observations.
	 * @param {string} dimension Adapter-approved dimension name.
	 * @param {((name:string)=>void)|null} choose Optional filter action.
	 * @returns {void} Appends one bounded breakdown.
	 */
	breakdown(title, records, dimension, choose = null) {
		const section = this.node("section", "", "monitor-breakdown");
		section.setAttribute("aria-label", title);
		section.append(this.node("h3", title));
		const rows = ObservationMetrics.groups(records, dimension);
		if (!rows.length) section.append(this.node("p", "No observations in the loaded history.", "monitor-note"));
		else {
			const table = this.node("table", "", "monitor-table");
			table.setAttribute("aria-label", title);
			const head = this.node("thead", "");
			const headings = this.node("tr", "");
			for (const label of ["Name", "Count", "Share"]) {
				const cell = this.node("th", label);
				cell.setAttribute("scope", "col");
				headings.append(cell);
			}
			head.append(headings);
			const body = this.node("tbody", "");
			for (const row of rows.slice(0, 12)) {
				const tr = this.node("tr", "");
				const name = this.node("td", "");
				if (choose && row.name) {
					const button = this.node("button", row.name, "monitor-breakdown-open");
					button.setAttribute("type", "button");
					button.setAttribute("aria-label", `Show ${title.toLowerCase()}: ${row.name}`);
					button.addEventListener("click", () => choose(row.name));
					name.append(button);
				} else name.textContent = row.name || "Not recorded";
				tr.append(name, this.node("td", String(row.count)), this.node("td", `${Math.round(row.count / records.length * 100)}%`));
				body.append(tr);
			}
			table.append(head, body);
			section.append(table);
			if (rows.length > 12) section.append(this.node("p", `Top 12 of ${rows.length} groups. All observations remain included in totals.`, "monitor-note"));
		}
		this.host.append(section);
	}
}
export {MetricsPanel};
