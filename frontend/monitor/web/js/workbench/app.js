/** Accepted District mockups implemented as one domain-aware workbench. */
import { MonitorIcons } from "../icons.js";
import { MonitorFonts } from "../fonts.js";
import { ResourceSamples } from "../resource-samples.js";
import { TerminalOutput } from "../terminal-output.js";
import { ActivityHistory } from "../activity-history.js";
import { HistoryModel } from "../history-model.js";
import { MonitorModel } from "../monitor-model.js";
import { StateBadge } from "../state-badge.js";
import { FilterContext } from "../filter-context.js";
/** Validated workbench record fields; adapters retain domain ownership.
 * @typedef {Record<string,unknown>&{id?:string,name?:string,command_id?:string,request_id?:string,trace_id?:string,session_id?:string,session?:string,agent?:string,client?:string,provider?:string,state?:string,command?:string,tool?:string,method?:string,timestamp?:string,started_at?:string,outcome?:string,event?:string,result?:string,registration_id?:string,policy?:string,matcher?:string,last_run?:string,agentSession?:string,cwd?:string,backend?:string,seconds?:number,duration_seconds?:number|null,duration_ms?:number,timeout?:number,cpuPercent?:number,rssBytes?:number,exit_code?:number|null,cpuHistory?:unknown,rssHistory?:unknown,output?:string}} WorkbenchRecord
 */
/** Shared shell; each domain owns its records, columns and inspector content. */
class Shipyard {
  constructor() {
    this.store = new MonitorModel();
    this.lifetime = new AbortController();
    this.renderPending = false;
    this.selected = "";
    this.view = "home";
    this.tab = "";
    this.query = "";
    this.agent = "";
    this.state = "";
    this.sort = "cpu";
    this.demo = false;
    /** @type {WebSocket|null} */
    this.socket = null;
    /** @type {ActivityHistory|null} */
    this.historyView = null;
    this.historyAddress = "";
  }
  /** Canonical session projections. @returns {WorkbenchRecord[]} Loaded graph records. */
  get sessions() {
    return /** @type {WorkbenchRecord[]} */ (this.store.records("session"));
  }
  /** Normalize a source session snapshot. @param {WorkbenchRecord[]} rows Source records. */
  set sessions(rows) {
    this.store.ingest("session", rows);
  }
  /** Canonical command projections. @returns {WorkbenchRecord[]} Loaded graph records. */
  get commands() {
    return /** @type {WorkbenchRecord[]} */ (this.store.records("command"));
  }
  /** Normalize a source command snapshot. @param {WorkbenchRecord[]} rows Source records. */
  set commands(rows) {
    this.store.ingest("command", rows);
  }
  /** Canonical request projections. @returns {WorkbenchRecord[]} Loaded graph records. */
  get calls() {
    return /** @type {WorkbenchRecord[]} */ (this.store.records("request"));
  }
  /** Normalize a source request snapshot. @param {WorkbenchRecord[]} rows Source records. */
  set calls(rows) {
    this.store.ingest("request", rows);
  }
  /** Canonical hook projections. @returns {WorkbenchRecord[]} Loaded graph records. */
  get hooks() {
    return /** @type {WorkbenchRecord[]} */ (this.store.records("hook"));
  }
  /** Normalize a source hook snapshot. @param {WorkbenchRecord[]} rows Source records. */
  set hooks(rows) {
    this.store.ingest("hook", rows);
  }
  /** Canonical hook_run projections. @returns {WorkbenchRecord[]} Loaded graph records. */
  get runs() {
    return /** @type {WorkbenchRecord[]} */ (this.store.records("hook_run"));
  }
  /** Normalize a source hook_run snapshot. @param {WorkbenchRecord[]} rows Source records. */
  set runs(rows) {
    this.store.ingest("hook_run", rows);
  }
  /** Shared URL-addressable route. @returns {string} Current value. */
  get view() {
    return this.store.view.route ?? "home";
  }
  /** Publish a shared route change. @param {string} value Next value. */
  set view(value) {
    this.store.setView({ route: value });
  }
  /** Shared URL-addressable tab. @returns {string} Current value. */
  get tab() {
    return this.store.view.tab ?? "";
  }
  /** Publish a shared tab change. @param {string} value Next value. */
  set tab(value) {
    this.store.setView({ tab: value });
  }
  /** Shared URL-addressable query. @returns {string} Current value. */
  get query() {
    return this.store.view.query ?? "";
  }
  /** Publish a shared query change. @param {string} value Next value. */
  set query(value) {
    this.store.setView({ query: value });
  }
  /** Shared URL-addressable agent. @returns {string} Current value. */
  get agent() {
    return this.store.view.agent ?? "";
  }
  /** Publish a shared agent change. @param {string} value Next value. */
  set agent(value) {
    this.store.setView({ agent: value });
  }
  /** Shared URL-addressable state. @returns {string} Current value. */
  get state() {
    return this.store.view.state ?? "";
  }
  /** Publish a shared state change. @param {string} value Next value. */
  set state(value) {
    this.store.setView({ state: value });
  }
  /** Shared URL-addressable sort. @returns {string} Current value. */
  get sort() {
    return this.store.view.sort ?? "cpu";
  }
  /** Publish a shared sort change. @param {string} value Next value. */
  set sort(value) {
    this.store.setView({ sort: value });
  }
  /** Shared selected identity. @returns {string} Selected entity ID. */
  get selected() {
    return this.store.selection?.id ?? "";
  }
  /** Publish the canonical selected entity. @param {string} id Selected stable ID. */
  set selected(id) {
    this.store.select(id ? { kind: this.entityKind(), id } : null);
  }
  /** Resolve the entity namespace belonging to this panel. @returns {string} Entity kind. */
  entityKind() {
    return this.view === "hooks"
      ? this.tab === "runs"
        ? "hook_run"
        : "hook"
      : ({
          shells: "session",
          commands: "command",
          mcp: "request",
          home: "agent",
          activity: "process",
        }[this.view] ?? "agent");
  }
  /** Coalesce model notifications without re-entering DOM reconciliation. @returns {void} Schedules one render. */
  invalidate() {
    if (this.renderPending || this.lifetime.signal.aborted) return;
    this.renderPending = true;
    queueMicrotask(() => {
      this.renderPending = false;
      if (!this.lifetime.signal.aborted) this.render();
    });
  }
  /** Save filters and sorting into the same shared URL context used by links. @returns {void} Updates the address. */
  address() {
    const params = new URLSearchParams();
    if (this.selected) params.set("id", this.selected);
    if (this.tab) params.set("tab", this.tab);
    for (const key of [
      "agent",
      "state",
      "session",
      "command",
      "trace",
      "sort",
      "query",
    ]) {
      const value = this.store.view[key];
      if (value) params.set(key, value);
    }
    history.replaceState(
      null,
      "",
      `#/${this.view}${params.size ? `?${params}` : ""}`,
    );
  }
  /**
   * Resolve a required workbench element.
   * @param {string} id Element identifier.
   * @returns {HTMLElement} Required element.
   */
  static el = id => {
    const node = document.getElementById(id);
    if (!node) throw new Error(`Missing ${id}`);
    return node;
  };
  /**
   * Create a safe text-bearing element.
   * @param {string} tag Element type.
   * @param {string} text Plain text.
   * @param {string} kind CSS class.
   * @returns {HTMLElement} Safe element.
   */
  static node = (tag, text = "", kind = "") => {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = kind;
    return node;
  };
  /**
   * Create a safe text-bearing element.
   * @param {string} text Label.
   * @param {string} href Same-origin route.
   * @returns {HTMLElement} Link.
   */
  static link = (text, href) => {
    const node = Shipyard.node("a", text);
    node.setAttribute("href", href);
    return node;
  };
  /**
   * Create a safe text-bearing element.
   * @param {string} state Status label.
   * @returns {HTMLElement} Semantic badge.
   */
  static badge = state => StateBadge.render(document, state);

