/**
 * M36 Workspace picker handler: tests the extracted workspacePicker.ts logic.
 */
import { describe, expect, it, vi } from 'vitest';
import { createWorkspacePickerHandler, registerWorkspacePickerIpc, BOLT_SELECT_WORKSPACE_CHANNEL } from './workspacePicker';

describe('workspacePicker', () => {
  it('returns selected directory path on success', async () => {
    const dialog = { showOpenDialog: vi.fn().mockResolvedValue({ canceled: false, filePaths: ['D:/Projects/Bolt'] }) };
    const handler = createWorkspacePickerHandler(dialog as never);
    const result = await handler();
    expect(result).toBe('D:/Projects/Bolt');
  });

  it('opens the selected directory in the Core before returning it to the renderer', async () => {
    const openWorkspace = vi.fn().mockResolvedValue(true);
    const dialog = { showOpenDialog: vi.fn().mockResolvedValue({ canceled: false, filePaths: ['D:/Projects/Bolt'] }) };
    const handler = createWorkspacePickerHandler(dialog as never, openWorkspace);

    await expect(handler()).resolves.toBe('D:/Projects/Bolt');
    expect(openWorkspace).toHaveBeenCalledWith('D:/Projects/Bolt');
  });

  it('does not return a project path when Core startup for it fails', async () => {
    const dialog = { showOpenDialog: vi.fn().mockResolvedValue({ canceled: false, filePaths: ['D:/Projects/Bolt'] }) };
    const handler = createWorkspacePickerHandler(dialog as never, vi.fn().mockResolvedValue(false));

    await expect(handler()).rejects.toThrow('WORKSPACE_OPEN_FAILED');
  });

  it('returns null when user cancels', async () => {
    const dialog = { showOpenDialog: vi.fn().mockResolvedValue({ canceled: true, filePaths: [] }) };
    const handler = createWorkspacePickerHandler(dialog as never);
    const result = await handler();
    expect(result).toBeNull();
  });

  it('calls showOpenDialog with openDirectory only', async () => {
    const dialog = { showOpenDialog: vi.fn().mockResolvedValue({ canceled: true, filePaths: [] }) };
    const handler = createWorkspacePickerHandler(dialog as never);
    await handler();
    expect(dialog.showOpenDialog).toHaveBeenCalledWith({ properties: ['openDirectory'] });
  });

  it('returns null when filePaths is empty but not canceled', async () => {
    const dialog = { showOpenDialog: vi.fn().mockResolvedValue({ canceled: false, filePaths: [] }) };
    const handler = createWorkspacePickerHandler(dialog as never);
    const result = await handler();
    expect(result).toBeNull();
  });

  it('uses bolt:select-workspace as the IPC channel name', () => {
    expect(BOLT_SELECT_WORKSPACE_CHANNEL).toBe('bolt:select-workspace');
  });

  it('accepts the picker IPC only from the trusted desktop renderer', async () => {
    const dialog = { showOpenDialog: vi.fn().mockResolvedValue({ canceled: false, filePaths: ['D:/Projects/Bolt'] }) };
    const ipcMain = { handle: vi.fn() };
    registerWorkspacePickerIpc(ipcMain as never, dialog as never, undefined, (event) => event.sender.id === 7);
    const handler = ipcMain.handle.mock.calls[0][1];

    await expect(handler({ sender: { id: 7 } })).resolves.toBe('D:/Projects/Bolt');
    await expect(handler({ sender: { id: 8 } })).rejects.toThrow('WORKSPACE_PICKER_DENIED');
    expect(dialog.showOpenDialog).toHaveBeenCalledOnce();
  });
});
