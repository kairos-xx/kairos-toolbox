import {Gantt} from "./gantt.js";
import {Kit} from "../kit.js";
/** @typedef {import("./model.js").ActivityMetric} ActivityMetric */
/** @typedef {import("./model.js").ActivityProcess} ActivityProcess */
/** @typedef {import("./state.js").ActivityStateValue} ActivityStateValue */
/** @type {readonly ActivityMetric[]} */
const metricKeys = Object.freeze(["cpu", "memory", "disk", "network"]);
/** @type {Readonly<Record<ActivityMetric, string>>} */
const metricLabels = Object.freeze({cpu: "CPU", memory: "Memory", disk: "Disk I/O", network: "Network"});
/** @type {Readonly<Record<ActivityMetric, string>>} */
const metricClasses = Object.freeze({cpu: "cpu", memory: "mem", disk: "dsk", network: "net"});
/** Render the accessible process treegrid from ActivityProcess values. */
class TreeTable {
	/** @param {HTMLElement} container Treegrid container. */
	constructor(container) { this.container = container; }
	/** @param {readonly ActivityProcess[]} rows @param {ActivityStateValue} state */
	render(rows, state) {
		/** @type {Record<ActivityMetric, number>} */
		const maxima = {cpu: 1, memory: 1, disk: 1, network: 1};
		metricKeys.forEach(metric => { maxima[metric] = Math.max(1, ...rows.map(row => row.metrics[metric] ?? 0)); });
		this.container.replaceChildren(TreeTable.header(state.metric), ...rows.map(process => TreeTable.row(process, state, maxima)));
	}
	/** @param {ActivityMetric} metric Currently focused metric key. @returns {HTMLElement} Header row element. */
	static header = metric => {
		const row = Kit.el("div", "mon-r h");
		row.setAttribute("role", "row");
		const tree = Kit.el("div", "mon-tree-cells");
		const name = Kit.el("div", "mon-n", "Shell / process");
		name.setAttribute("role", "columnheader");
		tree.append(name, ...metricKeys.map(key => {
			const cell = Kit.el("button", "mon-c", metricLabels[key]);
			cell.setAttribute("data-activity-metric", key);
			cell.setAttribute("data-metric", metricClasses[key]);
			cell.setAttribute("aria-pressed", String(metric === key));
			return cell;
		}));
		row.append(tree, Kit.el("div", "mon-l mon-ax2", "Last hour"));
		return row;
	};
	/** @param {ActivityProcess} process @param {ActivityStateValue} state @param {Record<ActivityMetric, number>} maxima @returns {HTMLElement} */
	static row = (process, state, maxima) => {
		const selected = process.key === state.selectedKey;
		const row = Kit.el("div", `mon-r d${Math.min(2, process.depth)}${selected ? " sel" : ""}`);
		row.setAttribute("data-process-key", process.key);
		row.setAttribute("data-depth", process.depth === 0 ? "root" : process.depth === 1 ? "first" : "second");
		row.setAttribute("data-dist", selected ? "self" : "unrelated");
		row.setAttribute("role", "row");
		row.setAttribute("aria-level", String(process.depth + 1));
		row.setAttribute("aria-selected", String(selected));
		const tree = Kit.el("div", "mon-tree-cells");
		const identity = Kit.el("div", "mon-n");
		identity.setAttribute("role", "gridcell");
		identity.append(Kit.el("span", "mon-name-text", process.name), Kit.el("i", "mon-tag", String(process.pid)), Kit.el("i", `mon-badge ${process.state === "running" ? "on" : ""}`, process.state));
		tree.append(identity, ...metricKeys.map(metric => TreeTable.metric(process, metric, state.metric)));
		row.append(tree, Gantt.lane(process, state.metric, maxima[state.metric]));
		return row;
	};
	/** @param {ActivityProcess} process @param {ActivityMetric} metric @param {ActivityMetric} selectedMetric @returns {HTMLElement} */
	static metric = (process, metric, selectedMetric) => {
		const value = process.metrics[metric];
		const text = value === null ? "—" : metric === "cpu" ? `${Math.round(value)}%` : Kit.bytes(value);
		const cell = Kit.el("div", "mon-c", text);
		cell.setAttribute("data-activity-metric", metric);
		cell.setAttribute("data-metric", metricClasses[metric]);
		if (selectedMetric === metric) cell.setAttribute("data-focus-metric", metricClasses[metric]);
		return cell;
	};
}
export {TreeTable, metricKeys, metricLabels};
