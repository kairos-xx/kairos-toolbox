/**
 * The URI screen. A district URI is a signed, expiring, single-use ticket that
 * runs one district command with fixed input, so a tap, a scan or a pasted link
 * can do exactly one thing. Here a person issues them, sees which still work,
 * copies, runs or revokes them, and redeems one that was sent to them.
 */
import {
	Forms
} from "./forms.js";
import {
	Kit
} from "./kit.js";
import {
	Sheet
} from "./sheet.js";
import {
	Widgets
} from "./widgets.js";
/**
 * @typedef {{id:string,uri:string,command:string,title:string,values:Record<string,string>,destructive:boolean,createdAt:string,expiresAt:string,state:string}} Ticket
 */
/** Draw the URI screen and talk to the server about tickets. */
class UriScreen {
	/** Milliseconds between refreshes while the screen is open. */
	static every = 5000;
	/** What a ticket's state is called. */
	static states = {
		active: "Active",
		used: "Used",
		expired: "Expired",
		revoked: "Revoked"
	};
	/** @type {[string, string][]} Lifetimes a ticket can be given, in seconds. */
	static lifetimes = [
		["600", "10 minutes"],
		["3600", "1 hour"],
		["86400", "1 day"],
		["604800", "7 days"]
	];
	/** Read one browser-local sharing default without making storage mandatory. */
	static preference = ( /** @type {string} */ key, /** @type {string} */ fallback) => {
		try {
			return localStorage.getItem(key) ?? fallback;
		} catch {
			return fallback;
		}
	};
	/**
	 * @param {HTMLElement} root The screen to draw into.
	 * @param {import("./api.js").Api} api How to reach the server.
	 * @param {() => number} clock Current time in milliseconds.
	 * @param {(text:string) => Promise<boolean>} copier How to copy text.
	 */
	constructor(root, api, clock, copier) {
		this.api = api;
		this.clock = clock;
		this.copier = copier;
		/** @type {import("./palette.js").CommandSpec[]|null} */
		this.catalog = null;
		/** @type {import("./forms.js").District[]} */
		this.lakes = [];
		this.last = Number.NEGATIVE_INFINITY;
		const bar = Kit.el("div", "uri-bar");
		const create = Kit.el("button", "uri-new", "➶");
		create.setAttribute("type", "button");
		create.setAttribute("aria-label", "Create Arrow");
		create.setAttribute("title", "Create share");
		create.setAttribute("data-tone", String("primary"));
		create.addEventListener("click", () => {
			this.create();
		});
		const paste = Kit.el("button", "uri-paste", "➶");
		paste.setAttribute("type", "button");
		paste.setAttribute("aria-label", "Open Arrow");
		paste.setAttribute("title", "Open share");
		paste.addEventListener("click", () => this.paste());
		bar.append(create, paste);
		this.list = Kit.el("ol", "uri-list");
		this.result = Kit.el("section", "uri-result");
		this.result.setAttribute("aria-label", "Result");
		this.result.setAttribute("aria-live", "polite");
		root.append(bar, this.result, this.list);
		this.sheet = new Sheet(root);
	}
	/**
	 * Refresh the list when the screen is watched, but not on every redraw.
	 * @returns {Promise<void>} Settles when the list is current.
	 */
	show() {
		return this.refresh(false);
	}
	/**
	 * Read the tickets and draw them.
	 * @param {boolean} force Read even if the list was read a moment ago.
	 * @returns {Promise<void>} Settles when the list is drawn.
	 */
	async refresh(force) {
		const moment = this.clock();
		if (!force && moment - this.last < UriScreen.every) return;
		this.last = moment;
		try {
			const body = await this.api.get("/api/uris");
			this.draw( /** @type {Ticket[]} */ (body.items));
		} catch (failure) {
			this.list.replaceChildren(UriScreen.none(failure instanceof Error ? failure.message : "Could not read the URIs."));
		}
	}
	/**
	 * Draw the tickets, or invite the first one.
	 * @param {Ticket[]} tickets Tickets, newest first.
	 * @returns {void}
	 */
	draw(tickets) {
		if (tickets.length === 0) {
			this.list.replaceChildren(UriScreen.none("No shares yet."));
			return;
		}
		this.list.replaceChildren(...tickets.map(ticket => this.card(ticket)));
	}
	/**
	 * A message in place of the list.
	 * @param {string} message What to say.
	 * @returns {HTMLElement} The message.
	 */
	static none = message => {
		const item = Kit.el("li", "uri-none", message);
		return item;
	};
	/**
	 * One ticket as a card.
	 * @param {Ticket} ticket The ticket.
	 * @returns {HTMLElement} Its card.
	 */
	card(ticket) {
		const card = Kit.el("li", "uri-card");
		card.setAttribute("data-state", String(ticket.state));
		const head = Kit.el("div", "uri-head");
		head.append(Kit.el("h3", "uri-name", ticket.title));
		const state = Kit.el("span", "uri-state", UriScreen.states[ /** @type {keyof typeof UriScreen.states} */ (ticket.state)] ?? ticket.state);
		state.setAttribute("data-state", String(ticket.state));
		head.append(state);
		card.append(head);
		const given = Object.entries(ticket.values).filter(([, value]) => value !== "").map(([key, value]) => `${key} ${value}`).join(" · ");
		if (given !== "") card.append(Kit.el("p", "uri-values", given));
		if (ticket.state === "active") card.append(Kit.el("p", "uri-when", `expires ${Kit.ago(ticket.expiresAt, this.clock())}`));
		if (ticket.state === "expired") card.append(Kit.el("p", "uri-when", `expired ${Kit.ago(ticket.expiresAt, this.clock())}`));
		card.append(Kit.el("code", "uri-text", UriScreen.short(ticket.uri)));
		const actions = Kit.el("div", "uri-actions");
		const copy = UriScreen.action("Copy");
		copy.addEventListener("click", () => {
			this.copy(ticket, card, copy);
		});
		actions.append(copy);
		const qr = UriScreen.action("QR");
		qr.addEventListener("click", () => {
			this.qr(ticket);
		});
		const share = UriScreen.action("Share");
		share.addEventListener("click", () => {
			this.share(ticket, share);
		});
		actions.append(qr, share);
		if (ticket.state === "active") {
			const more = Kit.el("details", "uri-more");
			more.append(Kit.el("summary", "uri-action", "More"));
			const menu = Kit.el("div", "uri-more-menu");
			const run = UriScreen.action("Run");
			run.addEventListener("click", () => {
				this.run(ticket);
			});
			const revoke = UriScreen.action("Revoke", "danger");
			revoke.addEventListener("click", () => {
				this.revoke(ticket);
			});
			menu.append(run, revoke);
			more.append(menu);
			actions.append(more);
		}
		card.append(actions);
		return card;
	}
	/**
	 * A small button.
	 * @param {string} label Its words.
	 * @param {string} [tone] Optional visual tone.
	 * @returns {HTMLButtonElement} The button.
	 */
	static action = (label, tone = "quiet") => {
		const button = /** @type {HTMLButtonElement} */ (Kit.el("button", "uri-action", label));
		button.setAttribute("type", "button");
		button.setAttribute("data-tone", tone);
		return button;
	};
	/**
	 * Shorten a URI to the start and end that tell tickets apart.
	 * @param {string} uri The URI.
	 * @returns {string} A form short enough for a phone.
	 */
	static short = uri => uri.length <= 56 ? uri : `${uri.slice(0, 40)}…${uri.slice(-10)}`;
	/**
	 * Draw a QR matrix through explicit SVG DOM APIs.
	 * @param {boolean[][]} modules QR rows.
	 * @param {number} size Matrix side length.
	 * @returns {SVGSVGElement} Scannable vector image.
	 */
	static svg = (modules, size) => {
		const namespace = "http://www.w3.org/2000/svg";
		const quiet = 4;
		const extent = size + quiet * 2;
		const svg = document.createElementNS(namespace, "svg");
		svg.setAttribute("viewBox", `0 0 ${extent} ${extent}`);
		svg.setAttribute("role", "img");
		svg.setAttribute("aria-label", "Bowman URI QR code");
		const path = document.createElementNS(namespace, "path");
		path.setAttribute("fill", "currentColor");
		path.setAttribute("d", modules.flatMap((row, y) => row.flatMap((dark, x) => dark ? [`M${x + quiet} ${y + quiet}h1v1h-1z`] : [])).join(""));
		svg.append(path);
		return svg;
	};
	/**
	 * Find the constrained browser destination returned by a view command.
	 * @param {import("./widgets.js").CommandResult} answer Command result.
	 * @returns {string|null} Read-only console path, when present.
	 */
	static destination = answer => {
		if (answer.command !== "view") return null;
		for (const widget of answer.widgets)
			if (widget.type === "facts")
				for (const item of widget.items ?? [])
					if ("href" in item && item.label === "Open view" && item.href !== "") return item.href;
		return null;
	};
	/** @param {Ticket} ticket Newly issued ticket. @returns {HTMLElement} Confirmation panel. */
	static issued = ticket => {
		const panel = Kit.el("article", "uri-issued");
		panel.append(Kit.el("strong", "uri-issued-title", "Share ready"), Kit.el("p", "uri-issued-copy", `${ticket.title} · ${UriScreen.states[/** @type {keyof typeof UriScreen.states} */ (ticket.state)] ?? ticket.state}`), Kit.el("code", "uri-full", ticket.uri));
		return panel;
	};
	/**
	 * Copy a ticket's URI, or show it whole so it can be selected by hand.
	 * @param {Ticket} ticket The ticket.
	 * @param {HTMLElement} card Its card.
	 * @param {HTMLButtonElement} button The Copy button.
	 * @returns {Promise<void>} Settles when the outcome is shown.
	 */
	async copy(ticket, card, button) {
		if (await this.copier(ticket.uri)) {
			button.textContent = "Copied";
			return;
		}
		if (card.querySelector(".uri-full") === null) card.append(Kit.el("code", "uri-full", ticket.uri));
		button.textContent = "Select and copy";
	}
	/**
	 * Share through the operating system, falling back to a normal copy.
	 * @param {Ticket} ticket Ticket to share.
	 * @param {HTMLButtonElement} button Triggering button.
	 * @returns {Promise<void>} Settles after sharing or copying.
	 */
	async share(ticket, button) {
		if (typeof navigator !== "undefined" && typeof navigator.share === "function") try {
			await navigator.share({
				title: ticket.title,
				text: ticket.uri
			});
			button.textContent = "Shared";
			return;
		} catch (failure) {
			if (failure instanceof DOMException && failure.name === "AbortError") return;
		}
		button.textContent = await this.copier(ticket.uri) ? "Copied" : "Copy failed";
	}
	/**
	 * Show the same signed URI as a QR code without creating another authority.
	 * @param {Ticket} ticket Ticket to encode.
	 * @returns {Promise<void>} Settles once the sheet is shown or an error is reported.
	 * @throws {Error} When the clipboard refuses the copy requested from the sheet.
	 */
	async qr(ticket) {
		try {
			const payload = /** @type {{uri:string,target:string,size:number,modules:boolean[][]}} */ (await this.api.get(`/api/uris/${ticket.id}/qr`));
			const body = Kit.el("div", "uri-qr");
			body.append(UriScreen.svg(payload.modules, payload.size));
			this.sheet.open({
				title: `${ticket.title} QR`,
				summary: ticket.command === "view" ? "Scan to open this live shell directly in a view-only mobile browser." : "Scan to open this exact signed Bowman URI. Its expiry and one-use limit do not change.",
				body,
				actions: [{
					label: "Close",
					tone: "quiet",
					run: null
				}, {
					label: "Copy link",
					tone: "primary",
					run: async () => {
						if (!await this.copier(payload.uri)) throw new Error("Clipboard access was refused.");
					}
				}],
				onClose: () => {}
			});
		} catch (failure) {
			await this.outcome(() => Promise.reject(failure));
		}
	}
	/**
	 * Run a ticket and show what it produced.
	 * @param {Ticket} ticket The ticket.
	 * @returns {Promise<void>} Settles when the result is shown.
	 */
	async run(ticket) {
		await this.outcome(() => this.api.post(`/api/uris/${ticket.id}/run`, {}));
		await this.refresh(true);
	}
	/**
	 * Cancel a ticket.
	 * @param {Ticket} ticket The ticket.
	 * @returns {Promise<void>} Settles when the list is current.
	 */
	async revoke(ticket) {
		await this.outcome(() => this.api.post(`/api/uris/${ticket.id}/revoke`, {}), false);
		await this.refresh(true);
	}
	/**
	 * Show a command result, or why there is none.
	 * @param {() => Promise<import("./widgets.js").CommandResult>} work The request.
	 * @param {boolean} [display] Whether a successful answer is a result to show.
	 * @returns {Promise<void>} Settles when shown.
	 */
	async outcome(work, display = true) {
		try {
			const answer = await work();
			const destination = UriScreen.destination(answer);
			if (destination !== null && typeof location !== "undefined") {
				location.assign(destination);
				return;
			}
			if (display) Widgets.render(this.result, answer, this.clock());
		} catch (failure) {
			const notice = Kit.el("p", "w-notice", failure instanceof Error ? failure.message : "That did not work.");
			notice.setAttribute("data-tone", String("bad"));
			notice.setAttribute("role", "status");
			this.result.replaceChildren(notice);
		}
	}
	/**
	 * Open the sheet that issues a ticket.
	 * @param {string} [preferredSession] Session to preselect for a contextual share.
	 * @returns {Promise<void>} Settles when the sheet is open.
	 * @throws {Error} When required or destructive input is not confirmed.
	 */
	async create(preferredSession = "") {
		if (this.catalog === null) try {
			this.catalog = (await this.api.get("/api/commands")).commands;
		} catch (failure) {
			await this.outcome(() => Promise.reject(failure));
			return;
		}
		const commands = /** @type {import("./palette.js").CommandSpec[]} */ (this.catalog);
		const body = Kit.el("div", "u-body");
		const picker = /** @type {HTMLInputElement} */ (Kit.el("select", "f-input u-command"));
		picker.setAttribute("name", "command");
		commands.forEach(spec => {
			const option = Kit.el("option", "", spec.title);
			option.setAttribute("value", spec.name);
			picker.append(option);
		});
		const contextual = preferredSession === "" ? undefined : commands.find(spec => spec.danger !== "destructive" && spec.params.some(param => param.kind === "session"));
		picker.value = contextual?.name ?? commands[0]?.name ?? "";
		const choose = Kit.el("label", "f-field");
		choose.append(Kit.el("span", "f-name", "Does"), picker);
		const params = Kit.el("div", "u-params");
		const life = /** @type {HTMLInputElement} */ (Kit.el("select", "f-input u-ttl"));
		life.setAttribute("name", "ttl");
		UriScreen.lifetimes.forEach(([seconds, text]) => {
			const option = Kit.el("option", "", text);
			option.setAttribute("value", seconds);
			life.append(option);
		});
		life.value = UriScreen.preference("district.uri.ttl", UriScreen.lifetimes[0]?.[0] ?? "");
		const lifetime = Kit.el("label", "f-field");
		lifetime.append(Kit.el("span", "f-name", "Works for"), life);
		const confirm = Kit.el("label", "f-field f-flag u-confirm");
		const tick = /** @type {HTMLInputElement} */ (Kit.el("input", "f-input"));
		tick.setAttribute("type", "checkbox");
		confirm.append(tick, Kit.el("span", "f-name", "Run without asking again."));
		confirm.hidden = true;
		/** @type {import("./forms.js").Built} */
		let built = Forms.build([], this.lakes);
		/** Fill a session parameter when this sheet was opened from one shell. */
		const preferSession = () => {
			if (preferredSession === "") return;
			const controls = [...built.form.querySelectorAll("select"), ...built.form.querySelectorAll("input")];
			const control = /** @type {HTMLInputElement|undefined} */ (controls.find(candidate => candidate.getAttribute("name") === "session"));
			if (control !== undefined) control.value = preferredSession;
		};
		const rebuild = () => {
			const spec = /** @type {import("./palette.js").CommandSpec} */ (commands.find(candidate => candidate.name === picker.value));
			built = Forms.build(spec.params, this.lakes);
			params.replaceChildren(built.form);
			preferSession();
			confirm.hidden = spec.danger !== "destructive";
			tick.checked = false;
		};
		picker.addEventListener("change", rebuild);
		rebuild();
		body.append(choose, params, lifetime, confirm);
		this.sheet.open({
			title: "New share link",
			summary: "Choose an action and expiry.",
			body,
			actions: [{
				label: "Cancel",
				tone: "quiet",
				run: null
			}, {
				label: "Create share link",
				tone: "primary",
				run: async () => {
					const spec = /** @type {import("./palette.js").CommandSpec} */ (commands.find(candidate => candidate.name === picker.value));
					const values = built.read();
					const missing = Forms.missing(spec.params, values);
					if (missing !== "") throw new Error(`${missing} is required.`);
					if (spec.danger === "destructive" && !tick.checked) throw new Error("Tick the box to confirm.");
					const ticket = /** @type {Ticket} */ (await this.api.post("/api/uris", {
						command: spec.name,
						values,
						ttlSeconds: Number(life.value),
						confirmed: tick.checked
					}));
					await this.refresh(true);
					if (UriScreen.preference("district.uri.result", "uri") === "qr") await this.qr(ticket);
					else this.result.replaceChildren(UriScreen.issued(ticket));
				}
			}],
			onClose: () => {}
		});
	}
	/**
	 * Open the sheet that redeems a URI sent by someone.
	 * @returns {void}
	 * @throws {Error} When no URI is provided for redemption.
	 */
	paste() {
		const field = /** @type {HTMLInputElement} */ (Kit.el("textarea", "f-input u-paste"));
		field.setAttribute("name", "uri");
		field.setAttribute("rows", "4");
		field.setAttribute("spellcheck", "false");
		field.setAttribute("autocapitalize", "off");
		const label = Kit.el("label", "f-field");
		label.append(Kit.el("span", "f-name", "Paste share"), field);
		this.sheet.open({
			title: "Open share",
			summary: "Check its signature, rights, and expiry before using it.",
			body: label,
			actions: [{
				label: "Cancel",
				tone: "quiet",
				run: null
			}, {
				label: "Open link",
				tone: "primary",
				run: async () => {
					const uri = field.value.trim();
					if (uri === "") throw new Error("Paste a Bowman link first.");
					Widgets.render(this.result, await this.api.post("/api/uris/redeem", {
						uri
					}), this.clock());
					await this.refresh(true);
				}
			}],
			onClose: () => {}
		});
	}
}
export {
	UriScreen
};
