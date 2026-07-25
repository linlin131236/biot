import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { App } from './App';

const memorySnapshot = {
  records: [
    {
      id: 'mem_profile',
      kind: 'project' as const,
      scope: 'workspace_profile',
      content: 'Workspace profile captured',
      status: 'active' as const,
      source: 'perception',
      tags: ['perception', 'workspace_profile'],
      metadata: { package_manager: 'pnpm', languages: ['typescript'], truncated: false }
    },
    {
      id: 'mem_snapshot',
      kind: 'session' as const,
      scope: 'run_1',
      content: 'Perception snapshot captured',
      status: 'active' as const,
      source: 'perception',
      tags: ['perception', 'snapshot'],
      metadata: { intent: { category: 'code_change' }, scheduler: [{ priority: 'P1', task: 'workspace_profile', status: 'executed' }] }
    }
  ],
  p0_context: { unresolved_failures: [], hard_constraints: [] }
};


const emptyWorkbench = {
  summary_cn: '测试工作台',
  read_only: true,
  current_stage_id: 'plan',
  stages: [],
  lanes: [],
  safety: {
    auto_apply_allowed: false,
    auto_approve_allowed: false,
    human_approval_required: true,
    dangerous_operations_blocked: true,
    summary_cn: '写入需批准',
  },
  next_actions: [],
};

function withCoreDefaults(impl: (input: string, init?: RequestInit) => Promise<Response>) {
  return async (input: string, init?: RequestInit) => {
    if (input === '/product-workbench' || input.endsWith('/product-workbench')) return json(emptyWorkbench);
    if (input === '/desktop/settings' || input.endsWith('/desktop/settings')) {
      return json({ theme: 'dark', language: 'zh-CN', default_workspace: '', has_api_key: false, credential_revision: 0 });
    }
    if (input === '/goals/unfinished' || input.endsWith('/goals/unfinished')) return json([]);
    if (input === '/health' || input.endsWith('/health')) return json({ status: 'ok', service: 'bolt-agent-core' });
    if (input === '/runtime' || input.endsWith('/runtime')) return json({ runtimes: [{ runtime_id: 'hermes', protocol_type: 'acp', protocol_version: 'v1', capabilities: {}, state: 'release_unavailable', start_available: false, blocked_reason: 'release_unavailable', active_session_count: 0 }] });
    if (input.endsWith('/permissions/pending')) return json([]);
    if (input.endsWith('/memory')) return json({ records: [], p0_context: { unresolved_failures: [], hard_constraints: [] } });
    if (input.includes('/execution-queue') || input.includes('/execution-handoffs')) return json([]);
    return impl(input, init);
  };
}

beforeEach(() => {
  localStorage.clear();
});

