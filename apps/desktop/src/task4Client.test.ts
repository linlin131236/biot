import { describe, expect, it, vi } from 'vitest';

import { fetchHarnessChanges, fetchHarnessWorktree, fetchMcpServers, fetchPermissionAudit, fetchSandboxStatus, fetchRunTerminalOutput, fetchRunTerminalSessions, killRunTerminal, writeRunTerminalStdin } from './task4Client';

describe('Task 4 desktop client', () => {
  it('uses fixed, encoded Core routes and leaves approval decisions to Core', async () => {
    const fetcher = vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ ok: true }), { status: 200 })));

    await fetchHarnessWorktree('run 1', fetcher);
    await fetchHarnessChanges('run 1', fetcher);
    await fetchPermissionAudit(fetcher);
    await fetchSandboxStatus(fetcher);
    await fetchMcpServers(fetcher);

    expect(fetcher.mock.calls.map(([path]) => path)).toEqual([
      '/harness/runs/run%201/worktree',
      '/harness/runs/run%201/changes',
      '/permission-audit/events',
      '/sandbox/status',
      '/mcp/servers',
    ]);
    expect(fetcher.mock.calls.every(([, init]) => init === undefined)).toBe(true);
  });

  it.each(['', '../run', 'run?query=1', 'run#fragment'])('rejects invalid run ids before Core access: %s', async (runId) => {
    const fetcher = vi.fn();

    await expect(fetchHarnessWorktree(runId, fetcher)).rejects.toThrow('TASK4_RUN_ID_INVALID');
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('uses run-scoped terminal routes and only sends user-confirmed stdin', async () => {
    const fetcher = vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ ok: true }), { status: 200 })));

    await fetchRunTerminalSessions('run 1', fetcher);
    await fetchRunTerminalOutput('run 1', 'terminal_1', fetcher);
    await writeRunTerminalStdin('run 1', 'terminal_1', 'npm test', fetcher);
    await killRunTerminal('run 1', 'terminal_1', fetcher);

    expect(fetcher.mock.calls).toEqual([
      ['/harness/runs/run%201/terminal'],
      ['/harness/runs/run%201/terminal/terminal_1/output'],
      ['/harness/runs/run%201/terminal/terminal_1/stdin', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text: 'npm test' }) }],
      ['/harness/runs/run%201/terminal/terminal_1/kill', { method: 'POST' }],
    ]);
  });
});
