"""The tools' registry: what each of Jake's tools is, what it reads and writes, and what it was last checked with.

One file per tool in ``<Dropbox>/_software/interop/registry/<id>.json`` (one writer per file, so the Mac and the PC
never fight over one file through Dropbox). A tool writes its own file when it is released and reads all of them when
it starts, then shows what ``check(<its id>)`` returns: another tool released since this one was last checked against
it ("update"), or a file format this tool cannot read ("incompatible").

This file is the canonical copy. Each tool carries a copy of it (same name); ``MODULE_VERSION`` says which. Standard
library only, Python 3.8+, safe to import inside TouchDesigner.

Entry (format ``interop.tool``, format_version 1)::

    {"format": "interop.tool", "format_version": 1,
     "id": "montage", "name": "Montage", "version": "0.17.4", "released_at": "2026-12-11T12:30:00+01:00",
     "machine": "mac", "release": ["dropbox://_software/touchdesigner/components/Video/Montage.tox"],
     "produces": {"montage.sequence": 0},
     "consumes": {"depthseg.manifest": [1, 1], "fpa.focal": [2, 2]},
     "checked_with": {"depthseg": "0.12.1", "aligner": "0.6.1"},
     "changes": [{"version": "0.17.4", "for_others": "Reads the ABL Hub's song/tempo and song/play."}]}
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone

MODULE_VERSION = 1
ENTRY_FORMAT = 'interop.tool'
REGISTRY_REL = ('_software', 'interop', 'registry')
TOOL_IDS = ('depthseg', 'aligner', 'montage', 'animator', 'abl_hub', 'interop')


# ------------------------------------------------------------------ where things are

def dropbox_root():
	"""The Dropbox folder on this machine (Mac or Windows), or None."""
	for key in ('INTEROP_DROPBOX', 'DROPBOX_ROOT', 'MONTAGE_DROPBOX'):
		if os.environ.get(key) and os.path.isdir(os.environ[key]):
			return os.path.normpath(os.environ[key])
	home = os.path.expanduser('~')
	infos = [os.path.join(home, '.dropbox', 'info.json')]
	for env in ('APPDATA', 'LOCALAPPDATA'):
		if os.environ.get(env):
			infos.append(os.path.join(os.environ[env], 'Dropbox', 'info.json'))
	for info in infos:
		try:
			with open(info, encoding='utf-8') as f:
				data = json.load(f)
			for account in ('personal', 'business'):
				path = (data.get(account) or {}).get('path')
				if path and os.path.isdir(path):
					return os.path.normpath(path)
		except (OSError, ValueError, AttributeError):
			pass
	for cand in (os.path.join(home, 'Library', 'CloudStorage', 'Dropbox'), os.path.join(home, 'Dropbox')):
		if os.path.isdir(cand):
			return cand
	return None


def registry_dir(root=None):
	root = root or dropbox_root()
	return os.path.join(root, *REGISTRY_REL) if root else None


def resolve(path, root=None):
	"""A dropbox:// path as a path on this machine (other paths unchanged)."""
	if isinstance(path, str) and path.startswith('dropbox://'):
		root = root or dropbox_root()
		if root:
			return os.path.normpath(os.path.join(root, *path[len('dropbox://'):].split('/')))
	return path


# ------------------------------------------------------------------ versions

def parse_version(v):
	"""'0.12.1' -> (0, 12, 1); anything unreadable -> ()."""
	nums = re.findall(r'\d+', str(v or ''))
	return tuple(int(n) for n in nums[:3])


def newer(a, b):
	"""True when version a is newer than version b (an unknown b counts as older)."""
	pa, pb = parse_version(a), parse_version(b)
	return bool(pa) and pa > pb


def now_iso():
	return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


# ------------------------------------------------------------------ reading and writing

def load(directory=None):
	"""{id: entry} for every readable entry; problems go into the result under '_problems'."""
	directory = directory or registry_dir()
	out = {'_problems': []}
	if not directory or not os.path.isdir(directory):
		out['_problems'].append('no registry folder (%s)' % (directory or 'Dropbox not found'))
		return out
	for name in sorted(os.listdir(directory)):
		if not name.endswith('.json') or name.startswith('.'):
			continue
		path = os.path.join(directory, name)
		try:
			with open(path, encoding='utf-8') as f:
				entry = json.load(f)
		except (OSError, ValueError) as e:
			out['_problems'].append('%s unreadable: %s' % (name, e))
			continue
		if not isinstance(entry, dict) or entry.get('format') != ENTRY_FORMAT or not entry.get('id'):
			out['_problems'].append('%s is not an %s entry' % (name, ENTRY_FORMAT))
			continue
		out[str(entry['id'])] = entry
	return out