describe('App', () => {
  it('renders the first-run wizard on a fresh profile', () => {
    render(<App />);

    expect(screen.getByText('首次运行')).toBeInTheDocument();
    expect(screen.getByLabelText('工作区路径')).toBeInTheDocument();
    expect(screen.queryByLabelText('核心服务地址')).not.toBeInTheDocument();
  });

  it('completes first-run and restores workspace state', () => {
    render(<App />);

    fireEvent.change(screen.getByLabelText('工作区路径'), { target: { value: 'C:/Projects/Bolt' } });
    fireEvent.click(screen.getByRole('button', { name: '进入工作台' }));

    expect(screen.getAllByText(/工作区/).length).toBeGreaterThan(0);
    expect(screen.getByText('C:/Projects/Bolt')).toBeInTheDocument();
    expect(localStorage.getItem('bolt.desktop.session')).toContain('C:/Projects/Bolt');
    expect(localStorage.getItem('bolt.desktop.session')).not.toContain('coreUrl');
  });



  it('uses the native project picker during first-run instead of exposing internal configuration', async () => {
    const selectWorkspace = vi.fn().mockResolvedValue('D:/picked/project');

    render(<App selectWorkspace={selectWorkspace} />);

    fireEvent.click(screen.getByRole('button', { name: '选择项目文件夹' }));

    await vi.waitFor(() => expect(selectWorkspace).toHaveBeenCalledOnce());
    await vi.waitFor(() => expect(screen.getByLabelText('工作区路径')).toHaveValue('D:/picked/project'));
    expect(screen.queryByLabelText('核心服务地址')).not.toBeInTheDocument();
  });

  it('keeps the renderer on the onboarding page when Core cannot open the selected project', async () => {
    const selectWorkspace = vi.fn().mockRejectedValue(new Error('WORKSPACE_OPEN_FAILED'));

    render(<App selectWorkspace={selectWorkspace} />);
    fireEvent.click(screen.getByRole('button', { name: '选择项目文件夹' }));

    expect(await screen.findByText('项目打开失败：本地核心服务尚未完成项目切换。')).toBeInTheDocument();
    expect(screen.getByText('首次运行')).toBeInTheDocument();
  });

  it('runs first-run productization checks before entering without persisting secrets or core internals', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string, init?: RequestInit) => {
      if (input.endsWith('/model/settings') && init?.method === 'POST') {
        return json({ provider: 'openai-compatible', base_url: 'https://models.example/v1', model: 'bito-agent', temperature: 0.2, has_api_key: true });
      }
      if (input.endsWith('/model/settings')) {
        return json({ provider: 'openai-compatible', base_url: 'https://models.example/v1', model: 'bito-agent', temperature: 0.2, has_api_key: true });
      }
      if (input.endsWith('/desktop/settings/workspace-history')) return json({ recent_workspaces: ['D:/work/app'] });
      return json({});
    }));

    render(<App fetcher={fetcher} />);

    fireEvent.change(screen.getByLabelText('工作区路径'), { target: { value: 'D:/work/app' } });
    fireEvent.change(screen.getByLabelText('首次启动 Provider'), { target: { value: 'openai-compatible' } });
    fireEvent.change(screen.getByLabelText('首次启动 Base URL'), { target: { value: 'https://models.example/v1' } });
    fireEvent.change(screen.getByLabelText('首次启动模型'), { target: { value: 'bito-agent' } });
    fireEvent.change(screen.getByLabelText('首次启动 API 密钥'), { target: { value: 'sk-first-run-secret' } });
    fireEvent.click(screen.getByRole('button', { name: '检查连接与运行时' }));

    expect(await screen.findByText('模型配置已保存')).toBeInTheDocument();
    expect(await screen.findByText('Agent Core 正常')).toBeInTheDocument();
    expect(await screen.findByText('Hermes：等待受信任构建')).toBeInTheDocument();
    expect(document.body.textContent).not.toContain('127.0.0.1');
    expect(document.body.textContent).not.toContain('BOLT_RUNTIME_TOKEN');

    fireEvent.click(screen.getByRole('button', { name: '进入工作台' }));

    expect(localStorage.getItem('bolt.desktop.session')).toContain('D:/work/app');
    expect(localStorage.getItem('bolt.desktop.session')).not.toContain('sk-first-run-secret');
    expect(fetcher).toHaveBeenCalledWith('/desktop/settings/workspace-history', expect.objectContaining({ body: JSON.stringify({ path: 'D:/work/app' }) }));
  });

  it('restores the last run from local storage', () => {
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt', lastRunId: 'run_7' }));

    render(<App />);

    expect(screen.getByText('当前运行')).toBeInTheDocument();
    expect(screen.getByText('run_7')).toBeInTheDocument();
  });

  it('checks agent core health when the workbench opens', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async () => json({})));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt', lastRunId: null }));

    render(<App fetcher={fetcher} />);

    await vi.waitFor(() => {
      expect(fetcher).toHaveBeenCalledWith('/health');
    });
    expect(await screen.findByText('本地')).toBeInTheDocument();
  });

  it('restores the project shown by the renderer from the workspace bound to the verified Core', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string) => {
      if (input === '/workspace/status') return json({ accessible: true, path: 'D:/Projects/Restored' });
      return json({});
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Stale', lastRunId: null }));

    render(<App fetcher={fetcher} />);

    expect(await screen.findByText('D:/Projects/Restored')).toBeInTheDocument();
    expect(localStorage.getItem('bolt.desktop.session')).toContain('D:/Projects/Restored');
  });

  it('shows only derived project-readiness signals from the Core-bound project profile', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string) => {
      if (input === '/project/profile') return json({
        project_name: 'Widget',
        origin_state: '## main...origin/main',
        tech_stack: { language: 'TypeScript + Python', desktop: 'Electron' },
        key_commands: { test: 'pnpm test --token=profile-canary', build: 'pnpm build --secret=profile-canary' },
        hard_rules: ['rule A', 'rule B'],
      });
      return json({});
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'D:/Projects/Widget', lastRunId: null }));

    render(<App fetcher={fetcher} />);

    const readiness = await screen.findByRole('region', { name: '项目就绪状态' });
    expect(readiness).toHaveTextContent('Widget');
    expect(readiness).toHaveTextContent('TypeScript + Python · Electron');
    expect(readiness).toHaveTextContent('Git已识别');
    expect(readiness).toHaveTextContent('测试命令已识别');
    expect(readiness).toHaveTextContent('构建命令已识别');
    expect(readiness).toHaveTextContent('2 条已加载');
    expect(fetcher).toHaveBeenCalledWith('/project/profile');
    expect(document.body.textContent).not.toContain('profile-canary');
    expect(document.body.textContent).not.toContain('127.0.0.1');
    expect(document.body.textContent).not.toContain('BOLT_RUNTIME_TOKEN');
  });

  it('does not let a slow profile response from the previous workspace replace the active project', async () => {
    const profileResponses: Array<(response: Response) => void> = [];
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string) => {
      if (input === '/workspace/status') return json({ accessible: true, path: 'D:/Projects/B' });
      if (input === '/project/profile') return new Promise<Response>((resolve) => profileResponses.push(resolve));
      return json({});
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'D:/Projects/A', lastRunId: null }));

    render(<App fetcher={fetcher} />);
    await vi.waitFor(() => expect(profileResponses).toHaveLength(2));
    profileResponses[1](json({ project_name: 'Project B', origin_state: '## main', tech_stack: {}, key_commands: {}, hard_rules: [] }));

    const readiness = await screen.findByRole('region', { name: '项目就绪状态' });
    expect(readiness).toHaveTextContent('Project B');
    profileResponses[0](json({ project_name: 'Project A', origin_state: '## stale', tech_stack: {}, key_commands: {}, hard_rules: [] }));

    await vi.waitFor(() => expect(readiness).toHaveTextContent('Project B'));
    expect(readiness).not.toHaveTextContent('Project A');
  });

  it('loads and refreshes the real Runtime availability without exposing Core internals', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string) => {
      if (input === '/runtime') return json({ runtimes: [{ runtime_id: 'hermes', protocol_type: 'acp', protocol_version: 'v1', capabilities: {}, state: 'release_unavailable', start_available: false, blocked_reason: 'release_unavailable', active_session_count: 0 }] });
      return json({});
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt' }));

    render(<App fetcher={fetcher} />);

    expect((await screen.findAllByText('等待受信任构建')).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: '刷新运行时状态' }));
    await vi.waitFor(() => expect(fetcher.mock.calls.filter(([path]) => path === '/runtime').length).toBeGreaterThanOrEqual(2));
    expect(document.body.textContent).not.toContain('127.0.0.1');
    expect(document.body.textContent).not.toContain('BOLT_RUNTIME_TOKEN');
  });

  it('shows a readable error when a core action fails', async () => {
    const fetcher = vi.fn().mockRejectedValue(new Error('network down'));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt' }));

    render(<App fetcher={fetcher} />);
    fireEvent.click(screen.getByRole('button', { name: '刷新记忆' }));

    expect(await screen.findByText('无法连接本地 Agent Core。请确认 Bolt 桌面端已启动核心服务。')).toBeInTheDocument();
  });

  it('renders perception memory and pending diff permissions', () => {
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt' }));

    render(<App initialMemorySnapshot={memorySnapshot} initialPendingPermissions={[{
      id: 'perm_1',
      run_id: 'run_1',
      request_id: 'tool_1',
      tool: 'file.write',
      operation: 'write',
      payload: { change_set: { path: 'src/App.tsx', base_hash: 'abc', proposed: 'new', diff: '+new', status: 'pending_review' } },
      action: 'confirm_with_diff',
      reason: 'workspace write',
      status: 'pending_permission'
    }]} />);

    expect(screen.getByText('pnpm')).toBeInTheDocument();
    expect(screen.getByText('typescript')).toBeInTheDocument();
    expect(screen.getByText('code_change')).toBeInTheDocument();
    expect(screen.getByText(/src\/App\.tsx/)).toBeInTheDocument();
    expect(screen.getByText(/\+new/)).toBeInTheDocument();
    expect(screen.getByLabelText('待批准变更')).not.toBeNull();
    expect(screen.getByLabelText('待批准变更').closest('details')).toBeNull();
  });

  it('redacts sensitive command and diff payloads before rendering a main approval item', () => {
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt' }));

    render(<App initialPendingPermissions={[{
      id: 'perm_secret', run_id: 'run_secret', request_id: 'tool_secret', tool: 'file.write', operation: 'write', payload: {
        command: 'credential=permission-canary',
        change_set: { path: 'README.md', diff: '+ headers: {"note":"}","X-Test":"permission-canary"}\n+ Authorization: Bearer permission-canary\n+ client_secret=permission-canary' },
      }, action: 'confirm_with_diff', reason: 'workspace write', status: 'pending_permission'
    }]} />);

    const approval = screen.getByLabelText('待批准变更');
    expect(within(approval).queryByText(/permission-canary/)).toBeNull();
    expect(within(approval).getAllByText(/已脱敏/).length).toBeGreaterThan(0);
  });

  it('marks a truncated approval preview after redacting its full payload', () => {
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt' }));
    render(<App initialPendingPermissions={[{
      id: 'perm_long', run_id: 'run_long', request_id: 'tool_long', tool: 'file.write', operation: 'write', payload: {
        command: `${'safe '.repeat(1000)}api_key=permission-canary`,
      }, action: 'confirm_with_diff', reason: 'workspace write', status: 'pending_permission'
    }]} />);

    const approval = screen.getByLabelText('待批准变更');
    expect(approval.textContent).toContain('[内容已截断]');
    expect(within(approval).queryByText(/permission-canary/)).toBeNull();
  });
  it('starts a user-requested bounded agent loop from the workbench without auto-approving writes', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string) => {
      if (input.endsWith('/harness/runs')) return Promise.resolve(json({ id: 'run_9', goal: 'fix bug', workspace: 'C:/Projects/Bolt' }));
      if (input.endsWith('/agent-loops')) return Promise.resolve(json({ status: 'pending_permission', steps: 1, last_step: { status: 'pending_permission', model_output: '{}', tool_result: { request_id: 'tool_1', status: 'pending_permission', reason: 'workspace write', output: '等待批准' } } }));
      if (input.endsWith('/trace')) return Promise.resolve(json([{ run_id: 'run_9', sequence: 1, type: 'run.created', payload: {} }]));
      if (input.endsWith('/permissions/pending')) return Promise.resolve(json([]));
      if (input.includes('/execution-queue') || input.includes('/execution-handoffs')) return Promise.resolve(json([]));
      if (input.endsWith('/memory')) return Promise.resolve(json({ records: [], p0_context: { unresolved_failures: [], hard_constraints: [] } }));
      return Promise.resolve(json({}));
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt' }));

    render(<App fetcher={fetcher} />);
    fireEvent.change(screen.getByLabelText('任务目标'), { target: { value: 'fix bug' } });
    fireEvent.click(screen.getByRole('button', { name: '开始任务' }));
    expect(await screen.findByText('run_9')).toBeInTheDocument();
    expect(fetcher).toHaveBeenCalledWith('/harness/runs', expect.objectContaining({ body: JSON.stringify({ goal: 'fix bug', workspace: 'C:/Projects/Bolt' }) }));
    expect(fetcher).toHaveBeenCalledWith('/harness/runs/run_9/agent-loops', expect.objectContaining({ body: JSON.stringify({ max_steps: 10 }) }));
    expect(await screen.findByText('等待批准')).toBeInTheDocument();
    expect(fetcher.mock.calls.some(([path]) => String(path).endsWith('/approve'))).toBe(false);
    expect(localStorage.getItem('bolt.desktop.session')).toContain('run_9');
  });

  it('keeps the completed loop result visible when a follow-up refresh fails', async () => {
    const coreFetcher = withCoreDefaults(async (input: string) => {
      if (input.endsWith('/harness/runs')) return json({ id: 'run_refresh', goal: 'fix bug', workspace: 'C:/Projects/Bolt' });
      if (input.endsWith('/agent-loops')) return json({ status: 'pending_permission', steps: 1, last_step: { status: 'pending_permission', model_output: '{}', tool_result: { request_id: 'tool_refresh', status: 'pending_permission', reason: 'workspace write', output: '等待人工批准' } } });
      if (input.endsWith('/trace')) throw new Error('refresh unavailable');
      return json({});
    });
    const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
      if (input.endsWith('/permissions/pending')) return json([{
        id: 'perm_refresh', run_id: 'run_refresh', request_id: 'tool_refresh', tool: 'file.write', operation: 'write', payload: {}, action: 'confirm_with_diff', reason: 'workspace write', status: 'pending_permission',
      }]);
      return coreFetcher(input, init);
    });
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt', lastRunId: null }));

    render(<App fetcher={fetcher} />);
    fireEvent.click(screen.getByRole('button', { name: '开始任务' }));

    expect(await screen.findByText('等待人工批准')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: '批准并继续任务' })).toBeInTheDocument();
    expect(screen.getByText('任务已执行，状态刷新暂不可用。')).toBeInTheDocument();
    expect(localStorage.getItem('bolt.desktop.session')).toContain('run_refresh');
  });

  it('does not start overlapping agent loops when the user clicks start twice', async () => {
    let resolveLoop: ((response: Response) => void) | undefined;
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string) => {
      if (input.endsWith('/harness/runs')) return json({ id: 'run_once', goal: 'fix bug', workspace: 'C:/Projects/Bolt' });
      if (input.endsWith('/agent-loops')) return new Promise<Response>((resolve) => { resolveLoop = resolve; });
      if (input.endsWith('/trace')) return json([]);
      if (input.endsWith('/permissions/pending')) return json([]);
      if (input.endsWith('/memory')) return json({ records: [], p0_context: { unresolved_failures: [], hard_constraints: [] } });
      return json({});
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt', lastRunId: null }));

    render(<App fetcher={fetcher} />);
    const start = screen.getByRole('button', { name: '开始任务' });
    fireEvent.click(start);
    await vi.waitFor(() => expect(start).toBeDisabled());
    fireEvent.click(start);

    await vi.waitFor(() => expect(fetcher.mock.calls.filter(([path]) => path === '/harness/runs').length).toBe(1));
    await act(async () => {
      resolveLoop?.(json({ status: 'completed', steps: 1, last_step: { status: 'completed', model_output: 'done', tool_result: null } }));
    });
    expect(fetcher.mock.calls.filter(([path]) => path === '/harness/runs/run_once/agent-loops')).toHaveLength(1);
  });

  it('continues the same bounded agent run only after the user explicitly approves and continues', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string) => {
      if (input.endsWith('/approve')) return json({ request_id: 'tool_continue', status: 'executed', reason: 'approved', output: 'applied' });
      if (input.endsWith('/agent-loops')) return json({ status: 'completed', steps: 1, last_step: { status: 'completed', model_output: 'done', tool_result: null } });
      if (input.endsWith('/trace')) return json([]);
      return json({ records: [], p0_context: { unresolved_failures: [], hard_constraints: [] } });
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt', lastRunId: 'run_current' }));

    render(<App fetcher={fetcher} initialPendingPermissions={[{
      id: 'perm_continue', run_id: 'run_pending', request_id: 'tool_continue', tool: 'file.write', operation: 'write', payload: { change_set: { path: 'README.md', diff: '+line' } }, action: 'confirm_with_diff', reason: 'workspace write', status: 'pending_permission'
    }]} />);

    fireEvent.click(screen.getByRole('button', { name: '批准并继续任务' }));

    await vi.waitFor(() => expect(fetcher).toHaveBeenCalledWith('/permissions/tool_continue/approve', expect.objectContaining({ method: 'POST' })));
    await vi.waitFor(() => expect(fetcher).toHaveBeenCalledWith('/harness/runs/run_pending/agent-loops', expect.objectContaining({ body: JSON.stringify({ max_steps: 10 }) })));
  });
  it('disables permission decisions while an explicit continuation is running', async () => {
    let resolveLoop: ((response: Response) => void) | undefined;
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string) => {
      if (input.endsWith('/approve')) return json({ request_id: 'tool_busy', status: 'executed', reason: 'approved', output: 'applied' });
      if (input.endsWith('/agent-loops')) return new Promise<Response>((resolve) => { resolveLoop = resolve; });
      return json({ records: [], p0_context: { unresolved_failures: [], hard_constraints: [] } });
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt', lastRunId: 'run_busy' }));

    render(<App fetcher={fetcher} initialPendingPermissions={[{
      id: 'perm_busy', run_id: 'run_busy', request_id: 'tool_busy', tool: 'file.write', operation: 'write', payload: { change_set: { path: 'README.md', diff: '+line' } }, action: 'confirm_with_diff', reason: 'workspace write', status: 'pending_permission'
    }]} />);

    fireEvent.click(screen.getByRole('button', { name: '批准并继续任务' }));
    await vi.waitFor(() => expect(fetcher.mock.calls.some(([path]) => String(path).endsWith('/agent-loops'))).toBe(true));
    expect(screen.getByRole('button', { name: '批准并继续任务' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '仅批准' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '拒绝' })).toBeDisabled();

    await act(async () => { resolveLoop?.(json({ status: 'completed', steps: 1, last_step: null })); });
  });
  it('refreshes trace and approves permissions', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string) => {
      if (input.endsWith('/trace')) return Promise.resolve(json([{ run_id: 'run_1', sequence: 2, type: 'tool.requested', payload: {} }]));
      if (input.endsWith('/approve')) return Promise.resolve(json({ request_id: 'tool_1', status: 'executed', reason: 'ok', output: 'applied' }));
      if (input.endsWith('/permissions/pending')) return Promise.resolve(json([]));
      return Promise.resolve(json({ records: [], p0_context: { unresolved_failures: [], hard_constraints: [] } }));
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt', lastRunId: 'run_1' }));

    render(<App fetcher={fetcher} initialPendingPermissions={[{
      id: 'perm_1', run_id: 'run_1', request_id: 'tool_1', tool: 'shell.execute', operation: 'command', payload: { command: 'pnpm test', workdir: 'C:/Projects/Bolt' }, action: 'confirm', reason: 'known command execution', status: 'pending_permission'
    }]} />);
    fireEvent.click(screen.getByRole('button', { name: '刷新轨迹' }));
    expect(await screen.findByText('tool.requested')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '仅批准' }));
    expect(await screen.findByText('applied')).toBeInTheDocument();
    expect(fetcher.mock.calls.some(([path]) => String(path).endsWith('/agent-loops'))).toBe(false);
  });

  it('does not continue an agent task after the user rejects permission', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string) => {
      if (input.endsWith('/reject')) return json({ request_id: 'tool_reject', status: 'rejected', reason: 'rejected by user', output: null });
      return json({ records: [], p0_context: { unresolved_failures: [], hard_constraints: [] } });
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt', lastRunId: 'run_reject' }));

    render(<App fetcher={fetcher} initialPendingPermissions={[{
      id: 'perm_reject', run_id: 'run_reject', request_id: 'tool_reject', tool: 'file.write', operation: 'write', payload: { change_set: { path: 'README.md', diff: '+line' } }, action: 'confirm_with_diff', reason: 'workspace write', status: 'pending_permission'
    }]} />);

    fireEvent.click(screen.getByRole('button', { name: '拒绝' }));
    await vi.waitFor(() => expect(fetcher).toHaveBeenCalledWith('/permissions/tool_reject/reject', expect.objectContaining({ method: 'POST' })));
    expect(fetcher.mock.calls.some(([path]) => String(path).endsWith('/agent-loops'))).toBe(false);
  });
  it('saves model settings without storing api keys locally', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string, init?: RequestInit) => {
      if (init?.method === 'POST') return Promise.resolve(json({ provider: 'openai-compatible', base_url: 'http://llm', model: 'gpt-test', temperature: 0.2, has_api_key: true }));
      return Promise.resolve(json({ provider: 'fake', base_url: 'http://localhost', model: 'fake-model', temperature: 0.2, has_api_key: false }));
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt' }));

    render(<App fetcher={fetcher} />);
    fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'gpt-test' } });
    fireEvent.change(screen.getByLabelText('API 密钥'), { target: { value: 'secret-key' } });
    fireEvent.click(screen.getByRole('button', { name: '保存模型设置' }));

    expect(await screen.findByText('API 密钥已配置')).toBeInTheDocument();
    expect(localStorage.getItem('bolt.desktop.session')).not.toContain('secret-key');
  });

  it('runs document gardener for the current run', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (input: string) => {
      if (input.endsWith('/health')) return Promise.resolve(json({ status: 'ok', service: 'bolt-agent-core' }));
      return Promise.resolve(json({ request_id: 'tool_9', status: 'pending_permission', reason: 'workspace write' }));
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt', lastRunId: 'run_1' }));

    render(<App fetcher={fetcher} />);
    fireEvent.click(screen.getByRole('button', { name: '整理文档' }));

    expect(await screen.findByText('workspace write')).toBeInTheDocument();
  });

  it('does not nest panels grids inside panels grids', () => {
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt' }));

    const { container } = render(<App />);

    expect(container.querySelector('.panels .panels')).toBeNull();
  });

  it('does not re-dispatch for same runId from GoalConsole', async () => {
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async (u: string, init?: RequestInit) => {
      if (u.endsWith('/health')) return Promise.resolve(json({ status: 'ok', service: 'bolt-agent-core' }));
      if (u.endsWith('/goals/unfinished')) return Promise.resolve(json([]));
      if (u.endsWith('/harness/runs') && init?.method === 'POST') return Promise.resolve(json({ id: 'run_42' }));
      return Promise.resolve(json({}));
    }));
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt', lastRunId: 'run_42' }));
    render(<App fetcher={fetcher} />);
    await screen.findByText('Agent Core 状态');
    // If App already has lastRunId='run_42', GoalConsole returning same runId should NOT re-dispatch or more harness.run.created
    const runPosts = fetcher.mock.calls.filter(c => c[1]?.method === 'POST' && c[0].includes('/runs'));
    expect(runPosts).toHaveLength(0);
  });
  it('shows managed local Agent Core status instead of an editable URL', async () => {
    localStorage.setItem('bolt.desktop.session', JSON.stringify({ completed: true, workspacePath: 'C:/Projects/Bolt', lastRunId: null }));
    const fetcher = vi.fn().mockImplementation(withCoreDefaults(async () => json({})));
    render(<App fetcher={fetcher} />);
    expect(screen.queryByLabelText('核心服务地址')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    expect(await screen.findByText('本地 Agent Core · 由 Bolt 自动管理')).toBeInTheDocument();
  });

});

function json(value: unknown): Response {
  return new Response(JSON.stringify(value), { headers: { 'content-type': 'application/json' } });
}
