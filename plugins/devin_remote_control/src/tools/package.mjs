#!/usr/bin/env node
// Delegate packaging to the shared artifact builder used by the installer.
import { execFileSync } from "node:child_process";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
const project = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const {PYTHON: configuredPython} = process.env;
const python = configuredPython ||
    (process.platform === "win32" ? "python" : "python3");
const output = execFileSync(python, [join(project, "install.py"), "--package-only"], {
    encoding: "utf8",
    timeout: 120000,
    stdio: ["ignore", "pipe", "inherit"],
});
const artifacts = output.trim().split(/\r?\n/);
const source = artifacts.at(-2);
const vsix = artifacts.at(-1);
if (!source || !vsix)
    throw new Error("The package builder did not return both archive paths");
console.log(`package: ${basename(source)}, ${basename(vsix)}`);
