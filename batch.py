"""
Batch pipeline logic for the Focal Point Aligner - UI-free.

Provides discovery / done-detection / ordering for batch (root-folder) mode,
plus the merge and move-aligned operations.
"""

import filecmp
import json
import logging
import shutil
from pathlib import Path
from typing import Optional

import file_versions
import in_place
import tags as montage_tags
from focal_merge import folded, match_names, read_when_free, replace_when_free, WRITE_LOCK
from import_download import FORMAT_EXTENSIONS, extension_matches, sniff_image_format

IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tiff'}
VIDEO_EXTENSIONS = {'.mp4', '.mov', '.m4v', '.webm', '.hap'}
MEDIA_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS

logger = logging.getLogger(__name__)

def _contains_media(path: Path) -> bool:
    """True when the folder holds at least one image or video file (also when a stopped Work in place
    run still has them all in its own folder: opening the set brings them back)."""
    if not path.is_dir():
        return False
    try:
        return any(
            f.is_file() and f.suffix.lower() in MEDIA_EXTENSIONS
            for f in path.iterdir()
        ) or (path.name != in_place.STAGING and _contains_media(path / in_place.STAGING))
    except OSError:
        return False


# Back-compat alias used by older tests / callers.
_contains_images = _contains_media


def _has_export(output: Path) -> bool:
    """True when an export folder holds a whole export (one that was stopped does not count)."""
    return _contains_media(output) and not in_place.export_unfinished(output)


def _aligned_output_for(folder: Path) -> Path:
    return folder.parent / f"{folder.name}_aligned"


def _aligned_media(folder: Path):
    out = _aligned_output_for(folder)
    if not _has_export(out):
        return None
    imgs = sorted(
        f for f in out.iterdir()
        if f.is_file() and f.suffix.lower() in MEDIA_EXTENSIONS
    )
    return imgs or None


# Back-compat alias.
_aligned_images = _aligned_media


def folder_is_aligned(folder, use_aligned=True) -> bool:
    """True when merging `folder` contributes aligned output for the given
    checkbox state: the folder itself is an '*_aligned' folder containing
    media, or (only when use_aligned) it has an aligned output with media."""
    folder = Path(folder)
    if folder.name.lower().endswith("_aligned"):
        return _has_export(folder)
    return use_aligned and _has_export(_aligned_output_for(folder))


class BatchManager:
    """Manages a root folder of sub-folders to be aligned in sequence."""

    def __init__(self, root):
        self.root = Path(root)

    def aligned_output_for(self, folder: Path) -> Path:
        """Output folder for a batch item (matches AlignerScreen defaults)."""
        if Path(folder) == self.root:
            return self.root.parent / f"{self.root.name}_aligned"
        return _aligned_output_for(Path(folder))

    def is_done(self, folder: Path) -> bool:
        """A batch item is done when its aligned output exists and has media."""
        return _has_export(self.aligned_output_for(folder))

    def discover_subfolders(self) -> list:
        """Folders to process: media-bearing sub-folders (or un-done aligned
        outputs) plus the root itself when it holds loose media."""
        folders = []
        for sub in sorted(self.root.iterdir()):
            if not sub.is_dir():
                continue
            name = sub.name.lower()
            if name in ("discarded",):
                continue
            if name.endswith("_aligned"):
                continue
            if "_preview_" in name:
                continue
            if _contains_media(sub) or _contains_media(_aligned_output_for(sub)):
                folders.append(sub)
        if _contains_media(self.root):
            folders.insert(0, self.root)
        return folders

    def discover_all_folders(self) -> list:
        """Every media-bearing subfolder, including '*_aligned' outputs,
        for display in the batch list. Discarded and preview caches excluded."""
        folders = []
        for sub in sorted(self.root.iterdir()):
            if not sub.is_dir():
                continue
            name = sub.name.lower()
            if name == "discarded":
                continue
            if "_preview_" in name:
                continue
            if _contains_media(sub) or _contains_media(_aligned_output_for(sub)):
                folders.append(sub)
        if _contains_media(self.root):
            folders.insert(0, self.root)
        return folders

    def build_queue(self) -> list:
        """List of dicts {name, path, output, done} sorted for the UI."""
        folders = self.discover_all_folders()
        queue = []
        for folder in folders:
            if folder == self.root:
                name = f"{self.root.name} (root files)"
            else:
                name = folder.name
            done = self.is_done(folder)
            if not done and folder.name.lower().endswith("_aligned"):
                done = _has_export(folder)
            output = self.aligned_output_for(folder)
            if folder.name.lower().endswith("_aligned"):
                output = folder
            queue.append({
                "name": name,
                "path": str(folder),
                "output": str(output),
                "done": done,
            })
        return queue

    def next_pending(self):
        """First not-done folder, or None when every batch is finished."""
        for folder in self.discover_subfolders():
            if not self.is_done(folder):
                return folder
        return None


