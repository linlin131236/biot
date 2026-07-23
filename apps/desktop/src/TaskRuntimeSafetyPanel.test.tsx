import { render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { TaskRuntimeSafetyPanel } from './TaskRuntimeSafetyPanel';

describe('TaskRuntimeSafetyPanel', () => {
  it('shows the Core-authoritative sandbox and task worktree summary', async () => {
    const fetcher = vi.fn((path: string) => {
      const payloads: Record<string, unknown> = {
        '/sandbox/status': { workspace_write: { allowed: true, mode: 'workspace_write', reason: 'verified' } },
        '/permission-audit/events': { total: 3, events: [] },
        '/mcp/servers': { total: 1, servers: [{ server_id: 'server_123' }] },
        '/harness/runs/run-1/worktree': { worktree_path: 'D:/worktrees/run-1', base_commit: 'abc123' },
        '/harness/runs/run-1/changes': { changes: [{ path: 'src/a.py' }, { path: 'src/b.py' }] },
      };
      return Promise.resolve(new Response(JSON.stringify(payloads[path]), { status: 200 }));
    });

    render(<TaskRuntimeSafetyPanel runId="run-1" fetcher={fetcher} />);

    await waitFor(() => expect(screen.getByText('工作树：D:/worktrees/run-1')).toBeInTheDocument());
    expect(screen.getByText('沙箱：workspace_write')).toBeInTheDocument();
    expect(screen.getByText('变更文件：2')).toBeInTheDocument();
    expect(screen.getByText('审计事件：3')).toBeInTheDocument();
    expect(screen.getByText('MCP 服务器：1')).toBeInTheDocument();
    expect(fetcher).toHaveBeenCalledWith('/sandbox/status');
    expect(fetcher).toHaveBeenCalledWith('/permission-audit/events');
  });

  it('keeps task details unavailable until Core has a selected run', async () => {
    const fetcher = vi.fn(() => Promise.resolve(new Response(JSON.stringify({ total: 0 }), { status: 200 })));

    render(<TaskRuntimeSafetyPanel runId={null} fetcher={fetcher} />);

    await waitFor(() => expect(screen.getByText(/当前没有运行中的任务/)).toBeInTheDocument());
    expect(fetcher).not.toHaveBeenCalledWith(expect.stringContaining('/harness/runs/'));
  });
});
