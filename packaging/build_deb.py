#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build a Debian package of the Goodix 27c6:5125 libfprint driver.

The driver, the libfprint tree and the ChicagoHS native engine come from the
pinned upstream submodule (../upstream), copied and patched with
packaging/patches/*.patch (applied in name order). The submodule itself is
never modified. This builder only replaces what upstream ties to Fedora: host
checks (rpm/dnf), the /usr/local/lib64 runtime path, SELinux labelling and the
Plasma Login PAM selector. On Debian, PAM integration goes through the stock
libpam-fprintd profile (pam-auth-update).

It builds as an ordinary user, never opens USB and installs nothing.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
UPSTREAM = ROOT / 'upstream'
PATCHES = HERE / 'patches'
PACKAGE = 'goodix-27c6-5125'
DEBIAN_REVISION = '5'
FPRINTD = Path('/usr/libexec/fprintd')
STATE_DIR = '/var/lib/fprint/goodix-5125-state-v2'
DROPIN_NAME = '90-goodix-27c6-5125.conf'
ENV = {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'LC_ALL': 'C'}
COMMANDS = ('cc', 'ar', 'nm', 'readelf', 'ldd', 'meson', 'ninja', 'pkg-config',
            'glib-mkenums', 'dpkg-architecture', 'dpkg-shlibdeps', 'dpkg-deb', 'dpkg-query',
            'patch')
PKGCONFIG_MODULES = ('glib-2.0', 'gio-unix-2.0', 'gobject-2.0', 'gmodule-2.0', 'gusb', 'openssl')
APT_BUILD_DEPS = ('build-essential', 'meson', 'ninja-build', 'pkgconf', 'libglib2.0-dev',
                  'libgusb-dev', 'libusb-1.0-0-dev', 'libssl-dev', 'dpkg-dev', 'fprintd')


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(*args, env=None, cwd=None, timeout=None):
    result = subprocess.run([str(a) for a in args], env=env or ENV, cwd=cwd,
                            text=True, capture_output=True, timeout=timeout)
    require(result.returncode == 0,
            f'{args[0]} failed: {result.stderr.strip() or result.stdout.strip()}')
    return result.stdout.strip()


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def prerequisites():
    require(os.geteuid() != 0, 'lancer le build en utilisateur normal, pas en root')
    require((UPSTREAM / 'production/build-public.py').is_file(),
            'sous-module upstream absent : git submodule update --init')
    release = platform.freedesktop_os_release()
    family = {release.get('ID', '')} | set(release.get('ID_LIKE', '').split())
    require('debian' in family, 'une distribution Debian (ou dérivée) est requise')
    missing = [c for c in COMMANDS if shutil.which(c, path=ENV['PATH']) is None]
    require(FPRINTD.is_file(), f'{FPRINTD} absent (paquet fprintd) : nécessaire pour vérifier l\'ABI')
    if not missing:
        missing = [m for m in PKGCONFIG_MODULES
                   if subprocess.run(['pkg-config', '--exists', m], env=ENV).returncode]
    require(not missing, 'dépendances de build manquantes (' + ' '.join(missing) + '). '
            'Installer : sudo apt install ' + ' '.join(APT_BUILD_DEPS))


def patch_series():
    return sorted(PATCHES.glob('*.patch')) if PATCHES.is_dir() else []


def prepare_source(destination):
    """Copy the pinned upstream tree (without .git) and apply the port's patches."""
    require((UPSTREAM / 'production/build-public.py').is_file(),
            'sous-module upstream absent : git submodule update --init')
    destination = Path(destination)
    require(not destination.exists(), f'{destination} existe déjà')
    shutil.copytree(UPSTREAM, destination, symlinks=True,
                    ignore=shutil.ignore_patterns('.git'))
    applied = []
    for path in patch_series():
        run('patch', '-p1', '--batch', '--forward', '--fuzz=0', '--no-backup-if-mismatch',
            '-d', destination, '-i', path)
        applied.append({'name': path.name, 'sha256': sha256(path.read_bytes())})
    require(not list(destination.rglob('*.rej')) and not list(destination.rglob('*.orig')),
            'application incomplète des patchs')
    return applied


def upstream_commit():
    """Commit of upstream/: the submodule's, or the one a source archive records."""
    if (UPSTREAM / '.git').exists():
        return run('git', '-C', UPSTREAM, 'rev-parse', 'HEAD')
    recorded = ROOT / 'UPSTREAM_COMMIT'
    require(recorded.is_file(), 'upstream/ n\'est ni un sous-module git ni une archive de sources')
    commit = recorded.read_text().strip()
    require(re.fullmatch(r'[0-9a-f]{40}', commit) is not None, 'UPSTREAM_COMMIT invalide')
    return commit


def package_versions(names):
    rows = []
    for name in names:
        result = subprocess.run(['dpkg-query', '-W', '-f=${Package} ${Version} ${Architecture}', name],
                                env=ENV, text=True, capture_output=True)
        if result.returncode == 0 and result.stdout.strip():
            rows.append(result.stdout.strip())
    return rows


def build_library(upstream, source, work):
    """Same meson configuration as upstream build_payload(), Debian libdir."""
    native = upstream.native
    # Upstream compiles the ChicagoHS sources from the caller's directory, and
    # the compiler records that directory in the debug information. Run those
    # commands from the directory upstream already maps to /usr/src, so that
    # the local build path stays out of the library.
    native_source = (source / native.NATIVE_SOURCE).resolve()

    def run_native(*args, **kwargs):
        kwargs.setdefault('cwd', native_source)
        return run(*args, **kwargs)

    archive, native_include, native_provenance = native.build_native(source, work, run_native)
    multiarch = run('dpkg-architecture', '-qDEB_HOST_MULTIARCH')
    build = work / 'build'
    cflags = ['-DGOODIX_PRODUCTION_FPRINTD_ACTION_PROFILE',
              f'-ffile-prefix-map={source}=/usr/src/goodix',
              f'-ffile-prefix-map={work}=/usr/src/goodix-build']
    env = dict(ENV, CC='cc')
    run('meson', 'setup', build, source / upstream.LIBFPRINT_SOURCE, '--prefix=/usr',
        f'--libdir=lib/{multiarch}', '--buildtype=release', '--wrap-mode=nodownload',
        '-Ddrivers=goodix_27c6_5125', '-Dintrospection=false', '-Ddoc=false',
        '-Dinstalled-tests=false', '-Dudev_rules=disabled', '-Dudev_hwdb=disabled',
        '-Dgoodix_production_minimal=true', '-Dgoodix_chicago=true',
        '-Dgoodix_chicago_native_archive=' + str(archive),
        '-Dgoodix_chicago_native_include=' + str(native_include),
        '-Dc_args=' + json.dumps(cflags), env=env)
    run('meson', 'compile', '-C', build, 'fprint-2', env=env)
    library = build / 'libfprint/libfprint-2.so.2.0.0'
    # Upstream production audits, unchanged.
    require(upstream.soname(library) == 'libfprint-2.so.2', 'ABI libfprint inattendue')
    symbols = set(re.findall(r'\b(goodix_\w+)$', run('nm', library), flags=re.M))
    forbidden = set((source / 'production/host-test-only-symbols.txt').read_text().splitlines())
    require(not symbols & forbidden, 'points d\'entrée de test présents dans la bibliothèque')
    all_symbols = run('nm', library).lower()
    require(not any(n in all_symbols for n in ('sigfm', 'opencv', 'milan')),
                'symboles Milan/SIGFM/OpenCV présents')
    dynamic = run('readelf', '-d', library).lower()
    require(not any(n in dynamic for n in ('opencv', 'libstdc++', 'libc++')),
            'dépendance OpenCV/C++ présente')
    # Debian port: the library is published, it must not name the build machine.
    payload = library.read_bytes()
    for local in {ROOT, Path.cwd(), Path.home(), Path(work), Path(work).resolve()}:
        if len(local.parts) < 3:
            continue  # "/" or "/root": too short to be told apart from other text
        require(str(local).encode() not in payload,
                f'chemin de build local présent dans la bibliothèque : {local}')
    return library, multiarch, native_provenance


def shlibs_depends(library, work):
    """dpkg-shlibdeps needs a debian/control in its working directory."""
    tree = work / 'shlibdeps'
    (tree / 'debian').mkdir(parents=True)
    (tree / 'debian/control').write_text(f'Source: {PACKAGE}\n\nPackage: {PACKAGE}\nArchitecture: any\n')
    output = run('dpkg-shlibdeps', '-O', '-e' + str(library), cwd=tree)
    found = re.search(r'^shlibs:Depends=(.*)$', output, flags=re.M)
    require(found is not None, 'dpkg-shlibdeps n\'a produit aucune dépendance')
    return found.group(1).strip()


def render(name, **values):
    text = (HERE / name).read_text()
    for key, value in values.items():
        text = text.replace('@' + key + '@', value)
    require(not re.search(r'@[A-Z_]+@', text), f'gabarit incomplet : {name}')
    return text


def stage_package(stage, source, library, multiarch, upstream, provenance, version, arch, depends):
    libdir = f'/usr/lib/{multiarch}/{PACKAGE}'
    runtime = stage / libdir.lstrip('/')
    runtime.mkdir(parents=True)
    shutil.copyfile(library, runtime / 'libfprint-2.so.2.0.0')
    (runtime / 'libfprint-2.so.2').symlink_to('libfprint-2.so.2.0.0')
    # Same stock-fprintd resolution check upstream runs before activation.
    upstream.verify_runtime_abi(runtime)

    dropin = stage / 'usr/lib/systemd/system/fprintd.service.d' / DROPIN_NAME
    dropin.parent.mkdir(parents=True)
    dropin.write_text(render('fprintd-dropin.conf.in', LIBDIR=libdir))

    tool = stage / 'usr/sbin/goodix-5125-check'
    tool.parent.mkdir(parents=True)
    tool.write_text(render('goodix-5125-check.in', LIBDIR=libdir, STATE_DIR=STATE_DIR,
                           DROPIN=f'/usr/lib/systemd/system/fprintd.service.d/{DROPIN_NAME}'))

    doc = stage / 'usr/share/doc' / PACKAGE
    (doc / 'licenses').mkdir(parents=True)
    for name in upstream.LICENSES:
        shutil.copyfile(source / 'LICENSES' / (name + '.txt'), doc / 'licenses' / (name + '.txt'))
    shutil.copyfile(source / upstream.native.NATIVE_SOURCE / 'NOTICES.txt', doc / 'ChicagoHS-NOTICES.txt')
    shutil.copyfile(source / 'docs/LICENSING_AND_PROVENANCE.md', doc / 'LICENSING_AND_PROVENANCE.md')
    if patch_series():
        (doc / 'patches').mkdir()
        for path in patch_series():
            shutil.copyfile(path, doc / 'patches' / path.name)
    shutil.copyfile(HERE / 'copyright', doc / 'copyright')
    shutil.copyfile(HERE / 'README.Debian', doc / 'README.Debian')
    (doc / 'source-files.sha256').write_text(provenance.pop('inventory'))
    (doc / 'build-provenance.json').write_text(json.dumps(provenance, sort_keys=True, indent=1) + '\n')

    control = stage / 'DEBIAN'
    control.mkdir()
    size_kib = sum(p.lstat().st_size for p in stage.rglob('*') if not p.is_dir()) // 1024 + 1
    (control / 'control').write_text(render(
        'control.in', PACKAGE=PACKAGE, VERSION=version, ARCH=arch, DEPENDS=depends,
        SIZE=str(size_kib)))
    for script in ('postinst', 'postrm'):
        (control / script).write_text(render(script + '.in', LIBDIR=libdir, STATE_DIR=STATE_DIR))
    shutil.copyfile(HERE / 'triggers', control / 'triggers')

    stage.chmod(0o755)
    for path in sorted(stage.rglob('*')):
        if path.is_symlink():
            continue
        executable = path.is_dir() or path == tool or path.parent == control and path.name in ('postinst', 'postrm')
        path.chmod(0o755 if executable else 0o644)
    sums = []
    for path in sorted(stage.rglob('*')):
        if path.is_file() and not path.is_symlink() and control not in path.parents:
            sums.append(f'{hashlib.md5(path.read_bytes()).hexdigest()}  {path.relative_to(stage).as_posix()}\n')
    (control / 'md5sums').write_text(''.join(sums))
    (control / 'md5sums').chmod(0o644)


def build(output_dir):
    prerequisites()
    os_release = platform.freedesktop_os_release()
    arch = run('dpkg', '--print-architecture')
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='goodix-deb-') as temporary:
        work = Path(temporary)
        source = work / 'src'
        patches = prepare_source(source)
        upstream = load('goodix_upstream_builder', source / 'production/build-public.py')
        upstream.validate_chicago_sources()
        inventory = upstream.source_inventory()
        upstream_version = upstream.project_version()
        version = f'{upstream_version}-{DEBIAN_REVISION}~{os_release.get("ID", "debian")}{os_release.get("VERSION_ID", "")}'
        deb = output_dir / f'{PACKAGE}_{version}_{arch}.deb'
        require(not deb.exists(), f'{deb} existe déjà ; le supprimer avant de reconstruire')
        library, multiarch, native_provenance = build_library(upstream, source, work)
        depends = shlibs_depends(library, work)
        provenance = {
            'inventory': inventory, 'source_id': sha256(inventory.encode()),
            'upstream_version': upstream_version,
            'upstream_commit': upstream_commit(),
            'debian_version': version, 'debian_patches': patches,
            'matcher': 'chicago-type24', 'native': native_provenance,
            'build_host': f'{os_release.get("PRETTY_NAME")} {arch}',
            'packages': package_versions(('gcc', 'meson', 'libglib2.0-dev', 'libgusb-dev',
                                          'libssl-dev', 'fprintd', 'libfprint-2-2')),
        }
        stage = work / 'stage'
        stage.mkdir()
        stage_package(stage, source, library, multiarch, upstream, provenance, version, arch,
                      f'{depends}, fprintd (>= 1.94)')
        require(upstream.source_inventory() == inventory, 'les sources ont changé pendant le build')
        run('dpkg-deb', '--root-owner-group', '-Zxz', '--build', stage, deb)
    return deb


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    parser.add_argument('--prepare-source', type=Path, metavar='DIR',
                        help='copier et patcher les sources amont dans DIR, sans compiler')
    args = parser.parse_args()
    if args.prepare_source is not None:
        for patch in prepare_source(args.prepare_source.absolute()):
            print('GOODIX_PATCH_APPLIED=' + patch['name'])
        return
    deb = build(args.output.absolute())
    print(run('dpkg-deb', '--info', deb))
    print('GOODIX_DEB_BUILD=PASS ' + str(deb))


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f'GOODIX_DEB_BUILD=STOP {error}')
