"""Licence notices for the Rust code inside the tokenizers wheel, which ships none. Used by add_name_model.py.

Reads a folder of archives that must already be there (nothing is downloaded, built or run):
    tokenizers-0.22.2.tar.gz                    from PyPI; its Cargo.lock names every library and its SHA-256
    <name>-<version>.crate                      from https://static.crates.io/crates/<name>/, one per library (and per row of IN_RUST)
    rustc-1.92.0-aarch64-apple-darwin.tar.xz    from https://static.rust-lang.org/dist/, for the standard library
"""
from pathlib import PurePosixPath
import hashlib
import re
import tarfile
import tomllib

SOURCE = ('tokenizers-0.22.2.tar.gz', '473b83b915e547aa366d1eee11806deaf419e17be16310ac0a14077f1e28f917')
RUST = ('rustc-1.92.0-aarch64-apple-darwin.tar.xz', '15dee753c9217dff4cf45d734b29dc13ce6017d8a55fe34eed75022b39a63ff0')
RUST_COMMIT = 'ded5c06cf21d2b93bffd5d884aa6e96934ee4234'  # the compiler named inside tokenizers.abi3.so
# Inside the standard library and tokenizers.abi3.so, but missing from Rust's own notice file. Pinned by Rust's library/Cargo.lock.
IN_RUST = (('addr2line', '0.25.0', '9acbfca36652500c911ddb767ed433e3ed99b032b5d935be73c6923662db1d43'),
           ('object', '0.37.3', 'ff76201f031d8863c38aa7f905eca4f53abbfa15f609db4277d44cd8938f33fe'))
# In Cargo.lock, but only for other systems, tests or the build itself. From:
# cargo tree --locked --target aarch64-apple-darwin -e normal (a library missing here is only noticed once too often)
NOT_SHIPPED = set('''
    anstyle-wincon autocfg bumpalo cc encode_unicode errno fastrand find-msvc-tools jiff-static js-sys
    linux-raw-sys once_cell_polyfill pkg-config portable-atomic-util r-efi rustix shlex tempfile version_check
    wasi wasip2 wasm-bindgen wasm-bindgen-macro wasm-bindgen-macro-support wasm-bindgen-shared web-time
    windows-link windows-sys wit-bindgen zerocopy-derive
'''.split())
LICENCE = re.compile(r'licen[sc]e|copying|copyright|notice', re.I)
CODE = ('.rs', '.c', '.h', '.cpp', '.hpp', '.hxx')
ASIDE = {'tests', 'test', 'benches', 'examples', 'sample', 'harnesses'}
GRANT = re.compile(r'Permission is hereby granted|Permission to use, copy|Redistribution and use in|software is freely granted')
# A licence written at the top of a source file, from its copyright line to the usual last words.
WRITTEN = re.compile(r'Copyright (?:(?:\(c\)|©) )?\d{4}.*?(?:TORTIOUS\s+ACTION.*?SOFTWARE\.|DEALINGS\s+IN\s+THE\s+SOFTWARE\.|POSSIBILITY\s+OF\s+SUCH\s+DAMAGE\.'
                     r'(?:\n\nThe views and conclusions.*?\.(?=\n))?|notice\s+is\s+preserved\.)', re.I | re.S)
HOLDER = re.compile(r'copyright (?:(?:\(c\)|©).*|\d{4}.*)', re.I)


def require(condition, message):
    if not condition: raise ValueError(message)


def texts(path, digest, keep):
    """{name inside the archive, without its top folder: text} of the files keep(name) accepts."""
    require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, 'RUST_ARCHIVE_CHANGED: ' + path.name)
    found = {}
    with tarfile.open(path) as archive:
        for member in archive:
            name = member.name.partition('/')[2]
            if member.isfile() and keep(name): found[name] = archive.extractfile(member).read().decode('utf-8', 'replace')
    return found


def is_code(name):
    path = PurePosixPath(name)
    return path.suffix in CODE and not ASIDE & set(path.parts)


def is_licence(name):
    path = PurePosixPath(name)
    return bool(LICENCE.search(path.name)) and path.suffix not in CODE + ('.py', '.html')


def plain(text):
    """Source text without its comment marks."""
    return '\n'.join(re.sub(r'^\s*(?:/{2,}!?|/\*+)?(?:\s*\*+(?!/))*\s?', '', line).rstrip() for line in text.splitlines())


