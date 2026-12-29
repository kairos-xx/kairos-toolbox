import {Kit} from "../kit.js";
import {AnsiTerminal} from "../ansi.js";
/** @typedef {{seq:number,t:number,pid:number,stream:string,data:string}} ShellIoRow */
/** Render timestamped shell I/O using text nodes only. */
class ShellIo {
	/** @param {HTMLElement} container Output container. */
	constructor(container) { this.container = container; }
	/** @param {readonly ShellIoRow[]} rows Timestamped output rows. */
	render(rows) {
		this.container.replaceChildren(...rows.map(row => {
			const line = Kit.el("div", "mon-io-row");
			let decoded;
			try { decoded = decodeURIComponent(Array.from(atob(row.data), character => `%${character.charCodeAt(0).toString(16).padStart(2, "0")}`).join("")); } catch { decoded = "[Unreadable output]"; }
			line.append(Kit.el("time", "mon-io-time", new Date(row.t).toLocaleTimeString()), Kit.el("span", "mon-io-stream", row.stream), ...AnsiTerminal.nodes(decoded));
			return line;
		}));
	}
}
export {ShellIo};
