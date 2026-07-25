import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, FolderOpen, RefreshCw, ShieldCheck } from 'lucide-react';
import type { MemorySnapshot, ModelSettings, PendingPermission, ToolResult } from '@bolt/shared';
import type { Goal } from '@bolt/shared/autonomy';
import type { DesktopSettingsStatus } from './LiquidGlassSettingsData';
import { fetchHarnessTrace, fetchMemorySnapshot, fetchPendingPermissions, submitToolRequest } from './harnessClient';
import { createBoltState, reduceBoltState, type BoltState } from './state';
import { loadDesktopSession, saveDesktopSession, type DesktopSession } from './desktopSession';
import { fetchCoreHealth } from './coreClient';
import { createAgentCoreFetcher } from './agentCoreAuth';
import { fetchRuntimeStatuses, type RuntimeStatus } from './runtimeClient';
import { decidePermission, evaluateWorkflowReview, executeWorkflowRun, executeWorkflowStep, loadModelSettings, maintainMemory, refreshWorkflow, startWorkflowRun, storeModelSettings, createWorkflowGoal, fetchWorkflowTimeline, loadDesktopSettings, storeDesktopSettings, addWorkspaceToHistory, loadRecentSessions, loadWorkspaceStatus } from './workflowClient';
import { PanelsSection } from './PanelsSection';
import { LiquidGlassWorkbench } from './LiquidGlassWorkbench';
import { RunTerminalPanel } from './RunTerminalPanel';
import type { ThemeMode } from './LiquidGlassTypes';
import { fetchProjectProfile, fetchUnfinishedGoals } from './harnessClientAutonomy';
import { createPanelsApi } from './panelsApi';
import './styles.css';

type Fetcher = (input: string, init?: RequestInit) => Promise<Response>;

async function defaultSelectWorkspace(): Promise<string | null> {
  if (typeof window !== 'undefined' && window.bolt?.selectWorkspace) {
    return window.bolt.selectWorkspace();
  }
  const path = prompt('请输入工作区路径：');
  return path || null;
}

interface AppProps {
  fetcher?: Fetcher;
  initialMemorySnapshot?: MemorySnapshot;
  initialPendingPermissions?: PendingPermission[];
  selectWorkspace?: () => Promise<string | null>;
}

