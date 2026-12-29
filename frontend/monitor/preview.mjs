/** Serve isolated, read-only mock telemetry without connecting to District. */
import process from "node:process";
import {Buffer} from "node:buffer";
import {Socket} from "node:net";
import {createServer} from "node:http";
import {createHash} from "node:crypto";
import {readFile} from "node:fs/promises";
import {dirname, resolve, sep, extname} from "node:path";
import {fileURLToPath} from "node:url";
import {DemoHistory} from "./demo-history.mjs";

const base = dirname(fileURLToPath(import.meta.url));
const shared = resolve(base, "web");
const district = resolve(base, "../../tools/district/web");
/** Demo call metadata. @typedef {Record<string,string|number>&{tool:string,client:string,outcome:string,seconds:number,timestamp:string}} DemoCall */
/** @type {{calls:DemoCall[],payload:Record<string,unknown>,registrations:unknown[],runs:unknown[]}} */
const fixture = JSON.parse(await readFile(resolve(base, "fixtures/demo.json"), "utf8"));
const args = process.argv.slice(2);
if (args.includes("--help")) {
	console.log("Usage: node frontend/monitor/preview.mjs [--port 63382]\nRead-only demo. All mutations are disabled. Binds to 127.0.0.1 only.");
	process.exit(0);
}
const port = args.length === 0 ? 63382 : args[0] === "--port" && args.length === 2 ? Number(args[1]) : NaN;
if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error("Use --port with an integer between 1024 and 65535.");
/** @type {Record<string,string>} */
const kinds = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".json": "application/json"};
/** @type {Set<import('node:net').Socket>} */
const sockets = new Set();
const demoEpoch = Date.now();
const activity = new DemoHistory(fixture.payload, demoEpoch);
const stats = {calls: fixture.calls.length, errors: fixture.calls.filter(row => row.outcome !== "ok").length, clients: Object.fromEntries([...new Set(fixture.calls.map(row => row.client))].map(name => [name, fixture.calls.filter(row => row.client === name).length])), tools: Object.fromEntries([...new Set(fixture.calls.map(row => row.tool))].map(name => {const rows = fixture.calls.filter(row => row.tool === name); const durations = rows.map(row => row.seconds).sort((a,b) => a-b); return [name, {calls: rows.length, errors: rows.filter(row => row.outcome !== "ok").length, p50_seconds: durations[Math.ceil(rows.length*.5)-1], p95_seconds: durations[Math.ceil(rows.length*.95)-1], p99_seconds: durations[Math.ceil(rows.length*.99)-1]}];})), recent: fixture.calls};
const server = createServer(async (request, response) => {
	response.setHeader("Cache-Control", "no-store");
	response.setHeader("X-Content-Type-Options", "nosniff");
	response.setHeader("X-District-Demo", "true");
	/**
 * Write a read-only demo API response.
 * @param {unknown} body Response value.
 * @param {number} status HTTP status.
 * @returns {void}
 */
	const json = (body, status = 200) => {response.writeHead(status, {"Content-Type": "application/json"}); response.end(JSON.stringify(body));};
	if (request.method !== "GET") {json({detail: "Demo mode: execution, sharing and mutations are disabled."}, 405); return;}
	try {
		const url = new URL(request.url ?? "/", "http://127.0.0.1");
		const history = activity.route(url);
		if (history !== null) {json(history); return;}
		if (url.pathname === "/api/monitor/demo") {json({demo:true,registrations:fixture.registrations,runs:fixture.runs}); return;}
		if (url.pathname === "/api/mcp/stats") {json(stats); return;}
		if (url.pathname === "/api/mcp/history") {
			const calls = fixture.calls.filter(row => [...url.searchParams].every(([key,value]) => ["limit","scope"].includes(key) || !value || key === "since" && Date.parse(row.timestamp) > Date.parse(value) || key === "until" && Date.parse(row.timestamp) <= Date.parse(value) || key === "text" && JSON.stringify(row).toLowerCase().includes(value.toLowerCase()) || !["since","until","text"].includes(key) && String(row[key] ?? "") === value));
			json({calls: calls.slice(0, Math.min(1000, Math.max(0, Number(url.searchParams.get("limit") ?? 1000) || 0)))}); return;
		}
		if (/^\/district\/session\/v1\/demo-[1-6]\/metrics$/u.test(url.pathname)) {
			const from = Number(url.searchParams.get("from") ?? 0);
			const to = Number(url.searchParams.get("to") ?? demoEpoch);
			const lines = ["$ python -m pytest", "DEMO DATA — synthetic shell output; no execution.", "Collected 128 tests", "126 passed, 2 skipped in 12.0s"];
			json({data: {rows: lines.map((line,index) => ({seq: index + 1,t: demoEpoch - 60000 + index * 4000,pid: 4200,stream: index === 0 ? "in" : "out",data: Buffer.from(line).toString("base64")})).filter(row => row.t >= from && row.t <= to)}}); return;
		}
		if (url.pathname === "/api/commands") {json({commands: []}); return;}
		if (url.pathname.startsWith("/api/")) {json({detail: "This action is unavailable in the read-only demo."}, 404); return;}
		let boundary = shared;
		let path = "workbench.html";
		if (url.pathname === "/mcp/dashboard") {boundary = shared; path = "mcp.html";}
		else if (url.pathname.startsWith("/monitor-assets/")) {boundary = shared; path = decodeURIComponent(url.pathname.slice(16));}
		else if (url.pathname.startsWith("/assets/")) {boundary=district;path = decodeURIComponent(url.pathname.slice(8));}
		else if (url.pathname === "/activity") {boundary=district;path = "activity.html";}
		else if (url.pathname === "/district") {boundary=district;path="index.html";}
		else if (!["/", "/district"].includes(url.pathname)) {json({detail: "Unavailable in demo mode."}, 404); return;}
		const file = resolve(boundary, path);
		if (!file.startsWith(boundary + sep)) {json({detail: "Invalid asset path."}, 400); return;}
		let body = await readFile(file);
		if (extname(file) === ".html") body = Buffer.from(body.toString().replace("<title>", "<title>Demo · ").replaceAll(">District<", ">District · Demo<").replace('id="view-title">', 'id="view-title" data-demo="true">').replace("MCP activity</h1>", "MCP activity · Demo</h1>").replace("<h1>Activity</h1>", "<h1>Activity · Demo</h1>"));
		response.writeHead(200, {"Content-Type": kinds[extname(file)] ?? "application/octet-stream"}); response.end(body);
	} catch {if (!response.headersSent) json({detail: "Demo asset not found."}, 404); else response.end();}
});
server.on("connection", socket => {sockets.add(socket); socket.on("close", () => sockets.delete(socket));});
server.on("upgrade", (request, socket) => {
	if (!(socket instanceof Socket)) {socket.destroy(); return;}
	const key = request.headers["sec-websocket-key"];
	if (!["/ws", "/ws/activity"].includes(request.url ?? "") || typeof key !== "string" || request.headers["sec-websocket-version"] !== "13") {socket.destroy(); return;}
	const accept = createHash("sha1").update(`${key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`).digest("base64");
	socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`);
	const body = Buffer.from(JSON.stringify(fixture.payload));
	const header = Buffer.alloc(4); header[0] = 0x81; header[1] = 126; header.writeUInt16BE(body.length, 2);
	socket.write(Buffer.concat([header,body]));
	socket.setTimeout(120000, () => socket.destroy());
	socket.on("data", () => socket.destroy());
	socket.on("error", () => socket.destroy());
});
/** Close every owned socket before stopping the fixture server. @returns {void} */
const stop = () => {for (const socket of sockets) socket.destroy(); server.close();};
process.once("SIGINT", stop); process.once("SIGTERM", stop);
server.listen(port, "127.0.0.1", () => console.log(`Read-only DEMO DATA: http://127.0.0.1:${port}/ · MCP: /mcp/dashboard`));
