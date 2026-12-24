"""Which engine versions this app may run: the approval list.

One list replaces the version literals that used to sit in each module. The list
shipped with the app names the bundled version of every engine and its package
hash. A version is run only when the list names it, so "newer" never means
"whatever the registry serves today": a release is added after the product
checks passed with it, together with the hash of the exact package.
This module reads and validates lists; it downloads nothing.
"""
import base64
import binascii
import json
import re

SCHEMA = 'omniforge.engine-approvals.v1'
ENGINES = ('kordoc', 'opendataloader-pdf', 'anydoc')
# Official package pages; an entry pointing anywhere else is not an approval.
SOURCES = {'kordoc': 'https://registry.npmjs.org/kordoc/{version}',
           'opendataloader-pdf': 'https://pypi.org/pypi/opendataloader-pdf/{version}/json',
           'anydoc': 'https://pypi.org/pypi/firecrawl-anydoc/{version}/json'}
MAX_LIST_BYTES = 256 * 1024
MAX_VERSIONS = 64
_VERSION = re.compile(r'(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}')
_SHA256 = re.compile(r'[0-9a-f]{64}')
_NPM_NAME = re.compile(r'(?:@[a-z0-9][a-z0-9._-]{0,80}/)?[a-z0-9][a-z0-9._-]{0,80}')
MAX_PACKAGES = 600
_REQUIRED = {'version', 'source_url', 'package_hash'}
# tree_sha256: the hash of every installed file, taken when the version was approved; a version without it is
#   never downloaded (the shipped ones have none: they are verified by the app's own file list).
# packages: see _packages. min_app: the oldest app version whose code works with this engine version.
_OPTIONAL = {'tree_sha256', 'packages', 'min_app'}
# The list shipped with the app. It is code, not a data file, so the installed app's code fingerprint covers it.
_SHIPPED = {
    'schema': SCHEMA,
    'bundled': {'kordoc': '4.24.54', 'opendataloader-pdf': '2.5.20', 'anydoc': '0.2.4'},
    'engines': {
        'kordoc': [{'version': '4.24.54', 'source_url': 'https://registry.npmjs.org/kordoc/4.24.54',
            'package_hash': 'sha512-ziFNovB86X6BV7Y0qb8D+8085KjhS0wK5Ek+MdLhW5ZaNL/LihWo0WVuaDL9iz+a9quzFKs627SAiTPg4hR9pQ=='}],
        'opendataloader-pdf': [{'version': '2.5.20', 'source_url': 'https://pypi.org/pypi/opendataloader-pdf/2.5.20/json',
            'package_hash': '1284037567c5ca5dae23a785c2ca93c2ddcd6ac7e8d3b5b92e175aa7bab2f6a6'}],
        'anydoc': [{'version': '0.2.4', 'source_url': 'https://pypi.org/pypi/firecrawl-anydoc/0.2.4/json',
            'package_hash': 'b2a01eecaa0b99f99ff6749a098f8c7a5250d41db9c53673eb93536ad575bfed'}],
    },
}


class ApprovalError(ValueError):
    pass


def _fail(code):
    raise ApprovalError('ENGINE_APPROVALS_' + code)


def _integrity(value):
    if not isinstance(value, str) or not value.startswith('sha512-'): return False
    try: return len(base64.b64decode(value[7:], validate=True)) == 64
    except (binascii.Error, ValueError): return False


def _package_hash(engine, value):
    if engine == 'kordoc': return _integrity(value)
    return isinstance(value, str) and bool(_SHA256.fullmatch(value))


def _packages(engine, row):
    """Kordoc only: every npm package of the installation, each pinned by version and hash, placed at a fixed path."""
    rows = row.get('packages')
    if engine != 'kordoc': return rows is None
    if rows is None: return 'tree_sha256' not in row
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_PACKAGES: return False
    paths = set()
    for item in rows:
        if (not isinstance(item, dict) or set(item) != {'path', 'name', 'version', 'integrity'}
                or not isinstance(item['name'], str) or not _NPM_NAME.fullmatch(item['name'])
                or not isinstance(item['version'], str) or not _VERSION.fullmatch(item['version'])
                or not _integrity(item['integrity']) or not isinstance(item['path'], str) or item['path'] in paths):
            return False
        # node_modules/<name>, or nested: node_modules/<a>/node_modules/<name>. Nothing else is a place for a package.
        parts = item['path'].split('/node_modules/')
        if not parts[0].startswith('node_modules/'): return False
        parts[0] = parts[0][len('node_modules/'):]
        if parts[-1] != item['name'] or not all(_NPM_NAME.fullmatch(part) for part in parts): return False
        paths.add(item['path'])
    # A nested package sits inside a package that is listed too.
    if any('/node_modules/' in path and path.rsplit('/node_modules/', 1)[0] not in paths for path in paths): return False
    main = [item for item in rows if item['path'] == 'node_modules/kordoc']
    return len(main) == 1 and main[0]['version'] == row['version'] and main[0]['integrity'] == row['package_hash']


