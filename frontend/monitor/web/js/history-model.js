/** Timestamped activity selection and aggregation without inferred samples. */
/** @typedef {{t:number,min:number,max:number}} HistoryPoint */
/** @typedef {{kind:"cursor",at:number}|{kind:"span",from:number,to:number}} HistorySelection */
class HistoryModel {
  /**
   * Nest only observed parent PIDs within the same shell; tolerate cycles.
   * @template {{key:string,sessionId:string,pid:number,parentPid:number,t:number}} T
   * @param {readonly T[]} processes Recorded process identities.
   * @returns {{process:T,depth:number,parentKey:string|null}[]} Stable tree order.
   */
  static tree = processes => {
    const parents = new Map(
      processes.map(process => [
        process.key,
        processes
          .filter(
            candidate =>
              candidate.key !== process.key &&
              candidate.sessionId === process.sessionId &&
              candidate.pid === process.parentPid &&
              candidate.t <= process.t,
          )
          .sort((a, b) => b.t - a.t)[0]?.key ?? null,
      ]),
    );
    const visited = new Set();
    /** @type {{process:T,depth:number,parentKey:string|null}[]} */ const output =
      [];
    /** Visit one recorded branch once. @param {T} process Process identity. @param {number} depth Nesting level. @returns {void} Appends a bounded branch. */
    const visit = (process, depth) => {
      if (visited.has(process.key)) return;
      visited.add(process.key);
      output.push({
        process,
        depth,
        parentKey: parents.get(process.key) ?? null,
      });
      if (depth < 64)
        for (const child of processes.filter(
          candidate => parents.get(candidate.key) === process.key,
        ))
          visit(child, depth + 1);
    };
    for (const process of processes.filter(
      row => parents.get(row.key) === null,
    ))
      visit(process, 0);
    for (const process of processes)
      if (!visited.has(process.key)) visit(process, 0);
    return output;
  };
  /**
   * Validate bounded timestamped buckets from the history API.
   * @param {unknown} input Untrusted point array.
   * @returns {HistoryPoint[]} Chronological finite buckets.
   */
  static points = input =>
    Array.isArray(input)
      ? input
          .filter(
            point =>
              point &&
              typeof point.t === "number" &&
              Number.isFinite(point.t) &&
              typeof point.min === "number" &&
              Number.isFinite(point.min) &&
              typeof point.max === "number" &&
              Number.isFinite(point.max),
          )
          .slice(0, 1200)
          .map(point => ({
            t: Number(point.t),
            min: Number(point.min),
            max: Number(point.max),
          }))
          .sort((a, b) => a.t - b.t)
      : [];
  /**
   * Find the closest measured point, without creating an interpolated value.
   * @param {readonly HistoryPoint[]} points Ordered observations.
   * @param {number} at Requested time.
   * @returns {HistoryPoint|null} Existing nearest observation.
   */
  static nearest = (points, at) =>
    points.reduce(
      (nearest, point) =>
        nearest === null || Math.abs(point.t - at) < Math.abs(nearest.t - at)
          ? point
          : nearest,
      /** @type {HistoryPoint|null} */ (null),
    );
  /**
   * Select measured buckets inside an inclusive range, or the nearest cursor.
   * @param {readonly HistoryPoint[]} points Observations.
   * @param {HistorySelection} selection Cursor or range.
   * @returns {HistoryPoint[]} Selected existing buckets.
   */
  static selected = (points, selection) =>
    selection.kind === "span"
      ? points.filter(
          point => point.t >= selection.from && point.t <= selection.to,
        )
      : [HistoryModel.nearest(points, selection.at)].filter(
          point => point !== null,
        );
  /**
   * Summarize bucket maxima and retain the original min/max envelope.
   * @param {readonly HistoryPoint[]} points Observed buckets.
   * @returns {{count:number,average:number|null,peak:number|null,low:number|null}} Measured summary.
   */
  static summary = points => ({
    count: points.length,
    average: points.length
      ? points.reduce((sum, point) => sum + point.max, 0) / points.length
      : null,
    peak: points.length ? Math.max(...points.map(point => point.max)) : null,
    low: points.length ? Math.min(...points.map(point => point.min)) : null,
  });
  /**
   * Link a shell chart to its metric's historical analysis.
   * @param {string} session Stable shell identity.
   * @param {string} metric Metric identifier.
   * @returns {string} URL-addressable activity route.
   */
  static href = (session, metric) =>
    `#/activity?${new URLSearchParams({ session, metric })}`;
}
export { HistoryModel };
