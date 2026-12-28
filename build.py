# SPDX-License-Identifier: GPL-3.0-only
# SPDX-FileCopyrightText: 2017 Virgil Dupras
# SPDX-FileCopyrightText: 2019-2026 Andrew Senetar and dupeGuru contributors

import os
import shutil
import subprocess
import sys
from multiprocessing import Pool
from optparse import OptionParser
from pathlib import Path


def parse_args():
    usage = "usage: %prog [options]"
    parser = OptionParser(usage=usage)
    parser.add_option(
        "--clean",
        action="store_true",
        dest="clean",
        help="Clean build folder before building",
    )
    parser.add_option("--doc", action="store_true", dest="doc", help="Build only the help file (en)")
    parser.add_option("--alldoc", action="store_true", dest="all_doc", help="Build only the help file in all languages")
    parser.add_option(
        "--system-docs", action="store_true", dest="system_docs", help="Use system-managed documentation tools"
    )
    parser.add_option("--loc", action="store_true", dest="loc", help="Build only localization")
    parser.add_option(
        "--updatepot",
        action="store_true",
        dest="updatepot",
        help="Generate .pot files from source code.",
    )
    parser.add_option(
        "--mergepot",
        action="store_true",
        dest="mergepot",
        help="Update all .po files based on .pot files.",
    )
    parser.add_option(
        "--normpo",
        action="store_true",
        dest="normpo",
        help="Normalize all PO files (do this before commit).",
    )
    parser.add_option(
        "--modules",
        action="store_true",
        dest="modules",
        help="Build the python modules.",
    )
    options, args = parser.parse_args()
    if options.system_docs and not (options.doc or options.all_doc):
        parser.error("--system-docs requires --doc or --alldoc")
    return options


def build_one_help(language):
    from dupeguru.hscommon import sphinxgen

    print(f"Generating Help in {language}")
    current_path = Path(".").absolute()
    changelog_path = current_path.joinpath("help", "changelog")
    tixurl = "https://github.com/arsenetar/dupeguru/issues/{}"
    changelogtmpl = current_path.joinpath("help", "changelog.tmpl")
    conftmpl = current_path.joinpath("help", "conf.tmpl")
    help_basepath = current_path.joinpath("help", language)
    help_destpath = current_path.joinpath("build", "help", language)
    confrepl = {"language": language}
    sphinxgen.gen(
        help_basepath,
        help_destpath,
        changelog_path,
        tixurl,
        confrepl,
        conftmpl,
        changelogtmpl,
    )


def docs_python(root: Path) -> Path:
    """Create or synchronize the separate, locked documentation environment."""
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError("uv is required to build locked help; install uv or use distro-managed --system-docs.")
    env = root / "build" / ".docs-env"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        subprocess.check_call([uv, "venv", "--python", "3.13", str(env)])
    subprocess.check_call(
        [
            uv,
            "--preview-features",
            "pylock",
            "pip",
            "sync",
            "--no-build",
            "--python",
            str(python),
            str(root / "pylock.docs.toml"),
        ]
    )
    return python


def build_help(all_languages=False, system_docs=False):
    if not system_docs:
        root = Path(__file__).resolve().parent
        # The subprocess ignores inherited Python environment/user site packages, and only the
        # docs venv receives Sphinx/Docutils. The caller's app interpreter is unchanged.
        python = docs_python(root)
        mode = "--alldoc" if all_languages else "--doc"
        subprocess.check_call(
            [str(python), "-E", "-s", str(root / "build.py"), mode, "--system-docs"],
            cwd=root,
        )
        return

    if not all_languages:
        build_one_help("en")
        return
    languages = ["en", "de", "fr", "hy", "ru", "uk"]
    # Isolate Sphinx between languages to avoid cross-contaminating the output.
    with Pool(len(languages)) as p:
        p.map(build_one_help, languages)


def build_localizations():
    from dupeguru.hscommon import loc

    loc.compile_all_po("locale")
    locale_dest = Path("build", "locale")
    if locale_dest.exists():
        shutil.rmtree(locale_dest)
    shutil.copytree("locale", locale_dest, ignore=shutil.ignore_patterns("*.po", "*.pot"))


def build_updatepot():
    from dupeguru.hscommon import loc

    print("Building .pot files from source files")
    print("Building core.pot")
    loc.generate_pot(["dupeguru/core"], Path("locale", "core.pot"), ["tr"])
    print("Building columns.pot")
    loc.generate_pot(["dupeguru/core"], Path("locale", "columns.pot"), ["coltr"])
    print("Building ui.pot")
    loc.generate_pot(["dupeguru/qt"], Path("locale", "ui.pot"), ["tr"], merge=True)


def build_mergepot():
    from dupeguru.hscommon import loc

    print("Updating .po files using .pot files")
    loc.merge_pots_into_pos("locale")


def build_normpo():
    from dupeguru.hscommon import loc

    loc.normalize_all_pos("locale")


def build_pe_modules():
    print("Building PE Modules")
    # Leverage setup.py to build modules
    subprocess.check_call([sys.executable, "setup.py", "build_ext", "--inplace"])


def build_normal():
    from dupeguru.hscommon.build import add_to_pythonpath, fix_qt_resource_file, print_and_do

    print("Building dupeGuru with UI qt")
    add_to_pythonpath(".")
    print("Building dupeGuru")
    build_pe_modules()
    print("Building localizations")
    build_localizations()
    print("Building Qt stuff")
    Path("dupeguru", "qt", "dg_rc.py").unlink(missing_ok=True)
    print_and_do("pyrcc5 {} > {}".format(Path("dupeguru", "qt", "dg.qrc"), Path("dupeguru", "qt", "dg_rc.py")))
    fix_qt_resource_file(Path("dupeguru", "qt", "dg_rc.py"))
    build_help(all_languages=True)


def main():
    if sys.version_info < (3, 10):
        sys.exit("Python < 3.10 is unsupported.")
    options = parse_args()
    if options.clean and Path("build").exists():
        shutil.rmtree("build")
    if not Path("build").exists():
        Path("build").mkdir()
    if options.doc or options.all_doc:
        build_help(all_languages=bool(options.all_doc), system_docs=bool(options.system_docs))
    elif options.loc:
        build_localizations()
    elif options.updatepot:
        build_updatepot()
    elif options.mergepot:
        build_mergepot()
    elif options.normpo:
        build_normpo()
    elif options.modules:
        build_pe_modules()
    else:
        build_normal()


if __name__ == "__main__":
    main()