def merge_folders(sources, dest, use_aligned=True, delete_sources=False, prefixes=None) -> dict:
    """Copy media from each source folder into dest, prefixing each file with
    its source folder name. Returns a report dict.

    dest is created lazily, only when the first file is copied. When
    delete_sources is True, every source whose files were fully merged is
    removed afterwards (by rmtree); failed sources are never deleted. ``prefixes``
    (one per source) replaces the folder name as the file prefix."""
    dest = Path(dest)

    merged_count = 0
    skipped = 0
    warnings = []
    deleted = []
    failed_sources = set()
    used_names = set()

    def taken(name, img):
        """Used in this merge, or another picture's in the folder already (the same one: a merge run again)."""
        there = dest / name
        return folded(name) in used_names or (there.exists() and not filecmp.cmp(img, there, shallow=False))

    for i, src in enumerate(sources):
        src = Path(src)
        if in_place.unfinished(src):   # some of its pictures are in there
            skipped += 1
            failed_sources.add(src)
            warnings.append(f"{src.name}: Work in place is not finished in this folder; not merged (open the set first)")
            continue
        src_name = prefixes[i] if prefixes and i < len(prefixes) else src.name
        if use_aligned:
            imgs = _aligned_media(src) or sorted(
                f for f in src.iterdir()
                if f.is_file() and f.suffix.lower() in MEDIA_EXTENSIONS
            )
        else:
            try:
                imgs = sorted(
                    f for f in src.iterdir()
                    if f.is_file() and f.suffix.lower() in MEDIA_EXTENSIONS
                )
            except OSError as e:
                skipped += 1
                failed_sources.add(Path(src))
                warnings.append(f"{src_name}: {e}")
                continue

        for img in imgs:
            new_name = f"{src_name}_{img.name}"
            try:
                k = 2
                while taken(new_name, img):
                    new_name = f"{src_name}_{img.stem}_{k}{img.suffix}"
                    k += 1
                used_names.add(folded(new_name))
                if merged_count == 0:
                    dest.mkdir(parents=True, exist_ok=True)
                part = dest / f".{new_name}.part"   # a merge that is stopped leaves no half picture
                try:
                    shutil.copy2(img, part)
                    replace_when_free(part, dest / new_name)
                finally:
                    part.unlink(missing_ok=True)
                merged_count += 1
            except OSError as e:
                skipped += 1
                failed_sources.add(Path(src))
                warnings.append(f"Could not copy {img.name} from {src_name}: {e}")

    if delete_sources:
        for src in sources:
            src = Path(src)
            if src in failed_sources:
                continue
            if not src.exists():
                continue
            merged = Path(dest).resolve()
            if any(p.exists() and p.samefile(src) for p in (merged, *merged.parents)):   # however the paths are written
                warnings.append(f"Not deleting {src}: merged output lies inside it")
                continue
            try:
                shutil.rmtree(src)
                deleted.append(str(src))
            except OSError as e:
                warnings.append(f"Could not delete {src}: {e}")

    return {
        "merged_count": merged_count,
        "skipped": skipped,
        "warnings": warnings,
        "deleted": deleted,
        "dest": str(dest),
    }


def move_aligned_outputs(root: Path) -> dict:
    """Move every '<name>_aligned' folder under root into a sibling folder named
    '<root>_aligned'. Returns {moved, dest}."""
    root = Path(root)
    dest = root.parent / f"{root.name}_aligned"
    dest.mkdir(parents=True, exist_ok=True)
    moved = []

    for sub in sorted(root.iterdir()):
        if not sub.is_dir() or not sub.name.lower().endswith("_aligned"):
            continue
        target = dest / sub.name
        if target.exists():
            for f in sub.iterdir():
                if f.is_file() and not (target / f.name).exists():
                    shutil.move(str(f), str(target / f.name))
            try:
                sub.rmdir()
            except OSError:
                pass
        else:
            shutil.move(str(sub), str(target))
        moved.append(str(target))

    return {"moved": moved, "dest": str(dest)}


def _unique_rename_target(folder: Path, stem: str, ext: str, taken: set) -> Path:
    candidate = folder / f"{stem}{ext}"
    n = 2
    while candidate.exists() or folded(candidate.name) in taken:
        candidate = folder / f"{stem}_{n}{ext}"
        n += 1
    return candidate


