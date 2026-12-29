/**
 * Live District Terminal dashboard with a stateful ANSI terminal emulator and observability widgets.
 */
import {
	AnsiTerminal
} from "./ansi.js";
import {
	Api
} from "./api.js";
import {
	Filters
} from "./filters.js";
import {
	Fonts
} from "./fonts.js";
import {
	Kit
} from "./kit.js";
import {
	Palette
} from "./palette.js";
import {
	Route
} from "./route.js";
import {
	UriScreen
} from "./uris.js";
/**
 * @typedef {{pid:number,parentPid:number,name:string,command:string,cpuPercent:number,rssBytes:number,readBytes:number,writeBytes:number,ports:number[]}} ProcessSnapshot
 */
/**
 * @typedef {{id:string,agent:string,agentSession:string,agentState:string,state:string,command:string,cwd:string,surface:string,editor:string,backend:string,workspace:string,attribution:string,hostId:string,output:string,clients:number,ageSeconds:number,lastActivityAt:string,reconnectable:boolean,processCount:number,cpuPercent:number,rssBytes:number,vmsBytes:number,readBytes:number,writeBytes:number,ports:number[],connections:string[],networkBytesSupported:boolean,partialResources:boolean,processes:ProcessSnapshot[],cpuHistory:number[],rssHistory:number[]}} SessionSnapshot
 */
/**
 * @typedef {{mode:string,consumers:number,version:string,pid:number,startedAt:string,uptimeSeconds:number,sampleMs:number}} ServerMeta
 */
/**
 * @typedef {{sessions:number,active:number,idle:number,dead:number,cpuPercent:number,rssBytes:number,processes:number,clients:number}} FleetTotals
 */
/**
 * @typedef {{id:string,event_type:string,occurred_at:string,agent:string,agent_session:string,session_id:string,state:string,command:string,exit_code:number|null,duration_seconds:number}} ActivityEvent
 */
/**
 * @typedef {{command_id:string,session_id:string,agent:string,command:string,started_at:string,finished_at:string,exit_code:number|null,duration_seconds:number|null}} CommandRecord
 */
/**
 * @typedef {{sessions:SessionSnapshot[],server:ServerMeta,totals:FleetTotals,events:ActivityEvent[],commands:CommandRecord[]}} DashboardPayload
 */
/**
   * @typedef {{card:HTMLElement,terminal:AnsiTerminal}} SessionView

   * @typedef {{level?:string,kind?:string,state?:string,exit?:string,connected?:string,ownerTone?:string}} CardData

   * @typedef {(a:SessionSnapshot,b:SessionSnapshot)=>number} RankFn
   */
/**
 * Represent Dom.
 */
class Dom {
	/**
	 * Query one required element.
	 * @template {Element} T
	 * @param {string} selector Selector.
	 * @param {ParentNode} [root] Root.
	 * @returns {T} Element.
	 */
	static one = (selector, root = document) => {
		const element = root.querySelector(selector);
		if (element === null) throw new Error(`Missing dashboard element: ${selector}`);
		return /** @type {T} */ (element);
	};
}
/**
 * Represent Format.
 */
class Format {
	/**
	 * Format a duration in seconds.
	 * @param {number} seconds Seconds.
	 * @returns {string} Compact duration.
	 */
	static age = seconds => {
		if (seconds < 60) return `${Math.floor(seconds)}s`;
		if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
		const hours = Math.floor(seconds / 3600);
		return `${hours}h ${Math.floor((seconds % 3600) / 60)}m`;
	};
	/**
	 * Extract a wall clock from an ISO timestamp.
	 * @param {string} iso ISO timestamp.
	 * @returns {string} Clock text.
	 */
	static clock = iso => {
		const match = /T(\d{2}:\d{2}:\d{2})/u.exec(iso);
		return match?.[1] ?? "—";
	};
	/**
	 * Format a command duration.
	 * @param {number|null} seconds Seconds.
	 * @returns {string} Duration text.
	 */
	static duration = seconds => seconds === null ? "—" : seconds >= 1 ? `${seconds.toFixed(1)}s` : `${Math.round(seconds * 1000)}ms`;
	/**
	 * Format bytes.
	 * @param {number} value Byte count.
	 * @returns {string} MiB display value.
	 */
	static mib = value => (value / 1048576).toFixed(1);
	/**
	 * Keep the newest useful terminal lines for a compact mobile shell preview.
	 * @param {string} output Raw pane output, possibly containing ANSI controls.
	 * @returns {string} At most three visible lines.
	 */
	static preview = output => output.split("\u001b[").map((part, index) => index === 0 ? part : part.replace(/^[0-?]*[ -/]*[@-~]/u, "")).join("").split("\n").map(line => line.trimEnd()).filter(line => line.trim() !== "").slice(-3).join("\n");
}
/** Browser-local preferences for the control plane and terminal. */
class Preferences {
	static terminalMode = "district.console.mode";
	static consoleTarget = "district.dashboard.console-target";
	static previews = "district.dashboard.previews";
	static density = "district.dashboard.density";
	static contrast = "district.dashboard.contrast";
	static uriTtl = "district.uri.ttl";
	static uriResult = "district.uri.result";
	/**
	 * Initialize the settings screen when its controls exist.
	 * @param {(message:string) => void} notify Report a settings change to the user.
	 */
	constructor(notify) {
		this.notify = notify;
		this.bind("#setting-terminal-mode", Preferences.terminalMode, "fit");
		this.bind("#setting-console-target", Preferences.consoleTarget, "window");
		this.bind("#setting-previews", Preferences.previews, "shown");
		this.bind("#setting-density", Preferences.density, "comfortable");
		this.bind("#setting-contrast", Preferences.contrast, "standard");
		this.bind("#setting-uri-ttl", Preferences.uriTtl, "600");
		this.bind("#setting-uri-result", Preferences.uriResult, "uri");
		const reset = document.querySelector("#settings-reset");
		reset?.addEventListener("click", () => this.reset());
		Preferences.apply();
	}
	/**
	 * Bind one setting selector.
	 * @param {string} selector Control selector.
	 * @param {string} key Storage key.
	 * @param {string} fallback Default value.
	 * @returns {void}
	 */
	bind(selector, key, fallback) {
		const control = /** @type {HTMLSelectElement|null} */ (document.querySelector(selector));
		if (control === null) return;
		control.value = Preferences.read(key, fallback);
		control.addEventListener("change", () => {
			Preferences.write(key, control.value);
			Preferences.apply();
			this.notify("Setting saved");
		});
	}
	/** Apply stored preferences to the live document. @returns {void} */
	static apply = () => {
		document.documentElement.setAttribute("data-previews", Preferences.read(Preferences.previews, "shown"));
		document.documentElement.setAttribute("data-density", Preferences.read(Preferences.density, "comfortable"));
		document.documentElement.setAttribute("data-contrast", Preferences.read(Preferences.contrast, "standard"));
		const target = Preferences.target();
		document.querySelectorAll(".console-link, .row-open").forEach(link => {
			if (link instanceof HTMLAnchorElement) link.target = target;
		});
	};
	/** Restore safe defaults. @returns {void} */
	reset() {
		[Preferences.terminalMode, Preferences.consoleTarget, Preferences.previews, Preferences.density, Preferences.contrast, Preferences.uriTtl, Preferences.uriResult].forEach(key => {
			try {
				localStorage.removeItem(key);
			} catch {
				// Storage is optional; the live page can still use defaults.
			}
		});
		Preferences.bindValue("#setting-terminal-mode", "fit");
		Preferences.bindValue("#setting-console-target", "window");
		Preferences.bindValue("#setting-previews", "shown");
		Preferences.bindValue("#setting-density", "comfortable");
		Preferences.bindValue("#setting-contrast", "standard");
		Preferences.bindValue("#setting-uri-ttl", "600");
		Preferences.bindValue("#setting-uri-result", "uri");
		Preferences.apply();
		this.notify("Browser settings reset");
	}
	/**
	 * Reset one settings control to its default value.
	 * @param {string} selector Control selector.
	 * @param {string} value Default value to select.
	 * @returns {void}
	 */
	static bindValue = (selector, value) => {
		const control = /** @type {HTMLSelectElement|null} */ (document.querySelector(selector));
		if (control !== null) control.value = value;
	};
	/** @returns {string} Browser target for console links. */
	static target = () => Preferences.read(Preferences.consoleTarget, "window") === "same" ? "_self" : "district-console";
	/** @param {string} key Storage key. @param {string} fallback Default. @returns {string} Stored value. */
	static read = (key, fallback) => {
		try {
			return localStorage.getItem(key) ?? fallback;
		} catch {
			return fallback;
		}
	};
	/** @param {string} key Storage key. @param {string} value Value. @returns {void} */
	static write = (key, value) => {
		try {
			localStorage.setItem(key, value);
		} catch {
			// Private browsing can reject storage; keep the current UI working.
		}
	};
}
/**
 * Represent Sparkline.
 */
