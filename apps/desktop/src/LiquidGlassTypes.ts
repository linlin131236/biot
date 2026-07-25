import type { ReactNode } from 'react';
import type { DesktopSettingsStatus } from './LiquidGlassSettingsData';
import type { RuntimeStatus } from './runtimeClient';

export type Fetcher = (input: string, init?: RequestInit) => Promise<Response>;

export type ThemeMode = 'dark' | 'light';
export type ViewMode = 'home' | 'settings';

export interface LiquidGlassWorkbenchProps {
  workspacePath: string;
  coreStatus: string;
  runId: string | null;
  goal: string;
  setGoal: (value: string) => void;
  hasWorkspace: boolean;
  startRun: () => void;
  createGoal: () => void;
  runStep: () => void;
  refreshTrace: () => void;
  refreshMemory: () => void;
  refreshPermissions: () => void;
  runGardener: () => void;
  fetchTimeline: () => void;
  runReview: () => void;
  changeWorkspace: () => void;
  loadRecentSessions: (limit: number, fetcher: Fetcher) => Promise<RecentSession[]>;
  error?: ReactNode;
  toolFlow?: ReactNode;
  modelPanel?: ReactNode;
  legacyPanels: ReactNode;
  approvalPanel?: ReactNode;
  terminalPanel?: ReactNode;
  theme: ThemeMode;
  setTheme: (value: ThemeMode) => void;
  onSaveTheme: (next: ThemeMode) => void;
  settings: DesktopSettingsStatus | null;
  runtimeStatuses: RuntimeStatus[];
  projectProfile: Record<string, unknown> | null;
  isStartingRun: boolean;
  refreshRuntimeStatuses: () => void;
  fetcher: Fetcher;
}

export type RecentSession = {
  id: string;
  title: string;
  time: string;
  status: string;
};

export interface LiquidGlassHomeProps {
  goal: string;
  setGoal: (value: string) => void;
  hasWorkspace: boolean;
  startRun: () => void;
  createGoal: () => void;
  runStep: () => void;
  refreshTrace: () => void;
  refreshMemory: () => void;
  refreshPermissions: () => void;
  runGardener: () => void;
  fetchTimeline: () => void;
  runReview: () => void;
  workspacePath: string;
  coreStatus: string;
  runId: string | null;
  runtimeStatuses?: RuntimeStatus[];
  projectProfile?: Record<string, unknown> | null;
  isStartingRun?: boolean;
  refreshRuntimeStatuses?: () => void;
  error?: ReactNode;
  toolFlow?: ReactNode;
  modelPanel?: ReactNode;
  legacyPanels: ReactNode;
  approvalPanel?: ReactNode;
  terminalPanel?: ReactNode;
}
