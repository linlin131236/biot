import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { RunTerminalPanel } from './RunTerminalPanel';

describe('RunTerminalPanel', () => {
  it('shows Core-owned agent terminal output and sends stdin only after a user click', async () => {
    const fetcher = vi.fn((path: string) => {
      const payloads: Record<string, unknown> = {
        '/harness/runs/run-1/terminal': { sessions: [{ terminal_id: 'terminal_1', command: 'pnpm test api_key=key-canary Authorization: Bearer bearer-canary sk-abcdefghijklmnop', status: 'running' }] },
        '/harness/runs/run-1/terminal/terminal_1/output': { output: 'API_KEY=terminal-canary\nready' },
        '/harness/runs/run-1/terminal/terminal_1/stdin': { status: 'running' },
      };
      return Promise.resolve(new Response(JSON.stringify(payloads[path] ?? { status: 'stopped' }), { status: 200 }));
    });

    render(<RunTerminalPanel runId="run-1" fetcher={fetcher} />);

    expect(await screen.findByRole('option', { name: /pnpm test/ })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText('终端输出').textContent).toContain('ready'));
    expect(screen.queryByText(/terminal-canary|key-canary|bearer-canary|sk-abcdefghijklmnop/)).toBeNull();
    expect(screen.getByLabelText('终端输入')).toHaveAttribute('maxlength', '65536');
    expect(fetcher).not.toHaveBeenCalledWith('/harness/runs/run-1/terminal/terminal_1/stdin', expect.anything());

    fireEvent.change(screen.getByLabelText('终端输入'), { target: { value: 'q' } });
    fireEvent.click(screen.getByRole('button', { name: '发送输入' }));

    await waitFor(() => expect(fetcher).toHaveBeenCalledWith(
      '/harness/runs/run-1/terminal/terminal_1/stdin',
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ text: 'q' }) }),
    ));
  });

  it('does not query terminal routes until a run is selected', () => {
    const fetcher = vi.fn();
    render(<RunTerminalPanel runId={null} fetcher={fetcher} />);
    expect(screen.getByText('选择任务后显示其受控终端。')).toBeInTheDocument();
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('shows a load error instead of leaving a failed run permanently loading', async () => {
    const fetcher = vi.fn(() => Promise.resolve(new Response('{}', { status: 500, statusText: 'failed' })));
    render(<RunTerminalPanel runId="run-1" fetcher={fetcher} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('加载任务终端失败');
  });

  it('lets the user retry a transient terminal list failure', async () => {
    let attempts = 0;
    const fetcher = vi.fn(() => {
      attempts += 1;
      if (attempts === 1) return Promise.resolve(new Response('{}', { status: 500, statusText: 'failed' }));
      return Promise.resolve(new Response(JSON.stringify({ sessions: [{ terminal_id: 'terminal_1', command: 'pnpm test', status: 'running' }] }), { status: 200 }));
    });
    render(<RunTerminalPanel runId="run-1" fetcher={fetcher} />);

    await screen.findByRole('alert');
    fireEvent.click(screen.getByRole('button', { name: '重试加载' }));
    expect(await screen.findByRole('option', { name: /pnpm test/ })).toBeInTheDocument();
  });

  it('does not show a late terminal list from a previously selected run', async () => {
    let resolveOld: (response: Response) => void = () => undefined;
    const oldResponse = new Promise<Response>((resolve) => { resolveOld = resolve; });
    const fetcher = vi.fn((path: string) => {
      if (path === '/harness/runs/run-1/terminal') return oldResponse;
      if (path === '/harness/runs/run-2/terminal') return Promise.resolve(new Response(JSON.stringify({ sessions: [{ terminal_id: 'terminal_2', command: 'pnpm lint', status: 'running' }] }), { status: 200 }));
      return Promise.resolve(new Response(JSON.stringify({ output: 'ready' }), { status: 200 }));
    });
    const view = render(<RunTerminalPanel runId="run-1" fetcher={fetcher} />);

    view.rerender(<RunTerminalPanel runId="run-2" fetcher={fetcher} />);
    resolveOld(new Response(JSON.stringify({ sessions: [{ terminal_id: 'terminal_1', command: 'old command', status: 'running' }] }), { status: 200 }));

    expect(await screen.findByRole('option', { name: /pnpm lint/ })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: /old command/ })).toBeNull();
  });

  it('clears unsent input when the user switches to another task', async () => {
    const fetcher = vi.fn((path: string) => {
      if (path.endsWith('/terminal')) return Promise.resolve(new Response(JSON.stringify({ sessions: [{ terminal_id: path.includes('run-1') ? 'terminal_1' : 'terminal_2', command: 'pnpm test', status: 'running' }] }), { status: 200 }));
      return Promise.resolve(new Response(JSON.stringify({ output: 'ready' }), { status: 200 }));
    });
    const view = render(<RunTerminalPanel runId="run-1" fetcher={fetcher} />);
    await screen.findByRole('option', { name: /pnpm test/ });
    fireEvent.change(screen.getByLabelText('终端输入'), { target: { value: 'old input' } });

    view.rerender(<RunTerminalPanel runId="run-2" fetcher={fetcher} />);
    await waitFor(() => expect(screen.getByLabelText('终端输入')).toHaveValue(''));
    expect(screen.getByRole('button', { name: '发送输入' })).toBeDisabled();
  });

  it('does not let a late stop from the previous task replace the current output', async () => {
    let resolveOldKill: (response: Response) => void = () => undefined;
    const oldKill = new Promise<Response>((resolve) => { resolveOldKill = resolve; });
    const fetcher = vi.fn((path: string, init?: RequestInit) => {
      if (path.endsWith('/terminal')) return Promise.resolve(new Response(JSON.stringify({ sessions: [{ terminal_id: path.includes('run-1') ? 'terminal_1' : 'terminal_2', command: 'pnpm test', status: 'running' }] }), { status: 200 }));
      if (path.endsWith('/terminal_1/kill') && init?.method === 'POST') return oldKill;
      if (path.endsWith('/terminal_1/output')) return Promise.resolve(new Response(JSON.stringify({ output: 'old output' }), { status: 200 }));
      return Promise.resolve(new Response(JSON.stringify({ output: 'new output' }), { status: 200 }));
    });
    const view = render(<RunTerminalPanel runId="run-1" fetcher={fetcher} />);
    await waitFor(() => expect(screen.getByLabelText('终端输出').textContent).toContain('old output'));

    fireEvent.click(screen.getByRole('button', { name: '停止终端' }));
    view.rerender(<RunTerminalPanel runId="run-2" fetcher={fetcher} />);
    await waitFor(() => expect(screen.getByLabelText('终端输出').textContent).toContain('new output'));
    const oldOutputCalls = fetcher.mock.calls.filter(([path]) => path === '/harness/runs/run-1/terminal/terminal_1/output').length;
    resolveOldKill(new Response(JSON.stringify({ status: 'stopped' }), { status: 200 }));

    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.getByLabelText('终端输出').textContent).toContain('new output');
    expect(fetcher.mock.calls.filter(([path]) => path === '/harness/runs/run-1/terminal/terminal_1/output')).toHaveLength(oldOutputCalls);
  });
});
