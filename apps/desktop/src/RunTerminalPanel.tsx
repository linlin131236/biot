import { useEffect, useRef, useState } from 'react';
import { fetchRunTerminalOutput, fetchRunTerminalSessions, killRunTerminal, writeRunTerminalStdin } from './task4Client';

type Fetcher = (input: string, init?: RequestInit) => Promise<Response>;
type TerminalSession = { terminal_id: string; command: string; status: string };

export function RunTerminalPanel({ runId, fetcher }: { runId: string | null; fetcher: Fetcher }) {
  const [sessions, setSessions] = useState<TerminalSession[]>([]);
  const [terminalId, setTerminalId] = useState('');
  const [output, setOutput] = useState('');
  const [input, setInput] = useState('');
  const [error, setError] = useState('');
  const [loadedRunId, setLoadedRunId] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const targetRef = useRef({ runId, terminalId });
  targetRef.current = { runId, terminalId };

  useEffect(() => {
    if (!runId) return;
    let active = true;
    setLoadedRunId(null);
    setSessions([]);
    setTerminalId('');
    setOutput('');
    setInput('');
    setError('');
    fetchRunTerminalSessions(runId, fetcher).then((payload) => {
      if (!active) return;
      const next = terminalSessions(payload);
      setSessions(next);
      setTerminalId((current) => next.some((item) => item.terminal_id === current) ? current : (next[0]?.terminal_id ?? ''));
      setLoadedRunId(runId);
    }).catch(() => {
      if (!active) return;
      setLoadedRunId(runId);
      setError('加载任务终端失败');
    });
    return () => { active = false; };
  }, [fetcher, reloadToken, runId]);

  useEffect(() => {
    if (!runId || !terminalId) return;
    let active = true;
    readTerminalOutput(runId, terminalId, fetcher).then((next) => {
      if (!active) return;
      setOutput(next);
      setError('');
    }).catch(() => active && setError('读取终端输出失败'));
    return () => { active = false; };
  }, [fetcher, runId, terminalId]);

  if (!runId) return <section aria-label="任务终端"><h2>任务终端</h2><p>选择任务后显示其受控终端。</p></section>;
  if (loadedRunId !== runId) return <section aria-label="任务终端"><h2>任务终端</h2><p>加载任务终端中。</p></section>;
  return <section aria-label="任务终端"><h2>任务终端</h2><p>仅查看 Agent 已创建的受控终端；发送输入与停止均需你的点击。</p>{error ? <p role="alert">{error}<button type="button" onClick={() => setReloadToken((value) => value + 1)}>重试加载</button></p> : null}{sessions.length ? <><label>选择终端<select aria-label="选择终端" value={terminalId} onChange={(event) => setTerminalId(event.target.value)}>{sessions.map((item) => <option key={item.terminal_id} value={item.terminal_id}>{redactTerminalText(item.command)}（{item.status}）</option>)}</select></label><pre aria-label="终端输出">{output || '暂无输出'}</pre><div><textarea aria-label="终端输入" maxLength={65536} value={input} onChange={(event) => setInput(event.target.value)} /><button type="button" disabled={!input.trim()} onClick={() => sendInput(runId, terminalId, input, fetcher, targetRef, setInput, setError)}>发送输入</button><button type="button" onClick={() => refreshOutput(runId, terminalId, fetcher, targetRef, setOutput, setError)}>刷新输出</button><button type="button" onClick={() => stopTerminal(runId, terminalId, fetcher, targetRef, setOutput, setError)}>停止终端</button></div></> : <p>当前任务没有活动终端。</p>}</section>;
}

function terminalSessions(payload: Record<string, unknown>): TerminalSession[] {
  return Array.isArray(payload.sessions) ? payload.sessions.filter(isTerminalSession) : [];
}

function isTerminalSession(value: unknown): value is TerminalSession {
  return typeof value === 'object' && value !== null && typeof (value as TerminalSession).terminal_id === 'string' && typeof (value as TerminalSession).command === 'string' && typeof (value as TerminalSession).status === 'string';
}

type TargetRef = { current: { runId: string | null; terminalId: string } };

async function refreshOutput(runId: string, terminalId: string, fetcher: Fetcher, targetRef: TargetRef, setOutput: (value: string) => void, setError: (value: string) => void) {
  try {
    const next = await readTerminalOutput(runId, terminalId, fetcher);
    if (!isCurrentTarget(targetRef, runId, terminalId)) return;
    setOutput(next);
    setError('');
  } catch {
    if (!isCurrentTarget(targetRef, runId, terminalId)) return;
    setError('读取终端输出失败');
  }
}

async function readTerminalOutput(runId: string, terminalId: string, fetcher: Fetcher): Promise<string> {
  const payload = await fetchRunTerminalOutput(runId, terminalId, fetcher);
  return redactTerminalText(typeof payload.output === 'string' ? payload.output : '');
}

async function sendInput(runId: string, terminalId: string, input: string, fetcher: Fetcher, targetRef: TargetRef, setInput: (value: string) => void, setError: (value: string) => void) {
  try {
    await writeRunTerminalStdin(runId, terminalId, input, fetcher);
    if (!isCurrentTarget(targetRef, runId, terminalId)) return;
    setInput('');
    setError('');
  } catch {
    if (!isCurrentTarget(targetRef, runId, terminalId)) return;
    setError('发送终端输入失败');
  }
}

async function stopTerminal(runId: string, terminalId: string, fetcher: Fetcher, targetRef: TargetRef, setOutput: (value: string) => void, setError: (value: string) => void) {
  try {
    await killRunTerminal(runId, terminalId, fetcher);
    if (!isCurrentTarget(targetRef, runId, terminalId)) return;
    await refreshOutput(runId, terminalId, fetcher, targetRef, setOutput, setError);
  } catch {
    if (!isCurrentTarget(targetRef, runId, terminalId)) return;
    setError('停止终端失败');
  }
}

function isCurrentTarget(targetRef: TargetRef, runId: string, terminalId: string): boolean {
  return targetRef.current.runId === runId && targetRef.current.terminalId === terminalId;
}

function redactTerminalText(value: string): string {
  if (/\bheaders?\b\s*[:=]/i.test(value)) return '[已脱敏：终端输出包含请求头]';
  return value.replace(/\bBearer\s+\S+/gi, 'Bearer [已脱敏]').replace(/(["']?(?:api[_-]?key|authorization|password|private[_-]?key|client[_-]?secret|access[_-]?token|credential|secret|token|cookie)["']?\s*[:=]\s*["']?)([^,\s"'}`\r\n]+)/gi, '$1[已脱敏]').replace(/\bsk-[A-Za-z0-9_-]{15,}\b/g, 'sk-[已脱敏]').slice(0, 65536);
}
