/** Shared historical process analysis backed by authenticated Activity queries. */
import { HistoryModel } from "./history-model.js";
import { MonitorIcons } from "./icons.js";
import { HistoryResources } from "./history-resources.js";
import { TerminalOutput } from "./terminal-output.js";
import { MonitorModel } from "./monitor-model.js";
/** @typedef {import("./history-model.js").HistoryPoint} HistoryPoint */
/** @typedef {import("./history-model.js").HistorySelection} HistorySelection */
/** @typedef {{key:string,sessionId:string,pid:number,parentPid:number,name:string,command:string,t:number,cpuMilli:number,rssBytes:number,readBytes:number,writeBytes:number,state:string}} HistoryProcess */
class ActivityHistory {
  /**
   * Own one cancellable history view and its local selection.
   * @param {Document} doc Host document.
   * @param {HTMLElement} host History region.
   * @param {typeof fetch} fetcher Authenticated transport.
   * @param {MonitorModel|null} model Shared application graph and event bus.
   */
  constructor(doc, host, fetcher = fetch, model = null) {
    this.ownsModel = model === null;
    this.model = model ?? new MonitorModel();
    this.doc = doc;
    this.host = host;
    this.fetcher = fetcher.bind(globalThis);
    this.controller = new AbortController();
    /** @type {HistoryProcess[]} */ this.processes = [];
    /** @type {Map<string,HistoryPoint[]>} */ this.series = new Map();
    /** @type {Map<string,HistoryPoint[]>} */ this.lanes = new Map();
    /** @type {{t:number,text:string}[]} */ this.io = [];
    /** @type {HistorySelection} */ this.selection = {
      kind: "cursor",
      at: Date.now(),
    };
    this.from = Date.now() - 3600000;
    this.to = Date.now();
    this.session = "";
    this.metric = "cpu";
    this.key = "";
    this.network = false;
    this.collapsed = new Set();
    /** @type {Map<string,import("./resource-widget.js").ResourceWidget>} */
    this.widgets = new Map();
    this.ioNotice = "";
    this.loading = false;
    this.fit = true;
    this.interval = 2000;
    this.model.bus.subscribe(
      "timeline.changed",
      () => {
        const context = this.model.timeline;
        if (
          context &&
          context.session === this.session &&
          context.process === this.key
        )
          this.applySelection(context.selection);
      },
      this.controller.signal,
    );
  }
  /** Cancel requests when the owner navigates away. @returns {void} */
  close() {
    this.controller.abort();
    for (const widget of this.widgets.values()) widget.destroy();
    this.widgets.clear();
    this.host.replaceChildren();
    if (this.ownsModel) this.model.bus.destroy();
  }
  /**
   * Create an inert DOM element.
   * @param {string} tag Element name.
   * @param {string} text Literal label.
   * @param {string} kind CSS class.
   * @returns {HTMLElement} Safe element.
   */
  node(tag, text = "", kind = "") {
    const element = this.doc.createElement(tag);
    element.textContent = text;
    element.className = kind;
    return element;
  }
  /**
   * Fetch a validated top-level object with cancellation.
   * @param {string} path Same-origin API path.
   * @returns {Promise<Record<string,unknown>>} Response object.
   */
  async read(path) {
    const response = await this.fetcher(path, {
      signal: this.controller.signal,
      headers: { Accept: "application/json" },
    });
    if (!response.ok)
      throw new Error(`History unavailable (${response.status})`);
    const value = await response.json();
    if (!value || typeof value !== "object" || Array.isArray(value))
      throw new Error("Malformed history response");
    return /** @type {Record<string,unknown>} */ (value);
  }
  /**
   * Load the requested shell, window and process from persisted observations.
   * @param {URLSearchParams} params Address parameters.
   * @returns {Promise<void>} Loaded view.
   */
  async mount(params) {
    this.session = params.get("session") ?? "";
    this.metric = ["cpu", "memory", "disk", "network"].includes(
      params.get("metric") ?? "",
    )
      ? String(params.get("metric"))
      : "cpu";
    this.key = params.get("process") ?? "";
    const from = Number(params.get("from"));
    const to = Number(params.get("to"));
    if (
      params.has("from") &&
      params.has("to") &&
      Number.isFinite(from) &&
      Number.isFinite(to) &&
      from >= 0 &&
      to > from
    ) {
      this.from = from;
      this.to = to;
      this.fit = false;
    }
    this.host.replaceChildren(
      this.node("p", "Loading recorded activity…", "monitor-note"),
    );
    try {
      const query = new URLSearchParams({
        from: String(this.from),
        to: String(this.to),
        maxPoints: "300",
      });
      const [capabilities, tree] = await Promise.all([
        this.read("/api/activity/capabilities"),
        this.read(`/api/activity/tree?${query}`),
      ]);
      if (this.controller.signal.aborted) return;
      this.network = capabilities.network === true;
      this.interval =
        typeof capabilities.intervalMs === "number"
          ? Math.max(1, capabilities.intervalMs)
          : 2000;
      if (!Array.isArray(tree.processes))
        throw new Error("History has no process list");
      this.processes = tree.processes
        .filter(
          row =>
            row &&
            typeof row.key === "string" &&
            typeof row.sessionId === "string" &&
            (!this.session || row.sessionId === this.session),
        )
        .map(row => /** @type {HistoryProcess} */ (row));
      this.model.ingest(
        "process",
        this.processes.map(row => ({ ...row })),
      );
      if (!this.processes.length) {
        this.host.replaceChildren(
          this.node("h1", "No recorded activity"),
          this.node(
            "p",
            "No process samples exist for this shell and time window. Select another shell or return to live sessions.",
            "monitor-note",
          ),
        );
        return;
      }
      const process =
        this.processes.find(row => row.key === this.key) ?? this.processes[0];
      if (!process) return;
      this.key = process.key;
      this.session = process.sessionId;
      const at = Number(params.get("at"));
      this.selection =
        params.has("at") && Number.isFinite(at)
          ? { kind: "cursor", at: Math.max(this.from, Math.min(this.to, at)) }
          : { kind: "cursor", at: this.to };
      if (params.has("spanFrom") && params.has("spanTo")) {
        const a = Number(params.get("spanFrom"));
        const b = Number(params.get("spanTo"));
        if (
          Number.isFinite(a) &&
          Number.isFinite(b) &&
          a >= this.from &&
          b <= this.to &&
          b > a
        )
          this.selection = { kind: "span", from: a, to: b };
      }
      await this.loadProcess();
    } catch (error) {
      if (!this.controller.signal.aborted)
        this.host.replaceChildren(
          this.node("h1", "Activity history unavailable"),
          this.node(
            "p",
            error instanceof Error
              ? error.message
              : "Unable to read historical observations",
            "monitor-note",
          ),
        );
    }
  }
  /**
   * Read one metric's timestamped buckets; unsupported sensors remain empty.
   * @param {string} key Process identity.
   * @param {string} metric Sensor identifier.
   * @returns {Promise<HistoryPoint[]>} Bounded observed series.
   */
  async readSeries(key, metric) {
    if (metric === "network" && !this.network) return [];
    const query = new URLSearchParams({
      key,
      metric,
      from: String(this.from),
      to: String(this.to),
      maxPoints: "300",
    });
    const data = await this.read(`/api/activity/series?${query}`);
    const divisor = data.unit === "permille" ? 10 : 1;
    return HistoryModel.points(data.points).map(point => ({
      t: point.t,
      min: point.min / divisor,
      max: point.max / divisor,
    }));
  }
  /** Load selected sensors and shell I/O, retaining explicit permission failures. @returns {Promise<void>} */
  async loadProcess() {
    if (this.loading) return;
    this.loading = true;
    const selectedKey = this.key;
    const metrics = ["cpu", "memory", "disk", "network"];
    const values = await Promise.all(
      metrics.map(metric => this.readSeries(selectedKey, metric)),
    );
    if (this.controller.signal.aborted || selectedKey !== this.key) return;
    this.series = new Map(
      metrics.map((metric, index) => [metric, values[index] ?? []]),
    );
    if (this.fit) {
      const measured = values.flat();
      if (measured.length) {
        this.from = Math.min(...measured.map(point => point.t));
        this.to = Math.max(...measured.map(point => point.t));
        if (this.to <= this.from) this.to = this.from + this.interval;
      }
      this.fit = false;
    }
    this.lanes.clear();
    this.lanes.set(selectedKey, this.series.get(this.metric) ?? []);
    // Bound concurrent requests and show recorded points rather than inferred lifetimes.
    const queue = this.processes
      .slice(0, 24)
      .filter(row => row.key !== selectedKey);
    /** Read one bounded queue slot and continue this worker. @returns {Promise<void>} Completes assigned traces. */
    const worker = async () => {
      const row = queue.shift();
      if (!row || this.controller.signal.aborted) return;
      this.lanes.set(row.key, await this.readSeries(row.key, this.metric));
      await worker();
    };
    await Promise.all(Array.from({ length: 4 }, () => worker()));
    this.io = [];
    this.ioNotice = "";
    try {
      const query = new URLSearchParams({
        session: this.session,
        from: String(this.from),
        to: String(this.to),
        limit: "500",
      });
      const data = await this.read(`/api/activity/io?${query}`);
      if (Array.isArray(data.rows))
        this.io = data.rows
          .filter(
            row =>
              row && typeof row.t === "number" && typeof row.data === "string",
          )
          .flatMap(row =>
            new TextDecoder()
              .decode(
                Uint8Array.from(atob(String(row.data)), char =>
                  char.charCodeAt(0),
                ),
              )
              .split("\n")
              .map(text => ({ t: Number(row.t), text })),
          );
    } catch (error) {
      if (!this.controller.signal.aborted)
        this.ioNotice =
          error instanceof Error ? error.message : "Shell I/O unavailable";
    }
    if (this.controller.signal.aborted || selectedKey !== this.key) return;
    this.selection =
      this.selection.kind === "cursor"
        ? {
            kind: "cursor",
            at: Math.max(this.from, Math.min(this.to, this.selection.at)),
          }
        : this.selection;
    this.loading = false;
    this.model.select({ kind: "process", id: this.key });
    this.render();
    this.select(this.selection);
    this.address();
  }
  /**
   * Format a sensor value without pretending unsupported values are zero.
   * @param {string} metric Sensor identifier.
   * @param {number|null} value Measured value.
   * @returns {string} Display value.
   */
  static format = (metric, value) =>
    value === null
      ? "Unavailable"
      : metric === "cpu"
        ? `${value.toFixed(1)}%`
        : `${(value / 1048576).toFixed(1)} MiB`;
  /**
   * Format an observed local time consistently.
   * @param {number} time Epoch milliseconds.
   * @returns {string} Local time label.
   */
  static time = time =>
    new Date(time).toLocaleTimeString([], { hour12: false });
  /** Render a recorded process table, sensor panels and correlated output. @returns {void} */
  render() {
    const pageHeader = this.node("header", "", "shipyard-history-heading");
    const h = this.node("h1", "Activity history");
    h.prepend(MonitorIcons.create(this.doc, "activity"));
    pageHeader.append(
      h,
      this.node(
        "span",
        `${this.processes.length} recorded processes · ${this.session}`,
        "shipyard-detail-context",
      ),
    );
    const scope = this.node(
      "p",
      `${ActivityHistory.time(this.from)} — ${ActivityHistory.time(this.to)} · persisted observations · first 24 process traces`,
      "monitor-note",
    );
    const table = this.node(
      "table",
      "",
      "shipyard-table shipyard-history-table",
    );
    const head = this.node("tr");
    for (const [label, metric] of [
      ["Shell / process", ""],
      ["CPU", "cpu"],
      ["Memory", "memory"],
      ["Disk bytes", "disk"],
      ["Network", "network"],
      ["Recorded samples", ""],
    ]) {
      const cell = this.node("th");
      cell.setAttribute("scope", "col");
      if (metric) {
        const button = this.node("button", label);
        if (metric === "network" && !this.network) {
          button.setAttribute("disabled", "");
          button.title = "Network byte sampling is unavailable on this host";
        }
        button.prepend(MonitorIcons.create(this.doc, metric));
        button.setAttribute("aria-pressed", String(this.metric === metric));
        button.addEventListener("click", () => {
          if (this.loading) return;
          this.metric = String(metric);
          this.loadProcess().catch(error => this.fail(error));
        });
        cell.append(button);
      } else if (label === "Recorded samples") {
        const ruler = this.node("div", "", "shipyard-history-ruler");
        for (const fraction of [0, 0.25, 0.5, 0.75, 1])
          ruler.append(
            this.node(
              "span",
              ActivityHistory.time(
                this.from + (this.to - this.from) * fraction,
              ),
            ),
          );
        cell.append(ruler);
      } else cell.textContent = String(label);
      head.append(cell);
    }
    const thead = this.node("thead");
    thead.append(head);
    table.append(thead);
    const body = this.node("tbody");
    const tree = HistoryModel.tree(this.processes.slice(0, 24));
    for (const session of new Set(tree.map(row => row.process.sessionId))) {
      const grouped = tree.filter(row => row.process.sessionId === session);
      const group = this.node("tr", "", "shipyard-history-group");
      const label = this.node("td");
      const open = this.node("button", session, "shipyard-tree-toggle");
      open.prepend(MonitorIcons.create(this.doc, "chevron"));
      open.setAttribute(
        "aria-expanded",
        String(!this.collapsed.has(`session:${session}`)),
      );
      open.addEventListener("click", () => {
        this.toggle(`session:${session}`);
      });
      label.append(
        open,
        this.node(
          "span",
          `${grouped.length} recorded processes`,
          "shipyard-sub",
        ),
      );
      group.append(label);
      const totalCpu = grouped.reduce(
        (sum, row) => sum + row.process.cpuMilli / 10,
        0,
      );
      const totalMemory = grouped.reduce(
        (sum, row) => sum + row.process.rssBytes,
        0,
      );
      const totalDisk = grouped.reduce(
        (sum, row) => sum + row.process.readBytes + row.process.writeBytes,
        0,
      );
      group.append(
        this.node("td", `${totalCpu.toFixed(1)}%`),
        this.node("td", ActivityHistory.format("memory", totalMemory)),
        this.node("td", ActivityHistory.format("disk", totalDisk)),
        this.node("td", this.network ? "Recorded" : "Unavailable"),
      );
      const aggregate = new Map();
      for (const row of grouped)
        for (const point of this.lanes.get(row.process.key) ?? []) {
          const current = aggregate.get(point.t) ?? {
            t: point.t,
            min: 0,
            max: 0,
          };
          aggregate.set(point.t, {
            t: point.t,
            min: current.min + point.min,
            max: current.max + point.max,
          });
        }
      const lane = this.node("td");
      lane.append(
        this.gantt(
          [...aggregate.values()].sort((a, b) => a.t - b.t),
          `${session} measured process aggregate`,
        ),
      );
      group.append(lane);
      body.append(group);
      if (this.collapsed.has(`session:${session}`)) continue;
      const hidden = new Set();
      for (const item of grouped) {
        const process = item.process;
        if (
          item.parentKey &&
          (this.collapsed.has(item.parentKey) || hidden.has(item.parentKey))
        ) {
          hidden.add(process.key);
          continue;
        }
        const row = this.node("tr");
        row.setAttribute("data-selected", String(process.key === this.key));
        const name = this.node("td");
        const identity = this.node("div", "", "shipyard-history-process");
        identity.style.setProperty(
          "--dynamic-history-depth",
          String(Math.min(12, item.depth + 1)),
        );
        const hasChildren = grouped.some(
          child => child.parentKey === process.key,
        );
        if (hasChildren) {
          const expand = this.node("button", "", "shipyard-tree-toggle");
          expand.append(MonitorIcons.create(this.doc, "chevron"));
          expand.setAttribute(
            "aria-label",
            `${this.collapsed.has(process.key) ? "Expand" : "Collapse"} ${process.name} ${process.pid}`,
          );
          expand.setAttribute(
            "aria-expanded",
            String(!this.collapsed.has(process.key)),
          );
          expand.addEventListener("click", () => this.toggle(process.key));
          identity.append(expand);
        }
        const button = this.node("button", `${process.name} · ${process.pid}`);
        button.prepend(MonitorIcons.create(this.doc, "terminal"));
        button.addEventListener("click", () => {
          if (this.loading) return;
          this.key = process.key;
          this.session = process.sessionId;
          this.loadProcess().catch(error => this.fail(error));
        });
        identity.append(button);
        name.append(
          identity,
          this.node("span", process.command, "shipyard-sub"),
        );
        row.append(
          name,
          this.node("td", `${(process.cpuMilli / 10).toFixed(1)}%`),
          this.node("td", ActivityHistory.format("memory", process.rssBytes)),
          this.node(
            "td",
            ActivityHistory.format(
              "disk",
              process.readBytes + process.writeBytes,
            ),
          ),
          this.node("td", this.network ? "Recorded" : "Unavailable"),
        );
        const trace = this.node("td");
        trace.append(
          this.gantt(
            this.lanes.get(process.key) ?? [],
            `${process.name} recorded ${this.metric}`,
          ),
        );
        row.append(trace);
        body.append(row);
      }
    }
    table.append(body);
    const scroll = this.node("div", "", "shipyard-history-table-scroll");
    scroll.append(table);
    const selection = this.node("div", "", "shipyard-history-selection");
    selection.setAttribute("aria-live", "polite");
    const widgets = this.node("div", "", "shipyard-history-widgets");
    for (const widget of this.widgets.values()) widget.destroy();
    this.widgets.clear();
    for (const [metric, title] of [
      ["cpu", "CPU load"],
      ["memory", "Resident memory"],
      ["disk", "Disk I/O bytes"],
      ["network", "Network"],
    ]) {
      const points = this.series.get(String(metric)) ?? [];
      const widget = HistoryResources.render(this.doc, widgets, {
        metric: String(metric),
        title: String(title),
        points,
        plot: this.plot(points, String(title)),
        active: this.metric === metric,
        choose: () => {
          if (this.loading) return;
          this.metric = String(metric);
          this.loadProcess().catch(error => this.fail(error));
        },
      });
      this.widgets.set(String(metric), widget);
    }
    const output = this.node(
      "section",
      "",
      "shipyard-section shipyard-history-output",
    );
    const outputTitle = this.node(
      "h2",
      `Shell I/O · ${this.io.length} loaded lines`,
    );
    outputTitle.prepend(MonitorIcons.create(this.doc, "terminal"));
    output.append(outputTitle);
    const text = this.io
      .map(row => `${ActivityHistory.time(row.t)}  ${row.text}`)
      .join("\n");
    output.append(
      TerminalOutput.render(
        this.doc,
        text || this.ioNotice || "No output retained in this window.",
        false,
      ),
    );
    const back = this.node("a", "Back to shell");
    back.setAttribute(
      "href",
      `#/shells?id=${encodeURIComponent(this.session)}`,
    );
    pageHeader.append(back);
    this.host.replaceChildren(pageHeader, scope, scroll, selection, widgets, output);
  }
  /**
   * Display a transport failure without an unhandled background rejection.
   * @param {unknown} error Failure value.
   * @returns {void} Updates the visible error.
   */
  fail(error) {
    this.loading = false;
    if (!this.controller.signal.aborted)
      this.host.prepend(
        this.node(
          "p",
          error instanceof Error ? error.message : "Unable to read history",
          "monitor-note",
        ),
      );
  }
  /** Toggle a shell or process branch without losing the shared cursor. @param {string} key Stable branch identity. @returns {void} Updated tree. */
  toggle(key) {
    if (this.collapsed.has(key)) this.collapsed.delete(key);
    else this.collapsed.add(key);
    this.render();
    this.select(this.selection);
  }
  /**
   * Render observed sample intervals as a heat-stepped Gantt lane.
   * @param {HistoryPoint[]} points Existing timestamped buckets.
   * @param {string} label Accessible process trace.
   * @returns {SVGSVGElement} Shared-time process lane.
   */
  gantt(points, label) {
    const svg = this.plot(points, label);
    svg.classList.add("shipyard-history-gantt");
    svg.setAttribute("data-metric", this.metric);
    svg.querySelectorAll("polyline,polygon").forEach(line => {
      line.remove();
    });
    const peak = Math.max(1, ...points.map(point => point.max));
    const bucket = Math.max(this.interval, (this.to - this.from) / 300);
    for (const [index, point] of points.entries()) {
      const next = points[index + 1];
      const end = Math.min(
        this.to,
        point.t + Math.min(bucket, next ? next.t - point.t : bucket),
      );
      const bar = this.doc.createElementNS(MonitorIcons.namespace, "rect");
      bar.setAttribute("class", "shipyard-history-bar");
      bar.setAttribute(
        "x",
        String(((point.t - this.from) / (this.to - this.from)) * 100),
      );
      bar.setAttribute(
        "width",
        String(Math.max(0, ((end - point.t) / (this.to - this.from)) * 100)),
      );
      bar.setAttribute(
        "data-level",
        String(Math.min(7, Math.floor((point.max / peak) * 8))),
      );
      const title = this.doc.createElementNS(MonitorIcons.namespace, "title");
      title.textContent = `${ActivityHistory.time(point.t)} · ${ActivityHistory.format(this.metric, point.max)}`;
      bar.append(title);
      svg.insertBefore(bar, svg.querySelector(".shipyard-history-cursor"));
    }
    return svg;
  }
  /**
   * Create a pointer and keyboard accessible observed timeline.
   * @param {HistoryPoint[]} points Existing samples.
   * @param {string} label Accessible name.
   * @returns {SVGSVGElement} Interactive timeline chart.
   */
  plot(points, label) {
    const svg = this.doc.createElementNS(MonitorIcons.namespace, "svg");
    svg.setAttribute("viewBox", "0 0 100 40");
    svg.setAttribute("class", "shipyard-history-plot");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("role", "slider");
    svg.setAttribute("tabindex", "0");
    svg.setAttribute(
      "aria-label",
      `${label}; arrows move by sample, drag selects a time range`,
    );
    svg.setAttribute("aria-valuemin", String(this.from));
    svg.setAttribute("aria-valuemax", String(this.to));
    const peak = Math.max(1, ...points.map(point => point.max));
    /** @type {HistoryPoint[]} */ let segment = [];
    /** Draw only contiguous measured buckets. @returns {void} */
    const flush = () => {
      if (!segment.length) return;
      const line = this.doc.createElementNS(MonitorIcons.namespace, "polyline");
      line.setAttribute(
        "points",
        segment
          .map(
            point =>
              `${((point.t - this.from) / (this.to - this.from)) * 100},${38 - (point.max / peak) * 34}`,
          )
          .join(" "),
      );
      line.setAttribute("vector-effect", "non-scaling-stroke");
      if (segment.length > 1) {
        const area = this.doc.createElementNS(
          MonitorIcons.namespace,
          "polygon",
        );
        const first = segment[0];
        const last = segment.at(-1);
        if (first && last) {
          area.setAttribute(
            "points",
            `${((first.t - this.from) / (this.to - this.from)) * 100},40 ${line.getAttribute("points")} ${((last.t - this.from) / (this.to - this.from)) * 100},40`,
          );
          svg.prepend(area);
        }
      }
      svg.append(line);
      segment = [];
    };
    for (const point of points) {
      const previous = segment.at(-1);
      if (
        previous &&
        point.t - previous.t >
          Math.max(this.interval, (this.to - this.from) / 300) * 2
      )
        flush();
      segment.push(point);
    }
    flush();
    if (!points.length) {
      svg.setAttribute("role", "img");
      svg.removeAttribute("tabindex");
      svg.setAttribute("aria-label", `${label}: no recorded samples`);
      return svg;
    }
    const band = this.doc.createElementNS(MonitorIcons.namespace, "rect");
    band.setAttribute("class", "shipyard-history-band");
    band.setAttribute("y", "0");
    band.setAttribute("height", "40");
    svg.prepend(band);
    const cursor = this.doc.createElementNS(MonitorIcons.namespace, "line");
    cursor.setAttribute("class", "shipyard-history-cursor");
    cursor.setAttribute("y1", "0");
    cursor.setAttribute("y2", "40");
    cursor.setAttribute("vector-effect", "non-scaling-stroke");
    svg.append(cursor);
    /** Convert a pointer coordinate into a bounded time. @param {PointerEvent} event Pointer. @returns {number} Epoch time. */
    const at = event => {
      const rect = svg.getBoundingClientRect();
      return (
        this.from +
        Math.max(
          0,
          Math.min(1, (event.clientX - rect.left) / Math.max(1, rect.width)),
        ) *
          (this.to - this.from)
      );
    };
    let start = 0;
    let dragging = false;
    svg.addEventListener("pointerdown", event => {
      start = at(event);
      dragging = true;
      svg.setPointerCapture(event.pointerId);
      this.select({ kind: "cursor", at: start });
    });
    svg.addEventListener("pointermove", event => {
      if (dragging) {
        const end = at(event);
        this.select({
          kind: "span",
          from: Math.min(start, end),
          to: Math.max(start, end),
        });
      }
    });
    svg.addEventListener("pointerup", event => {
      if (!dragging) return;
      dragging = false;
      const end = at(event);
      if (Math.abs(end - start) < (this.to - this.from) / 200)
        this.select({ kind: "cursor", at: end });
      this.address();
    });
    svg.addEventListener("pointercancel", () => {
      dragging = false;
    });
    svg.addEventListener("keydown", event => {
      const current =
        this.selection.kind === "cursor"
          ? this.selection.at
          : this.selection.to;
      const position = HistoryModel.nearest(points, current);
      const index = position ? points.indexOf(position) : 0;
      const next =
        event.key === "Home"
          ? points[0]
          : event.key === "End"
            ? points.at(-1)
            : event.key === "ArrowLeft"
              ? points[Math.max(0, index - 1)]
              : event.key === "ArrowRight"
                ? points[Math.min(points.length - 1, index + 1)]
                : null;
      if (next) {
        event.preventDefault();
        this.select({ kind: "cursor", at: next.t });
        this.address();
      } else if (event.key === "Escape") {
        this.select({ kind: "cursor", at: current });
        this.address();
      }
    });
    return svg;
  }
  /**
   * Synchronize all metric cursors, summaries and historical shell output.
   * @param {HistorySelection} selection Cursor or selected span.
   * @returns {void} Updated measurement context.
   */
  select(selection) {
    this.selection = selection;
    if (
      !this.model.setTimeline({
        session: this.session,
        process: this.key,
        from: this.from,
        to: this.to,
        selection,
      })
    )
      this.applySelection(selection);
  }
  /** Update owned views from the central timeline event. @param {HistorySelection} selection Shared time selection. @returns {void} Synchronizes widget projections. */
  applySelection(selection) {
    this.selection = selection;
    const at = selection.kind === "cursor" ? selection.at : selection.to;
    const label =
      selection.kind === "cursor"
        ? `Cursor ${ActivityHistory.time(at)}`
        : `Span ${ActivityHistory.time(selection.from)} → ${ActivityHistory.time(selection.to)}`;
    const summary = this.host.querySelector(".shipyard-history-selection");
    if (summary) summary.textContent = label;
    for (const svg of this.host.querySelectorAll(
      '.shipyard-history-plot[role="slider"]',
    )) {
      svg.setAttribute("aria-valuenow", String(at));
      svg.setAttribute("aria-valuetext", label);
      const x = ((at - this.from) / (this.to - this.from)) * 100;
      const cursor = svg.querySelector(".shipyard-history-cursor");
      cursor?.setAttribute("x1", String(x));
      cursor?.setAttribute("x2", String(x));
      const band = svg.querySelector(".shipyard-history-band");
      band?.setAttribute(
        "x",
        String(
          selection.kind === "span"
            ? ((selection.from - this.from) / (this.to - this.from)) * 100
            : x,
        ),
      );
      band?.setAttribute(
        "width",
        String(
          selection.kind === "span"
            ? ((selection.to - selection.from) / (this.to - this.from)) * 100
            : 0,
        ),
      );
    }
    HistoryResources.update(this.widgets, this.series, selection);
    const current = this.io.filter(row => row.t <= at).at(-1);
    for (const [index, line] of [
      ...this.host.querySelectorAll(
        ".shipyard-history-output .shipyard-terminal-line",
      ),
    ].entries()) {
      const row = this.io[index];
      const active = Boolean(
        row &&
        (selection.kind === "span"
          ? row.t >= selection.from && row.t <= selection.to
          : row === current),
      );
      line.setAttribute("data-current", String(active));
      line.setAttribute("data-future", String(Boolean(row && row.t > at)));
    }
  }
  /** Persist the selected process, sensor, time window and cursor in the URL. @returns {void} */
  address() {
    const query = new URLSearchParams({
      session: this.session,
      metric: this.metric,
      process: this.key,
      from: String(this.from),
      to: String(this.to),
    });
    if (this.selection.kind === "cursor")
      query.set("at", String(Math.round(this.selection.at)));
    else {
      query.set("spanFrom", String(Math.round(this.selection.from)));
      query.set("spanTo", String(Math.round(this.selection.to)));
    }
    history.replaceState(null, "", `#/activity?${query}`);
  }
}
export { ActivityHistory };