def focal_json_refusal(json_path: Path) -> Optional[str]:
    """Why this app must not write over ``json_path`` (a focal_points.json of another major
    version or format: ``file_versions``, or one that cannot be read), or None (also when it is missing)."""
    try:
        data = json.loads(read_when_free(json_path).decode("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        return f"focal_points.json cannot be read ({e})"
    status, text = file_versions.check("fpa.focal", data)
    return text if status == file_versions.UNKNOWN else None


def _rename_in_focal_json(json_path: Path, renames: dict, folder: Path) -> bool:
    """Rename filename keys in focal_points.json so focal points follow the files (in ``folder``, renamed already).

    Updates the per-file entries, ``order``, ``discarded`` and every list in
    ``arrangements``. Returns True when the file changed.
    """
    if not renames or not json_path.is_file():
        return False
    with WRITE_LOCK:
        return _rename_keys_in(json_path, renames, folder)


def _rename_keys_in(json_path: Path, renames: dict, folder: Path) -> bool:
    try:
        data = json.loads(read_when_free(json_path).decode("utf-8"))
    except (OSError, ValueError):
        logger.warning("Could not read %s; focal points not renamed", json_path)
        return False
    if not isinstance(data, dict):
        return False
    status, text = file_versions.check("fpa.focal", data)
    if status == file_versions.UNKNOWN:
        logger.warning("%s: %s; focal points not renamed", json_path, text)
        return False
    data = match_names(data, [*renames, *(f.name for f in Path(folder).iterdir())])
    changed = False
    out = {}
    for key, val in data.items():
        if key in renames:
            out[renames[key]] = val
            changed = True
        elif key not in renames.values():   # else left by a file that is gone: the name is another's now
            out[key] = val
    for list_key in ("order", "discarded"):
        lst = out.get(list_key)
        if isinstance(lst, list):
            new = [renames.get(n, n) if isinstance(n, str) else n for n in lst]
            if new != lst:
                out[list_key] = new
                changed = True
    for entry in out.values():
        if isinstance(entry, dict) and isinstance(entry.get("from_clip"), str) and entry["from_clip"] in renames:
            entry["from_clip"] = renames[entry["from_clip"]]
            changed = True
    arrangements = out.get("arrangements")
    if isinstance(arrangements, dict):
        for slot, lst in arrangements.items():
            if isinstance(lst, list):
                new = [renames.get(n, n) if isinstance(n, str) else n for n in lst]
                if new != lst:
                    arrangements[slot] = new
                    changed = True
    if changed:
        tmp = json_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(out, indent=2), encoding="utf-8")
        replace_when_free(tmp, json_path)
    return changed


def fix_media_extensions(folder, dry_run=False) -> dict:
    """Rename images whose extension does not match their contents.

    Downloads used to take the extension from the URL, and CDNs often serve JPEG
    for a ``.webp`` or ``.png`` URL. The file is renamed to the extension its bytes
    call for, and its key in ``focal_points.json`` is renamed with it so the focal
    point is kept. Its entry in Montage's ``montage.json`` sidecar moves too; a sidecar
    that exists but cannot be read (online-only, damaged) stops the folder with an
    ``error`` and nothing renamed, so its tags are never left on the old names.
    Returns ``{folder, renamed: [{from, to, format}], json_updated, sidecar_updated}``.
    """
    folder = Path(folder)
    report = {"folder": str(folder), "renamed": [], "json_updated": False,
              "sidecar_updated": False, "dry_run": bool(dry_run)}
    if not folder.is_dir():
        report["error"] = f"Not a directory: {folder}"
        return report
    if in_place.unfinished(folder):
        report["error"] = "Work in place is not finished in this folder; nothing renamed (open the set first)"
        return report
    try:
        montage_tags.check_sidecar(folder)
    except montage_tags.SidecarError as e:
        report["error"] = f"{e}; nothing renamed (its tags would stay on the old names)"
        return report
    refusal = focal_json_refusal(folder / "focal_points.json")
    if refusal:
        report["error"] = f"{refusal}; nothing renamed (its focal points would stay on the old names)"
        return report
    plan = []
    taken = set()
    for f in sorted(folder.iterdir()):
        if not f.is_file() or f.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        try:
            with open(f, "rb") as fh:
                head = fh.read(16)
        except OSError:
            continue
        fmt = sniff_image_format(head)
        wanted = FORMAT_EXTENSIONS.get(fmt or "")
        if not wanted or extension_matches(f.suffix, wanted):
            continue
        target = _unique_rename_target(folder, f.stem, wanted, taken)
        taken.add(folded(target.name))
        plan.append((f, target, fmt))
    renames = {}
    for src, dst, fmt in plan:
        if not dry_run:
            try:
                src.rename(dst)
            except OSError as e:   # open in another program: the others, and what follows them, go on
                report["error"] = f"{src.name} could not be renamed: {e}"
                continue
            renames[src.name] = dst.name
        report["renamed"].append({"from": src.name, "to": dst.name, "format": fmt})
    if renames:
        report["json_updated"] = _rename_in_focal_json(folder / "focal_points.json", renames, folder)
        try:
            report["sidecar_updated"] = montage_tags.rename_keys(folder, renames)
        except montage_tags.SidecarError as e:
            report["sidecar_error"] = str(e)
            logger.warning("montage.json tags not renamed: %s", e)
    return report


def fix_media_extensions_tree(root, dry_run=False) -> dict:
    """``fix_media_extensions`` on ``root`` and each media subfolder (not ``*_aligned``)."""
    root = Path(root)
    folders = [root] + [
        sub for sub in sorted(root.iterdir())
        if sub.is_dir() and not sub.name.lower().endswith("_aligned")
        and not sub.name.startswith(".") and sub.name != "discarded"
    ] if root.is_dir() else [root]
    reports = [fix_media_extensions(f, dry_run=dry_run) for f in folders]
    reports = [r for r in reports if r.get("renamed") or r.get("error")]
    return {
        "root": str(root),
        "folders": reports,
        "renamed": sum(len(r.get("renamed") or []) for r in reports),
        "dry_run": bool(dry_run),
    }
