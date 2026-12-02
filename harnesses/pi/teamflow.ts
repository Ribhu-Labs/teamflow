// Loaded in every teamflow child (subagentOnlyExtensions in the generated agent files) and,
// through manager.ts, in the main session. Maps Claude Code's `isolation: worktree`: a launch
// of such a role always gets its own managed worktree, whoever launches it.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export const HERE = dirname(fileURLToPath(import.meta.url));
const AGENTS = join(HERE, "..", "..", "agents");

const ISOLATED = new Set(
	readdirSync(AGENTS)
		.filter((f) => /^isolation: worktree$/m.test(readFileSync(join(AGENTS, f), "utf8")))
		.map((f) => `teamflow.${f.replace(/\.md$/, "")}`),
);

export default function (pi: ExtensionAPI) {
	pi.on("tool_call", (event) => {
		if (event.toolName !== "subagent") return;
		const input = event.input as Record<string, unknown>;
		if (input.action === undefined && ISOLATED.has(input.agent as string)) input.worktree = true;
	});
}
