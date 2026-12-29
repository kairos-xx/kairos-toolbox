/** Explicit synthetic Activity API fixtures; never reads real processes or output. */
import { Buffer } from "node:buffer";
/** @typedef {{key:string,sessionId:string,pid:number,parentPid:number,name:string,command:string,t:number,cpuMilli:number,rssBytes:number,readBytes:number,writeBytes:number,state:string}} DemoProcess */
class DemoHistory {
  /**
   * Anchor the existing demo arrays and output to one explicit fixture epoch.
   * @param {Record<string,unknown>} payload Isolated demo telemetry.
   * @param {number} now Fixture epoch.
   */
  constructor(payload, now = Date.now()) {
    this.now = now;
    /** @type {DemoProcess[]} */ this.processes = [];
    /** @type {Map<string,Record<string,{t:number,min:number,max:number}[]>>} */ this.points =
      new Map();
    /** @type {Map<string,{seq:number,t:number,pid:number,stream:string,data:string}[]>} */ this.output =
      new Map();
    const sessions = Array.isArray(payload.sessions) ? payload.sessions : [];
    for (const session of sessions) {
      if (
        !session ||
        typeof session.id !== "string" ||
        !Array.isArray(session.processes)
      )
        continue;
      const times = Array.isArray(session.cpuHistory)
        ? session.cpuHistory.map(
            (_, index, values) => now - (values.length - 1 - index) * 2000,
          )
        : [];
      session.sampleTimes = times;
      session.lastActivityAt = new Date(now).toISOString();
      const lines = String(session.output ?? "").split("\n");
      const matched = lines.flatMap(line => {
        const stamp = /^(\d{2}):(\d{2}):(\d{2})/u.exec(line);
        return stamp
          ? [
              (Number(stamp[1]) * 3600 +
                Number(stamp[2]) * 60 +
                Number(stamp[3])) *
                1000,
            ]
          : [];
      });
      const end = matched.at(-1) ?? 0;
      const io = lines.map((line, index) => {
        const stamp = /^(\d{2}):(\d{2}):(\d{2})\s+(.*)$/u.exec(line);
        const at = stamp
          ? (Number(stamp[1]) * 3600 +
              Number(stamp[2]) * 60 +
              Number(stamp[3])) *
            1000
          : end;
        return {
          seq: index + 1,
          t: now - (end - at),
          pid: Number(session.processes[0]?.pid ?? 0),
          stream: stamp?.[4]?.startsWith("$") ? "in" : "out",
          data: Buffer.from(stamp?.[4] ?? line).toString("base64"),
        };
      });
      this.output.set(session.id, io);
      session.output = io
        .map(
          row =>
            `${new Date(row.t).toLocaleTimeString([], { hour12: false })}  ${Buffer.from(row.data, "base64").toString("utf8")}`,
        )
        .join("\n");
      for (const process of session.processes) {
        if (!process || typeof process.pid !== "number" || !times.length)
          continue;
        const key = `${session.id}:${process.pid}:demo`;
        this.processes.push({
          key,
          sessionId: session.id,
          pid: process.pid,
          parentPid: Number(process.parentPid ?? 0),
          name: String(process.name ?? "process"),
          command: String(process.command ?? ""),
          t: now,
          cpuMilli: Number(process.cpuPercent ?? 0) * 10,
          rssBytes: Number(process.rssBytes ?? 0),
          readBytes: Number(process.readBytes ?? 0),
          writeBytes: Number(process.writeBytes ?? 0),
          state: session.state === "DEAD" ? "exited" : "running",
        });
        /** @type {Record<string,{t:number,min:number,max:number}[]>} */ const metrics =
          {};
        for (const metric of ["cpu", "memory", "disk"]) {
          const values =
            metric === "cpu"
              ? session.cpuHistory
              : metric === "memory"
                ? session.rssHistory
                : times.map(
                    () =>
                      Number(process.readBytes ?? 0) +
                      Number(process.writeBytes ?? 0),
                  );
          metrics[metric] = Array.isArray(values)
            ? values.map((value, index) => ({
                t: times[index] ?? now,
                min: Number(value) * (metric === "cpu" ? 10 : 1),
                max: Number(value) * (metric === "cpu" ? 10 : 1),
              }))
            : [];
        }
        this.points.set(key, metrics);
      }
    }
  }
  /**
   * Serve only the read-only synthetic Activity endpoints.
   * @param {URL} url Incoming request.
   * @returns {Record<string,unknown>|null} Fixture response or unmatched route.
   */
  route(url) {
    const from = Number(url.searchParams.get("from") ?? 0);
    const to = Number(url.searchParams.get("to") ?? this.now);
    if (url.pathname === "/api/activity/capabilities")
      return {
        demo: true,
        network: false,
        ioOps: true,
        intervalMs: 2000,
        retention: { sampleMs: 3600000, historyMs: 604800000 },
      };
    if (url.pathname === "/api/activity/tree")
      return {
        demo: true,
        from,
        to,
        processes: this.processes.filter(row => row.t >= from && row.t <= to),
      };
    if (url.pathname === "/api/activity/series") {
      const metric = url.searchParams.get("metric") ?? "cpu";
      return {
        demo: true,
        tier: "sample",
        unit:
          metric === "cpu"
            ? "permille"
            : metric === "network"
              ? "unavailable"
              : "bytes",
        points: (
          this.points.get(url.searchParams.get("key") ?? "")?.[metric] ?? []
        ).filter(point => point.t >= from && point.t <= to),
      };
    }
    if (url.pathname === "/api/activity/io") {
      const rows = (
        this.output.get(url.searchParams.get("session") ?? "") ?? []
      )
        .filter(
          row =>
            row.t >= from &&
            row.t <= to &&
            row.seq > Number(url.searchParams.get("after") ?? 0),
        )
        .slice(0, Math.min(500, Number(url.searchParams.get("limit") ?? 500)));
      return { demo: true, rows, next: rows.at(-1)?.seq ?? 0 };
    }
    return null;
  }
}
export { DemoHistory };