def write_entry(entry, directory=None):
	"""Write one tool's entry atomically (only that tool's file). Returns the path."""
	directory = directory or registry_dir()
	if not directory:
		raise OSError('Dropbox not found: cannot write the registry')
	os.makedirs(directory, exist_ok=True)
	entry = dict(entry)
	entry.setdefault('format', ENTRY_FORMAT)
	entry.setdefault('format_version', 1)
	entry.setdefault('released_at', now_iso())
	path = os.path.join(directory, '%s.json' % entry['id'])
	fd, tmp = tempfile.mkstemp(prefix='.%s.' % entry['id'], suffix='.tmp', dir=directory)
	try:
		with os.fdopen(fd, 'w', encoding='utf-8') as f:
			json.dump(entry, f, indent=1, ensure_ascii=False)
			f.write('\n')
		for attempt in range(20):   # Windows: Dropbox (or a reader) can hold the file for a moment
			try:
				os.replace(tmp, path)
				break
			except PermissionError:
				if attempt == 19:
					raise
				import time
				time.sleep(0.25)
	finally:
		if os.path.exists(tmp):
			os.remove(tmp)
	return path


def update_entry(tool_id, directory=None, **fields):
	"""Read this tool's entry, change the given fields, write it back. A new version adds released_at."""
	reg = load(directory)
	entry = dict(reg.get(tool_id) or {'id': tool_id})
	if 'version' in fields and fields['version'] != entry.get('version'):
		entry['released_at'] = now_iso()
	entry.update(fields)
	return write_entry(entry, directory)


# ------------------------------------------------------------------ the check

def check(tool_id, registry=None, directory=None):
	"""What this tool should flag, as a list of {'level', 'tool', 'text'}.

	level 'update': another tool was released since this one was checked with it (review its changes and propose an
	update); 'incompatible': another tool writes a format version this one does not read; 'info': anything else.
	"""
	reg = registry if registry is not None else load(directory)
	flags = [{'level': 'info', 'tool': '', 'text': p} for p in reg.get('_problems', [])]
	me = reg.get(tool_id)
	if not me:
		flags.append({'level': 'info', 'tool': tool_id, 'text': 'not in the registry yet'})
		return flags
	checked = me.get('checked_with') or {}
	for other_id, other in sorted(reg.items()):
		if other_id.startswith('_') or other_id == tool_id:
			continue
		if other_id not in checked:
			continue
		seen = checked.get(other_id)
		if newer(other.get('version'), seen):
			notes = [c.get('for_others') for c in other.get('changes') or []
					 if isinstance(c, dict) and c.get('for_others') and newer(c.get('version'), seen)]
			text = '%s %s is newer than the %s this was checked with.' % (
				other.get('name', other_id), other.get('version'), seen or 'version')
			if notes:
				text += ' What changed for other tools: ' + ' '.join(notes)
			text += ' Review it and propose an update.'
			flags.append({'level': 'update', 'tool': other_id, 'text': text})
	for fmt, span in sorted((me.get('consumes') or {}).items()):
		try:
			lo, hi = (span, span) if not isinstance(span, (list, tuple)) else (span[0], span[-1])
		except IndexError:
			continue
		for other_id, other in sorted(reg.items()):
			if other_id.startswith('_') or other_id == tool_id:
				continue
			produced = (other.get('produces') or {}).get(fmt)
			if produced is None:
				continue
			try:
				ok = float(lo) <= float(produced) <= float(hi)
			except (TypeError, ValueError):
				ok = str(produced) in (str(lo), str(hi))
			if not ok:
				flags.append({'level': 'incompatible', 'tool': other_id, 'text': '%s writes %s version %s; this reads %s to %s.'
							  % (other.get('name', other_id), fmt, produced, lo, hi)})
	return flags


def summary(tool_id, registry=None, directory=None):
	"""One line for a status parameter: 'ok' or the counts and the first flag."""
	flags = [f for f in check(tool_id, registry, directory) if f['level'] != 'info']
	if not flags:
		return 'ok: checked with every tool in the registry'
	ups = sum(1 for f in flags if f['level'] == 'update')
	bad = sum(1 for f in flags if f['level'] == 'incompatible')
	parts = []
	if bad:
		parts.append('%d incompatible' % bad)
	if ups:
		parts.append('%d update%s to review' % (ups, '' if ups == 1 else 's'))
	return '%s: %s' % (', '.join(parts), flags[0]['text'])


if __name__ == '__main__':      # python interop_registry.py [tool id]: print the registry and the flags
	reg = load()
	for tid, e in sorted(reg.items()):
		if not tid.startswith('_'):
			print('%-9s %-8s %s' % (tid, e.get('version', '?'), e.get('released_at', '')))
	for tid in (sys.argv[1:] or [t for t in sorted(reg) if not t.startswith('_')]):
		for f in check(tid, reg):
			print('[%s] %s: %s' % (tid, f['level'], f['text']))