export function App({ fetcher: providedFetcher, initialMemorySnapshot, initialPendingPermissions = [], selectWorkspace = defaultSelectWorkspace }: AppProps) {
  const fetcher = useMemo(() => providedFetcher ?? createAgentCoreFetcher(fetch), [providedFetcher]);
  const [session, setSession] = useState<DesktopSession>(() => loadDesktopSession());
  const [goal, setGoal] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [model, setModel] = useState<ModelSettings>({ provider: 'openai-compatible', base_url: 'http://localhost:11434/v1', model: 'fake-model', temperature: 0.2 });
  const [apiKey, setApiKey] = useState('');
  const [theme, setTheme] = useState<ThemeMode>('dark');
  const [settings, setSettings] = useState<DesktopSettingsStatus | null>(null);
  const [state, dispatch] = useReducer(reduceBoltState, createInitialState(session, initialMemorySnapshot, initialPendingPermissions));
  const [goalInfo, setGoalInfo] = useState<Goal | null>(null);
  const [reviewResult, setReviewResult] = useState<{ passed: boolean; failures: string[] } | null>(null);
  const [timeline, setTimeline] = useState<unknown[]>([]);
  const [unfinishedGoals, setUnfinishedGoals] = useState<Goal[]>([]);
  const [runtimeStatuses, setRuntimeStatuses] = useState<RuntimeStatus[]>([]);
  const [projectProfile, setProjectProfile] = useState<Record<string, unknown> | null>(null);
  const [isStartingRun, setIsStartingRun] = useState(false);
  const runStartInFlight = useRef(false);
  const [filePath, setFilePath] = useState('');
  const [oldText, setOldText] = useState('');
  const [newText, setNewText] = useState('');
  const runId = state.currentRunId || session.lastRunId;
  const panelsApi = useMemo(() => createPanelsApi(fetcher, goalInfo), [fetcher, goalInfo]);

  useEffect(() => {
    if (!session.completed) return;
    let active = true;
    fetchCoreHealth(fetcher).then((status) => { if (active) dispatch({ type: 'core.health.changed', status }); });
    fetchUnfinishedGoals(fetcher).then((goals) => { if (active) setUnfinishedGoals(goals); }).catch(() => {});
    return () => { active = false; };
  }, [fetcher, session.completed]);

  useEffect(() => {
    if (!session.completed) return;
    let active = true;
    loadWorkspaceStatus(fetcher).then((workspace) => {
      if (!active || !workspace.accessible || !workspace.path || workspace.path === session.workspacePath) return;
      const next = { ...session, workspacePath: workspace.path };
      saveSession(next);
      dispatch({ type: 'workspace.selected', path: workspace.path });
    }).catch(() => {});
    return () => { active = false; };
  }, [fetcher, session, session.completed, session.workspacePath]);

  useEffect(() => {
    if (!session.completed) { setProjectProfile(null); return; }
    let active = true;
    setProjectProfile(null);
    fetchProjectProfile(fetcher).then((profile) => { if (active) setProjectProfile(profile); }).catch(() => { if (active) setProjectProfile(null); });
    return () => { active = false; };
  }, [fetcher, session.completed, session.workspacePath]);

  useEffect(() => {
    if (!session.completed) return;
    let active = true;
    loadDesktopSettings(fetcher).then((s) => {
      if (active) { setTheme(s.theme as ThemeMode); setSettings(s); }
    }).catch(() => setSettings({ theme: 'dark', language: 'zh-CN', default_workspace: '', has_api_key: false }));
    return () => { active = false; };
  }, [fetcher, session.completed]);

  useEffect(() => {
    if (!session.completed) return;
    let active = true;
    fetchRuntimeStatuses(fetcher).then((statuses) => {
      if (active) setRuntimeStatuses(statuses);
    }).catch(() => {
      if (active) setRuntimeStatuses([]);
    });
    return () => { active = false; };
  }, [fetcher, session.completed]);

  async function handleSaveTheme(nextTheme: ThemeMode) {
    setTheme(nextTheme);
    await storeDesktopSettings({ theme: nextTheme }, fetcher);
    // Refresh full settings from server
    try {
      const s = await loadDesktopSettings(fetcher);
      setSettings(s);
    } catch { /* non-blocking */ }
  }

  function completeFirstRun(next: DesktopSession) { saveSession(next); dispatch({ type: 'workspace.selected', path: next.workspacePath }); if (next.workspacePath) void addWorkspaceToHistory(next.workspacePath, fetcher).catch(() => {}); }

  async function guarded(action: () => Promise<void>, fallback: string) {
    try { setError(null); await action(); } catch (err) { setError(err instanceof Error && err.message.startsWith('Agent Core request failed') ? err.message : fallback); }
  }

  async function refreshRuntimeStatuses() {
    await guarded(async () => setRuntimeStatuses(await fetchRuntimeStatuses(fetcher)), '无法读取运行时状态。');
  }

  async function runBoundedAgentLoop(nextRunId: string) {
    const { loop, refresh, refreshFailed } = await executeWorkflowRun(nextRunId, 10, fetcher);
    if (loop.last_step) {
      dispatch({ type: 'agent.step.recorded', result: loop.last_step });
      if (loop.last_step.tool_result) dispatch({ type: 'tool.result.recorded', result: loop.last_step.tool_result });
    }
    applyRefresh(refresh);
    if (refreshFailed) setError('任务已执行，状态刷新暂不可用。');
  }

  async function startRun() {
    if (runStartInFlight.current) return;
    runStartInFlight.current = true;
    setIsStartingRun(true);
    try {
      await guarded(async () => {
        const run = await startWorkflowRun(goal || '继续任务', session.workspacePath, fetcher);
        dispatch({ type: 'harness.run.created', runId: run.id });
        saveSession({ ...session, lastRunId: run.id });
        await runBoundedAgentLoop(run.id);
      }, '无法启动任务执行。');
    } finally {
      runStartInFlight.current = false;
      setIsStartingRun(false);
    }
  }

  async function createGoal() {
    await guarded(async () => { const g = await createWorkflowGoal({ objective: goal || 'Bolt 任务', criteria: ['文件读取', '补丁批准'], max_steps: 10, max_cost: 5.0, max_wall_time: 300, workspace: session.workspacePath }, fetcher); setGoalInfo(g); }, '无法创建目标。');
  }

  async function runStep() {
    if (!runId) return;
    await guarded(async () => { const { step, refresh } = await executeWorkflowStep(runId, fetcher); dispatch({ type: 'agent.step.recorded', result: step }); if (step.tool_result) dispatch({ type: 'tool.result.recorded', result: step.tool_result }); applyRefresh(refresh); }, '无法执行步骤。');
  }

  async function refreshTraceOnly() { if (!runId) return; await guarded(async () => dispatch({ type: 'harness.trace.loaded', events: await fetchHarnessTrace(runId, fetcher) }), '无法刷新轨迹。'); }
  async function refreshMemory() { await guarded(async () => dispatch({ type: 'memory.snapshot.loaded', snapshot: await fetchMemorySnapshot(fetcher) }), '无法连接本地 Agent Core。请确认 Bolt 桌面端已启动核心服务。'); }
  async function refreshPermissions() { await guarded(async () => dispatch({ type: 'permissions.pending.loaded', permissions: await fetchPendingPermissions(fetcher) }), '无法加载权限请求。'); }

  async function onPermission(requestId: string, approved: boolean, continueRun = false, permissionRunId?: string) {
    const targetRunId = permissionRunId || runId;
    if (continueRun && (!targetRunId || runStartInFlight.current)) return;
    if (continueRun) { runStartInFlight.current = true; setIsStartingRun(true); }
    try {
      await guarded(async () => {
        const result = await decidePermission(requestId, approved, fetcher);
        dispatch({ type: 'tool.result.recorded', result });
        if (approved && continueRun && targetRunId) {
          dispatch({ type: 'harness.run.created', runId: targetRunId });
          saveSession({ ...session, lastRunId: targetRunId });
          await runBoundedAgentLoop(targetRunId);
        } else if (runId) applyRefresh(await refreshWorkflow(runId, fetcher));
      }, '无法处理权限请求。');
    } finally {
      if (continueRun) { runStartInFlight.current = false; setIsStartingRun(false); }
    }
  }

  async function saveModel() { await guarded(async () => { const status = await storeModelSettings({ ...model, api_key: apiKey || undefined }, fetcher); dispatch({ type: 'model.settings.loaded', status }); setApiKey(''); }, '无法保存模型设置。'); }
  async function runGardener() { if (!runId) return; await guarded(async () => recordToolResult(await maintainMemory(runId, fetcher)), '无法运行文档整理。'); }
  async function fetchTimelineAction() { if (!runId) return; await guarded(async () => setTimeline(await fetchWorkflowTimeline(runId, fetcher)), '无法加载时间线。'); }
  const handleGoalConsoleChange = useCallback((g: Goal | null, rId: string | null) => {
    if (g && (g.id !== goalInfo?.id || g.status !== goalInfo?.status)) setGoalInfo(g);
    if (rId && rId !== (state.currentRunId || session.lastRunId)) { dispatch({ type: 'harness.run.created', runId: rId }); }
    if (rId && rId !== session.lastRunId) { saveSession({ ...session, lastRunId: rId }); }
  }, [goalInfo?.id, state.currentRunId, session.lastRunId, session]);

  async function runReview() { await guarded(async () => { const result = await evaluateWorkflowReview({ items: ['pytest', 'build'], results: { pytest: true, build: true } }, fetcher); setReviewResult(result); }, '无法评估审查。'); }

  async function readFile() {
    if (!hasWorkspace || !filePath || !runId) return;
    await guarded(async () => {
      const result = await submitToolRequest(runId, { tool: 'file.read', operation: 'read', payload: { path: filePath } }, fetcher);
      dispatch({ type: 'tool.result.recorded', result });
    }, '无法读取文件。');
  }

  async function submitPatch() {
    if (!hasWorkspace || !filePath || !oldText || !newText || !runId) return;
    await guarded(async () => {
      const result = await submitToolRequest(runId, { tool: 'file.patch', operation: 'patch', payload: { path: filePath, old_string: oldText, new_string: newText } }, fetcher);
      dispatch({ type: 'tool.result.recorded', result });
    }, '无法提交补丁。');
  }

  function applyRefresh(refresh: { trace?: BoltState['traceEvents']; memory?: MemorySnapshot; permissions?: PendingPermission[] }) {
    if (refresh.trace) dispatch({ type: 'harness.trace.loaded', events: refresh.trace });
    if (refresh.memory) dispatch({ type: 'memory.snapshot.loaded', snapshot: refresh.memory });
    if (refresh.permissions) dispatch({ type: 'permissions.pending.loaded', permissions: refresh.permissions });
  }

  function recordToolResult(result: ToolResult) { dispatch({ type: 'tool.result.recorded', result }); }
  function saveSession(next: DesktopSession) { saveDesktopSession(next); setSession(next); }

  async function changeWorkspace() {
    if (runId) { setError('请先完成或停止当前任务，再切换项目。'); return; }
    try {
      const path = await selectWorkspace();
      if (path) {
        const next = { ...session, workspacePath: path };
        saveSession(next);
        dispatch({ type: 'workspace.selected', path });
        addWorkspaceToHistory(path, fetcher).catch(() => {});
      }
    } catch {
      setError('项目打开失败：本地核心服务尚未完成项目切换。');
    }
  }

  const hasWorkspace = !!(state.workspacePath || session.workspacePath);

  if (!session.completed) return <FirstRunWizard session={session} onComplete={completeFirstRun} fetcher={fetcher} selectWorkspace={selectWorkspace} />;

  return (
      <LiquidGlassWorkbench
        workspacePath={hasWorkspace ? (state.workspacePath || session.workspacePath) : ''}
        coreStatus={state.coreStatus}
        runId={runId}
        goal={goal}
        setGoal={setGoal}
        hasWorkspace={hasWorkspace}
        startRun={startRun}
        createGoal={createGoal}
        runStep={runStep}
        refreshTrace={refreshTraceOnly}
        refreshMemory={refreshMemory}
        refreshPermissions={refreshPermissions}
        runGardener={runGardener}
        fetchTimeline={fetchTimelineAction}
        runReview={runReview}
        changeWorkspace={changeWorkspace}
        loadRecentSessions={loadRecentSessions}
        theme={theme}
        setTheme={setTheme}
        onSaveTheme={handleSaveTheme}
        settings={settings}
        runtimeStatuses={runtimeStatuses}
        projectProfile={projectProfile}
        isStartingRun={isStartingRun}
        refreshRuntimeStatuses={refreshRuntimeStatuses}
        fetcher={fetcher}
        error={error ? <div className="error"><AlertTriangle size={16} />{error}</div> : null}
        toolFlow={<ToolFlowPanel hasWorkspace={hasWorkspace} filePath={filePath} setFilePath={setFilePath} oldText={oldText} setOldText={setOldText} newText={newText} setNewText={setNewText} readFile={readFile} submitPatch={submitPatch} />}
        modelPanel={<ModelPanel model={model} setModel={setModel} apiKey={apiKey} setApiKey={setApiKey} saveModel={saveModel} status={state.modelSettingsStatus} />}
        approvalPanel={<PermissionsPanel permissions={state.pendingPermissions} onDecision={onPermission} busy={isStartingRun} />}
        terminalPanel={<RunTerminalPanel runId={runId} fetcher={fetcher} />}
        legacyPanels={<><PanelsSection runId={runId} goalInfo={goalInfo} unfinishedGoals={unfinishedGoals} workspace={hasWorkspace ? (state.workspacePath || session.workspacePath) : ''} fetcher={fetcher} onGoalChange={handleGoalConsoleChange} api={panelsApi} /><TaskLog state={state} /><TracePanel state={state} /><DogfoodPanel goalInfo={goalInfo} reviewResult={reviewResult} timeline={timeline} /><MemoryPanel snapshot={state.memorySnapshot} /></>}
      />
  );

}

