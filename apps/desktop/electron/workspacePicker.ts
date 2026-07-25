/**
 * Workspace picker: pure logic for Electron dialog.showOpenDialog.
 * Extracted from main process for testability.
 */

import type { BrowserWindow, OpenDialogOptions, OpenDialogReturnValue } from 'electron';

const BOLT_SELECT_WORKSPACE_CHANNEL = 'bolt:select-workspace';

export { BOLT_SELECT_WORKSPACE_CHANNEL };

export interface DialogLike {
  showOpenDialog(options: OpenDialogOptions): Promise<OpenDialogReturnValue>;
}

type PickerEvent = { sender: { id: number } };
type TrustedSender = (event: PickerEvent) => boolean;

export function createWorkspacePickerHandler(dialog: DialogLike, openWorkspace?: (path: string) => Promise<boolean>) {
  return async function handleSelectWorkspace(): Promise<string | null> {
    const result = await dialog.showOpenDialog({ properties: ['openDirectory'] });
    if (result.canceled || result.filePaths.length === 0) return null;
    const selected = result.filePaths[0];
    if (openWorkspace && !await openWorkspace(selected)) throw new Error('WORKSPACE_OPEN_FAILED');
    return selected;
  };
}

export function registerWorkspacePickerIpc(
  ipcMain: Electron.IpcMain,
  dialog: DialogLike,
  openWorkspace?: (path: string) => Promise<boolean>,
  isTrustedSender: TrustedSender = () => false,
): void {
  const picker = createWorkspacePickerHandler(dialog, openWorkspace);
  ipcMain.handle(BOLT_SELECT_WORKSPACE_CHANNEL, async (event) => {
    if (!isTrustedSender(event)) throw new Error('WORKSPACE_PICKER_DENIED');
    return picker();
  });
}
