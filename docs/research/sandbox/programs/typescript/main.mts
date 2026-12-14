import { accessSync, constants, existsSync, readFileSync } from "node:fs";
type Input = { args: { version: string }, state: Record<string, unknown> };
const request: Input = JSON.parse(readFileSync(0, "utf8"));
const [major] = request.args.version.split(".").map(Number);
let writable: boolean = true;
try {
  accessSync(import.meta.filename, constants.W_OK);
} catch {
  writable = false;
}
console.log(JSON.stringify({
  ok: major === 2,
  state: request.state,
  boot: readFileSync("/proc/sys/kernel/random/boot_id", "utf8").trim(),
  routes: readFileSync("/proc/net/route", "utf8").trim().split("\n").length - 1,
  source: existsSync("main.mts"),
  writable,
}));