function Toolbar(props: { goal: string; setGoal: (v: string) => void; runId: string | null; hasWorkspace: boolean; startRun: () => void; createGoal: () => void; runStep: () => void; refreshTrace: () => void; refreshMemory: () => void; refreshPermissions: () => void; runGardener: () => void; fetchTimeline: () => void; runReview: () => void }) {
  return <header className="toolbar"><label>任务目标<input aria-label="任务目标" value={props.goal} onChange={(e) => props.setGoal(e.target.value)} /></label><div className="actions"><button type="button" disabled={!props.hasWorkspace} onClick={props.startRun}>开始任务</button><button type="button" disabled={!props.hasWorkspace} onClick={props.createGoal}>创建目标</button><button type="button" disabled={!props.runId} onClick={props.runStep}>执行一步</button><button type="button" disabled={!props.runId} onClick={props.refreshTrace}>刷新轨迹</button><button type="button" onClick={props.refreshMemory}><RefreshCw size={16} />刷新记忆</button><button type="button" onClick={props.refreshPermissions}>刷新权限</button><button type="button" disabled={!props.runId} onClick={props.runGardener}>整理文档</button><button type="button" disabled={!props.runId} onClick={props.fetchTimeline}>时间线</button><button type="button" onClick={props.runReview}>审查</button></div></header>;
}