def words(text):
    return re.sub(r'[\W_]+', ' ', text).lower().strip()


def in_sources(files, known):
    """(licences, copyright lines) that stand only in the source files, not in the licence files."""
    licences, holders = [], []
    for name in sorted(files):
        text = plain(files[name])
        written = WRITTEN.findall(text)
        require(sum(len(GRANT.findall(item)) for item in written) == len(GRANT.findall(text)), 'RUST_LICENCE_NOT_READ: ' + name)
        for item in written:
            require(len(item) < 4000, 'RUST_LICENCE_NOT_READ: ' + name)
            if words(item) not in map(words, licences): licences.append(item)
        for item in HOLDER.findall(text):
            item = re.sub(r'\s*(?:\*/|",)$', '', item)
            if words(item) not in known and item not in holders: holders.append(item)
    return licences, [item for item in holders if not any(words(item) in words(licence) for licence in licences)]


def collect(folder):
    """{file name: bytes} to put in the app's licence folder."""
    source = texts(folder / SOURCE[0], SOURCE[1], lambda name: name == 'bindings/python/Cargo.lock' or name.startswith('tokenizers/'))
    locked = [row for row in tomllib.loads(source['bindings/python/Cargo.lock'])['package'] if 'source' in row]
    require(NOT_SHIPPED <= {row['name'] for row in locked}, 'RUST_LIST_CHANGED')
    parts, same = [], {}

    def add(title, files):
        licences = {name: text.strip('\n') for name, text in files.items() if is_licence(name)}
        require(licences, 'RUST_LICENCE_MISSING: ' + title)
        lines = ['=' * 100, title]
        written, holders = in_sources({name: text for name, text in files.items() if is_code(name)}, words(' '.join(licences.values())))
        if holders: lines += ['', 'Copyright lines in its source files:', *('  ' + item for item in holders)]
        for name, text in [*sorted(licences.items()), *(('in a source file', text) for text in written)]:
            first = same.setdefault(text, f'{title}, {name}')
            lines += ['', f'--- {name}' + ('' if first == f'{title}, {name}' else f': the same text as {first}')]
            if first == f'{title}, {name}': lines += ['', text]
        parts.append('\n'.join(lines))

    add('tokenizers 0.22.2 (Apache-2.0)', {name.partition('/')[2]: text for name, text in source.items() if name.startswith('tokenizers/')})
    shipped = [row for row in locked if row['name'] not in NOT_SHIPPED]
    def add_crate(name, version, digest):
        files = texts(folder / f'{name}-{version}.crate', digest, lambda name: name == 'Cargo.toml' or is_licence(name) or is_code(name))
        licence = tomllib.loads(files['Cargo.toml'])['package']['license']
        add(f'{name} {version} ({licence})', files)

    for row in shipped: add_crate(row['name'], row['version'], row['checksum'])

    rust = texts(folder / RUST[0], RUST[1], lambda name: name == 'git-commit-hash' or name.startswith('rustc/share/doc/rust/'))
    require(rust['git-commit-hash'].strip() == RUST_COMMIT, 'RUST_VERSION_CHANGED')
    doc = 'rustc/share/doc/rust/'
    add('Rust standard library 1.92.0 (MIT OR Apache-2.0, and others: see rust-standard-library.html)',
        {'LICENSE ' + name: rust[doc + 'licenses/' + name] for name in ('MIT.txt', 'Apache-2.0.txt', 'BSD-2-Clause.txt', 'Unicode-3.0.txt')})
    for row in IN_RUST: add_crate(*row)
    intro = ('Notices for the Rust code inside tokenizers.abi3.so (tokenizers 0.22.2, macOS arm64).\n'
             f'{len(shipped)} libraries from https://crates.io, as pinned by the Cargo.lock of the official source, and the Rust standard library.\n'
             'The count includes macros that run only while building. Two libraries Rust leaves out of its own notices are at the end.\n'
             'Each text is copied from the official archive. Where a library offers a choice of licences, all of them are included.\n'
             'Libraries used only for other systems or by build scripts are left out.\n\n')
    return {'tokenizers-rust.txt': (intro + '\n\n'.join(parts) + '\n').encode('utf-8'),
            'rust-standard-library.html': rust[doc + 'COPYRIGHT-library.html'].encode('utf-8')}
