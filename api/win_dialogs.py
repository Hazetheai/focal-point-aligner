"""Native Windows pickers for the engine's /dialog routes (the macOS ones use osascript).

Folders use the Explorer-style picker (IFileOpenDialog with FOS_PICKFOLDERS), which, like
macOS's ``choose folder ... with multiple selections allowed``, can return several folders;
files use OpenFileDialog. Both run in a PowerShell child (STA, no console window) that writes
UTF-8, so folder names such as "Café" or "Łódź" reach Python intact (PowerShell's default
output code page would mangle or drop them). When the Explorer picker cannot be built, the
older FolderBrowserDialog (one folder) is used instead.
"""

from __future__ import annotations

import subprocess
from typing import Optional

CREATE_NO_WINDOW = 0x08000000

# IFileOpenDialog (shobjidl_core.h), vtable order matters: IModalWindow::Show, IFileDialog, then
# IFileOpenDialog's GetResults / GetSelectedItems.
_PICKER_CS = r"""
using System;
using System.Runtime.InteropServices;
public static class FpaFolderPicker {
  [ComImport, Guid("DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7")] class FileOpenDialogRCW {}
  [ComImport, Guid("d57c7288-d4ad-4768-be02-9d969532d960"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IFileOpenDialog {
    [PreserveSig] int Show(IntPtr parent);
    void SetFileTypes(uint c, IntPtr specs);
    void SetFileTypeIndex(uint i);
    void GetFileTypeIndex(out uint i);
    void Advise(IntPtr sink, out uint cookie);
    void Unadvise(uint cookie);
    void SetOptions(uint fos);
    void GetOptions(out uint fos);
    void SetDefaultFolder(IShellItem si);
    void SetFolder(IShellItem si);
    void GetFolder(out IShellItem si);
    void GetCurrentSelection(out IShellItem si);
    void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
    void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string name);
    void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
    void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
    void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
    void GetResult(out IShellItem si);
    void AddPlace(IShellItem si, int fdap);
    void SetDefaultExtension([MarshalAs(UnmanagedType.LPWStr)] string ext);
    void Close(int hr);
    void SetClientGuid(ref Guid guid);
    void ClearClientData();
    void SetFilter(IntPtr filter);
    void GetResults(out IShellItemArray items);
    void GetSelectedItems(out IShellItemArray items);
  }
  [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellItem {
    void BindToHandler(IntPtr pbc, ref Guid bhid, ref Guid riid, out IntPtr ppv);
    void GetParent(out IShellItem si);
    void GetDisplayName(uint sigdn, [MarshalAs(UnmanagedType.LPWStr)] out string name);
    void GetAttributes(uint mask, out uint attribs);
    void Compare(IShellItem si, uint hint, out int order);
  }
  [ComImport, Guid("B63EA76D-1F85-456F-A19C-48159EFA858B"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellItemArray {
    void BindToHandler(IntPtr pbc, ref Guid bhid, ref Guid riid, out IntPtr ppv);
    void GetPropertyStore(int flags, ref Guid riid, out IntPtr ppv);
    void GetPropertyDescriptionList(IntPtr keyType, ref Guid riid, out IntPtr ppv);
    void GetAttributes(int attribFlags, uint sfgaoMask, out uint attribs);
    void GetCount(out uint count);
    void GetItemAt(uint index, out IShellItem si);
    void EnumItems(out IntPtr ppenum);
  }
  public static string[] Pick(IntPtr owner, string title, bool multiple) {
    IFileOpenDialog dlg = (IFileOpenDialog)new FileOpenDialogRCW();
    uint opts;
    dlg.GetOptions(out opts);
    opts |= 0x20 | 0x40 | 0x800;          // PICKFOLDERS | FORCEFILESYSTEM | PATHMUSTEXIST
    if (multiple) opts |= 0x200;          // ALLOWMULTISELECT
    dlg.SetOptions(opts);
    dlg.SetTitle(title);
    if (dlg.Show(owner) != 0) return new string[0];   // cancelled
    IShellItemArray items;
    dlg.GetResults(out items);
    uint n;
    items.GetCount(out n);
    string[] paths = new string[n];
    for (uint i = 0; i < n; i++) {
      IShellItem item;
      items.GetItemAt(i, out item);
      string path;
      item.GetDisplayName(0x80058000, out path);    // SIGDN_FILESYSPATH
      paths[i] = path;
    }
    return paths;
  }
}
"""

# A hidden top-most owner so the picker opens in front of the browser / app window.
_PRELUDE = (
    "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
    "Add-Type -AssemblyName System.Windows.Forms; "
    "$owner = New-Object System.Windows.Forms.Form -Property @{"
    "TopMost = $true; ShowInTaskbar = $false; Opacity = 0; "
    "StartPosition = 'Manual'; Location = New-Object System.Drawing.Point(-32000, -32000)}; "
    "$owner.Show(); $owner.Activate(); "
)


def _ps_quote(text: str) -> str:
    """A PowerShell single-quoted string literal."""
    return "'" + str(text).replace("'", "''") + "'"


def _run(script: str) -> list[str]:
    proc = subprocess.run(
        ["powershell", "-STA", "-NoProfile", "-NonInteractive", "-Command", _PRELUDE + script],
        capture_output=True, encoding="utf-8", errors="replace", check=False,
        creationflags=CREATE_NO_WINDOW,
    )
    return [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]


def folder_script(title: str, multiple: bool) -> str:
    """The PowerShell that shows the folder picker and prints one path per line."""
    cs = _ps_quote(_PICKER_CS)
    fallback = (
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
        f"$d.Description = {_ps_quote(title)}; $d.ShowNewFolderButton = $true; "
        "if ($d.ShowDialog($owner) -eq 'OK') { $d.SelectedPath }"
    )
    return (
        f"try {{ Add-Type -TypeDefinition {cs} -Language CSharp -ErrorAction Stop; $ok = $true }} "
        "catch { $ok = $false }; "
        f"if ($ok) {{ [FpaFolderPicker]::Pick($owner.Handle, {_ps_quote(title)}, "
        f"${'true' if multiple else 'false'}) }} else {{ {fallback} }}; "
        "$owner.Close()"
    )


def file_script(title: str, types: Optional[list[str]] = None, label: Optional[str] = None) -> str:
    filt = "All files (*.*)|*.*"
    if types:
        pats = ";".join(f"*.{t}" for t in types)
        name = (label or "Text").replace("|", "")
        filt = f"{name} ({pats})|{pats}|All files (*.*)|*.*"
    return (
        "$d = New-Object System.Windows.Forms.OpenFileDialog; "
        f"$d.Title = {_ps_quote(title)}; $d.Filter = {_ps_quote(filt)}; "
        "if ($d.ShowDialog($owner) -eq 'OK') { $d.FileName }; "
        "$owner.Close()"
    )


def pick_folders(title: str = "Select folders", multiple: bool = True) -> list[str]:
    """Folders picked in Explorer's picker ([] when cancelled)."""
    return _run(folder_script(title, multiple))


def pick_file(title: str = "Select file", types: Optional[list[str]] = None,
              label: Optional[str] = None) -> Optional[str]:
    picked = _run(file_script(title, types, label))
    return picked[0] if picked else None
