"""The file contracts between Jake's tools, checked: validate a file (or the data already read) against its contract.

    validate(contract_id, data_or_path, strict=False) -> [problem, ...]   (empty: valid)
    version_check(contract_id, data) -> ('ok' | 'newer' | 'unknown', text)
    samples(contract_id, invalid=False) -> [path, ...]
    detect(path) -> contract id from the file name, or None
    scan(folder) -> {path: [problem, ...]} for every contract file under a folder (online-only files left alone)

    python contract_check.py                      every sample (valid ones must pass, invalid ones must fail)
    python contract_check.py ID                   that contract's samples
    python contract_check.py ID FILE [--strict]   one file
    python contract_check.py FILE [--strict]      one file, the contract from its name
    python contract_check.py --scan FOLDER        every contract file under a folder

The contracts are documented in CONTRACTS.md beside this file. The JSON contracts are JSON Schema (draft 2020-12)
files in schemas/; this module implements the subset they use: type, const, enum, required, properties,
patternProperties, additionalProperties, propertyNames, dependentRequired, items, prefixItems, minItems, maxItems,
minProperties, minimum, maximum, exclusiveMinimum, exclusiveMaximum, minLength, pattern, anyOf, oneOf, allOf,
$ref (within the file). One extension: "x-recommended" lists keys that strict=True treats as required (written_by /
written_at and the like: every writer must stamp them, readers must not depend on them). td.camera_csv has a small
column description of its own (schemas/td.camera_csv.json).

Canonical copy: td-interop/contracts/contract_check.py. Each tool keeps a copy of this file (and of schemas/ and
samples/) in its tests, like interop_registry.py; MODULE_VERSION says which. Standard library only, Python 3.8+,
safe to import inside TouchDesigner (nothing runs at import).
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import sys

MODULE_VERSION = 1
HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMAS = os.path.join(HERE, 'schemas')
SAMPLES = os.path.join(HERE, 'samples')

# contract id -> (schema file, file names it applies to, where its version is, the version readers know)
CONTRACTS = {
	'depthseg.manifest': ('depthseg.manifest.schema.json', ('depthseg_manifest.json',), ('version',), 1),
	'depthseg.status': ('depthseg.status.schema.json', ('status.json',), ('version',), 1),
	'montage.sidecar': ('montage.sidecar.schema.json', ('montage.json',), ('_meta', 'version'), 0),
	'fpa.focal': ('fpa.focal.schema.json', ('focal_points.json',), ('_meta', 'version'), 2),
	'fpa.export': ('fpa.export.schema.json', ('fpa_export.json',), ('_meta', 'version'), 1),
	'animator.clips': ('animator.clips.schema.json', ('animator_clips.json',), ('version',), 1),
	'td.camera_csv': ('td.camera_csv.json', ('camera.csv',), None, 1),
	'interop.tool': ('interop.tool.schema.json', (), ('format_version',), 1),
	'montage.sequence': ('montage.sequence.schema.json', ('.sequence.json',), ('version',), 0),
}
FORMAT_KEY = {'montage.sidecar': ('_meta', 'format'), 'fpa.export': ('_meta', 'format')}
ONLINE_ONLY = 0x400000 | 0x40000 | 0x1000      # Windows: recall on data access, recall on open, offline
SF_DATALESS = 0x40000000                       # macOS st_flags: a Dropbox placeholder

_schema_cache: dict = {}


# ------------------------------------------------------------------ loading

def schema_path(contract_id: str) -> str:
	if contract_id not in CONTRACTS:
		raise KeyError('unknown contract %r (known: %s)' % (contract_id, ', '.join(sorted(CONTRACTS))))
	return os.path.join(SCHEMAS, CONTRACTS[contract_id][0])


def schema(contract_id: str) -> dict:
	path = schema_path(contract_id)
	if path not in _schema_cache:
		with open(path, encoding='utf-8') as f:
			_schema_cache[path] = json.load(f)
	return _schema_cache[path]


def is_online_only(path: str) -> bool:
	"""A Dropbox online-only placeholder (reading it would download it). Only stat is used."""
	try:
		st = os.stat(path)
	except OSError:
		return False
	return bool(getattr(st, 'st_file_attributes', 0) & ONLINE_ONLY) or bool(getattr(st, 'st_flags', 0) & SF_DATALESS)


def detect(path: str):
	"""The contract a file name implies (registry entries: a .json inside a folder named registry), else None."""
	name = os.path.basename(str(path))
	if name.endswith('.json') and os.path.basename(os.path.dirname(os.path.abspath(path))) == 'registry':
		return 'interop.tool'
	for cid, (_, names, _, _) in CONTRACTS.items():
		if any(name == n or (n.startswith('.') and name.endswith(n)) for n in names):
			return cid
	return None


# ------------------------------------------------------------------ the JSON Schema subset

_TYPES = {
	'object': lambda v: isinstance(v, dict),
	'array': lambda v: isinstance(v, list),
	'string': lambda v: isinstance(v, str),
	'integer': lambda v: isinstance(v, int) and not isinstance(v, bool),
	'number': lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
	'boolean': lambda v: isinstance(v, bool),
	'null': lambda v: v is None,
}


def _same(a, b) -> bool:
	"""JSON equality: 1 == 1.0, but True is not 1."""
	if isinstance(a, bool) or isinstance(b, bool):
		return type(a) is type(b) and a == b
	if isinstance(a, (int, float)) and isinstance(b, (int, float)):
		return a == b
	if isinstance(a, list) and isinstance(b, list):
		return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
	if isinstance(a, dict) and isinstance(b, dict):
		return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
	return a == b


def _resolve(ref: str, root: dict) -> dict:
	if not ref.startswith('#'):
		raise ValueError('only refs within the schema are supported: %s' % ref)
	node = root
	for part in [p for p in ref[1:].split('/') if p]:
		node = node[part.replace('~1', '/').replace('~0', '~')]
	return node


def _check(value, sch, root, where: str, out: list, strict: bool) -> None:
	if sch is True or sch == {}:
		return
	if sch is False:
		out.append('%s: not allowed here' % where)
		return
	if '$ref' in sch:
		_check(value, _resolve(sch['$ref'], root), root, where, out, strict)
	if 'type' in sch:
		types = sch['type'] if isinstance(sch['type'], list) else [sch['type']]
		if not any(_TYPES[t](value) for t in types):
			out.append('%s: %s, expected %s' % (where, _kind(value), ' or '.join(types)))
			return
	if 'const' in sch and not _same(value, sch['const']):
		out.append('%s: %s, expected %s' % (where, _short(value), json.dumps(sch['const'])))
	if 'enum' in sch and not any(_same(value, e) for e in sch['enum']):
		out.append('%s: %s is not one of %s' % (where, _short(value), ', '.join(json.dumps(e) for e in sch['enum'])))
	if _TYPES['number'](value):
		if 'minimum' in sch and value < sch['minimum']:
			out.append('%s: %s is below %s' % (where, value, sch['minimum']))
		if 'maximum' in sch and value > sch['maximum']:
			out.append('%s: %s is above %s' % (where, value, sch['maximum']))
		if 'exclusiveMinimum' in sch and value <= sch['exclusiveMinimum']:
			out.append('%s: %s must be above %s' % (where, value, sch['exclusiveMinimum']))
		if 'exclusiveMaximum' in sch and value >= sch['exclusiveMaximum']:
			out.append('%s: %s must be below %s' % (where, value, sch['exclusiveMaximum']))
	if isinstance(value, str):
		if 'minLength' in sch and len(value) < sch['minLength']:
			out.append('%s: shorter than %d characters' % (where, sch['minLength']))
		if 'pattern' in sch and not re.search(sch['pattern'], value):
			out.append('%s: %s does not match %s' % (where, _short(value), sch['pattern']))
	if isinstance(value, list):
		if 'minItems' in sch and len(value) < sch['minItems']:
			out.append('%s: %d items, at least %d expected' % (where, len(value), sch['minItems']))
		if 'maxItems' in sch and len(value) > sch['maxItems']:
			out.append('%s: %d items, at most %d expected' % (where, len(value), sch['maxItems']))
		prefix = sch.get('prefixItems') or []
		for i, v in enumerate(value):
			if i < len(prefix):
				_check(v, prefix[i], root, '%s[%d]' % (where, i), out, strict)
			elif 'items' in sch:
				_check(v, sch['items'], root, '%s[%d]' % (where, i), out, strict)
	if isinstance(value, dict):
		required = list(sch.get('required') or []) + (list(sch.get('x-recommended') or []) if strict else [])
		for k in required:
			if k not in value:
				out.append('%s: %s missing%s' % (where, k, '' if k in (sch.get('required') or []) else ' (strict)'))
		for k, deps in (sch.get('dependentRequired') or {}).items():
			if k in value:
				for d in deps:
					if d not in value:
						out.append('%s: has %s but not %s' % (where, k, d))
		if 'minProperties' in sch and len(value) < sch['minProperties']:
			out.append('%s: at least %d keys expected' % (where, sch['minProperties']))
		props = sch.get('properties') or {}
		pats = sch.get('patternProperties') or {}
		for k, v in value.items():
			sub = '%s.%s' % (where, k) if where else k
			if 'propertyNames' in sch:
				_check(k, sch['propertyNames'], root, '%s (key)' % sub, out, strict)
			matched = False
			if k in props:
				matched = True
				_check(v, props[k], root, sub, out, strict)
			for p, ps in pats.items():
				if re.search(p, k):
					matched = True
					_check(v, ps, root, sub, out, strict)
			if not matched and 'additionalProperties' in sch:
				_check(v, sch['additionalProperties'], root, sub, out, strict)
	for s in sch.get('allOf') or []:
		_check(value, s, root, where, out, strict)
	if 'anyOf' in sch:
		trials = [_try(value, s, root, where, strict) for s in sch['anyOf']]
		if not any(not t for t in trials):
			out.append('%s: matches none of the allowed forms (%s)' % (where, '; '.join(min(trials, key=len)[:2])))
	if 'oneOf' in sch:
		trials = [_try(value, s, root, where, strict) for s in sch['oneOf']]
		ok = sum(1 for t in trials if not t)
		if ok != 1:
			out.append('%s: matches %d of the oneOf forms, exactly one expected' % (where, ok))


def _try(value, sch, root, where, strict) -> list:
	out: list = []
	_check(value, sch, root, where, out, strict)
	return out


def _kind(v) -> str:
	return 'null' if v is None else {bool: 'boolean', int: 'integer', float: 'number', str: 'string', list: 'array',
									  dict: 'object'}.get(type(v), type(v).__name__)


def _short(v) -> str:
	s = json.dumps(v, ensure_ascii=False)
	return s if len(s) <= 60 else s[:57] + '...'


def check_schema(sch, root=None, where='') -> list:
	"""Problems with a schema itself: unknown keywords of the subset, refs that do not resolve, bad patterns."""
	root = root if root is not None else sch
	known = {'$schema', '$id', 'title', 'description', '$defs', 'type', 'const', 'enum', 'required', 'properties',
			 'patternProperties', 'additionalProperties', 'propertyNames', 'dependentRequired', 'items', 'prefixItems',
			 'minItems', 'maxItems', 'minProperties', 'minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum',
			 'minLength', 'pattern', 'anyOf', 'oneOf', 'allOf', '$ref', 'x-recommended'}
	out = []
	if isinstance(sch, bool):
		return out
	if not isinstance(sch, dict):
		return ['%s: a schema must be an object or a boolean' % (where or '/')]
	for k in sch:
		if k not in known:
			out.append('%s: keyword %r is not in the subset contract_check implements' % (where or '/', k))
	if '$ref' in sch:
		try:
			_resolve(sch['$ref'], root)
		except (KeyError, ValueError, TypeError):
			out.append('%s: $ref %s does not resolve' % (where or '/', sch['$ref']))
	for t in (sch['type'] if isinstance(sch.get('type'), list) else [sch['type']]) if 'type' in sch else []:
		if t not in _TYPES:
			out.append('%s: unknown type %r' % (where or '/', t))
	if 'pattern' in sch:
		try:
			re.compile(sch['pattern'])
		except re.error as e:
			out.append('%s: bad pattern %r (%s)' % (where or '/', sch['pattern'], e))
	for k in ('properties', 'patternProperties', '$defs'):
		for name, s in (sch.get(k) or {}).items():
			out += check_schema(s, root, '%s/%s/%s' % (where, k, name))
			if k == 'patternProperties':
				try:
					re.compile(name)
				except re.error as e:
					out.append('%s: bad patternProperties key %r (%s)' % (where, name, e))
	for k in ('additionalProperties', 'items', 'propertyNames'):
		if k in sch:
			out += check_schema(sch[k], root, '%s/%s' % (where, k))
	for k in ('prefixItems', 'anyOf', 'oneOf', 'allOf'):
		for i, s in enumerate(sch.get(k) or []):
			out += check_schema(s, root, '%s/%s/%d' % (where, k, i))
	return out


# ------------------------------------------------------------------ td.camera_csv

def _float(text):
	try:
		v = float(text)
	except (TypeError, ValueError):
		return None
	return v if math.isfinite(v) else None


def check_camera_csv(text: str, strict: bool = False) -> list:
	spec = schema('td.camera_csv')
	out = []
	if text.startswith('\ufeff'):
		out.append('starts with a byte order mark (readers open it as plain utf-8: the first column would be "\\ufefffr' +
				   'ame")')
		text = text[1:]
	rows = list(csv.reader(io.StringIO(text, newline='')))
	rows = [r for r in rows if r]
	if not rows:
		return ['empty: no header']
	head = [h.strip() for h in rows[0]]
	names = [c['name'] for c in spec['columns']]
	missing = [n for n in names if n not in head]
	if missing:
		out.append('header: missing column%s %s' % ('' if len(missing) == 1 else 's', ', '.join(missing)))
	if not missing and head[:len(names)] != names:
		out.append('header: columns out of order (%s; expected %s)' % (','.join(head[:len(names)]), ','.join(names)))
	if len(set(head)) != len(head):
		out.append('header: a column name appears twice')
	body = rows[1:]
	if len(body) < spec.get('min_rows', 1):
		out.append('%d row%s, at least %d expected' % (len(body), '' if len(body) == 1 else 's', spec.get('min_rows', 1)))
	cols = {c['name']: c for c in spec['columns']}
	prev: dict = {}
	bad = 0
	for i, r in enumerate(body, start=2):
		if len(r) != len(head):
			out.append('line %d: %d cells, the header has %d' % (i, len(r), len(head)))
			bad += 1
			continue
		for name, cell in zip(head, r):
			v = _float(cell)
			c = cols.get(name)
			if v is None:
				out.append('line %d: %s = %r is not a number' % (i, name, cell))
				bad += 1
				continue
			if c is None:
				continue
			if c['type'] == 'integer' and not re.match(r'^-?\d+$', cell.strip()):
				out.append('line %d: %s = %r is not an integer' % (i, name, cell))
			if 'minimum' in c and v < c['minimum']:
				out.append('line %d: %s = %s is below %s' % (i, name, cell, c['minimum']))
			if 'exclusiveMinimum' in c and v <= c['exclusiveMinimum']:
				out.append('line %d: %s = %s must be above %s' % (i, name, cell, c['exclusiveMinimum']))
			if 'maximum' in c and v > c['maximum']:
				out.append('line %d: %s = %s is above %s' % (i, name, cell, c['maximum']))
			if c.get('increasing') and name in prev and v <= prev[name]:
				out.append('line %d: %s = %s does not increase (previous %s)' % (i, name, cell, prev[name]))
			if strict and name in ('rx', 'ry', 'rz') and name in prev:
				step = abs(v - prev[name])
				if step > spec.get('strict_max_rotation_step_deg', 180):
					out.append('line %d: %s jumps %.1f degrees (angles must be continuous; strict)' % (i, name, step))
			prev[name] = v
		if bad > 20:
			out.append('... (stopped after 20 bad cells)')
			break
	return out


# ------------------------------------------------------------------ the public calls

def _load(data_or_path, contract_id):
	"""(data, text, problems): a path is read (never an online-only one); data passes through."""
	if isinstance(data_or_path, os.PathLike) or (isinstance(data_or_path, str) and '\n' not in data_or_path
												 and not data_or_path.lstrip().startswith(('{', '['))):
		path = os.fspath(data_or_path)
		if is_online_only(path):
			return None, None, ['%s is online-only in Dropbox: not read' % path]
		try:
			with open(path, encoding='utf-8', newline='') as f:
				text = f.read()
		except (OSError, UnicodeDecodeError) as e:
			return None, None, ['%s: %s' % (path, e)]
		if contract_id == 'td.camera_csv':
			return None, text, []
		try:
			return json.loads(text), text, []
		except ValueError as e:
			return None, text, ['%s: not JSON (%s)' % (path, e)]
	if isinstance(data_or_path, str):            # JSON or CSV text
		if contract_id == 'td.camera_csv':
			return None, data_or_path, []
		try:
			return json.loads(data_or_path), data_or_path, []
		except ValueError as e:
			return None, data_or_path, ['not JSON (%s)' % e]
	if isinstance(data_or_path, bytes):
		return _load(data_or_path.decode('utf-8'), contract_id)
	return data_or_path, None, []


def validate(contract_id: str, data_or_path, strict: bool = False) -> list:
	"""Problems with a file (a path, its text, or the data already read) under a contract; [] when it is valid.
	strict: also require what every writer must stamp (x-recommended: written_by, written_at, ...), and for
	camera.csv continuous angles."""
	sch = schema(contract_id)
	data, text, problems = _load(data_or_path, contract_id)
	if problems:
		return problems
	if contract_id == 'td.camera_csv':
		if text is None:
			return ['camera.csv: give a path or the CSV text']
		return check_camera_csv(text, strict)
	out: list = []
	_check(data, sch, sch, '', out, strict)
	return [p if not p.startswith(': ') else '(top)' + p for p in out]


def _get(data, keys):
	for k in keys:
		if not isinstance(data, dict):
			return None
		data = data.get(k)
	return data


def version_check(contract_id: str, data) -> tuple:
	"""The rule every reader and writer follows. ('ok', ''): a version this module's readers know (a file with no
	version is the first one); ('newer', text): a newer minor version: read it as far as it goes and say so;
	('unknown', text): another major version (or another format): read it only if you can, and never write over it."""
	if contract_id == 'td.camera_csv':
		return 'ok', ''
	if not isinstance(data, dict):
		return 'unknown', '%s: not a JSON object' % contract_id
	fmt_key = FORMAT_KEY.get(contract_id, ('format',))
	if contract_id != 'fpa.focal':
		fmt = _get(data, fmt_key)
		if fmt is not None and fmt != contract_id:
			return 'unknown', 'format %r, expected %s' % (fmt, contract_id)
	known = CONTRACTS[contract_id][3]
	ver = _get(data, CONTRACTS[contract_id][2])
	if ver is None:
		return 'ok', ''
	m = re.match(r'^\s*(\d+)(?:\.(\d+))?', str(ver))
	if not m or isinstance(ver, bool):
		return 'unknown', '%s version %r is not a version' % (contract_id, ver)
	major, minor = int(m.group(1)), int(m.group(2) or 0)
	if major != known:
		return 'unknown', '%s version %s: this reads %s.x; do not write over it' % (contract_id, ver, known)
	if minor > 0:
		return 'newer', '%s version %s is newer than %s.0: read as far as it goes' % (contract_id, ver, known)
	return 'ok', ''


def samples(contract_id: str, invalid: bool = False) -> list:
	"""The sample files of a contract (sorted paths); invalid=True: the ones that must fail."""
	d = os.path.join(SAMPLES, contract_id, 'invalid') if invalid else os.path.join(SAMPLES, contract_id)
	if contract_id not in CONTRACTS:
		raise KeyError('unknown contract %r' % contract_id)
	try:
		names = sorted(os.listdir(d))
	except OSError:
		return []
	return [os.path.join(d, n) for n in names if os.path.isfile(os.path.join(d, n)) and not n.startswith('.')]


def load_sample(path: str):
	"""A sample as data (JSON) or text (CSV)."""
	with open(path, encoding='utf-8', newline='') as f:
		text = f.read()
	return text if path.endswith('.csv') else json.loads(text)


def scan(folder: str, strict: bool = False, depth: int = 6) -> dict:
	"""{path: problems} for every contract file under folder (registry entries included). Online-only files are
	listed with that problem and never read."""
	out = {}
	base = os.path.abspath(folder).rstrip(os.sep).count(os.sep)
	for d, dirs, files in os.walk(folder):
		dirs[:] = [x for x in dirs if not x.startswith('.') and x not in ('__pycache__', 'node_modules')]
		if os.path.abspath(d).count(os.sep) - base >= depth:
			dirs[:] = []
		for n in sorted(files):
			p = os.path.join(d, n)
			cid = detect(p)
			if cid:
				out[p] = ['[%s] %s' % (cid, x) for x in validate(cid, p, strict)]
	return out


def _main(argv) -> int:
	strict = '--strict' in argv
	args = [a for a in argv if a != '--strict']
	if args[:1] == ['--scan']:
		res = scan(args[1] if len(args) > 1 else '.', strict)
		for p, probs in sorted(res.items()):
			print('%s %s' % ('ok  ' if not probs else 'FAIL', p))
			for x in probs:
				print('     ' + x)
		return 1 if any(res.values()) else 0
	if len(args) == 1 and args[0] not in CONTRACTS:
		args = [detect(args[0]) or '?', args[0]]
	if len(args) >= 2:
		cid, path = args[0], args[1]
		if cid not in CONTRACTS:
			print('cannot tell the contract of %s; give it first (%s)' % (path, ', '.join(sorted(CONTRACTS))))
			return 2
		probs = validate(cid, path, strict)
		print('%s %s (%s%s)' % ('ok  ' if not probs else 'FAIL', path, cid, ', strict' if strict else ''))
		for x in probs:
			print('     ' + x)
		return 1 if probs else 0
	failed = 0
	for cid in (args or sorted(CONTRACTS)):
		for p in samples(cid):
			probs = validate(cid, p, strict)
			failed += bool(probs)
			print('%s %s' % ('ok  ' if not probs else 'FAIL', os.path.relpath(p, HERE)))
			for x in probs:
				print('     ' + x)
		for p in samples(cid, invalid=True):
			probs = validate(cid, p, strict)
			failed += not probs
			print('%s %s%s' % ('ok  ' if probs else 'FAIL', os.path.relpath(p, HERE), '' if probs else ' (should fail)'))
			for x in probs[:3]:
				print('     (expected) ' + x)
	return 1 if failed else 0


if __name__ == '__main__':
	sys.exit(_main(sys.argv[1:]))