function ToolFlowPanel(props: { hasWorkspace: boolean; filePath: string; setFilePath: (v: string) => void; oldText: string; setOldText: (v: string) => void; newText: string; setNewText: (v: string) => void; readFile: () => void; submitPatch: () => void }) {
  return <section className="toolPanel"><label>文件路径<input aria-label="文件路径" placeholder="可输入相对路径，如 README.md" value={props.filePath} onChange={(e) => props.setFilePath(e.target.value)} /></label><label>原文本<input aria-label="原文本" value={props.oldText} onChange={(e) => props.setOldText(e.target.value)} /></label><label>新文本<input aria-label="新文本" value={props.newText} onChange={(e) => props.setNewText(e.target.value)} /></label><button type="button" disabled={!props.hasWorkspace} onClick={props.readFile}>读取文件</button><button type="button" disabled={!props.hasWorkspace} onClick={props.submitPatch}>提交补丁</button></section>;
}

function createInitialState(session: DesktopSession, memory: MemorySnapshot | undefined, permissions: PendingPermission[]): BoltState {
  let state = reduceBoltState(createBoltState(), { type: 'workspace.selected', path: session.workspacePath });
  if (session.lastRunId) state = reduceBoltState(state, { type: 'harness.run.created', runId: session.lastRunId });
  if (memory) state = reduceBoltState(state, { type: 'memory.snapshot.loaded', snapshot: memory });
  if (permissions.length) state = reduceBoltState(state, { type: 'permissions.pending.loaded', permissions });
  return state;
}

