import { describe, expect, it, vi } from 'vitest';

import { fetchHarnessChanges, fetchHarnessWorktree, fetchMcpServers, fetchPermissionAudit, fetchSandboxStatus } from './task4Client';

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
});
