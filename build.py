# SPDX-License-Identifier: GPL-3.0-only
# SPDX-FileCopyrightText: 2017 Virgil Dupras
# SPDX-FileCopyrightText: 2019-2026 Andrew Senetar and dupeGuru contributors

import os
import shutil
import subprocess
import sys
from functools import partial
from multiprocessing import Pool
from optparse import OptionParser
from pathlib import Path

DOC_LANGUAGES = ["en", "de", "fr", "hy", "ru", "uk"]
DOC_GETTEXT_DOMAIN = "dupeguru-help"
DOC_SOURCE_PREFIX = "help/en/"
DOC_CHANGELOG_PATH = DOC_SOURCE_PREFIX + "changelog.md"
SITE_DOMAIN = "dupeguru.voltaicideas.net"
SITE_URL = f"https://{SITE_DOMAIN}/"
SITE_INDEX = "index.html"
LATEST_RELEASE_URL = "https://github.com/arsenetar/dupeguru/releases/latest"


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
    parser.add_option("--site", action="store_true", dest="site", help="Build the GitHub Pages site")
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
        "--updatedocpot",
        action="store_true",
        dest="updatedocpot",
        help="Generate the help .pot template and merge it into help .po files.",
    )
    parser.add_option(
        "--modules",
        action="store_true",
        dest="modules",
        help="Build the python modules.",
    )
    options, args = parser.parse_args()
    if options.system_docs and not (options.doc or options.all_doc or options.site):
        parser.error("--system-docs requires --doc, --alldoc or --site")
    return options


def help_generation_parameters():
    current_path = Path(".").absolute()
    return (
        current_path.joinpath("help", "en"),
        current_path.joinpath("help", "changelog"),
        "https://github.com/arsenetar/dupeguru/issues/{}",
        current_path.joinpath("help", "conf.tmpl"),
        current_path.joinpath("help", "changelog.tmpl"),
    )


def prepare_help():
    from dupeguru.hscommon import sphinxgen

    help_basepath, changelog_path, tixurl, conftmpl, changelogtmpl = help_generation_parameters()
    sphinxgen.prepare(
        help_basepath,
        changelog_path,
        tixurl,
        confpath=conftmpl,
        changelogtmpl=changelogtmpl,
    )


def build_one_help(language, write_files=False, *, website=False):
    from dupeguru.hscommon import sphinxgen

    print(f"Generating Help in {language}")
    help_basepath, changelog_path, tixurl, conftmpl, changelogtmpl = help_generation_parameters()
    build_path = Path(".").absolute() / "build"
    sphinx_args = ["-D", f"language={language}"]
    if website:
        site_path = build_path / "site"
        help_destpath = site_path if language == "en" else site_path / "help" / language
        sphinx_args.extend(["-t", "website"])
    else:
        help_destpath = build_path / "help" / language
    sphinxgen.gen(
        help_basepath,
        help_destpath,
        changelog_path,
        tixurl,
        confpath=conftmpl,
        changelogtmpl=changelogtmpl,
        write_files=write_files,
        sphinx_args=sphinx_args,
    )


def doc_languages() -> list[str]:
    locale_root = Path("help", "locale")
    if not locale_root.exists():
        return DOC_LANGUAGES
    localized = sorted(
        path.name for path in locale_root.iterdir() if path.joinpath("LC_MESSAGES", f"{DOC_GETTEXT_DOMAIN}.po").exists()
    )
    return ["en", *localized]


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


def run_locked_docs(mode):
    root = Path(__file__).resolve().parent
    # The subprocess ignores inherited Python environment/user site packages, and only the
    # docs venv receives Sphinx/Docutils. The caller's app interpreter is unchanged.
    python = docs_python(root)
    subprocess.check_call(
        [str(python), "-E", "-s", str(root / "build.py"), mode, "--system-docs"],
        cwd=root,
    )


def build_help(all_languages=False, system_docs=False):
    if not system_docs:
        run_locked_docs("--alldoc" if all_languages else "--doc")
        return

    prepare_help()
    if not all_languages:
        build_one_help("en", write_files=True)
        return
    languages = doc_languages()
    # Isolate Sphinx between languages to avoid cross-contaminating the output.
    with Pool(len(languages)) as p:
        p.map(build_one_help, languages)


