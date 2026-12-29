/** Shared, validated Activity domain model. */
/** @typedef {"cpu"|"memory"|"disk"|"network"} ActivityMetric */
/** @typedef {"all"|"running"|"exited"} ActivityStatusFilter */
/** @typedef {{kind:"none"}|{kind:"cursor",at:number}|{kind:"span",from:number,to:number}} TimelineSelection */
/** @typedef {{from:number,to:number,live:boolean}} ActivityWindow */
/** @typedef {{pid:number,parentPid:number|null,name:string,command:string,cpuPercent:number,rssBytes:number,readBytes:number,writeBytes:number,ports:readonly number[]}} ProcessSnapshot */
/** @typedef {{id:string,agent:string,state:string,command:string,cwd:string,ageSeconds:number,cpuPercent:number,rssBytes:number,readBytes:number,writeBytes:number,networkBytesSupported:boolean,processes:readonly ProcessSnapshot[]}} SessionSnapshot */
/** @typedef {{sessions:readonly SessionSnapshot[],sampleMs:number}} ActivityPayload */
/** @typedef {{key:string,sessionId:string,pid:number,parentPid:number|null,parentKey:string|null,name:string,command:string,state:"running"|"exited",depth:number,startedAt:number,endedAt:number|null,metrics:Record<ActivityMetric,number|null>,ports:readonly number[],children:readonly ActivityProcess[]}} ActivityProcess */
/** Validate untrusted JSON and expose one stable frontend model. */
class ActivityModel {
	/** @param {unknown} value Value from JSON. @returns {Record<string, unknown>} */
	static record = value => {
		if (value === null || typeof value !== "object" || Array.isArray(value)) throw new TypeError("Activity payload must be an object.");
		return /** @type {Record<string, unknown>} */ (value);
	};
	/** @param {unknown} value @param {string} field @returns {string} */
	static string = (value, field) => {
		if (typeof value !== "string") throw new TypeError(`${field} must be text.`);
		return value;
	};
	/** @param {unknown} value @param {string} field @returns {number} */
	static number = (value, field) => {
		if (typeof value !== "number" || !Number.isFinite(value)) throw new TypeError(`${field} must be a finite number.`);
		return value;
	};
	/** @param {unknown} value @returns {number[]} */
	static ports = value => Array.isArray(value) ? value.filter(item => Number.isInteger(item)).map(Number) : [];
	/** @param {unknown} value @returns {ProcessSnapshot} */
	static process = value => {
		const row = ActivityModel.record(value);
		const {pid, parentPid, name, command, cpuPercent, rssBytes, readBytes, writeBytes, ports} = row;
		return Object.freeze({
			pid: ActivityModel.number(pid, "process.pid"),
			parentPid: typeof parentPid === "number" ? parentPid : null,
			name: ActivityModel.string(name, "process.name"),
			command: typeof command === "string" ? command : "",
			cpuPercent: ActivityModel.number(cpuPercent ?? 0, "process.cpuPercent"),
			rssBytes: ActivityModel.number(rssBytes ?? 0, "process.rssBytes"),
			readBytes: ActivityModel.number(readBytes ?? 0, "process.readBytes"),
			writeBytes: ActivityModel.number(writeBytes ?? 0, "process.writeBytes"),
			ports: Object.freeze(ActivityModel.ports(ports))
		});
	};
	/** @param {unknown} value @returns {SessionSnapshot} */
	static session = value => {
		const row = ActivityModel.record(value);
		const {id, agent, state, command, cwd, ageSeconds, cpuPercent, rssBytes, readBytes, writeBytes, networkBytesSupported, processes: rawProcesses} = row;
		const processes = Array.isArray(rawProcesses) ? rawProcesses.map(ActivityModel.process) : [];
		return Object.freeze({
			id: ActivityModel.string(id, "session.id"),
			agent: typeof agent === "string" ? agent : "",
			state: typeof state === "string" ? state : "UNKNOWN",
			command: typeof command === "string" ? command : "",
			cwd: typeof cwd === "string" ? cwd : "",
			ageSeconds: ActivityModel.number(ageSeconds ?? 0, "session.ageSeconds"),
			cpuPercent: ActivityModel.number(cpuPercent ?? 0, "session.cpuPercent"),
			rssBytes: ActivityModel.number(rssBytes ?? 0, "session.rssBytes"),
			readBytes: ActivityModel.number(readBytes ?? 0, "session.readBytes"),
			writeBytes: ActivityModel.number(writeBytes ?? 0, "session.writeBytes"),
			networkBytesSupported: networkBytesSupported === true,
			processes: Object.freeze(processes)
		});
	};
	/** @param {unknown} value @returns {ActivityPayload} */
	static payload = value => {
		const root = ActivityModel.record(value);
		const {server: rawServer, sessions} = root;
		const server = ActivityModel.record(rawServer);
		const {sampleMs} = server;
		if (!Array.isArray(sessions)) throw new TypeError("Activity sessions must be a list.");
		return Object.freeze({sessions: Object.freeze(sessions.map(ActivityModel.session)), sampleMs: ActivityModel.number(sampleMs, "server.sampleMs")});
	};
	/** @param {SessionSnapshot} session @param {number} now @returns {ActivityProcess[]} */
	static tree = (session, now) => {
		const byPid = new Map(session.processes.map(process => [process.pid, process]));
		/** @type {Map<number|null, ProcessSnapshot[]>} */
		const children = new Map();
		for (const process of session.processes) {
			const parent = process.parentPid !== null && byPid.has(process.parentPid) ? process.parentPid : null;
			const group = children.get(parent) ?? [];
			group.push(process);
			children.set(parent, group);
		}
		/** @param {ProcessSnapshot} process Process to wrap. @param {number} depth Tree depth. @returns {ActivityProcess} */
		const build = (process, depth) => {
			const key = `${session.id}:${process.pid}:live`;
			return Object.freeze(/** @type {ActivityProcess} */ ({key, sessionId: session.id, pid: process.pid, parentPid: process.parentPid, parentKey: process.parentPid === null ? null : `${session.id}:${process.parentPid}:live`, name: process.name, command: process.command, state: "running", depth, startedAt: now - session.ageSeconds * 1000, endedAt: null, metrics: Object.freeze({cpu: process.cpuPercent, memory: process.rssBytes, disk: process.readBytes + process.writeBytes, network: session.networkBytesSupported ? 0 : null}), ports: process.ports, children: Object.freeze((children.get(process.pid) ?? []).map(child => build(child, depth + 1)))}));
		};
		return (children.get(null) ?? session.processes.filter(process => process.parentPid === null)).map(process => build(process, 0));
	};
}
export {ActivityModel};