function FirstRunWizard({ session, onComplete, fetcher, selectWorkspace }: { session: DesktopSession; onComplete: (s: DesktopSession) => void; fetcher: Fetcher; selectWorkspace: () => Promise<string | null> }) {
  const [workspacePath, setWorkspacePath] = useState(session.workspacePath || '');
  const [model, setModel] = useState<ModelSettings>({ provider: 'openai-compatible', base_url: '', model: '', temperature: 0.2 });
  const [apiKey, setApiKey] = useState('');
  const [checks, setChecks] = useState<string[]>([]);
  const [checkError, setCheckError] = useState<string | null>(null);

  async function pickWorkspace() {
    try {
      const path = await selectWorkspace();
      if (path) setWorkspacePath(path);
    } catch {
      setCheckError('项目打开失败：本地核心服务尚未完成项目切换。');
    }
  }

  async function runFirstRunChecks() {
    try {
      setCheckError(null);
      const nextChecks: string[] = [];
      const saved = await storeModelSettings({ ...model, api_key: apiKey || undefined }, fetcher);
      if (saved.provider && saved.model) nextChecks.push('模型配置已保存');
      const health = await fetchCoreHealth(fetcher);
      if (health === 'ok') nextChecks.push('Agent Core 正常');
      const runtimes = await fetchRuntimeStatuses(fetcher);
      const hermes = runtimes.find((runtime) => runtime.runtime_id === 'hermes');
      if (hermes) nextChecks.push(`Hermes：${runtimeStateLabel(hermes.state)}`);
      setApiKey('');
      setChecks(nextChecks);
    } catch (err) {
      setCheckError(err instanceof Error ? '首启检查失败：请核对模型配置、凭据和本地核心服务。' : '首启检查失败');
    }
  }

  return (
    <main className="wizard">
      <section className="wizardPanel">
        <div className="brand"><ShieldCheck size={24} /><h1>首次运行</h1></div>
        <label>工作区路径<input aria-label="工作区路径" value={workspacePath} onChange={(e) => setWorkspacePath(e.target.value)} /></label>
        <button type="button" onClick={pickWorkspace}>选择项目文件夹</button>
        <label>Provider<input aria-label="首次启动 Provider" value={model.provider} onChange={(e) => setModel({ ...model, provider: e.target.value })} /></label>
        <label>Base URL<input aria-label="首次启动 Base URL" value={model.base_url} onChange={(e) => setModel({ ...model, base_url: e.target.value })} /></label>
        <label>模型<input aria-label="首次启动模型" value={model.model} onChange={(e) => setModel({ ...model, model: e.target.value })} /></label>
        <label>API 密钥<input aria-label="首次启动 API 密钥" type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} /></label>
        <p>本地 Agent Core 由 Bolt 桌面端自动管理。API 密钥只交给 Agent Core 凭据入口，首启页不展示内部端口、Token 或 Python 细节。</p>
        <div className="actions"><button type="button" onClick={runFirstRunChecks}>检查连接与运行时</button><button type="button" onClick={() => onComplete({ completed: true, workspacePath, lastRunId: session.lastRunId })}><FolderOpen size={16} />进入工作台</button></div>
        {checks.length ? <ul aria-label="首启检查结果">{checks.map((item) => <li key={item}><CheckCircle2 size={14} />{item}</li>)}</ul> : null}
        {checkError ? <p role="alert">{checkError}</p> : null}
      </section>
    </main>
  );
}