def write_site_redirect(path, target):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<title>Page moved</title>
<meta http-equiv="refresh" content="0; url={target}">
<link rel="canonical" href="{target}">
<p>This page has moved. <a href="{target}">Continue to the new page</a>.</p>
</html>
""",
        encoding="utf-8",
    )


def build_site(system_docs=False):
    if not system_docs:
        run_locked_docs("--site")
        return

    prepare_help()
    site_path = Path("build", "site")
    if site_path.exists():
        shutil.rmtree(site_path)
    languages = doc_languages()
    with Pool(len(languages)) as p:
        p.map(partial(build_one_help, website=True), languages)
    site_path.joinpath(".nojekyll").write_text("", encoding="utf-8")
    site_path.joinpath("CNAME").write_text(f"{SITE_DOMAIN}\n", encoding="utf-8")
    for page in site_path.rglob("*.html"):
        relative = page.relative_to(site_path)
        if relative.parts[0] in {"help", "downloads", "about"} or not page.is_file():
            continue
        target = SITE_URL if relative == Path(SITE_INDEX) else f"{SITE_URL}{relative.as_posix()}"
        write_site_redirect(site_path / "help" / "en" / relative, target)
    write_site_redirect(site_path / "downloads" / SITE_INDEX, LATEST_RELEASE_URL)
    write_site_redirect(site_path / "about" / SITE_INDEX, SITE_URL)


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


def doc_occurrence_is_translatable(path: str) -> bool:
    normalized = path.replace("\\", "/").lower()
    if DOC_SOURCE_PREFIX not in normalized:
        return False
    return DOC_SOURCE_PREFIX + "developer/" not in normalized and not normalized.endswith(DOC_CHANGELOG_PATH)


def normalize_doc_occurrence_path(path: str) -> str:
    normalized = path.replace("\\", "/")
    source_index = normalized.lower().find(DOC_SOURCE_PREFIX)
    if source_index < 0:
        return path
    return "../en/" + normalized[source_index + len(DOC_SOURCE_PREFIX) :]


def filtered_doc_pot(potpath: Path):
    import copy

    import polib

    sourcepot = polib.pofile(str(potpath))
    filtered = polib.POFile()
    filtered.metadata = dict(sourcepot.metadata)
    for source_entry in sourcepot:
        occurrences = [
            (normalize_doc_occurrence_path(occurrence[0]), occurrence[1])
            for occurrence in source_entry.occurrences
            if doc_occurrence_is_translatable(occurrence[0])
        ]
        if source_entry.occurrences and not occurrences:
            continue
        entry = copy.deepcopy(source_entry)
        entry.occurrences = occurrences
        filtered.append(entry)
    return filtered


def new_doc_po(language: str, pot):
    import polib

    po = polib.POFile()
    po.metadata = dict(pot.metadata)
    po.metadata.update(
        {
            "PO-Revision-Date": pot.metadata.get("POT-Creation-Date", ""),
            "Last-Translator": "",
            "Language-Team": "",
            "Language": language,
        }
    )
    return po


def build_updatedocpot():
    from sphinx.cmd.build import build_main as sphinx_build

    from dupeguru.hscommon import loc

    prepare_help()
    extraction_path = Path("build", "help-pot")
    if extraction_path.exists():
        shutil.rmtree(extraction_path)
    extraction_path.mkdir(parents=True)
    print("Building help documentation .pot file")
    if sphinx_build(
        [
            "-q",
            "-b",
            "gettext",
            "-D",
            f"gettext_compact={DOC_GETTEXT_DOMAIN}",
            str(Path("help", "en")),
            str(extraction_path),
        ]
    ):
        raise RuntimeError("Sphinx gettext extraction failed")
    extracted_pot = extraction_path.joinpath(f"{DOC_GETTEXT_DOMAIN}.pot")
    pot = filtered_doc_pot(extracted_pot)
    loc.set_pot_header(pot, DOC_GETTEXT_DOMAIN)
    locale_root = Path("help", "locale")
    locale_root.mkdir(parents=True, exist_ok=True)
    final_pot_path = locale_root.joinpath(f"{DOC_GETTEXT_DOMAIN}.pot")
    pot.save(str(final_pot_path))

    existing_languages = {
        path.name for path in locale_root.iterdir() if path.joinpath("LC_MESSAGES", f"{DOC_GETTEXT_DOMAIN}.po").exists()
    }
    languages = sorted(set(DOC_LANGUAGES[1:]) | existing_languages)
    for language in languages:
        language_dir = locale_root.joinpath(language, "LC_MESSAGES")
        language_dir.mkdir(parents=True, exist_ok=True)
        po_path = language_dir.joinpath(f"{DOC_GETTEXT_DOMAIN}.po")
        if not po_path.exists():
            new_doc_po(language, pot).save(str(po_path))
    loc.merge_pots_into_pos(str(locale_root))
    print(f"Updated {final_pot_path} and {len(languages)} help translation catalogs")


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
    if sys.version_info < (3, 11):
        sys.exit("Python < 3.11 is unsupported.")
    options = parse_args()
    if options.clean and Path("build").exists():
        shutil.rmtree("build")
    if not Path("build").exists():
        Path("build").mkdir()
    if options.doc or options.all_doc:
        build_help(all_languages=bool(options.all_doc), system_docs=bool(options.system_docs))
    elif options.site:
        build_site(system_docs=bool(options.system_docs))
    elif options.loc:
        build_localizations()
    elif options.updatepot:
        build_updatepot()
    elif options.mergepot:
        build_mergepot()
    elif options.updatedocpot:
        build_updatedocpot()
    elif options.modules:
        build_pe_modules()
    else:
        build_normal()


if __name__ == "__main__":
    main()