class Sparkline {
	/**
	 * Render sampled values as a smooth SVG line.
	 * @param {HTMLElement} element Container.
	 * @param {number[]} values Samples.
	 * @param {number} [samplesLimit] Maximum samples.
	 * @returns {void}
	 */
	static render = (element, values, samplesLimit = 24) => {
		const samples = values.slice(-samplesLimit);
		if (samples.length === 0) {
			element.replaceChildren();
			return;
		}
		const width = 120;
		const height = 28;
		const inset = 2;
		const peak = Math.max(1e-9, ...samples);
		const span = width - inset * 2;
		const rise = height - inset * 2;
		const points = samples.map((value, index) => ({
			x: samples.length === 1 ? width / 2 : inset + index * span / (samples.length - 1),
			y: height - inset - value / peak * rise
		}));
		const first = points[0];
		if (first === undefined) return;
		let data = `M ${Sparkline.number(first.x)} ${Sparkline.number(first.y)}`;
		points.slice(1).forEach((point, index) => {
			const previous = points[index];
			if (previous === undefined) return;
			const middle = (previous.x + point.x) / 2;
			data += ` C ${Sparkline.number(middle)} ${Sparkline.number(previous.y)}, ${Sparkline.number(middle)} ${Sparkline.number(point.y)}, ${Sparkline.number(point.x)} ${Sparkline.number(point.y)}`;
		});
		const namespace = "http://www.w3.org/2000/svg";
		const svg = document.createElementNS(namespace, "svg");
		svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
		svg.setAttribute("preserveAspectRatio", "none");
		svg.setAttribute("aria-hidden", "true");
		const path = document.createElementNS(namespace, "path");
		path.setAttribute("class", "sparkline-path");
		path.setAttribute("d", data);
		const last = points.at(-1) ?? first;
		const endpoint = document.createElementNS(namespace, "path");
		endpoint.setAttribute("class", "sparkline-end");
		endpoint.setAttribute("d", `M ${Sparkline.number(last.x)} ${Sparkline.number(last.y)} h 0.01`);
		svg.append(path, endpoint);
		element.replaceChildren(svg);
	};
	/** @param {number} value Coordinate. @returns {string} Compact coordinate. */
	static number = value => value.toFixed(2).replace(/\.00$/u, "");
}
/**
 * Represent Dashboard.
 */