function runtimeStateLabel(state: string): string {
  if (state === 'release_unavailable') return '等待受信任构建';
  if (state === 'running') return '运行中';
  if (state === 'ready') return '就绪';
  if (state === 'failed') return '启动失败';
  return '已识别';
}

function ModelPanel({ model, setModel, apiKey, setApiKey, saveModel, status }: { model: ModelSettings; setModel: (m: ModelSettings) => void; apiKey: string; setApiKey: (v: string) => void; saveModel: () => void; status: BoltState['modelSettingsStatus'] }) {
  return <section className="modelPanel"><label>Provider<input aria-label="Provider" value={model.provider} onChange={(e) => setModel({ ...model, provider: e.target.value })} /></label><label>Base URL<input aria-label="Base URL" value={model.base_url} onChange={(e) => setModel({ ...model, base_url: e.target.value })} /></label><label>Model<input aria-label="Model" value={model.model} onChange={(e) => setModel({ ...model, model: e.target.value })} /></label><label>API 密钥<input aria-label="API 密钥" value={apiKey} onChange={(e) => setApiKey(e.target.value)} /></label><button type="button" onClick={saveModel}>保存模型设置</button><span>{status?.has_api_key ? 'API 密钥已配置' : 'API 密钥未配置'}</span></section>;
}

function TaskLog({ state }: { state: BoltState }) {
  const items = [...state.agentStepResults.map((r) => r.status), ...state.toolResults.map((r) => r.output || r.reason || r.status)];
  return <aside className="panel"><h2>任务日志</h2>{items.length ? items.map((item, index) => <p key={`${index}-${item}`}>{item}</p>) : <p>暂无执行结果</p>}</aside>;
}

function TracePanel({ state }: { state: BoltState }) {
  return <aside className="panel"><h2>执行轨迹</h2>{state.traceEvents.length ? state.traceEvents.map((e) => <p key={`${e.sequence}-${e.type}`}>{e.type}</p>) : <p>暂无轨迹事件</p>}</aside>;
}

