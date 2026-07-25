type Fetcher = (input: string, init?: RequestInit) => Promise<Response>;

export type TaskWorktree = Record<string, unknown>;
export type TaskChanges = Record<string, unknown>;
export type PermissionAudit = Record<string, unknown>;
export type SandboxStatus = Record<string, unknown>;

export async function fetchHarnessWorktree(runId: string, fetcher: Fetcher): Promise<TaskWorktree> {
  return readJson(await fetcher(`/harness/runs/${encodeRunId(runId)}/worktree`));
}

export async function fetchHarnessChanges(runId: string, fetcher: Fetcher): Promise<TaskChanges> {
  return readJson(await fetcher(`/harness/runs/${encodeRunId(runId)}/changes`));
}

export async function fetchRunTerminalSessions(runId: string, fetcher: Fetcher): Promise<Record<string, unknown>> {
  return readJson(await fetcher(`/harness/runs/${encodeRunId(runId)}/terminal`));
}

export async function fetchRunTerminalOutput(runId: string, terminalId: string, fetcher: Fetcher): Promise<Record<string, unknown>> {
  return readJson(await fetcher(`/harness/runs/${encodeRunId(runId)}/terminal/${encodeTerminalId(terminalId)}/output`));
}

export async function writeRunTerminalStdin(runId: string, terminalId: string, text: string, fetcher: Fetcher): Promise<Record<string, unknown>> {
  if (!text || text.length > 65536) throw new Error('TASK4_TERMINAL_INPUT_INVALID');
  return readJson(await fetcher(`/harness/runs/${encodeRunId(runId)}/terminal/${encodeTerminalId(terminalId)}/stdin`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text }) }));
}

export async function killRunTerminal(runId: string, terminalId: string, fetcher: Fetcher): Promise<Record<string, unknown>> {
  return readJson(await fetcher(`/harness/runs/${encodeRunId(runId)}/terminal/${encodeTerminalId(terminalId)}/kill`, { method: 'POST' }));
}

export async function fetchPermissionAudit(fetcher: Fetcher): Promise<PermissionAudit> {
  return readJson(await fetcher('/permission-audit/events'));
}

export async function fetchSandboxStatus(fetcher: Fetcher): Promise<SandboxStatus> {
  return readJson(await fetcher('/sandbox/status'));
}

export async function fetchMcpServers(fetcher: Fetcher): Promise<Record<string, unknown>> {
  return readJson(await fetcher('/mcp/servers'));
}

function encodeRunId(runId: string): string {
  if (!/^[A-Za-z0-9][A-Za-z0-9._ -]{0,127}$/.test(runId)) {
    throw new Error('TASK4_RUN_ID_INVALID');
  }
  return encodeURIComponent(runId);
}

function encodeTerminalId(terminalId: string): string {
  if (!/^[A-Za-z0-9][A-Za-z0-9._ -]{0,127}$/.test(terminalId)) throw new Error('TASK4_TERMINAL_ID_INVALID');
  return encodeURIComponent(terminalId);
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) throw new Error(`Agent Core request failed: ${response.status} ${response.statusText}`.trim());
  return response.json() as Promise<T>;
}
