// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';
import { loadSelectedWorkspace, saveSelectedWorkspace } from './workspaceState';

function io(overrides: Partial<Parameters<typeof loadSelectedWorkspace>[2]> = {}) {
  return {
    exists: vi.fn().mockReturnValue(true),
    isDirectory: vi.fn().mockReturnValue(true),
    mkdir: vi.fn(),
    read: vi.fn().mockReturnValue(JSON.stringify({ version: 1, workspace: 'D:/Projects/Restored' })),
    write: vi.fn(),
    rename: vi.fn(),
    ...overrides,
  };
}

describe('selected workspace state', () => {
  it('restores only a versioned directory from trusted userData', () => {
    const store = io();

    expect(loadSelectedWorkspace('C:/Users/Bolt', 'C:/Bolt', store)).toBe('D:/Projects/Restored');
    expect(store.isDirectory).toHaveBeenCalledWith('D:/Projects/Restored');
  });

  it('falls back when persisted JSON is malformed or points at a missing directory', () => {
    expect(loadSelectedWorkspace('C:/Users/Bolt', 'C:/Bolt', io({ read: vi.fn().mockReturnValue('{') }))).toBe('C:/Bolt');
    expect(loadSelectedWorkspace('C:/Users/Bolt', 'C:/Bolt', io({ isDirectory: vi.fn().mockReturnValue(false) }))).toBe('C:/Bolt');
    expect(loadSelectedWorkspace('C:/Users/Bolt', 'C:/Bolt', io({ read: vi.fn().mockReturnValue(JSON.stringify({ version: 1, workspace: 'relative-project' })) }))).toBe('C:/Bolt');
  });

  it('writes the selected project atomically and stores no runtime secret', () => {
    const store = io();

    saveSelectedWorkspace('C:/Users/Bolt', 'D:/Projects/Restored', store);

    expect(store.write).toHaveBeenCalledWith(expect.stringContaining('.tmp'), JSON.stringify({ version: 1, workspace: 'D:/Projects/Restored' }));
    expect(store.rename).toHaveBeenCalledWith(expect.stringContaining('.tmp'), expect.stringContaining('selected-workspace.json'));
    expect(JSON.stringify(store.write.mock.calls)).not.toContain('BOLT_RUNTIME_TOKEN');
  });

  it('rejects a relative workspace before writing userData state', () => {
    const store = io();
    expect(() => saveSelectedWorkspace('C:/Users/Bolt', 'relative-project', store)).toThrow('WORKSPACE_STATE_INVALID');
    expect(store.write).not.toHaveBeenCalled();
  });
});
