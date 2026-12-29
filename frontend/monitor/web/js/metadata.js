import {MonitorIcons} from "./icons.js";
/** Grouped metadata inspector for domain adapters. */
class MetadataInspector {
	/**
	 * @param {Document} doc Document containing the inspector.
	 * @param {{host:string,titleId:string,groups:[string,string[]][],labels:Record<string,string>,notice:string,emptyMessage:string,format?:(key:string,value:unknown)=>string,link?:(key:string,value:unknown)=>string|null}} config Adapter-owned metadata schema.
	 */
	constructor(doc, config) {
		this.doc = doc;
		this.config = config;
		this.activeGroup = "";
	}
	/**
	 * Build one read-only metadata group using text nodes exclusively.
	 * @param {string} title Group heading.
	 * @param {string[]} keys Retained fields to display.
	 * @param {Record<string, unknown>} record Redacted server record.
	 * @returns {HTMLElement} Group with explicit missing-value markers.
	 */
	group(title, keys, record) {
		const section = this.doc.createElement("section");
		section.className = "monitor-metadata-group";
		section.setAttribute("aria-label", title);
		const heading = this.doc.createElement("h3");
		heading.textContent = title;
		const list = this.doc.createElement("dl");
		const absent = [];
		for (const key of keys) {
			const retained = record[key];
			if (retained === undefined || retained === null || retained === "") {
				absent.push(this.config.labels[key] ?? key);
				continue;
			}
			const pair = this.doc.createElement("div");
			const name = this.doc.createElement("dt");
			name.textContent = this.config.labels[key] ?? key;
			const value = this.doc.createElement("dd");
			value.textContent = this.config.format ? this.config.format(key, retained) : typeof retained === "object" ? JSON.stringify(retained) : String(retained);
			const href = this.config.link?.(key,retained);
			if (href && href.startsWith("/") && !href.startsWith("//")) {
				const link = this.doc.createElement("a");
				link.setAttribute("href",href);
				link.textContent = value.textContent;
				value.replaceChildren(link);
			}
			pair.append(name, value);
			list.append(pair);
		}
		section.append(heading, list);
		if (absent.length) {
			const missing = this.doc.createElement("details");
			missing.className = "monitor-unavailable";
			const summary = this.doc.createElement("summary");
			summary.append(MonitorIcons.create(this.doc, "chevron"), this.doc.createTextNode(`Unavailable fields (${absent.length})`));
			const names = this.doc.createElement("p");
			names.className = "monitor-note";
			names.textContent = absent.join(", ");
			missing.append(summary, names);
			section.append(missing);
		}
		return section;
	}
	/**
	 * Keep the selected record visible beside the history list.
	 * @param {{title:string,metadata:Record<string,unknown>}|null} record Selected retained record.
	 * @returns {void} Updates the inspector when present.
	 */
	render(record) {
		const host = this.doc.getElementById(this.config.host);
		if (!host) return;
		const title = this.doc.createElement("h2");
		title.id = this.config.titleId;
		title.textContent = record?.title || "Record details";
		const note = this.doc.createElement("p");
		note.className = "monitor-note";
		note.textContent = record ? this.config.notice
			: this.config.emptyMessage;
		host.replaceChildren(title);
		if (!record) {
			host.append(note);
			return;
		}
		const controls = this.doc.createElement("div");
		controls.className = "monitor-inspector-controls";
		controls.setAttribute("role", "group");
		controls.setAttribute("aria-label", "Metadata section");
		if (!this.config.groups.some(([name]) => name === this.activeGroup)) this.activeGroup = this.config.groups[0]?.[0] ?? "";
		const sections = this.config.groups.map(([name, keys]) => {
			const section = this.group(name, keys, record.metadata);
			section.hidden = name !== this.activeGroup;
			const button = this.doc.createElement("button");
			button.type = "button";
			button.className = "monitor-inspector-choice";
			button.textContent = name;
			button.setAttribute("aria-pressed", String(!section.hidden));
			button.addEventListener("click", () => {
				this.activeGroup = name;
				for (const panel of sections) panel.hidden = panel !== section;
				for (const choice of controls.querySelectorAll("button")) choice.setAttribute("aria-pressed", String(choice === button));
			});
			controls.append(button);
			return section;
		});
		host.append(controls, ...sections, note);
		const raw = this.doc.createElement("details");
		const summary = this.doc.createElement("summary");
		summary.append(MonitorIcons.create(this.doc, "chevron"), this.doc.createTextNode("Record JSON"));
		const code = this.doc.createElement("pre");
		code.className = "monitor-code";
		code.textContent = JSON.stringify(record.metadata, null, 2);
		raw.append(summary, code);
		host.append(raw);
	}
}
export {MetadataInspector};
