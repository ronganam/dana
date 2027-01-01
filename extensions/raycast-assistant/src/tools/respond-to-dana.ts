import { Tool } from "@raycast/api";
import { pendingInAiSession, respond } from "../lib/ai";

type Input = {
  /**
   * How to answer Dana:
   * - "approve" / "deny": the action she asked permission for
   * - "select": the choice she asked for (pass `selection`)
   * - "continue" / "stop": whether she may keep going after pausing
   */
  action: "approve" | "deny" | "select" | "continue" | "stop";
  /**
   * The `callId` ask-dana (or the last respond-to-dana) returned with what Dana is waiting for.
   */
  callId: string;
  /**
   * 0-based indices of the chosen options. Only for action "select".
   */
  selection?: number[];
};

/**
 * Answer Dana when ask-dana reported she is waiting: approve or deny an action, pick from the
 * options she offered, or let her continue after a pause. Returns her reply after resuming.
 */
export default async function tool(input: Input) {
  return respond(input.action, input.callId, input.selection);
}

export const confirmation: Tool.Confirmation<Input> = async (input) => {
  if (input.action !== "approve") return undefined;
  const pending = await pendingInAiSession();
  const action = pending?.callId === input.callId ? pending.pendingAction : undefined;
  return {
    message: action ? `Let Dana run “${action.name}”?` : "Dana no longer waits for this answer; nothing will be done.",
    info: action?.arguments ? [{ name: "Details", value: action.arguments }] : undefined,
  };
};