function DogfoodPanel({ goalInfo, reviewResult, timeline }: { goalInfo: Goal | null; reviewResult: { passed: boolean; failures: string[] } | null; timeline: unknown[] }) {
  return <aside className="panel"><h2>自测工作流</h2>{goalInfo ? <div className="stack"><strong>目标</strong><span>{String(goalInfo.id)}</span><span>{String(goalInfo.status)}</span></div> : <p>暂无目标</p>}{reviewResult ? <div className="stack"><strong>审查</strong><span>{reviewResult.passed ? <CheckCircle2 size={14} /> : '审查失败'}</span>{reviewResult.failures.length ? <span>{reviewResult.failures.join(', ')}</span> : null}</div> : null}{timeline.length ? <div className="stack"><strong>时间线</strong><span>{timeline.length} 事件</span></div> : null}</aside>;
}

function PermissionsPanel({ permissions, onDecision, busy }: { permissions: PendingPermission[]; onDecision: (id: string, approved: boolean, continueRun?: boolean, permissionRunId?: string) => void; busy: boolean }) {
  return <aside className="panel"><h2>待批准权限</h2>{permissions.length ? permissions.map((p) => <PermissionItem key={p.request_id} permission={p} onDecision={onDecision} busy={busy} />) : <p>暂无待批准权限</p>}</aside>;
}

function PermissionItem({ permission, onDecision, busy }: { permission: PendingPermission; onDecision: (id: string, approved: boolean, continueRun?: boolean, permissionRunId?: string) => void; busy: boolean }) {
  const change = permission.payload.change_set as { path?: string; diff?: string } | undefined;
  const command = typeof permission.payload.command === 'string' ? redactApprovalPreview(permission.payload.command) : '';
  const diff = typeof change?.diff === 'string' ? redactApprovalPreview(change.diff) : '';
  return <div className="stack"><strong>{permission.tool}</strong><span>{permission.operation}</span><span>{permission.reason}</span>{command ? <code>{command}</code> : null}{change ? <pre>{`${change.path}\n${diff}`}</pre> : null}<div className="actions"><button type="button" disabled={busy} onClick={() => onDecision(permission.request_id, true, true, permission.run_id)}>批准并继续任务</button><button type="button" disabled={busy} onClick={() => onDecision(permission.request_id, true, false, permission.run_id)}>仅批准</button><button type="button" disabled={busy} onClick={() => onDecision(permission.request_id, false, false, permission.run_id)}>拒绝</button></div></div>;
}

function redactApprovalPreview(value: string): string {
  if (/\bheaders?\b\s*[:=]/i.test(value)) return '[已脱敏：请求头]';
  const redacted = value.replace(/\bBearer\s+\S+/gi, 'Bearer [已脱敏]').replace(/(["']?(?:api[_-]?key|authorization|password|private[_-]?key|client[_-]?secret|access[_-]?token|credential|secret|token|cookie)["']?\s*[:=]\s*["']?)([^,\s"'}`\r\n]+)/gi, '$1[已脱敏]').replace(/\bsk-[A-Za-z0-9_-]{15,}\b/g, 'sk-[已脱敏]');
  return redacted.length > 4000 ? `${redacted.slice(0, 4000)}\n[内容已截断]` : redacted;
}

function MemoryPanel({ snapshot }: { snapshot: MemorySnapshot | null }) {
  const perception = snapshot?.records.filter((r) => r.tags?.includes('perception')) ?? [];
  return <aside className="panel"><h2>记忆 / 感知</h2>{perception.length ? perception.map((r) => <PerceptionRecord key={r.id} record={r} />) : <p>暂无记忆</p>}</aside>;
}

function PerceptionRecord({ record }: { record: NonNullable<MemorySnapshot['records'][number]> }) {
  const metadata = record.metadata ?? {};
  const intent = readPath(metadata, ['intent', 'category']);
  const languages = Array.isArray(metadata.languages) ? metadata.languages.join(', ') : '';
  return <div className="stack"><CheckCircle2 size={14} /><strong>{record.scope}</strong><span>{String(metadata.package_manager ?? '')}</span><span>{languages}</span><span>{String(intent ?? '')}</span></div>;
}

function StatusRow({ label, value }: { label: string; value: string }) { return <div className="statusRow"><span>{label}</span><strong>{value}</strong></div>; }

function readPath(value: Record<string, unknown>, path: string[]): unknown { return path.reduce<unknown>((current, key) => isRecord(current) ? current[key] : undefined, value); }
function isRecord(value: unknown): value is Record<string, unknown> { return typeof value === 'object' && value !== null; }
