// Loaded only in the main session, by teamflow-pi's `pi -e`: children never load it, so the
// gate cannot mistake a lead for the manager. The decision is check-spawn's, which reads the
// same spawn table as hooks/check-spawn; if it cannot run, the launch is blocked.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { spawnSync } from "node:child_process";
import { join } from "node:path";
import teamflow, { HERE } from "./teamflow.ts";

export default function (pi: ExtensionAPI) {
	teamflow(pi);
	pi.on("tool_call", (event) => {
		if (event.toolName !== "subagent") return;
		const r = spawnSync(join(HERE, "check-spawn"), {
			input: JSON.stringify(event.input),
			encoding: "utf8",
		});
		if (r.status !== 0) {
			return { block: true, reason: (r.stdout || r.stderr || `check-spawn: ${r.error}`).trim() };
		}
	});
}
