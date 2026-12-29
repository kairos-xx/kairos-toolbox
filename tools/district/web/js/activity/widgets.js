import {Kit} from "../kit.js";
import {metricKeys, metricLabels} from "./tree.js";
/** @typedef {import("./model.js").ActivityMetric} ActivityMetric */
/** @typedef {import("./model.js").ActivityProcess} ActivityProcess */
/** @type {Readonly<Record<ActivityMetric, string>>} */
const metricClasses = Object.freeze({cpu: "cpu", memory: "mem", disk: "dsk", network: "net"});
/** Render the four stat-chart-stat process sensor widgets. */
class Widgets {
	/** @param {HTMLElement} container Detail container. */
	constructor(container) { this.container = container; }
	/** @param {ActivityProcess|null} process @param {ActivityMetric} metric */
	render(process, metric) {
		if (process === null) {
			this.container.replaceChildren(Kit.el("p", "mon-empty", "No matching processes."));
			return;
		}
		const header = Kit.el("div", "mon-dh");
		header.append(Kit.el("b", "mon-dh-title", process.name), Widgets.badge("PID", String(process.pid)), Widgets.badge("Ran", Kit.span((Date.now() - process.startedAt) / 1000)));
		const grid = Kit.el("div", "mon-grid2");
		grid.append(...metricKeys.map(key => {
			const panel = Kit.el("button", "mon-pn");
			panel.setAttribute("data-activity-metric", key);
			if (key === metric) panel.setAttribute("data-sel", metricClasses[key]);
			const value = process.metrics[key];
			panel.append(Kit.el("span", "mon-cap0", metricLabels[key]), Kit.el("strong", "mon-kv-val", value === null ? "Unavailable" : key === "cpu" ? `${Math.round(value)}%` : Kit.bytes(value)));
			return panel;
		}));
		this.container.replaceChildren(header, grid);
	}
	/** @param {string} label Badge label. @param {string} value Badge value text. @returns {HTMLElement} Badge element. */
	static badge = (label, value) => {
		const badge = Kit.el("span", "mon-bd");
		badge.append(Kit.el("i", "mon-bd-lbl", label), Kit.el("b", "mon-bd-val", value));
		return badge;
	};
}
export {Widgets};
