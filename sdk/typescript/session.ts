import { MCP_PROTOCOL_VERSION, RESOURCE_PATH } from "./transport.js"

/** Node client for the authenticated platform MCP endpoint. */
export class AgentError extends Error {
  constructor(public readonly code: string, message: string) {
    super(message)
    this.name = "AgentError"
  }
}

export class AgentSession {
  private readonly endpoint: URL
  private readonly headers: Headers
  private ready?: Promise<void>

  constructor(host: string, bearer: string, namespace?: string) {
    this.endpoint = new URL(RESOURCE_PATH, host)
    if (this.endpoint.protocol !== "https:" && !(this.endpoint.protocol === "http:" &&
      ["localhost", "127.0.0.1", "[::1]"].includes(this.endpoint.hostname))) {
      throw new Error("HTTPS required outside loopback")
    }
    if (!bearer.trim()) throw new Error("Missing platform credentials")
    this.headers = new Headers({
      Authorization: "Bearer " + bearer,
      Accept: "application/json, text/event-stream",
      "Content-Type": "application/json",
      "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
    })
    if (namespace) this.headers.set("X-Platform-Namespace", namespace)
  }

  private async rpc(method: string, params: object, notify = false): Promise<Record<string, unknown>> {
    const id = notify ? undefined : crypto.randomUUID()
    const response = await fetch(this.endpoint, {
      method: "POST", headers: this.headers, redirect: "error", signal: AbortSignal.timeout(30000),
      body: JSON.stringify({ jsonrpc: "2.0", id, method, params }),
    })
    if (!response.ok) throw new Error("Platform HTTP " + response.status)
    if (notify) return {}
    const frame = await response.json()
    if (frame?.id !== id || frame.jsonrpc !== "2.0" || frame.error || !frame.result) {
      throw new AgentError("mcp_invalid", frame?.error?.message ?? "Invalid JSON-RPC response")
    }
    return frame.result
  }

  private async initialize(): Promise<void> {
    const protocolVersion = this.headers.get("MCP-Protocol-Version")
    const init = await this.rpc("initialize", {
      protocolVersion, capabilities: {}, clientInfo: { name: "platform-sdk", version: "0.1.0" },
    })
    if (init.protocolVersion !== protocolVersion) throw new Error("Unsupported MCP version")
    await this.rpc("notifications/initialized", {}, true)
  }

  async call<T>(name: string, args: object): Promise<T> {
    this.ready ??= this.initialize().catch(error => {
      this.ready = undefined
      throw error
    })
    await this.ready
    const result = await this.rpc("tools/call", { name, arguments: args })
    const content = result.structuredContent
    if (result.isError) {
      const meta = result._meta
      const code = meta && typeof meta === "object" && "linnex/error" in meta ? meta["linnex/error"] : null
      const message = Array.isArray(result.content) ? result.content[0]?.text : null
      throw new AgentError(typeof code === "string" ? code : "action_unavailable",
        typeof message === "string" ? name + " — " + message : name)
    }
    if (!content || typeof content !== "object" || Array.isArray(content)) {
      throw new AgentError("mcp_invalid", "Missing action result for " + name)
    }
    return content as T
  }
}
