import {HeatScale} from "./heat.js";
import {Kit} from "../kit.js";
/** @typedef {import("./model.js").ActivityMetric} ActivityMetric */
/** @typedef {import("./model.js").ActivityProcess} ActivityProcess */
/** Render process lifetime and metric heat into one timeline lane. */
class Gantt {
	/** @param {ActivityProcess} process @param {ActivityMetric} metric @param {number} maximum @returns {HTMLElement} */
	static lane = (process, metric, maximum) => {
		const lane = Kit.el("div", "mon-l");
		const bar = Kit.el("div", process.depth >= 2 ? "mon-b line mon-b-full" : "mon-b group mon-b-full");
		const fill = Kit.el("div", "mon-b-fill");
		fill.setAttribute("data-heat", {cpu: "cpu", memory: "mem", disk: "dsk", network: "net"}[metric]);
		HeatScale.apply(fill, process.metrics[metric], maximum);
		bar.append(fill);
		lane.append(bar);
		return lane;
	};
}
export {Gantt};
