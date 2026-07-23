import { useEffect, useState } from 'react';
import { fetchHarnessChanges, fetchHarnessWorktree, fetchMcpServers, fetchPermissionAudit, fetchSandboxStatus } from './task4Client';

type Fetcher = (input: string, init?: RequestInit) => Promise<Response>;

interface Props {
  runId: string | null;
  fetcher: Fetcher;
}

type Summary = {
  sandbox: string;
  worktree: string;
  changes: number;
  auditEvents: number;
  mcpServers: number;
};

const initialSummary: Summary = { sandbox: '加载中', worktree: '当前没有运行中的任务', changes: 0, auditEvents: 0, mcpServers: 0 };

export function TaskRuntimeSafetyPanel({ runId, fetcher }: Props) {
  const [summary, setSummary] = useState(initialSummary);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    loadSummary(runId, fetcher)
      .then((next) => active && setSummary(next))
      .catch((cause) => active && setError(cause instanceof Error ? cause.message : '加载任务安全状态失败'));
    return () => { active = false; };
  }, [fetcher, runId]);

  return (
    <section aria-label="任务安全状态" style={{ padding: '12px 16px' }}>
      <h2 style={{ fontSize: 16 }}>任务安全状态</h2>
      {error && <p role="alert">{error}</p>}
      <p>沙箱：{summary.sandbox}</p>
      <p>工作树：{summary.worktree}</p>
      <p>变更文件：{summary.changes}</p>
      <p>审计事件：{summary.auditEvents}</p>
      <p>MCP 服务器：{summary.mcpServers}</p>
    </section>
  );
}

async function loadSummary(runId: string | null, fetcher: Fetcher): Promise<Summary> {
  const [sandbox, audit, mcp] = await Promise.all([fetchSandboxStatus(fetcher), fetchPermissionAudit(fetcher), fetchMcpServers(fetcher)]);
  if (!runId) return { ...initialSummary, sandbox: sandboxMode(sandbox), auditEvents: numberAt(audit, 'total'), mcpServers: numberAt(mcp, 'total') };
  const [worktree, changes] = await Promise.all([fetchHarnessWorktree(runId, fetcher), fetchHarnessChanges(runId, fetcher)]);
  return {
    sandbox: sandboxMode(sandbox),
    worktree: stringAt(worktree, 'worktree_path') || 'Core 未返回工作树路径',
    changes: arrayAt(changes, 'changes').length,
    auditEvents: numberAt(audit, 'total'),
    mcpServers: numberAt(mcp, 'total'),
  };
}

function sandboxMode(status: Record<string, unknown>): string {
  const decision = recordAt(status, 'workspace_write');
  return stringAt(decision, 'mode') || '未知';
}

function recordAt(value: Record<string, unknown>, key: string): Record<string, unknown> {
  const item = value[key];
  return typeof item === 'object' && item !== null && !Array.isArray(item) ? item as Record<string, unknown> : {};
}

function stringAt(value: Record<string, unknown>, key: string): string {
  return typeof value[key] === 'string' ? value[key] as string : '';
}

function numberAt(value: Record<string, unknown>, key: string): number {
  return typeof value[key] === 'number' ? value[key] as number : 0;
}

function arrayAt(value: Record<string, unknown>, key: string): unknown[] {
  return Array.isArray(value[key]) ? value[key] as unknown[] : [];
}