  /**
   * Create a safe text-bearing element.
   * @param {string} title Section heading.
   * @param {string} icon Sprite symbol.
   * @returns {HTMLElement} Section.
   */
  static section = (title, icon = "activity") => {
    const node = Shipyard.node("section", "", "shipyard-section");
    const h = Shipyard.node("h2");
    h.append(MonitorIcons.create(document, icon), Shipyard.node("span", title));
    node.append(h);
    return node;
  };
  /**
   * Create a safe text-bearing element.
   * @param {HTMLElement} host Parent.
   * @param {Array<[string,string|HTMLElement]>} pairs Aligned fields.
   * @returns {void}
   */
  static fields = (host, pairs) => {
    const dl = Shipyard.node("dl");
    for (const [label, value] of pairs) {
      const row = Shipyard.node("div");
      const dd = Shipyard.node("dd");
      if (typeof value === "string") dd.textContent = value;
      else dd.append(value);
      row.append(Shipyard.node("dt", label), dd);
      dl.append(row);
    }
    host.append(dl);
  };
  /**
   * Encode a domain selection in a shareable route.
   * @param {string} view Domain route.
   * @param {string} id Selected identity.
   * @returns {string} Route.
   */
  href(view, id = "") {
    if (id) {
      const kind =
        {
          shells: "session",
          commands: "command",
          mcp: "request",
          home: "agent",
        }[view] ?? (this.tab === "runs" ? "hook_run" : "hook");
      return this.store.href(view, { kind, id });
    }
    const query = new URLSearchParams();
    for (const key of ["agent", "session", "command", "trace", "query"]) {
      const value = this.store.view[key];
      if (value) query.set(key, value);
    }
    return `#/${view}${query.size ? `?${query}` : ""}`;
  }
  /**
   * Plot bounded observations without joining gaps or inventing timestamps.
   * @param {unknown} values Observed samples.
   * @param {string} label Accessible series description.
   * @returns {SVGSVGElement} Compact gap-aware series.
   */
  static spark = (values, label) => {
    const stats = ResourceSamples.summarize(values);
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 100 28");
    svg.setAttribute("class", "shipyard-spark");
    svg.setAttribute("role", "img");
    svg.setAttribute(
      "aria-label",
      `${label}: ${stats.count} measured samples; timing unavailable`,
    );
    const peak = Math.max(1, stats.peak ?? 0);
    /** @type {string[]} */
    let segment = [];
    const flush = () => {
      if (!segment.length) return;
      const line = document.createElementNS(
        "http://www.w3.org/2000/svg",
        "polyline",
      );
      line.setAttribute("points", segment.join(" "));
      svg.append(line);
      segment = [];
    };
    stats.points.forEach((value, index) => {
      if (value === null) {
        flush();
        return;
      }
      segment.push(
        `${(index / Math.max(1, stats.points.length - 1)) * 100},${26 - (value / peak) * 24}`,
      );
    });
    flush();
    return svg;
  };
  /**
   * Build metric panels from loaded records, keeping scope explicit.
   * @param {HTMLElement} host Inspector parent.
   * @param {WorkbenchRecord} row Current record.
   * @returns {void} Appends measured operational context.
   */
  cockpit(host, row) {
    const panel = Shipyard.section(
      "Execution cockpit · observed samples",
      "activity",
    );
    const grid = Shipyard.node("div", "", "shipyard-resource-pair");
    if (this.view === "hooks") {
      const observed = this.runs.filter(
        item => item.registration_id === (row.registration_id ?? row.id),
      );
      ResourceSamples.render(
        document,
        grid,
        "Hook latency",
        observed.map(item => item.duration_ms),
        value => `${value.toFixed(0)} ms`,
        "activity",
      );
      Shipyard.fields(panel, [
        ["Loaded runs", String(observed.length)],
        [
          "Blocked",
          String(observed.filter(item => item.result === "blocked").length),
        ],
        [
          "Allowed",
          String(observed.filter(item => item.result === "allowed").length),
        ],
      ]);
    } else if (this.view === "mcp") {
      const observed = this.calls.filter(item => item.tool === row.tool);
      ResourceSamples.render(
        document,
        grid,
        "Tool response time",
        observed.map(item => Number(item.seconds) * 1000),
        value => `${value.toFixed(0)} ms`,
        "activity",
      );
      Shipyard.fields(panel, [
        ["Loaded tool calls", String(observed.length)],
        [
          "Errors",
          String(observed.filter(item => item.outcome !== "ok").length),
        ],
      ]);
    } else {
      const session = this.sessions.find(item => item.id === row.session_id);
      const observed = this.commands.filter(
        item => item.session_id === row.session_id,
      );
      ResourceSamples.render(
        document,
        grid,
        "Related shell CPU",
        session?.cpuHistory,
        value => `${value.toFixed(1)}%`,
        "cpu",
      );
      ResourceSamples.render(
        document,
        grid,
        "Command durations",
        observed.map(item => item.duration_seconds),
        value => `${value.toFixed(1)} s`,
        "activity",
      );
    }
    panel.append(
      grid,
      Shipyard.node(
        "p",
        "Loaded observations only · gaps preserved · sample timing unavailable. Shell usage is not a per-command measurement.",
        "monitor-note",
      ),
    );
    host.append(panel);
  }
  /** Read only authenticated APIs; demo hook records are a separate endpoint. @returns {Promise<void>} */
  async start() {
    MonitorFonts.install("/monitor-assets/fonts/");
    this.context = new FilterContext(
      document,
      Shipyard.el("workbench-context"),
      key => {
        this.store.setView({ [key]: "" });
        this.selected = "";
        this.address();
      },
      (kind, id) =>
        this.store.href(
          { session: "shells", command: "commands", trace: this.view }[kind] ??
            this.view,
          { kind, id },
        ),
    );
    for (const topic of [
      "entities.changed",
      "view.changed",
      "selection.changed",
    ])
      this.store.bus.subscribe(
        topic,
        () => this.invalidate(),
        this.lifetime.signal,
      );
    for (const [view, label, icon] of /** @type {[string,string,string][]} */ ([
      ["home", "Home", "home"],
      ["shells", "Shells", "terminal"],
      ["hooks", "Hooks", "hook"],
      ["commands", "Commands", "code"],
      ["mcp", "MCP", "server"],
      ["activity", "Activity", "activity"],
    ])) {
      const link = Shipyard.link(label, this.href(view));
      link.prepend(MonitorIcons.create(document, icon));
      link.setAttribute("data-view", view);
      Shipyard.el("workbench-nav").append(link);
    }
    this.route();
    window.addEventListener("hashchange", () => this.route());
    Shipyard.el("workbench-search").addEventListener("input", event => {
      if (event.target instanceof HTMLInputElement)
        this.query = event.target.value;
      this.selected = "";
      this.address();
    });
    Shipyard.el("workbench-agent").addEventListener("change", event => {
      if (event.target instanceof HTMLSelectElement)
        this.agent = event.target.value;
      this.selected = "";
      this.address();
    });
    Shipyard.el("workbench-state").addEventListener("change", event => {
      if (event.target instanceof HTMLSelectElement)
        this.state = event.target.value;
      this.selected = "";
      this.address();
    });
    Shipyard.el("workbench-sort").addEventListener("change", event => {
      if (event.target instanceof HTMLSelectElement)
        this.sort = event.target.value;
      this.address();
    });
    this.socket = new WebSocket(
      `${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws`,
    );
    this.socket.addEventListener("message", event => {
      try {
        const data = JSON.parse(String(event.data));
        if (!Array.isArray(data.sessions) || !Array.isArray(data.commands))
          return;
        this.store.transaction(() => {
          this.sessions = data.sessions;
          this.commands = data.commands;
        });
        this.render();
      } catch {
        Shipyard.el("workbench-connection").textContent =
          "Invalid session snapshot";
      }
    });
    this.socket.addEventListener("close", () => {
      Shipyard.el("workbench-connection").textContent =
        "Disconnected · retained data";
    });
    window.addEventListener(
      "pagehide",
      () => {
        this.socket?.close();
        this.historyView?.close();
        this.lifetime.abort();
        this.store.bus.destroy();
      },
      {
        once: true,
      },
    );
    try {
      const response = await fetch("/api/monitor/demo", {
        credentials: "same-origin",
      });
      if (response.ok) {
        const data = await response.json();
        if (data.demo === true) {
          this.demo = true;
          this.hooks = data.registrations ?? [];
          this.runs = data.runs ?? [];
        }
      }
    } catch {
      this.demo = false;
    }
    try {
      const response = await fetch("/api/mcp/history?limit=1000&scope=all", {
        credentials: "same-origin",
      });
      if (response.ok) {
        const data = await response.json();
        this.calls = Array.isArray(data.calls) ? data.calls : [];
      }
    } catch {
      /** @type {WorkbenchRecord[]} */
      this.calls = [];
    }
    this.invalidate();
  }
  /** Restore navigation and selection from the address. @returns {void} */
  route() {
    const sheet = Shipyard.el("workbench-sheet");
    if (sheet instanceof HTMLDialogElement && sheet.open) sheet.close();
    const [view = "home", query = ""] = location.hash
      .replace(/^#\//u, "")
      .split("?");
    const route = [
      "home",
      "shells",
      "hooks",
      "commands",
      "mcp",
      "activity",
    ].includes(view)
      ? view
      : "home";
    const params = new URLSearchParams(query);
    this.store.transaction(() => {
      this.store.setView({
        route,
        tab: params.get("tab") ?? "",
        query: params.get("query") ?? "",
        agent: params.get("agent") ?? "",
        session: params.get("session") ?? "",
        command: params.get("command") ?? "",
        trace: params.get("trace") ?? "",
        state: params.get("state") ?? "",
        sort: params.get("sort") ?? "cpu",
      });
      this.selected =
        params.get("id") ??
        (route === "activity" ? (params.get("process") ?? "") : "");
    });
    const search = Shipyard.el("workbench-search");
    if (search instanceof HTMLInputElement) search.value = this.query;
    if (this.historyView) {
      this.historyView.close();
      this.historyView = null;
    }
    this.invalidate();
  }
  /** Return the retained records belonging to the selected domain.
   * @returns {WorkbenchRecord[]} Domain records.
   */
  records() {
    if (this.view === "home")
      return [
        ...new Set(this.sessions.map(row => String(row.agent ?? "Unknown"))),
      ].map(agent => {
        const own = this.sessions.filter(row => row.agent === agent);
        return {
          id: agent,
          agent,
          command: `${own.length} sessions`,
          state: own.some(row => row.state === "EXECUTING")
            ? "EXECUTING"
            : "IDLE",
          cpuPercent: own.reduce(
            (sum, row) => sum + Number(row.cpuPercent ?? 0),
            0,
          ),
          rssBytes: own.reduce(
            (sum, row) => sum + Number(row.rssBytes ?? 0),
            0,
          ),
        };
      });
    if (this.view === "shells")
      return /** @type {WorkbenchRecord[]} */ (
        this.store.records("session", this.store.view)
      );
    if (this.view === "hooks")
      return /** @type {WorkbenchRecord[]} */ (
        this.store.records(
          this.tab === "runs" ? "hook_run" : "hook",
          this.store.view,
        )
      );
    if (this.view === "commands")
      return [
        .../** @type {WorkbenchRecord[]} */ (
          this.store.records("command", this.store.view)
        ),
      ].sort((a, b) =>
        String(b.started_at).localeCompare(String(a.started_at)),
      );
    if (this.view === "mcp")
      return /** @type {WorkbenchRecord[]} */ (
        this.store.records("request", this.store.view)
      );
    return [...this.commands].sort((a, b) =>
      String(b.started_at).localeCompare(String(a.started_at)),
    );
  }
  /** Reconcile the shared workspace with domain-specific records. @returns {void} */
  render() {
    /** @type {Record<string,string>} */
    const titles = {
      home: "Workspace overview",
      shells: "Shells",
      hooks: "Hooks",
      commands: "Command executions",
      mcp: "MCP traffic",
      activity: "Activity",
    };
    Shipyard.el("workbench-crumb").textContent =
      titles[this.view] ?? "Workspace";
    document.title = `${titles[this.view]} · District Shipyard`;
    for (const link of document.querySelectorAll("#workbench-nav a"))
      link.setAttribute(
        "aria-current",
        link.getAttribute("data-view") === this.view ? "page" : "false",
      );
    for (const link of document.querySelectorAll("#workbench-nav a")) {
      const view = link.getAttribute("data-view");
      if (view) link.setAttribute("href", this.href(view));
    }
    this.context?.update(this.store.view);
    Shipyard.el("workbench-source").textContent = this.demo
      ? "MOCK DATA · Design review · Read-only"
      : "Authenticated service data";
    Shipyard.el("workbench-connection").textContent = this.demo
      ? "● Demo environment"
      : "● Connected";
    Shipyard.el("workbench-desk").setAttribute("data-domain", this.view);
    document.body.setAttribute("data-view", this.view);
    const historyHost = Shipyard.el("workbench-history");
    historyHost.hidden = this.view !== "activity";
    if (this.view === "activity") {
      if (this.historyView === null) {
        this.historyView?.close();
        this.historyAddress = location.hash;
        this.historyView = new ActivityHistory(
          document,
          historyHost,
          fetch,
          this.store,
        );
        this.historyView
          .mount(new URLSearchParams(location.hash.split("?")[1] ?? ""))
          .catch(error => this.historyView?.fail(error));
      }
      Shipyard.el("workbench-count").textContent =
        "Recorded history · timestamped samples";
      return;
    }
    this.historyView?.close();
    this.historyView = null;
    this.historyAddress = "";
    const summary = Shipyard.el("workbench-summary");
    summary.replaceChildren();
    const labels =
      this.view === "hooks"
        ? [
            `${this.hooks.length} registrations`,
            `${new Set(this.hooks.map(row => row.provider)).size} agent targets`,
            `${this.runs.length} retained executions`,
          ]
        : this.view === "mcp"
          ? [
              `${this.calls.length} retained calls`,
              `${this.calls.filter(row => row.outcome !== "ok").length} errors`,
              `${new Set(this.calls.map(row => row.client)).size} clients`,
            ]
          : [
              `${this.sessions.length} shells`,
              `${this.sessions.filter(row => row.state === "EXECUTING").length} executing`,
              `${this.commands.length} command runs`,
              `${this.sessions.reduce((sum, row) => sum + Number(row.cpuPercent ?? 0), 0).toFixed(1)}% CPU`,
              `${(this.sessions.reduce((sum, row) => sum + Number(row.rssBytes ?? 0), 0) / 1048576).toFixed(0)} MiB memory`,
            ];
    for (const [index, label] of labels.entries()) {
      const part = Shipyard.node("span", "", "shipyard-counter");
      const [value, ...description] = label.split(" ");
      const icon =
        this.view === "hooks"
          ? "hook"
          : this.view === "mcp"
            ? "server"
            : (["terminal", "play", "code", "cpu", "memory"][index] ??
              "activity");
      part.append(
        MonitorIcons.create(document, icon),
        Shipyard.node("strong", value),
        Shipyard.node("span", description.join(" ")),
      );
      summary.append(part);
    }
    const tabs = Shipyard.el("workbench-tabs");
    tabs.replaceChildren();
    /** @type {[string,string][]} */
    const options =
      this.view === "hooks"
        ? [
            ["", "Registrations"],
            ["runs", "Executions"],
          ]
        : [["", this.view === "mcp" ? "History" : "Overview"]];
    for (const [key, label] of options) {
      const button = Shipyard.node("button", label);
      button.setAttribute("aria-pressed", String(key === this.tab));
      button.addEventListener("click", () => {
        location.hash = `/${this.view}?tab=${key}`;
      });
      tabs.append(button);
    }
    const records = this.records();
    if (this.view === "shells")
      records.sort((a, b) =>
        this.sort === "name"
          ? String(a.id).localeCompare(String(b.id))
          : Number(this.sort === "memory" ? b.rssBytes : b.cpuPercent) -
            Number(this.sort === "memory" ? a.rssBytes : a.cpuPercent),
      );
    const requested = this.selected;
    const selected = requested
      ? records.find(row => Shipyard.key(row) === requested)
      : records[0];
    if (selected && !requested) {
      this.selected = Shipyard.key(selected);
      this.address();
    }
    Shipyard.el("workbench-list-heading").replaceChildren(
      MonitorIcons.create(
        document,
        this.view === "hooks"
          ? "hook"
          : this.view === "mcp"
            ? "server"
            : "terminal",
      ),
      Shipyard.node("strong", `${titles[this.view]} (${records.length})`),
    );
    const names = [...this.store.list("agent").map(entity => entity.id)];
    const agent = Shipyard.el("workbench-agent");
    if (!(agent instanceof HTMLSelectElement))
      throw new Error("Missing agent select");
    if (agent.options.length !== names.length + 1) {
      agent.replaceChildren(
        new Option("All agents", ""),
        ...names.map(name => new Option(name, name)),
      );
    }
    agent.value = this.agent;
    const stateFilter = Shipyard.el("workbench-state");
    if (stateFilter instanceof HTMLSelectElement)
      stateFilter.value = this.state.toUpperCase();
    const sortFilter = Shipyard.el("workbench-sort");
    if (sortFilter instanceof HTMLSelectElement) sortFilter.value = this.sort;
    const columns =
      this.view === "hooks"
        ? this.tab === "runs"
          ? ["Time / Run", "Event", "Result", "Latency"]
          : ["Hook", "Native event", "Target", "Policy", "Last run"]
        : this.view === "shells"
          ? ["Session", "Agent", "Current command", "State", "CPU", "RSS"]
          : this.view === "home"
            ? ["Agent", "Agent / Command", "State", "CPU", "RSS"]
            : this.view === "mcp"
              ? [
                  "Time / Request",
                  "Tool / method",
                  "Client",
                  "Outcome",
                  "Duration",
                ]
              : [
                  "Started / ID",
                  "Command",
                  "Agent / shell",
                  "Result",
                  "Duration",
                ];
    const head = Shipyard.node("tr");
    for (const label of columns) {
      const th = Shipyard.node("th", label);
      th.setAttribute("scope", "col");
      head.append(th);
    }
    Shipyard.el("workbench-columns").replaceChildren(head);
    Shipyard.el("workbench-records").replaceChildren(
      ...records.map(row => this.row(row)),
    );
    Shipyard.el("workbench-count").textContent =
      `${records.length} records · ${this.agent || "all agents"}${this.query ? " · filtered" : ""}`;
    this.detail(selected);
    const center = Shipyard.el("workbench-home-center");
    center.hidden = this.view !== "home";
    Shipyard.el("workbench-desk").setAttribute(
      "data-home",
      String(this.view === "home"),
    );
    if (this.view === "home") {
      center.replaceChildren();
      const attention = Shipyard.section("Needs attention", "hook");
      for (const record of this.commands
        .filter(item => item.exit_code !== 0)
        .slice(0, 3)) {
        const line = Shipyard.node("p", "", "monitor-note");
        line.append(
          Shipyard.badge(record.exit_code === null ? "Running" : "Failed"),
          document.createTextNode(" "),
          Shipyard.link(
            String(record.command),
            this.href("commands", String(record.command_id)),
          ),
          Shipyard.node(
            "span",
            `${record.agent} · ${record.session_id}`,
            "shipyard-sub",
          ),
        );
        attention.append(line);
      }
      if (!attention.querySelector("p"))
        attention.append(
          Shipyard.node(
            "p",
            "No failed or running commands in loaded history.",
            "monitor-note",
          ),
        );
      center.append(attention);
      const feed = Shipyard.section("Cross-domain activity", "activity");
      for (const record of this.commands.slice(-8).reverse()) {
        const line = Shipyard.node("p", "", "monitor-note");
        line.append(
          Shipyard.node("time", String(record.started_at).slice(11, 19)),
          document.createTextNode(" · "),
          Shipyard.link(
            String(record.command_id),
            this.href("commands", String(record.command_id)),
          ),
          Shipyard.node(
            "span",
            `${record.command} · ${record.agent}`,
            "shipyard-sub",
          ),
        );
        feed.append(line);
      }
      center.append(feed);
    }
  }
  /**
   * Read the stable identity of a domain record.
   * @param {WorkbenchRecord} row Record.
   * @returns {string} Stable identity.
   */
  static key = row =>
    String(row.id ?? row.command_id ?? row.request_id ?? row.timestamp ?? "");
  /**
   * Create a safe text-bearing element.
   * @param {WorkbenchRecord} row Record.
   * @returns {HTMLElement} Table row.
   */
  row(row) {
    const tr = Shipyard.node("tr");
    tr.setAttribute(
      "data-selected",
      String(Shipyard.key(row) === this.selected),
    );
    const first = Shipyard.node("td");
    const identity = Shipyard.node("div", "", "shipyard-record");
    const name = String(
      this.view === "hooks"
        ? this.tab === "runs"
          ? row.id
          : (row.name ?? row.id)
        : this.view === "shells" || this.view === "home"
          ? row.id
          : (row.started_at ?? row.timestamp ?? row.id),
    );
    const button = Shipyard.node(
      "button",
      /^\d{4}-\d{2}-\d{2}T/u.test(name)
        ? new Date(name).toLocaleTimeString([], { hour12: false })
        : name,
    );
    button.addEventListener("click", () => {
      this.selected = Shipyard.key(row);
      history.replaceState(
        null,
        "",
        this.href(this.view, this.selected) +
          (this.tab ? `&tab=${this.tab}` : ""),
      );
      this.render();
      if (matchMedia("(width < 900px)").matches) {
        const detail = Shipyard.el("workbench-detail");
        Shipyard.el("workbench-sheet-content").append(detail);
        const sheet = Shipyard.el("workbench-sheet");
        if (sheet instanceof HTMLDialogElement) sheet.showModal();
      }
    });
    identity.append(
      MonitorIcons.create(
        document,
        this.view === "hooks" ? "hook" : "terminal",
      ),
      button,
    );
    button.setAttribute("aria-label", `Inspect ${Shipyard.key(row)}`);
    if (this.view === "shells") {
      identity.append(
        Shipyard.node(
          "span",
          String(row.agent ?? "Unknown"),
          "shipyard-agent-label",
        ),
      );
      const command = Shipyard.node(
        "span",
        String(row.command ?? "No current command"),
        "shipyard-record-command",
      );
      command.title = String(row.command ?? "No current command");
      const directory = Shipyard.node(
        "span",
        String(row.cwd ?? "Directory unavailable"),
        "shipyard-record-directory",
      );
      directory.title = String(row.cwd ?? "Directory unavailable");
      first.append(identity, directory, command);
    } else
      first.append(
        identity,
        Shipyard.node("span", Shipyard.key(row), "shipyard-sub"),
      );
    tr.append(first);
    const cells =
      this.view === "hooks"
        ? this.tab === "runs"
          ? [row.event, row.result, `${row.duration_ms} ms`]
          : [row.event, row.provider, row.policy, row.last_run]
        : this.view === "shells"
          ? [
              row.agent,
              row.command,
              row.state,
              `${Number(row.cpuPercent).toFixed(1)}%`,
              `${(Number(row.rssBytes) / 1048576).toFixed(0)} MiB`,
            ]
          : this.view === "home"
            ? [
                `${row.agent} · ${row.command}`,
                row.state,
                `${Number(row.cpuPercent).toFixed(1)}%`,
                `${(Number(row.rssBytes) / 1048576).toFixed(0)} MiB`,
              ]
            : this.view === "mcp"
              ? [
                  row.tool ?? row.method,
                  row.client,
                  row.outcome,
                  `${Math.round(Number(row.seconds) * 1000)} ms`,
                ]
              : [
                  row.command,
                  `${row.agent} · ${row.session_id}`,
                  row.exit_code === null
                    ? "Running"
                    : row.exit_code === 0
                      ? "Success"
                      : "Failed",
                  `${Number(row.duration_seconds ?? 0).toFixed(1)} s`,
                ];
    for (const [index, value] of cells.entries()) {
      const td = Shipyard.node("td");
      const text = String(value ?? "—");
      td.title = text;
      if (
        [
          "EXECUTING",
          "IDLE",
          "DEAD",
          "Success",
          "Failed",
          "Running",
          "ok",
          "blocked",
          "allowed",
          "error",
          "tool_error",
        ].includes(text)
      )
        td.append(Shipyard.badge(text));
      else if (this.view === "shells" && index === 0) {
        const agent = Shipyard.node("span", "", "shipyard-agent-name");
        agent.append(
          MonitorIcons.agent(document, text),
          Shipyard.node("span", text),
        );
        td.append(agent);
      } else if (this.view === "shells" && index === 1) {
        const command = Shipyard.node("span", "", "shipyard-current-command");
        command.append(
          MonitorIcons.create(document, "code"),
          Shipyard.node("span", text),
        );
        td.append(command);
      } else td.textContent = text;
      tr.append(td);
    }
    const samples =
      this.view === "shells"
        ? row.cpuHistory
        : this.view === "hooks"
          ? this.runs
              .filter(item => item.registration_id === row.id)
              .map(item => item.duration_ms)
          : this.view === "mcp"
            ? this.calls
                .filter(item => item.tool === row.tool)
                .map(item => Number(item.seconds) * 1000)
            : this.commands
                .filter(item => item.session_id === row.session_id)
                .map(item => item.duration_seconds);
    if (this.view !== "home")
      tr.lastElementChild?.append(
        Shipyard.spark(
          samples,
          this.view === "shells" ? "Shell CPU" : "Related retained durations",
        ),
      );
    return tr;
  }
  /**
   * Resolve a required workbench element.
   * @param {WorkbenchRecord|undefined} row Selected record.
   * @returns {void}
   */
  detail(row) {
    const host = Shipyard.el("workbench-detail");
    host.replaceChildren();
    if (!row) {
      host.append(
        Shipyard.node(
          "h1",
          this.view === "hooks"
            ? "No hook registrations available"
            : "No matching records",
        ),
        Shipyard.node(
          "p",
          this.view === "hooks"
            ? "Hook registrations need a dedicated service adapter. Shell sessions are not hook definitions."
            : "Change the search or agent filter.",
          "monitor-note",
        ),
      );
      return;
    }
    const title = Shipyard.node("h1");
    title.append(
      MonitorIcons.create(
        document,
        this.view === "hooks" ? "hook" : "terminal",
      ),
      Shipyard.node(
        "span",
        String(
          this.view === "shells"
            ? row.id
            : (row.name ?? row.tool ?? row.command ?? row.id),
        ),
      ),
    );
    const heading = Shipyard.node("header", "", "shipyard-detail-heading");
    heading.append(
      title,
      Shipyard.node("span", Shipyard.key(row), "shipyard-detail-context"),
    );
    host.append(heading);
    const tabs = Shipyard.node("div", "", "shipyard-tabs");
    const choices =
      this.view === "hooks"
        ? this.tab === "runs"
          ? ["Overview", "Payload", "Response", "Related"]
          : ["Overview", "Configuration", "Runs"]
        : this.view === "shells" || this.view === "home"
          ? ["Terminal", "Processes", "Resources", "Related"]
          : ["Overview", "Request", "Response", "Related"];
    for (const name of choices) {
      const button = Shipyard.node("button", name);
      button.setAttribute(
        "aria-pressed",
        String(name === "Overview" || name === "Terminal"),
      );
      button.addEventListener("click", () => {
        for (const b of tabs.querySelectorAll("button"))
          b.setAttribute("aria-pressed", String(b === button));
        const destination = [...host.querySelectorAll("h2")].find(h =>
          h.textContent.toLowerCase().includes(name.toLowerCase()),
        );
        destination?.scrollIntoView({ block: "nearest" });
      });
      tabs.append(button);
    }
    host.append(tabs);
    if (this.view === "shells") {
      title.append(
        Shipyard.link(
          String(row.agent),
          `#/commands?agent=${encodeURIComponent(String(row.agent))}`,
        ),
        Shipyard.badge(String(row.state)),
      );
      title
        .querySelector("a")
        ?.prepend(MonitorIcons.agent(document, String(row.agent)));
      const subtitle = host.querySelector(".shipyard-detail-context");
      if (subtitle) subtitle.textContent = `${row.agentSession} · ${row.cwd}`;
    }
    if (["hooks", "commands", "mcp"].includes(this.view))
      this.cockpit(host, row);
    if (this.view === "hooks") {
      const info = Shipyard.section(
        this.tab === "runs" ? "Run details" : "Registration",
        "hook",
      );
      Shipyard.fields(info, [
        ["Provider", String(row.provider ?? "Codex")],
        ["Native event", String(row.event)],
        ["Result / policy", String(row.result ?? row.policy)],
        ["Registration", String(row.registration_id ?? row.id)],
        ["Consumer", "district"],
        ["Timeout", `${row.timeout ?? 5} s`],
        ["Matcher", String(row.matcher ?? "Bash")],
        ["Scope", "workspace"],
      ]);
      host.append(info);
      if (this.tab === "runs") {
        for (const [label, key] of /** @type {[string,string][]} */ ([
          ["Request payload", "payload"],
          ["Native response", "response"],
        ])) {
          const section = Shipyard.section(label, "code");
          section.append(
            Shipyard.node(
              "pre",
              JSON.stringify(row[key] ?? {}, null, 2),
              "shipyard-code",
            ),
          );
          host.append(section);
        }
        this.related(host, String(row.session_id), String(row.command_id));
      } else {
        const config = Shipyard.section("Configuration", "settings");
        config.append(
          Shipyard.node(
            "pre",
            JSON.stringify(
              {
                event: row.event,
                command: row.command,
                matcher: row.matcher,
                timeout: row.timeout,
                fail_closed: row.policy === "Block",
              },
              null,
              2,
            ),
            "shipyard-code",
          ),
        );
        host.append(config);
        const runs = Shipyard.section("Recent executions", "activity");
        for (const run of this.runs.filter(
          candidate => candidate.registration_id === row.id,
        )) {
          const line = Shipyard.node("p", "", "monitor-note");
          line.append(
            Shipyard.link(String(run.id), `#/hooks?id=${run.id}&tab=runs`),
            document.createTextNode(
              ` · ${run.result} · ${run.duration_ms} ms · ${run.last_run}`,
            ),
          );
          runs.append(line);
        }
        host.append(runs);
      }
      return;
    }
    if (this.view === "home") {
      const sessions = this.sessions.filter(item => item.agent === row.agent);
      const group = Shipyard.section("Agent sessions", "terminal");
      for (const session of sessions) {
        const line = Shipyard.node("p", "", "monitor-note");
        line.append(
          Shipyard.link(
            String(session.id),
            this.href("shells", String(session.id)),
          ),
          document.createTextNode(` · ${session.state} · ${session.command}`),
        );
        group.append(line);
      }
      host.append(group);
      const attention = Shipyard.section("Related command executions", "code");
      for (const command of this.commands
        .filter(item => item.agent === row.agent)
        .slice(-6)
        .reverse()) {
        const line = Shipyard.node("p", "", "monitor-note");
        line.append(
          Shipyard.link(
            String(command.command_id),
            this.href("commands", String(command.command_id)),
          ),
          document.createTextNode(
            ` · ${command.command} · exit ${command.exit_code ?? "running"}`,
          ),
        );
        attention.append(line);
      }
      host.append(attention);
      return;
    }
    if (this.view === "shells") {
      const meta = Shipyard.section("Session identity", "terminal");
      Shipyard.fields(meta, [
        [
          "Agent",
          Shipyard.link(
            String(row.agent),
            `#/commands?agent=${encodeURIComponent(String(row.agent))}`,
          ),
        ],
        ["Conversation", String(row.agentSession)],
        ["State", Shipyard.badge(String(row.state))],
        ["Directory", String(row.cwd)],
        ["Backend", String(row.backend)],
      ]);
      const identity = Shipyard.node("details", "", "shipyard-identity");
      identity.append(Shipyard.node("summary", "Session identity"), meta);
      const pair = Shipyard.node("div", "", "shipyard-resource-pair");
      ResourceSamples.render(
        document,
        pair,
        "CPU usage",
        row.cpuHistory,
        value => `${value.toFixed(1)}%`,
        "cpu",
        HistoryModel.href(String(row.id), "cpu"),
      );
      ResourceSamples.render(
        document,
        pair,
        "Resident memory",
        row.rssHistory,
        value => `${(value / 1048576).toFixed(0)} MiB`,
        "memory",
        HistoryModel.href(String(row.id), "memory"),
      );
      host.append(pair);
      const io = Shipyard.section(`Terminal — ${row.id}`, "terminal");
      io.append(
        TerminalOutput.render(
          document,
          String(row.output || "No output retained."),
        ),
      );
      host.append(io);
      const commands = Shipyard.section("Command history", "code");
      const table = Shipyard.node("table", "", "shipyard-table");
      const head = Shipyard.node("tr");
      for (const label of [
        "ID",
        "Started",
        "Duration",
        "Command",
        "State",
        "Exit",
      ]) {
        const cell = Shipyard.node("th", label);
        cell.setAttribute("scope", "col");
        head.append(cell);
      }
      const thead = Shipyard.node("thead");
      thead.append(head);
      table.append(thead);
      const body = Shipyard.node("tbody");
      for (const run of this.commands
        .filter(candidate => candidate.session_id === row.id)
        .slice(-4)
        .reverse()) {
        const line = Shipyard.node("tr");
        const id = Shipyard.node("td");
        id.append(
          Shipyard.link(
            String(run.command_id),
            this.href("commands", String(run.command_id)),
          ),
        );
        const state = Shipyard.node("td");
        state.append(
          Shipyard.badge(run.exit_code === null ? "Running" : "Exited"),
        );
        line.append(
          id,
          Shipyard.node("td", String(run.started_at).slice(11, 19)),
          Shipyard.node("td", `${Number(run.duration_seconds).toFixed(1)} s`),
          Shipyard.node("td", String(run.command)),
          state,
          Shipyard.node("td", String(run.exit_code ?? "—")),
        );
        body.append(line);
      }
      table.append(body);
      commands.append(table);
      host.append(commands);
      host.append(identity);
      this.related(host, String(row.id));
      return;
    }
    const meta = Shipyard.section("Execution summary", "code");
    const session = String(row.session_id ?? row.session ?? "");
    Shipyard.fields(meta, [
      ["Agent / client", String(row.agent ?? row.client ?? "—")],
      [
        "Shell session",
        session
          ? Shipyard.link(session, this.href("shells", session))
          : "Not correlated",
      ],
      ["Command / request", Shipyard.key(row)],
      ["Trace", String(row.trace_id ?? "Not recorded")],
      [
        "Outcome",
        Shipyard.badge(
          String(row.outcome ?? (row.exit_code === 0 ? "Success" : "Failed")),
        ),
      ],
    ]);
    host.append(meta);
    const code = Shipyard.section(
      this.view === "mcp" ? "Retained request metadata" : "Command",
      "code",
    );
    code.append(
      Shipyard.node(
        "pre",
        this.view === "mcp"
          ? JSON.stringify(row, null, 2)
          : String(row.command),
        "shipyard-code",
      ),
    );
    host.append(code);
    this.related(host, session, String(row.command_id ?? ""));
  }
  /**
   * Create a titled inspector section.
   * @param {HTMLElement} host Parent.
   * @param {string} session Session identity.
   * @param {string} command Command identity.
   * @returns {void}
   */
  related(host, session, command = "") {
    const section = Shipyard.section("Related records", "external");
    /** @type {Array<[string,string|HTMLElement]>} */
    const pairs = [];
    if (session)
      pairs.push([
        "Shell",
        Shipyard.link(session, this.href("shells", session)),
      ]);
    if (command)
      pairs.push([
        "Command",
        Shipyard.link(command, this.href("commands", command)),
      ]);
    for (const run of this.runs.filter(candidate =>
      command
        ? candidate.command_id === command
        : candidate.session_id === session,
    ))
      pairs.push([
        "Hook execution",
        Shipyard.link(String(run.id), `#/hooks?id=${run.id}&tab=runs`),
      ]);
    for (const call of this.calls
      .filter(candidate => candidate.session === session)
      .slice(0, 3))
      pairs.push([
        "MCP request",
        Shipyard.link(
          String(call.request_id),
          this.href("mcp", String(call.request_id)),
        ),
      ]);
    Shipyard.fields(section, pairs);
    if (this.view === "shells") {
      section.classList.add("shipyard-related-strip");
      const links = Shipyard.node("div", "", "shipyard-related-links");
      for (const [label, value] of pairs) {
        const entry = Shipyard.node("span", "", "shipyard-related-entry");
        entry.append(
          Shipyard.node("span", label),
          typeof value === "string" ? Shipyard.node("span", value) : value,
        );
        links.append(entry);
      }
      section.querySelector("dl")?.remove();
      section.append(links);
    }
    host.append(section);
  }
}
const app = new Shipyard();
Shipyard.el("workbench-sheet").addEventListener("close", () =>
  Shipyard.el("workbench-desk").append(Shipyard.el("workbench-detail")),
);
app.start().catch(error => {
  Shipyard.el("workbench-connection").textContent =
    error instanceof Error ? error.message : "Unable to load";
});