def parse(data):
    """Validate one approval list (bytes or text) and return {'bundled': {...}, 'engines': {engine: {version: entry}}}.

    Anything unexpected rejects the whole list: a half-read list must never approve a version.
    """
    if isinstance(data, str): data = data.encode('utf-8')
    if len(data) > MAX_LIST_BYTES: _fail('TOO_LARGE')
    try: value = json.loads(data.decode('utf-8'))
    except (UnicodeError, ValueError, RecursionError): _fail('NOT_JSON')
    if (not isinstance(value, dict) or set(value) != {'schema', 'bundled', 'engines'} or value['schema'] != SCHEMA
            or not isinstance(value['bundled'], dict) or not isinstance(value['engines'], dict)
            or set(value['bundled']) != set(ENGINES) or set(value['engines']) != set(ENGINES)
            or not all(isinstance(version, str) for version in value['bundled'].values())):
        _fail('INVALID')
    engines = {}
    for engine in ENGINES:
        rows = value['engines'][engine]
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_VERSIONS: _fail('INVALID')
        found = {}
        for row in rows:
            if (not isinstance(row, dict) or not _REQUIRED <= set(row) <= _REQUIRED | _OPTIONAL
                    or not isinstance(row['version'], str) or not _VERSION.fullmatch(row['version'])
                    or row['version'] in found or row['source_url'] != SOURCES[engine].format(version=row['version'])
                    or not _package_hash(engine, row['package_hash'])
                    or ('tree_sha256' in row and not (isinstance(row['tree_sha256'], str) and _SHA256.fullmatch(row['tree_sha256'])))
                    or ('min_app' in row and not (isinstance(row['min_app'], str) and _VERSION.fullmatch(row['min_app'])))
                    or not _packages(engine, row)):
                _fail('ENTRY_INVALID')
            found[row['version']] = json.loads(json.dumps(row))
        if value['bundled'][engine] not in found: _fail('BUNDLED_VERSION_NOT_LISTED')
        engines[engine] = found
    return {'bundled': dict(value['bundled']), 'engines': engines}


_BUNDLED = parse(json.dumps(_SHIPPED))
# The version of each engine shipped inside the app; the default when nothing newer was installed.
BUNDLED_VERSIONS = dict(_BUNDLED['bundled'])
# The list the user fetched with the update button (engine_updates keeps the file); None until one is in use.
_FETCHED = None


def use_fetched(value):
    """Put a parsed fetched list in force (None: only the shipped one) and return the one it replaces."""
    global _FETCHED
    previous, _FETCHED = _FETCHED, value
    return previous


def _lists():
    """Every list in force. The shipped one is asked first, so a fetched list cannot redefine a shipped version."""
    return (_BUNDLED,) if _FETCHED is None else (_BUNDLED, _FETCHED)


def entry(engine, version, fetched=None):
    """The approval of one engine version, or None when no list in force names it.

    fetched: a parsed fetched list to ask as well, for a caller that has not put it in force.
    """
    if engine not in ENGINES or not isinstance(version, str): return None
    for current in (_lists() if fetched is None else (_BUNDLED, fetched)):
        found = current['engines'][engine].get(version)
        if found is not None: return json.loads(json.dumps(found))
    return None


def approved(engine, version):
    return entry(engine, version) is not None


def number(version):
    return tuple(int(part) for part in version.split('.'))


def versions(engine, fetched=None):
    """Approved versions of one engine, oldest first."""
    if engine not in ENGINES: return ()
    found = {version for current in (_lists() if fetched is None else (_BUNDLED, fetched)) for version in current['engines'][engine]}
    return tuple(sorted(found, key=number))