class Dashboard {
	/** Shared hook inspector loaded only when its host is present. @type {Promise<import("../../../../frontend/monitor/web/js/hooks/panel.js").HookPanel>|null} */
	static hookPanel = null;
	/** Shared agent workbench adapter, loaded only when needed. @type {Promise<import("../../../../frontend/monitor/web/js/agent-panel.js").AgentPanel>|null} */
	static agentPanel = null;
	/**
	 * Initialize dashboard state.
	 */
	constructor() {
		this.api = new Api();
		this.shares = new UriScreen(Dom.one("#shares-root"), this.api, () => Date.now(), text => Kit.copy(text));
		this.palette = new Palette(Dom.one("#command-palette"), this.api, () => Date.now());
		this.palette.load().catch(() => undefined);
		this.preferences = new Preferences(message => Dashboard.toast(message));
		/** @type {Map<string,SessionView>} */
		this.cards = new Map();
		/** @type {SessionSnapshot[]} */
		this.sessions = [];
		/** @type {string|null} */
		this.selectedSessionId = null;
		/** @type {string|null} */
		this.uriAutoOpened = null;
		/** @type {WebSocket|null} */
		this.socket = null;
		/** Whether a socket has ever opened, which proves this browser is paired. */
		this.opened = false;
		this.receivedAt = Date.now();
		/** @type {import("./route.js").Place} */
		this.place = Route.parse(location.hash);
		/** @type {DashboardPayload|null} */
		this.payload = null;
		this.connect();
		this.controls();
		this.shellControls();
		Dashboard.inspectorControls();
		this.uriControls();
		this.syncControls();
		window.addEventListener("hashchange", () => this.navigate());
		setInterval(() => Dashboard.freshness(this.receivedAt), 1000);
	}
	/**
	 * Connect to live updates.
	 * @returns {void}
	 */
	connect() {
		const scheme = location.protocol === "https:" ? "wss" : "ws";
		this.socket = new WebSocket(`${scheme}://${location.host}/ws`);
		this.socket.addEventListener("open", () => {
			this.opened = true;
			Dashboard.connection(true);
		});
		this.socket.addEventListener("close", () => {
			Dashboard.connection(false);
			if (!this.opened) Dashboard.unpaired();
			setTimeout(() => this.connect(), this.opened ? 1000 : 5000);
		});
		this.socket.addEventListener("message", event => {
			this.receivedAt = Date.now();
			this.update( /** @type {DashboardPayload} */ (JSON.parse(String(event.data))));
		});
	}
	/**
	 * Bind the search, agent, state and sort controls.
	 * @returns {void}
	 */
	controls() {
		["#filter", "#agent-filter", "#state-filter", "#sort"].forEach(selector => {
			Dom.one(selector).addEventListener("input", () => this.choose());
		});
	}
	/**
	 * Switch the selected shell's operational inspector without leaving the list.
	 * @returns {void}
	 */
	static inspectorControls = () => {
		const tabs = [...document.querySelectorAll("[data-inspector-tab]")];
		/** @param {HTMLElement} chosen Tab to select. @returns {void} */
		const select = chosen => {
			const name = chosen.getAttribute("data-inspector-tab") ?? "terminal";
			tabs.forEach(tab => {
				const button = /** @type {HTMLElement} */ (tab);
				const active = button === chosen;
				button.setAttribute("aria-selected", String(active));
				button.setAttribute("tabindex", active ? "0" : "-1");
			});
			document.querySelectorAll("[data-inspector-pane]").forEach(pane => {
				const panel = /** @type {HTMLElement} */ (pane);
				panel.hidden = panel.getAttribute("data-inspector-pane") !== name;
			});
		};
		tabs.forEach((tab, index) => {
			const button = /** @type {HTMLElement} */ (tab);
			button.addEventListener("click", () => select(button));
			button.addEventListener("keydown", event => {
				if (!(event instanceof KeyboardEvent) || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
				event.preventDefault();
				const shift = event.key === "ArrowRight" ? 1 : -1;
				const next = /** @type {HTMLElement|undefined} */ (tabs[(index + shift + tabs.length) % tabs.length]);
				if (next === undefined) return;
				select(next);
				next.focus();
			});
		});
	};
	/**
	 * Keep issuing and receiving signed URIs one click away on every screen.
	 * @returns {void}
	 */
	uriControls() {
		Dom.one("#global-uri-new").addEventListener("click", () => {
			this.shares.create().catch(() => undefined);
		});
		Dom.one("#global-uri-open").addEventListener("click", () => this.shares.paste());
	}
	/**
	 * Wire the local shell creator shared by Home and the shells screen.
	 * @returns {void}
	 * @throws {Error} When the new-shell sheet or form is missing from the page.
	 */
	shellControls() {
		const sheet = Dom.one("#new-shell-sheet");
		const form = Dom.one("#new-shell-form");
		const cancel = Dom.one("#new-shell-cancel");
		if (!(sheet instanceof HTMLDialogElement) || !(form instanceof HTMLFormElement)) throw new Error("Invalid new shell sheet");
		document.querySelectorAll(".new-shell-trigger").forEach(trigger => {
			trigger.addEventListener("click", () => {
				/** @type {HTMLElement} */
				(Dom.one("#new-shell-error")).hidden = true;
				sheet.showModal();
				/** @type {HTMLInputElement} */
				(Dom.one("#new-shell-cwd")).focus();
			});
		});
		cancel.addEventListener("click", () => sheet.close());
		form.addEventListener("submit", event => {
			event.preventDefault();
			this.createShell(sheet).catch(() => undefined);
		});
		if (new URLSearchParams(location.search).get("create") === "shell") sheet.showModal();
	}
	/**
	 * Create a person-, tool-, or agent-owned persistent shell.
	 * @param {HTMLDialogElement} sheet Creator sheet.
	 * @returns {Promise<void>} Settles when the request is shown or opened.
	 */
	async createShell(sheet) {
		const cwd = /** @type {HTMLInputElement} */ (Dom.one("#new-shell-cwd"));
		const command = /** @type {HTMLInputElement} */ (Dom.one("#new-shell-command"));
		const create = /** @type {HTMLButtonElement} */ (Dom.one("#new-shell-create"));
		const error = /** @type {HTMLElement} */ (Dom.one("#new-shell-error"));
		create.disabled = true;
		error.hidden = true;
		try {
			const result =
				/** @type {{widgets?:Array<{type?:string,items?:Array<{label?:string,href?:string}>}>}} */
				(await this.api.post("/api/commands/new", {
					values: {
						cwd: cwd.value.trim(),
						command: command.value.trim()
					},
					confirmed: false
				}));
			const destination = result.widgets?.flatMap(widget => widget.items ?? []).find(item => item.label === "District")?.href ?? "#/sessions";
			const form = sheet.querySelector("form");
			if (form instanceof HTMLFormElement) form.reset();
			sheet.close();
			location.hash = destination;
			Dashboard.toast("Shell created");
		} catch (failure) {
			error.textContent = failure instanceof Error ? failure.message : "Could not create the shell.";
			error.hidden = false;
		} finally {
			create.disabled = false;
		}
	}
	/**
	 * Adopt the controls' values as this screen's filters and keep the address in step.
	 * @returns {void}
	 */
	choose() {
		/** @param {string} id Control id. @returns {string} Its trimmed value. */
		const value = id => /** @type {HTMLInputElement} */ (Dom.one(id)).value.trim();
		const scope = Filters.parse(Filters.query({
			...this.place.scope,
			q: value("#filter"),
			agent: value("#agent-filter"),
			state: value("#state-filter"),
			sort: value("#sort")
		}));
		this.place = {
			...this.place,
			scope
		};
		history.replaceState(null, "", Route.format(this.place));
		this.renderAll();
	}
	/**
	 * Follow the address to another screen, starting it at the top.
	 * @returns {void}
	 */
	navigate() {
		const before = this.place;
		this.place = Route.parse(location.hash);
		this.syncControls();
		this.renderAll();
		if (before.view !== this.place.view || before.id !== this.place.id) window.scrollTo(0, 0);
	}
	/**
	 * Show the filters in the controls without disturbing text being typed.
	 * @returns {void}
	 */
	syncControls() {
		const scope = this.place.scope;
		/** @param {string} id Control id. @param {string} value Wanted value. @returns {void} */
		const set = (id, value) => {
			const control = /** @type {HTMLInputElement} */ (Dom.one(id));
			if (control.value.trim() !== value) control.value = value;
		};
		set("#filter", scope.q ?? "");
		set("#agent-filter", scope.agent ?? "");
		set("#state-filter", scope.state ?? "");
		set("#sort", scope.sort ?? Filters.defaultSort);
	}
	/**
	 * Take a new payload and redraw.
	 * @param {DashboardPayload} payload Dashboard payload.
	 * @returns {void}
	 */
	update(payload) {
		this.payload = payload;
		this.renderAll();
	}
	/**
	 * Redraw the current screen from the last payload.
	 * @returns {void}
	 */
	renderAll() {
		const payload = this.payload;
		if (payload === null) return;
		const place = this.place;
		const scope = Route.effective(place);
		this.sessions = payload.sessions;
		this.shares.lakes = payload.sessions;
		const sessions = payload.sessions.filter(session => Filters.session(session, scope));
		const events = payload.events.filter(event => Filters.record(event, scope)).reverse();
		const commands = payload.commands.filter(record => Filters.record(record, scope)).reverse();
		Dashboard.renderHeader(payload.server);
		Dashboard.renderAgents(payload.sessions, place.scope);
		this.syncControls();
		Dashboard.frame(place, sessions.length, payload.sessions.length);
		Dashboard.renderScope(place);
		if (place.view === "overview") {
			Dashboard.renderStats(Filters.totals(payload.sessions), place.scope);
			Dashboard.renderOverview(payload, events, commands);
		} else if (["sessions", "hooks"].includes(place.view)) {
			const visible = place.view === "hooks" ? sessions.filter(session => session.backend === "hook") : sessions;
			Dashboard.renderStats(Filters.totals(visible), place.scope);
			this.renderSessionList(visible);
		}
		else if (place.view === "agent") this.renderAgent(sessions, events, commands);
		else if (place.view === "session") this.renderSession(payload, events, commands);
		else if (place.view === "activity") Dashboard.renderEvents("#activity-feed", events);
		else if (place.view === "commands") {
			this.palette.show("", sessions);
			Dashboard.renderCommands("#command-feed", commands);
		} else if (place.view === "shares") {
			this.shares.show().catch(() => undefined);
			const preferred = place.scope.session ?? "";
			if (preferred !== "" && this.uriAutoOpened !== preferred) {
				this.uriAutoOpened = preferred;
				this.shares.create(preferred).catch(() => undefined);
			}
		}
		if (place.view !== "shares") this.uriAutoOpened = null;
	}
	/**
	 * The chrome around a screen: which screen shows, its title and breadcrumb,
	 * which controls apply, and which tab is current.
	 * @param {import("./route.js").Place} place Current place.
	 * @param {number} shown Sessions in scope.
	 * @param {number} total All sessions.
	 * @returns {void}
	 */
	static frame = (place, shown, total) => {
		const view = place.view;
		document.querySelectorAll(".view").forEach(section => {
			const holder = /** @type {HTMLElement & {dataset:{view?:string}}} */ (section);
			holder.hidden = holder.dataset.view !== (view === "hooks" ? "sessions" : view);
		});
		/** @param {string} selector Selector. @param {boolean} hidden Hidden state. @returns {void} */
		const hide = (selector, hidden) => {
			/** @type {HTMLElement} */
			(Dom.one(selector)).hidden = hidden;
		};
		hide("#stats", !["overview", "sessions", "hooks"].includes(view));
		Dom.one("#stats").setAttribute("data-mode", ["sessions", "hooks"].includes(view) ? "workbench" : "overview");
		hide("#filters", !["sessions", "hooks", "activity"].includes(view));
		hide("#state-filter", !["sessions", "hooks"].includes(view));
		hide("#sort", !["sessions", "hooks"].includes(view));
		const titles = /** @type {Record<string,string>} */ ({
			overview: "Home",
			sessions: "Shells",
			hooks: "Hooks",
			shares: "Shares",
			devices: "Devices",
			settings: "Settings",
			more: "More",
			activity: "History",
			commands: "Commands",
			agent: place.id,
			session: place.id
		});
		const title = titles[view] ?? "Home";
		Dom.one("#view-title").textContent = title; /** @type {HTMLElement} */
		(Dom.one("#view-title")).hidden = view === "session";
		const sub = view === "sessions" ? (shown === total ? `${total} in total` : `${shown} of ${total}`) : view === "agent" ? `${shown} ${shown === 1 ? "shell" : "shells"}` : "";
		Dom.one("#view-sub").textContent = sub; /** @type {HTMLElement} */
		(Dom.one("#view-sub")).hidden = sub === "";
		const crumb = Dom.one("#crumb");
		/** @type {HTMLElement} */
		(crumb).hidden = view !== "agent" && view !== "session";
		if (view === "agent") crumb.replaceChildren(Dashboard.anchor("Home", Route.href("overview"), "crumb-link"));
		if (view === "session") crumb.replaceChildren(Dashboard.anchor("Home", Route.href("overview"), "crumb-link"), document.createTextNode(" › "), Dashboard.anchor(Dashboard.agentOf(place.id), Route.href("agent", Dashboard.agentOf(place.id)), "crumb-link"));
		document.title = view === "overview" ? "District Terminal" : `${title} · District Terminal`;
		const current = view === "agent" || view === "session" ? "sessions" : view;
		document.querySelectorAll(".tab-link").forEach(tab => {
			const link = /** @type {HTMLAnchorElement & {dataset:{tab?:string}}} */ (tab);
			const mobileMore = link.dataset.tab === "more" && ["commands", "activity", "devices", "settings"].includes(view);
			link.ariaCurrent = link.dataset.tab === current || mobileMore ? "page" : null;
		});
		const filter = /** @type {HTMLInputElement} */ (Dom.one("#filter"));
		filter.placeholder = view === "activity" ? "Search history, commands, folders" : "Search shells, folders, commands";
	};
	/**
	 * The agent a session belongs to, for breadcrumbs.
	 * @param {string} id Session id.
	 * @returns {string} Agent name, `shell` when unknown.
	 */
	static agentOf = id => {
		const found = Dashboard.known.get(id);
		return found === undefined ? "shell" : Filters.agent({
			agent: found
		});
	};
	/** @type {Map<string,string>} Agent of every session seen, so a breadcrumb survives the session ending. */
	static known = new Map();
	/**
	 * A link that navigates within the dashboard.
	 * @param {string} text Link text.
	 * @param {string} href Hash to go to.
	 * @param {string} className Style class.
	 * @returns {HTMLAnchorElement} The link.
	 */
	static anchor = (text, href, className) => {
		const link = document.createElement("a");
		link.className = className;
		link.href = href;
		link.textContent = text;
		return link;
	};
	/**
	 * @param {string} className Style class.
	 * @param {string} [text] Text.
	 * @returns {HTMLSpanElement} A span.
	 */
	static span = (className, text = "") => {
		const node = document.createElement("span");
		node.className = className;
		node.textContent = text;
		return node;
	};
	/**
	 * A compact row used when one inspector sample has no data.
	 * @param {string} text Explanation.
	 * @returns {HTMLLIElement} Empty row.
	 */
	static inspectorEmpty = text => {
		const row = document.createElement("li");
		row.className = "shell-inspector-empty";
		row.textContent = text;
		return row;
	};
	/**
	 * Set text only when it differs, so an unchanged value never touches the DOM.
	 * @param {Node} node Node to update.
	 * @param {string} text Wanted text.
	 * @returns {void}
	 */
	static put = (node, text) => {
		if (node.textContent !== text) node.textContent = text;
	};
	/**
	 * Keep a list in step with data without rebuilding it: reuse a row for an item
	 * it already shows, add and remove only the difference, and reorder only if
	 * the order changed. Rows survive a refresh, so taps and focus are not lost.
	 * @template T
	 * @param {Element} list The `ol`.
	 * @param {T[]} items Items, in display order.
	 * @param {(item:T)=>string} key Stable identity of an item.
	 * @param {(item:T)=>HTMLElement} create Build a row.
	 * @param {(row:HTMLElement,item:T)=>void} refresh Bring a row up to date.
	 * @returns {void}
	 */
	static reconcile = (list, items, key, create, refresh) => {
		/** @type {Map<string,HTMLElement>} */
		const present = new Map();
		[...list.children].forEach(child => {
			const row = /** @type {HTMLElement & {dataset:{key?:string}}} */ (child);
			present.set(row.dataset.key ?? "", row);
		});
		const wanted = items.map(item => {
			const id = key(item);
			let row = present.get(id);
			if (row === undefined) {
				row = create(item); /** @type {{key?:string}} */
				(row.dataset).key = id;
			}
			refresh(row, item);
			return row;
		});
		present.forEach(row => {
			if (!wanted.includes(row)) row.remove();
		});
		wanted.forEach((row, index) => {
			if (list.children[index] !== row) list.insertBefore(row, list.children[index] ?? null);
		});
	};
	/**
	 * The sessions screen: one compact row each, linking to the session.
	 * @param {SessionSnapshot[]} sessions Sessions in scope.
	 * @returns {void}
	 */
	renderSessionList(sessions) {
		const ordered = [...sessions];
		Dashboard.sort(ordered, this.place.scope.sort ?? Filters.defaultSort);
		Dashboard.renderSessionRows("#session-list", ordered);
		if (!ordered.some(session => session.id === this.selectedSessionId)) this.selectedSessionId = ordered[0]?.id ?? null;
		const list = Dom.one("#session-list");
		[...list.children].forEach(child => {
			const item = /** @type {HTMLElement & {dataset:{key?:string,selectionBound?:string}}} */ (child);
			item.setAttribute("data-selected", String(item.dataset.key === this.selectedSessionId));
			if (item.dataset.selectionBound === "true") return;
			item.dataset.selectionBound = "true";
			item.addEventListener("click", event => {
				if (!(event.target instanceof Element) || event.target.closest(".row-open") !== null) return;
				if (typeof matchMedia !== "function" || !matchMedia("(min-width: 900px)").matches) return;
				event.preventDefault();
				this.selectedSessionId = item.dataset.key ?? null;
				this.renderSessionInspector(ordered);
				[...list.children].forEach(row => {
					const selectable = /** @type {HTMLElement & {dataset:{key?:string}}} */ (row);
					selectable.setAttribute("data-selected", String(selectable.dataset.key === this.selectedSessionId));
				});
			});
		});
		this.renderSessionInspector(ordered);
		const none = ordered.length === 0;
		const any = this.sessions.length > 0;
		/** @type {HTMLElement} */
		(Dom.one("#empty-state")).hidden = !none;
		Dom.one("#empty-text").textContent = any ? "No session matches these filters." : "No sessions. Start one with district --new.";
		/** @type {HTMLElement} */
		(Dom.one("#empty-clear")).hidden = !any;
	}
	/**
	 * Keep one calm, stable desktop work area instead of repeating every detail in every row.
	 * @param {SessionSnapshot[]} sessions Sessions visible in the rail.
	 * @returns {void}
	 */
	renderSessionInspector(sessions) {
		const inspector = /** @type {HTMLElement} */ (Dom.one("#shell-inspector"));
		const session = sessions.find(item => item.id === this.selectedSessionId);
		inspector.hidden = session === undefined;
		if (session === undefined) return;
		Dashboard.put(Dom.one("#shell-inspector-title"), Filters.agent(session));
		Dashboard.put(Dom.one("#shell-inspector-id"), session.id);
		Dashboard.put(Dom.one("#shell-inspector-state"), session.state.toLowerCase());
		Dashboard.put(Dom.one("#shell-inspector-command"), session.command || "Interactive shell");
		Dashboard.put(Dom.one("#shell-inspector-preview"), Format.preview(session.output) || `$ ${session.command || "Waiting for input"}`);
		Dashboard.put(Dom.one("#shell-inspector-cpu"), `${session.cpuPercent.toFixed(1)}%`);
		Dashboard.put(Dom.one("#shell-inspector-memory"), `${Format.mib(session.rssBytes)} MiB`);
		Dashboard.put(Dom.one("#shell-inspector-processes"), String(session.processCount));
		Dashboard.put(Dom.one("#shell-inspector-clients"), String(session.clients));
		Dashboard.put(Dom.one("#shell-inspector-meta"), `${session.surface || "cli"} · ${session.backend} · ${session.cwd || "—"} · ${Format.age(session.ageSeconds)}`);
		Sparkline.render(Dom.one("#shell-inspector-cpu-trend"), session.cpuHistory);
		Sparkline.render(Dom.one("#shell-inspector-memory-trend"), session.rssHistory);
		const context = document.getElementById("shell-context-host");
		if (context) {
			context.hidden = session.backend !== "hook";
			const tab = document.getElementById("shell-tab-context");
			if (tab) {
				tab.hidden = session.backend !== "hook";
				if (tab.hidden && tab.getAttribute("aria-selected") === "true") document.getElementById("shell-tab-terminal")?.click();
			}
			if (session.backend === "hook") {
				Dashboard.monitorHooks([session], this.payload?.commands ?? []).catch(() => undefined);
				const actions = document.getElementById("shell-hook-actions");
				const controls = Dashboard.hookRow(session).querySelector(".hook-actions");
				if (actions && controls) actions.replaceChildren(controls);
			}
		}
		Dashboard.renderInspectorProcesses(session);
		Dashboard.renderInspectorPorts(session);
		const open = /** @type {HTMLAnchorElement} */ (Dom.one("#shell-inspector-open"));
		open.href = `/console?session=${encodeURIComponent(session.id)}`;
		open.target = Preferences.target();
		const details = /** @type {HTMLAnchorElement} */ (Dom.one("#shell-inspector-details"));
		details.href = Route.href("session", session.id);
		const createUri = /** @type {HTMLAnchorElement} */ (Dom.one("#shell-uri-create"));
		createUri.href = Route.href("shares", "", {
			session: session.id
		});
		const manageUris = /** @type {HTMLAnchorElement} */ (Dom.one("#shell-uri-manage"));
		manageUris.href = Route.href("shares");
		/** @type {CardData} */
		(inspector.dataset).state = session.state;
	}
	/**
	 * Draw the selected shell's real process sample, ordered by CPU pressure.
	 * @param {SessionSnapshot} session Selected shell.
	 * @returns {void}
	 */
	static renderInspectorProcesses = session => {
		const processes = [...session.processes].sort((left, right) => right.cpuPercent - left.cpuPercent);
		Dashboard.put(Dom.one("#shell-process-count"), `${session.processCount} running`);
		const rows = processes.map(process => {
			const row = document.createElement("li");
			row.className = "shell-process-row";
			const identity = Dashboard.span("shell-process-identity");
			identity.append(Dashboard.span("shell-process-name", process.name), Dashboard.span("shell-process-pid", `PID ${process.pid} · PPID ${process.parentPid}`));
			const cpu = Dashboard.span("shell-process-cpu", `${process.cpuPercent.toFixed(1)}% CPU`);
			const memory = Dashboard.span("shell-process-memory", `${Format.mib(process.rssBytes)} MiB`);
			const command = Dashboard.span("shell-process-command", process.command || process.name);
			row.append(identity, cpu, memory, command);
			return row;
		});
		Dom.one("#shell-process-list").replaceChildren(...(rows.length === 0 ? [Dashboard.inspectorEmpty("No process sample available.")] : rows));
	};
	/**
	 * Draw listening ports and current connections for the selected shell.
	 * @param {SessionSnapshot} session Selected shell.
	 * @returns {void}
	 */
	static renderInspectorPorts = session => {
		const ports = [...new Set(session.ports)].sort((left, right) => left - right);
		Dashboard.put(Dom.one("#shell-port-count"), `${ports.length} listening`);
		const portRows = ports.map(port => {
			const row = document.createElement("li");
			row.className = "shell-port-row";
			row.append(Dashboard.span("shell-port-number", `:${port}`), Dashboard.span("shell-port-state", "LISTEN"), Dashboard.span("shell-port-owner", `${Filters.agent(session)} · ${session.backend}`));
			return row;
		});
		Dom.one("#shell-port-list").replaceChildren(...(portRows.length === 0 ? [Dashboard.inspectorEmpty("No listening ports.")] : portRows));
		const connectionRows = session.connections.map(connection => {
			const row = document.createElement("li");
			row.className = "shell-connection-row";
			row.textContent = connection;
			return row;
		});
		Dom.one("#shell-connection-list").replaceChildren(...(connectionRows.length === 0 ? [Dashboard.inspectorEmpty("No active connections.")] : connectionRows));
	};
	/**
	 * @param {string} selector The `ol` to fill.
	 * @param {SessionSnapshot[]} sessions Sessions, in display order.
	 * @returns {void}
	 */
	static renderSessionRows = (selector, sessions) => {
		sessions.forEach(session => {
			Dashboard.known.set(session.id, session.agent);
		});
		Dashboard.reconcile(Dom.one(selector), sessions, session => session.id, () => {
			const item = document.createElement("li");
			const row = document.createElement("div");
			row.className = "row shell-row";
			const title = Dashboard.anchor("", "#", "row-title");
			title.append(Dashboard.span("row-agent"), Dashboard.span("row-id"));
			const open = Dashboard.anchor("Open", "#", "row-open");
			const trends = document.createElement("details");
			trends.className = "row-trends";
			const summary = document.createElement("summary");
			summary.textContent = "Performance";
			const trendBody = Dashboard.span("row-trend-body");
			trendBody.append(Dashboard.span("row-cpu-trend"), Dashboard.span("row-rss-trend"));
			trends.append(summary, trendBody);
			row.append(Dashboard.span("row-dot"), title, Dashboard.span("row-state"), Dashboard.span("row-command"), Dashboard.span("row-stats"), Dashboard.span("row-preview"), trends, open);
			item.append(row);
			return item;
		}, (item, session) => {
			const row = /** @type {HTMLElement} */ (item.children[0]);
			if (row === undefined) return;
			const [dot, title, state, command, stats, preview, trends, open] = /** @type {HTMLElement[]} */ ([...row.children]);
			if (dot === undefined || title === undefined || state === undefined || command === undefined || stats === undefined || preview === undefined || trends === undefined || open === undefined) return;
			if (title instanceof HTMLAnchorElement) title.href = Route.href("session", session.id);
			if (open instanceof HTMLAnchorElement) {
				open.href = `/console?session=${encodeURIComponent(session.id)}`;
				open.target = Preferences.target();
			}
			/** @type {CardData} */
			(item.dataset).state = session.state;
			/** @type {CardData} */
			(row.dataset).ownerTone = String(Dashboard.ownerTone(session));
			Dashboard.put( /** @type {Node} */ (title.children[0]), Filters.agent(session));
			Dashboard.put( /** @type {Node} */ (title.children[1]), session.id);
			Dashboard.put(state, session.state.toLowerCase());
			Dashboard.put(command, session.command || "idle");
			Dashboard.put(stats, `${session.cpuPercent.toFixed(1)}% · ${Format.mib(session.rssBytes)} MiB · ${session.processCount} proc`);
			Dashboard.put(preview, Format.preview(session.output) || `$ ${session.command || "Waiting for input"}`);
			const cpu = /** @type {HTMLElement} */ (trends.querySelector(".row-cpu-trend"));
			const rss = /** @type {HTMLElement} */ (trends.querySelector(".row-rss-trend"));
			cpu.textContent = "CPU ";
			rss.textContent = "RAM ";
			const cpuGraph = Dashboard.span("sparkline");
			const rssGraph = Dashboard.span("sparkline rss-spark");
			Sparkline.render(cpuGraph, session.cpuHistory);
			Sparkline.render(rssGraph, session.rssHistory);
			cpu.append(cpuGraph);
			rss.append(rssGraph);
		});
	};
	/** @param {SessionSnapshot} session Session whose identity gets a stable tone. @returns {number} Tone index. */
	static ownerTone = session => [...Filters.agent(session)].reduce((total, character) => total + (character.codePointAt(0) ?? 0), 0) % 4;
	/** @param {SessionSnapshot} session Hook session. @returns {HTMLElement} Hook row. */
	static hookRow = session => {
		const item = Kit.el("li", "hook-row");
		const heading = Kit.el("div", "hook-heading");
		heading.append(Kit.el("span", "row-dot"), Kit.el("strong", "hook-name", Filters.agent(session)), Kit.el("code", "hook-id", session.id), Kit.el("span", "hook-state", session.state.toLowerCase()));
		const actions = Kit.el("div", "hook-actions");
		const detail = Kit.link("Open", Route.href("session", session.id), "hook-detail");
		const view = Kit.el("button", "hook-action", "Copy view");
		const history = Kit.el("button", "hook-action", "Copy history");
		const end = Kit.el("button", "hook-action hook-end", "End");
		const inspect = Kit.el("button", "hook-action", "Inspect");
		inspect.setAttribute("type", "button");
		inspect.setAttribute("aria-label", `Inspect ${Filters.agent(session)} ${session.id}`);
		inspect.addEventListener("click", () => Dashboard.hookPanel?.then(panel => panel.select(session.id)).catch(() => undefined));
		[view, history, end].forEach(button => {
			button.setAttribute("type", "button");
		});
		view.addEventListener("click", () => Dashboard.copySessionAction(session.id, "view"));
		history.addEventListener("click", () => Dashboard.copySessionAction(session.id, "history"));
		end.addEventListener("click", () => Dashboard.endHook(end, session.id));
		const menu = Kit.el("details", "hook-menu");
		menu.append(Kit.el("summary", "", "More"), view, history, end);
		actions.append(inspect, detail, menu);
		item.append(heading, Kit.el("p", "hook-command", session.command || "Waiting for activity"), Kit.el("p", "hook-meta", session.cwd || "—"), actions);
		return item;
	};
	/** @param {string} id Session id. @param {string} action Command action. @returns {Promise<void>} */
	static copySessionAction = async (id, action) => {
		try {
			const response = await fetch(`/api/sessions/${encodeURIComponent(id)}/${action}`, {
				method: "POST"
			});
			const payload = /** @type {{command?:string,detail?:string}} */ (await response.json());
			if (!response.ok || payload.command === undefined) throw new Error(payload.detail ?? `${action} failed`);
			if (!await Kit.copy(payload.command)) throw new Error("Clipboard access was refused");
			Dashboard.toast(`${action === "view" ? "View" : "History"} command copied`);
		} catch (failure) {
			Dashboard.toast(failure instanceof Error ? failure.message : "Could not copy the command", "bad");
		}
	};
	/**
	 * End a hook after an explicit second click.
	 * @param {HTMLElement} button The End control.
	 * @param {string} id Session id.
	 * @returns {Promise<void>}
	 */
	static endHook = async (button, id) => {
		if (button.getAttribute("data-confirming") !== "true") {
			button.setAttribute("data-confirming", "true");
			button.textContent = "End?";
			return;
		}
		try {
			const response = await fetch(`/api/sessions/${encodeURIComponent(id)}/kill`, {
				method: "POST"
			});
			if (!response.ok) throw new Error("The hook could not be ended");
			Dashboard.toast(`Ended ${id}`);
		} catch (failure) {
			Dashboard.toast(failure instanceof Error ? failure.message : "The hook could not be ended", "bad");
		}
	};
	/**
	 * Render hook-backed sessions with direct, truthful controls.
	 * @param {SessionSnapshot[]} sessions Every live session.
	 * @param {CommandRecord[]} commands Filtered command history.
	 * @returns {void}
	 */
	static renderHooks = (sessions, commands = []) => {
		const hooks = sessions.filter(session => session.backend === "hook").sort((left, right) => left.ageSeconds - right.ageSeconds);
		Dom.one("#hook-count").textContent = String(hooks.length);
		Dashboard.monitorHooks(hooks, commands).catch(() => undefined);
		/** @type {HTMLElement} */
		(Dom.one("#hook-empty")).hidden = hooks.length !== 0;
		Dashboard.reconcile(Dom.one("#hook-list"), hooks, session => session.id, session => Dashboard.hookRow(session), (item, session) => {
			const row = /** @type {HTMLElement} */ (item);
			/** @type {CardData} */
			(row.dataset).state = session.state;
			Dashboard.put(Dom.one(".hook-name", row), Filters.agent(session));
			Dashboard.put(Dom.one(".hook-id", row), session.id);
			Dashboard.put(Dom.one(".hook-state", row), session.state.toLowerCase());
			Dashboard.put(Dom.one(".hook-command", row), session.command || "Waiting for activity");
			Dashboard.put(Dom.one(".hook-meta", row), `${session.surface || "cli"} · ${session.cwd || "—"} · ${Format.age(session.ageSeconds)}`);
			const detail = /** @type {HTMLAnchorElement} */ (Dom.one(".hook-detail", row));
			detail.href = Route.href("session", session.id);
		});
	};
	/**
	 * Feed hook-specific data into the shared frontend monitor.
	 * @param {SessionSnapshot[]} sessions Hook-backed sessions.
	 * @param {CommandRecord[]} commands Filtered command history.
	 * @returns {Promise<void>} Resolves after the shared view renders.
	 */
	static monitorHooks = async (sessions, commands = []) => {
		const host = document.getElementById("hook-inspector");
		if (!host) return;
		try {
			if (Dashboard.hookPanel === null) {
				const source = "/monitor-assets/js/hooks/panel.js";
				Dashboard.hookPanel = import(source).then(module => {
					const shared = /** @type {typeof import("../../../../frontend/monitor/web/js/hooks/panel.js")} */ (module);
					return new shared.HookPanel(document);
				}).catch(error => {
					Dashboard.hookPanel = null;
					throw error;
				});
			}
			(await Dashboard.hookPanel).render(sessions, commands);
		} catch {
			host.textContent = "Hook details could not load. The next refresh will retry.";
		}
	};
	/**
	 * The overview: totals, one row per agent, and the latest of everything.
	 * @param {DashboardPayload} payload Payload.
	 * @param {ActivityEvent[]} events Events, newest first.
	 * @param {CommandRecord[]} commands Commands, newest first.
	 * @returns {void}
	 */
	static renderOverview = (payload, events, commands) => {
		Dashboard.renderAgentRows(payload.sessions);
		Dashboard.renderEvents("#overview-activity", events.slice(0, 5));
		Dashboard.renderCommands("#overview-commands", commands.slice(0, 5));
	};
	/**
	 * One screen for an agent: its totals, sessions, activity and commands.
	 * @param {SessionSnapshot[]} sessions The agent's sessions.
	 * @param {ActivityEvent[]} events Its events, newest first.
	 * @param {CommandRecord[]} commands Its commands, newest first.
	 * @returns {void}
	 */
	renderAgent(sessions, events, commands) {
		if (Dashboard.agentPanel === null) {
			const source = "/monitor-assets/js/agent-panel.js";
			Dashboard.agentPanel = import(source).then(module => {
			const shared = /** @type {typeof import("../../../../frontend/monitor/web/js/agent-panel.js")} */ (module);
			return new shared.AgentPanel(document);
		}).catch(error => {Dashboard.agentPanel = null; throw error;});
		}
		Dashboard.agentPanel.then(panel => panel.render(sessions)).catch(() => {const host = document.getElementById("agent-metrics"); if (host) host.textContent = "Resource widgets could not load. The next update will retry.";});
		Dashboard.renderStats(Filters.totals(sessions), {
			agent: this.place.id
		});
		
		Dashboard.renderEvents("#agent-activity", events.slice(0, 10));
		Dashboard.renderCommands("#agent-commands", commands.slice(0, 10));
	}
	/**
	 * One screen for a session: the full card, then its activity and commands.
	 * @param {DashboardPayload} payload Payload.
	 * @param {ActivityEvent[]} events Its events, newest first.
	 * @param {CommandRecord[]} commands Its commands, newest first.
	 * @returns {void}
	 */
	renderSession(payload, events, commands) {
		const session = payload.sessions.find(item => item.id === this.place.id);
		Dashboard.known.set(this.place.id, session?.agent ?? Dashboard.known.get(this.place.id) ?? "");
		[...this.cards.keys()].filter(id => id !== this.place.id).forEach(id => {
			const view = this.cards.get(id);
			if (view !== undefined) view.card.remove();
			this.cards.delete(id);
		});
		/** @type {HTMLElement} */
		(Dom.one("#missing")).hidden = session !== undefined;
		if (session !== undefined) this.updateCard(session);
		else {
			const view = this.cards.get(this.place.id);
			if (view !== undefined) {
				view.card.remove();
				this.cards.delete(this.place.id);
			}
		}
		Dashboard.renderEvents("#session-activity", events.slice(0, 10));
		Dashboard.renderCommands("#session-commands", commands.slice(0, 10));
	}
	/**
	 * One row per agent, with what it is doing.
	 * @param {SessionSnapshot[]} sessions All sessions.
	 * @returns {void}
	 */
	static renderAgentRows = sessions => {
		const groups = Filters.agents(sessions).map(name => {
			const own = sessions.filter(session => Filters.agent(session) === name);
			return {
				name,
				...Filters.totals(own)
			};
		});
		Dashboard.reconcile(Dom.one("#agent-list"), groups, group => group.name, () => {
			const item = document.createElement("li");
			const link = Dashboard.anchor("", "#", "row");
			link.append(Dashboard.span("row-dot"), Dashboard.span("row-title"), Dashboard.span("row-state"), Dashboard.span("row-command"), Dashboard.span("row-stats"));
			item.append(link);
			return item;
		}, (item, group) => {
			const link = /** @type {HTMLAnchorElement} */ (item.children[0]);
			if (link === undefined) return;
			const [, title, state, command, stats] = /** @type {HTMLElement[]} */ ([...link.children]);
			if (title === undefined || state === undefined || command === undefined || stats === undefined) return;
			link.href = Route.href("agent", group.name);
			/** @type {CardData} */
			(item.dataset).state = group.active > 0 ? "ACTIVE" : group.dead === group.sessions ? "DEAD" : "IDLE";
			Dashboard.put(title, group.name);
			Dashboard.put(state, group.active > 0 ? `${group.active} live` : "idle");
			Dashboard.put(command, `${group.sessions} ${group.sessions === 1 ? "session" : "sessions"}${group.dead > 0 ? ` · ${group.dead} dead` : ""}`);
			Dashboard.put(stats, `${group.cpuPercent.toFixed(1)}% · ${Format.mib(group.rssBytes)} MiB`);
		});
	};
	/**
	 * Offer every agent that has a session.
	 * @param {SessionSnapshot[]} sessions All sessions.
	 * @param {import("./filters.js").Scope} scope Current filters.
	 * @returns {void}
	 */
	static renderAgents = (sessions, scope) => {
		const select = Dom.one("#agent-filter");
		const names = Filters.agents(sessions);
		if (scope.agent !== undefined && !names.includes(scope.agent)) names.push(scope.agent);
		if (!Dashboard.changed(select, names.join("\u0000"))) return;
		const all = document.createElement("option");
		all.value = "";
		all.textContent = "Owner";
		select.replaceChildren(all, ...names.map(name => {
			const option = document.createElement("option");
			option.value = name;
			option.textContent = name;
			return option;
		}));
		/** @type {HTMLSelectElement} */
		(select).value = scope.agent ?? "";
	};
	/**
	 * Show each active filter as a chip that removes it.
	 * @param {import("./route.js").Place} place Current place.
	 * @returns {void}
	 */
	static renderScope = place => {
		const nav = Dom.one("#scope");
		const scope = place.scope;
		const values = /** @type {Record<string,string|undefined>} */ (scope);
		const active = Filters.chips.filter(key => values[key] !== undefined && key !== "session");
		/** @type {HTMLElement} */
		(nav).hidden = active.length === 0;
		if (!Dashboard.changed(nav, JSON.stringify([place.view, scope]))) return;
		const chips = active.map(key => {
			const label = Filters.label(key, values[key] ?? "");
			const chip = Dashboard.anchor(`${label} ×`, Route.href(place.view, place.id, {
				...scope,
				[key]: ""
			}), "scope-chip");
			chip.ariaLabel = `Remove filter: ${label}`;
			return chip;
		});
		if (active.length > 1) chips.push(Dashboard.anchor("Clear all", Route.href(place.view, place.id, {
			sort: scope.sort ?? ""
		}), "scope-clear"));
		nav.replaceChildren(...chips);
	};
	/**
	 * Remember what each element last showed, so an unchanged list is left alone.
	 * A rebuild shifts everything below it, which Safari does not compensate for.
	 * @param {Element} element Element that renders the data.
	 * @param {string} key Serialized data.
	 * @returns {boolean} Whether the data differs from what is shown.
	 */
	static changed = (element, key) => {
		if (Dashboard.seen.get(element) === key) return false;
		Dashboard.seen.set(element, key);
		return true;
	};
	/** @type {WeakMap<Element, string>} */
	static seen = new WeakMap();
	/**
	 * Update header server metadata.
	 * @param {ServerMeta} server Server metadata.
	 * @returns {void}
	 */
	static renderHeader = server => {
		Dom.one("#server-version").textContent = `v${server.version}`;
		Dom.one("#server-uptime").textContent = `up ${Format.age(server.uptimeSeconds)}`;
		Dom.one("#server-mode").textContent = `${server.mode.toLowerCase()} · ${server.sampleMs}ms`;
		const service = document.querySelector("#settings-service");
		if (service !== null) service.textContent = `${server.mode.toLowerCase()} · v${server.version} · ${server.sampleMs}ms samples`;
	};
	/**
	 * Update the stat strip; each tile links to the sessions it counts.
	 * @param {FleetTotals} totals Totals.
	 * @param {import("./filters.js").Scope} scope Filters to carry into the link.
	 * @returns {void}
	 */
	static renderStats = (totals, scope) => {
		Dom.one("#stat-sessions").textContent = String(totals.sessions);
		Dom.one("#stat-active").textContent = String(totals.active);
		Dom.one("#stat-idle").textContent = String(totals.idle);
		Dom.one("#stat-dead").textContent = String(totals.dead);
		Dom.one("#stat-cpu").textContent = `${totals.cpuPercent.toFixed(1)}%`;
		Dom.one("#stat-mem").textContent = `${Format.mib(totals.rssBytes)} MiB`;
		Dom.one("#stat-procs").textContent = String(totals.processes);
		Dom.one("#stat-consumers").textContent = String(totals.clients);
		/** @type {Record<string,Record<string,string>>} */
		const patches = {
			sessions: {},
			active: {
				state: Filters.live
			},
			idle: {
				state: "IDLE"
			},
			dead: {
				state: "DEAD"
			},
			cpu: {
				sort: "cpu"
			},
			mem: {
				sort: "memory"
			},
			procs: {
				sort: "processes"
			},
			consumers: {
				clients: "1"
			}
		};
		Object.entries(patches).forEach(([name, patch]) => {
			const tile = Dom.one(`#stat-${name}`).parentNode;
			if (tile instanceof HTMLAnchorElement) tile.href = Route.href("sessions", "", {
				...scope,
				...patch
			});
		});
	};
	/**
	 * Render an activity feed; agents and sessions link to their screens.
	 * @param {string} selector The `ol` to fill.
	 * @param {ActivityEvent[]} events Events, newest first.
	 * @returns {void}
	 */
	static renderEvents = (selector, events) => {
		Dashboard.reconcile(Dom.one(selector), events.slice(0, 30), event => event.id, event => {
			const item = document.createElement("li");
			const time = document.createElement("time");
			time.textContent = Format.clock(event.occurred_at);
			const type = Dashboard.span("event-type", event.event_type.toLowerCase().replaceAll("_", " ")); /** @type {CardData} */
			(type.dataset).kind = event.event_type.split("_")[0] ?? "EVENT";
			const who = Dashboard.span("event-actor");
			who.append(Dashboard.anchor(Filters.agent(event), Route.href("agent", Filters.agent(event)), "agent-link"));
			if (event.session_id !== "") who.append(document.createTextNode(" · "), Dashboard.anchor(event.session_id, Route.href("session", event.session_id), "id-link"));
			const detail = Dashboard.span("event-detail", event.command || event.state || (event.exit_code === null ? "" : `exit ${event.exit_code}`));
			item.append(time, type, who, detail);
			return item;
		}, () => undefined);
	};
	/**
	 * Render a command feed, newest first, as one record per row.
	 * @param {string} selector The `ol` to fill.
	 * @param {CommandRecord[]} commands Commands, newest first.
	 * @returns {void}
	 */
	static renderCommands = (selector, commands) => {
		Dashboard.reconcile(Dom.one(selector), commands.slice(0, 30), record => record.command_id, record => {
			const item = document.createElement("li");
			const command = Dashboard.anchor(record.command, Route.href("commands", "", {session: record.session_id, command: record.command_id}), "command-text");
			const meta = Dashboard.span("command-meta");
			const who = Dashboard.span("command-who");
			who.append(Dashboard.anchor(Filters.agent(record), Route.href("agent", Filters.agent(record)), "agent-link"), document.createTextNode(" · "), Dashboard.anchor(record.session_id, Route.href("session", record.session_id), "id-link"));
			meta.append(Dashboard.span("command-time", Format.clock(record.started_at)), who, Dashboard.span("command-exit"), Dashboard.span("command-duration"));
			item.append(command, meta);
			return item;
		}, (item, record) => {
			const exit = item.querySelector(".command-exit");
			const duration = item.querySelector(".command-duration");
			if (exit === null || duration === null) return;
			const running = record.exit_code === null;
			Dashboard.put(exit, running ? "running" : `exit ${record.exit_code}`);
			/** @type {CardData} */
			(item.dataset).exit = running ? "running" : record.exit_code === 0 ? "ok" : "failed";
			Dashboard.put(duration, Format.duration(record.duration_seconds ?? null));
		});
	};
	/**
	 * Sort sessions in place.
	 * @param {SessionSnapshot[]} sessions Visible sessions.
	 * @param {string} order One of newest, cpu, memory, processes or agent.
	 * @returns {void}
	 */
	static sort = (sessions, order) => {
		const ranks = /** @type {Record<string,RankFn>} */ ({
			cpu: (a, b) => b.cpuPercent - a.cpuPercent,
			memory: (a, b) => b.rssBytes - a.rssBytes,
			processes: (a, b) => b.processCount - a.processCount,
			agent: (a, b) => (a.agent || a.id).localeCompare(b.agent || b.id),
			newest: (a, b) => a.ageSeconds - b.ageSeconds
		});
		sessions.sort(ranks[order] ?? ((a, b) => a.ageSeconds - b.ageSeconds));
	};
	/**
	 * * Handle updateCard.
	 *
	 * @param {SessionSnapshot} session Session snapshot.
	 * @returns {void}
	 *
	 * @throws {Error} When the operation cannot complete.
	 */
	updateCard(session) {
		let view = this.cards.get(session.id);
		if (view === undefined) view = this.createCard(session);
		/** @type {CardData} */
		(view.card.dataset).state = session.state;
		const title = Dom.one(".agent", view.card);
		if (Dashboard.changed(title, JSON.stringify([session.agent, session.id]))) title.replaceChildren(Dashboard.anchor(Filters.agent(session), Route.href("agent", Filters.agent(session)), "agent-link"), document.createTextNode(" · "), Dashboard.anchor(session.id, Route.href("session", session.id), "id-link"));
		Dom.one(".state", view.card).textContent = session.state;
		Dashboard.badge(Dom.one(".badge-age", view.card), `age ${Format.age(session.ageSeconds)}`);
		Dashboard.badge(Dom.one(".badge-clients", view.card), `${session.clients} ${session.clients === 1 ? "client" : "clients"}`);
		Dashboard.badge(Dom.one(".badge-provider", view.card), session.agentSession ? `${session.agent}@${session.agentSession}` : "");
		Dashboard.badge(Dom.one(".badge-editor", view.card), session.editor);
		Dom.one(".metadata", view.card).textContent = `${session.surface || "cli"} · ${session.backend} · ${session.cwd || "—"}`;
		Dom.one(".command", view.card).textContent = session.command || "idle";
		const meter = /** @type {HTMLMeterElement} */ (Dom.one(".cpu-meter", view.card));
		meter.value = Math.min(100, session.cpuPercent);
		Dom.one(".cpu-value", view.card).textContent = `${session.cpuPercent.toFixed(1)}%`;
		Dom.one(".rss-value", view.card).textContent = `${Format.mib(session.rssBytes)} MiB`;
		Dom.one(".io-text", view.card).textContent = `IO ↓${Format.mib(session.readBytes)}/↑${Format.mib(session.writeBytes)} MiB · ${session.processCount} proc${session.partialResources ? " · partial" : ""}`;
		Sparkline.render(Dom.one(".cpu-spark", view.card), session.cpuHistory);
		Sparkline.render(Dom.one(".rss-spark", view.card), session.rssHistory);
		const ports = /** @type {HTMLElement} */ (Dom.one(".ports", view.card));
		if (Dashboard.changed(ports, session.ports.join(","))) ports.replaceChildren(...session.ports.map(port => {
			const chip = document.createElement("span");
			chip.className = "port";
			chip.textContent = `:${port}`;
			return chip;
		}));
		ports.hidden = session.ports.length === 0;
		Dom.one(".resources", view.card).textContent = `${session.processCount} processes · ${session.connections.length} sockets · network bytes ${session.networkBytesSupported ? "available" : "unavailable"}${session.lastActivityAt ? ` · last activity ${Format.clock(session.lastActivityAt)}` : ""}`;
		Dom.one(".process-tree", view.card).textContent = session.processes.map(process => `${process.pid} ← ${process.parentPid}  ${process.cpuPercent.toFixed(1)}%  ${Format.mib(process.rssBytes)} MiB  ${process.name}  ${process.command}`).join("\n") + (session.connections.length ? `\n\nSockets\n${session.connections.join("\n")}` : "");
		const attach = Dom.one(".attach", view.card);
		if (attach instanceof HTMLButtonElement) attach.disabled = session.state === "DEAD";
		const command = Dom.one(".attach-command", view.card);
		if (command instanceof HTMLButtonElement) command.disabled = !session.reconnectable;
		if (view.terminal.text !== session.output) view.terminal.render(session.output);
	}
	/**
	 * Build a session card with wired actions.
	 * @param {SessionSnapshot} session Session snapshot.
	 * @returns {SessionView} Card view.
	 * @throws {Error} When the template is invalid.
	 */
	createCard(session) {
		const template = Dom.one("#session-template");
		if (!(template instanceof HTMLTemplateElement)) throw new Error("Invalid session template");
		const source = template.content.firstElementChild;
		if (!(source instanceof HTMLElement)) throw new Error("Missing session card");
		const card = /** @type {HTMLElement} */ (source.cloneNode(true));
		const terminalElement = Dom.one(".terminal", card);
		if (!(terminalElement instanceof HTMLElement)) throw new Error("Invalid terminal");
		const view = {
			card,
			terminal: new AnsiTerminal(terminalElement)
		};
		Dom.one("#sessions").append(card);
		const more = /** @type {HTMLElement & {open?:boolean}} */ (Dom.one(".more", card));
		const copy = Dom.one(".copy", card);
		if (!(copy instanceof HTMLButtonElement)) throw new Error("Invalid copy button");
		copy.addEventListener("click", () => {
			navigator.clipboard.writeText(Dom.one(".command", card).textContent ?? "");
			Dashboard.confirm(copy);
			more.open = false;
		});
		Dom.one(".attach", card).addEventListener("click", () => {
			window.open(`/console?session=${encodeURIComponent(session.id)}`, Preferences.target());
		});
		[
			["view", "view"],
			["history", "history"],
			["attach-command", "attach"]
		].forEach(([selector, action]) => {
			Dom.one(`.${selector}`, card).addEventListener("click", async () => {
				const response = await fetch(`/api/sessions/${session.id}/${action}`, {
					method: "POST"
				});
				const payload =
					/**
					 * @type {{command?:string}}
					 */
					(await response.json());
				if (payload.command !== undefined) {
					await navigator.clipboard.writeText(payload.command);
					Dashboard.toast(`${action} command copied: ${payload.command}`);
				} else Dashboard.toast(`${action} failed for ${session.id}`, "bad");
				more.open = false;
			});
		});
		Dom.one(".kill", card).addEventListener("click", async () => {
			const response = await fetch(`/api/sessions/${session.id}/kill`, {
				method: "POST"
			});
			Dashboard.toast(response.ok ? `Killed ${session.id}` : `Kill failed for ${session.id}`, response.ok ? "info" : "bad");
		});
		const form = Dom.one(".exec", card);
		const input = /** @type {HTMLInputElement} */ (Dom.one(".exec-input", card));
		const run = /** @type {HTMLButtonElement} */ (Dom.one(".exec-run", card));
		const output = /** @type {HTMLElement} */ (Dom.one(".exec-output", card));
		form.addEventListener("submit", event => {
			event.preventDefault();
			Dashboard.exec(session.id, input, run, output);
		});
		const typeInput = /** @type {HTMLInputElement} */ (Dom.one(".type-input", card));
		const typeSend = /** @type {HTMLButtonElement} */ (Dom.one(".type-send", card));
		Dom.one(".type", card).addEventListener("submit", event => {
			event.preventDefault();
			const text = typeInput.value.trim();
			if (text === "") return;
			typeInput.value = "";
			Dashboard.type(session.id, {
				text
			}, typeSend);
		});
		const keysMenu = /** @type {HTMLElement & {open?:boolean}} */ (Dom.one(".type-keys", card));
		const keys = /** @type {[string, string][]} */ ([
			["Enter", "key-enter"],
			["Escape", "key-escape"],
			["Tab", "key-tab"],
			["C-c", "key-interrupt"],
			["Up", "key-up"],
			["Down", "key-down"]
		]);
		keys.forEach(([name, cls]) => {
			const chip = /** @type {HTMLButtonElement} */ (Dom.one(`.${cls}`, card));
			chip.addEventListener("click", () => {
				Dashboard.type(session.id, {
					key: name
				}, chip);
				keysMenu.open = false;
			});
		});
		this.cards.set(session.id, view);
		return view;
	}
	/**
	 * Run one command inside a session and show the captured result.
	 * @param {string} id Session id.
	 * @param {HTMLInputElement} input Command input.
	 * @param {HTMLButtonElement} run Run button.
	 * @param {HTMLElement} output Output element.
	 * @returns {Promise<void>}
	 */
	static exec = async (id, input, run, output) => {
		const command = input.value.trim();
		if (command === "") return;
		run.disabled = true;
		input.value = "";
		try {
			const response = await fetch(`/api/sessions/${id}/exec`, {
				method: "POST",
				headers: {
					"Content-Type": "application/json"
				},
				body: JSON.stringify({
					command
				})
			});
			const payload =
				/**
				 * @type {{detail?:string,output?:string,exitStatus?:number}}
				 */
				(await response.json());
			if (!response.ok) {
				Dashboard.toast(`Command failed: ${payload.detail ?? response.status}`, "bad");
				return;
			}
			output.hidden = false;
			/** @type {CardData} */
			(output.dataset).exit = String(payload.exitStatus);
			output.textContent = `$ ${command}\n${(payload.output ?? "").trimEnd()}\n[exit ${payload.exitStatus}]`;
		} catch {
			Dashboard.toast(`Command failed: network error`, "bad");
		} finally {
			run.disabled = false;
		}
	};
	/**
	 * Inject literal text or one key press into a session pane.
	 * @param {string} id Session id.
	 * @param {{text?:string,key?:string}} body Send payload.
	 * @param {HTMLButtonElement} button Triggering button.
	 * @returns {Promise<void>}
	 */
	static type = async (id, body, button) => {
		button.disabled = true;
		try {
			const response = await fetch(`/api/sessions/${id}/send`, {
				method: "POST",
				headers: {
					"Content-Type": "application/json"
				},
				body: JSON.stringify(body)
			});
			const payload =
				/**
				 * @type {{detail?:string}}
				 */
				(await response.json());
			if (!response.ok) {
				Dashboard.toast(`Send failed: ${payload.detail ?? response.status}`, "bad");
				return;
			}
			Dashboard.confirm(button, "Sent");
		} catch {
			Dashboard.toast("Send failed: network error", "bad");
		} finally {
			button.disabled = false;
		}
	};
	/**
	 * Set badge text and visibility.
	 * @param {HTMLElement} badge Badge element.
	 * @param {string} text Badge text.
	 * @returns {void}
	 */
	static badge = (badge, text) => {
		badge.textContent = text;
		badge.hidden = text === "";
	};
	/**
	 * Flash a successful inline confirmation on a button.
	 * @param {HTMLButtonElement} button Button.
	 * @param {string} [label] Confirmation text.
	 * @returns {void}
	 */
	static confirm = (button, label = "Copied") => {
		const previous = button.textContent;
		button.textContent = label;
		setTimeout(() => {
			button.textContent = previous;
		}, 1500);
	};
	/**
	 * Append a transient status toast.
	 * @param {string} message Message.
	 * @param {string} [kind] Tone.
	 * @returns {void}
	 */
	static toast = (message, kind = "info") => {
		const toast = document.createElement("div");
		toast.className = "toast"; /** @type {CardData} */
		(toast.dataset).kind = kind;
		toast.textContent = message;
		Dom.one("#toasts").append(toast);
		setTimeout(() => toast.remove(), 4000);
	};
	/**
	 * Update the last-update freshness chip.
	 * @param {number} receivedAt Last message timestamp.
	 * @returns {void}
	 */
	static freshness = receivedAt => {
		Dom.one("#updated-ago").textContent = `updated ${Format.age(Math.max(0, (Date.now() - receivedAt) / 1000))} ago`;
	};
	/**
	 * @param {number} value Byte count.
	 * @returns {string} MiB display value.
	 */
	static mib = value => Format.mib(value);
	/**
	 * @param {boolean} connected Connection state.
	 * @returns {void}
	 */
	static connection = connected => {
		const status = Dom.one(".connection");
		if (!(status instanceof HTMLElement)) throw new Error("Invalid status");
		const dataset =
			/**
			 * @type {{connected?:string}}
			 */
			(status.dataset);
		dataset.connected = String(connected);
		Dom.one("#connection-label").textContent = connected ? "Live" : "Reconnecting";
		const device = document.querySelector("#device-status");
		if (device !== null) device.textContent = connected ? "Paired and live" : "Reconnecting";
		const browser = document.querySelector("#settings-browser");
		if (browser !== null) browser.textContent = connected ? "Paired and live" : "Reconnecting";
	};
	/**
	 * Explain that the server refused this browser because it was never paired.
	 * @returns {void}
	 */
	static unpaired = () => {
		Dom.one("#connection-label").textContent = "Not paired — scan the QR code";
		const device = document.querySelector("#device-status");
		if (device !== null) device.textContent = "Not paired";
		const browser = document.querySelector("#settings-browser");
		if (browser !== null) browser.textContent = "Not paired";
	};
}
if (typeof window !== "undefined") {
	Fonts.install();
	Reflect.construct(Dashboard, []);
}
export {
	AnsiTerminal,
	Dashboard,
	Format,
	Sparkline
};
