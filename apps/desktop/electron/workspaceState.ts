import { randomUUID } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, renameSync, statSync, writeFileSync } from 'node:fs';
import { isAbsolute, join } from 'node:path';

const STATE_FILE = 'selected-workspace.json';
const STATE_VERSION = 1;

type WorkspaceStateIo = {
  exists: (path: string) => boolean;
  isDirectory: (path: string) => boolean;
  mkdir: (path: string) => void;
  read: (path: string) => string;
  write: (path: string, value: string) => void;
  rename: (from: string, to: string) => void;
};

const defaultIo: WorkspaceStateIo = {
  exists: existsSync,
  isDirectory: (path) => statSync(path).isDirectory(),
  mkdir: (path) => mkdirSync(path, { recursive: true }),
  read: (path) => readFileSync(path, 'utf-8'),
  write: (path, value) => writeFileSync(path, value, { encoding: 'utf-8', mode: 0o600 }),
  rename: renameSync,
};

export function loadSelectedWorkspace(dataRoot: string, fallback: string, io: WorkspaceStateIo = defaultIo): string {
  const statePath = join(dataRoot, STATE_FILE);
  try {
    if (!io.exists(statePath)) return fallback;
    const state = JSON.parse(io.read(statePath)) as { version?: unknown; workspace?: unknown };
    if (state.version !== STATE_VERSION || typeof state.workspace !== 'string' || !isAbsolute(state.workspace) || !io.isDirectory(state.workspace)) return fallback;
    return state.workspace;
  } catch {
    return fallback;
  }
}

export function saveSelectedWorkspace(dataRoot: string, workspace: string, io: WorkspaceStateIo = defaultIo): void {
  if (!workspace || !isAbsolute(workspace) || !io.isDirectory(workspace)) throw new Error('WORKSPACE_STATE_INVALID');
  const statePath = join(dataRoot, STATE_FILE);
  const temporaryPath = `${statePath}.${randomUUID()}.tmp`;
  io.mkdir(dataRoot);
  io.write(temporaryPath, JSON.stringify({ version: STATE_VERSION, workspace }));
  io.rename(temporaryPath, statePath);
}
