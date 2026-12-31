# dupeGuru

[dupeGuru][dupeguru] is a cross-platform (Linux, OS X, Windows) GUI tool to find duplicate files in
a system. It is written mostly in Python 3 and uses [qt](https://www.qt.io/) for the UI.

## Current status
Still looking for additional help especially with regards to:
* OSX maintenance: reproducing bugs, packaging verification.
* Linux maintenance: reproducing bugs, maintaining PPA repository, Debian package, rpm package.
* Translations: updating missing strings in the [dupeGuru project on Hosted Weblate](https://hosted.weblate.org/projects/dupeguru/).
* Documentation: keeping it up-to-date.

## Contents of this folder

This folder contains the source for dupeGuru. Its documentation is in `help`, but is also
[available online][documentation] in its built form. Here's how this source tree is organized:

* core: Contains the core logic code for dupeGuru. It's Python code.
* qt: UI code for the Qt toolkit. It's written in Python and uses PyQt.
* images: Images used by the different UI codebases.
* pkg: Skeleton files required to create different packages
* help: Help document, written for Sphinx.
* locale: .po files for localization.
* hscommon: A collection of helpers used across HS applications.

## How to build dupeGuru from source

### Windows & macOS specific additional instructions
For windows instructions see the [Windows Instructions](Windows.md).

For macos instructions (qt version) see the [macOS Instructions](macos.md).

### Prerequisites
* [Python 3.11+][python]
* [uv 0.14.0][uv] (for installing development dependencies and building help from its separate lock)
* PyQt5

### System Setup
When running in a linux based environment the following system packages or equivalents are needed to build:
* python3-pyqt5
* pyqt5-dev-tools (on some systems, see note)
* python3-venv (only if using a virtual environment)
* python3-dev
* build-essential

Note: On some linux systems pyrcc5 is not put on the path when installing python3-pyqt5, this will cause some issues with the resource files (and icons). These systems should have a respective pyqt5-dev-tools package, which should also be installed. The presence of pyrcc5 can be checked with `which pyrcc5`.  Debian based systems need the extra package, and Arch does not.

### Building with Make
dupeGuru comes with a makefile that can be used to build and run:

    $ make && make run

### Building without Make

    $ cd <dupeGuru directory>
    $ python3 -m venv --system-site-packages ./env
    $ source ./env/bin/activate
    $ uv pip install -r pylock.toml
    $ python build.py
    $ python run.py

### Building help

`python build.py` builds the app with your selected Python (3.11+) and generates
all six languages of HTML help using a separate Python 3.13+ environment in
`build/.docs-env`. uv creates that environment on demand (downloading Python
3.13 if necessary) and synchronizes it with `pylock.docs.toml`; it reuses the
environment on subsequent builds. Run `python build.py --doc` for English help
only or `python build.py --alldoc` for all languages. Native-only
`python build.py --modules` and tests never provision the documentation environment.

### Updating application translation catalogs

Run `python build.py --updatepot` after changing translatable strings. Weblate's
gettext add-on merges POT updates into the target POs. Enable its **Remove
obsolete strings** option to match the local workflow. To merge locally, install
GNU gettext (`msgmerge` and `msgattrib`) and run `python build.py --mergepot`.
This keeps fuzzy matches, previous msgids, and source locations. Use gettext
0.23.1 (as shipped in Debian 13) to reproduce Weblate's line wrapping for its
target catalogs. Older versions such as 0.21 can wrap the same strings differently.

The POTs record Weblate's custom flags for rich text and custom-command tokens.
GNU gettext does not copy these custom flags into bilingual target POs.
Set them as additional source-string flags in Weblate to enable the checks
for all target languages.

### Updating help translation catalogs

After changing help source text, run `python build.py --updatedocpot` with Sphinx
and the same GNU gettext version. This extracts the English sources in
`help/en`, keeps the user manual and contributor pages in
`help/locale/dupeguru-help.pot`, and merges the template into the help POs with
the same gettext options as the application catalogs.

### Generating a Debian package
Use a distribution with the build dependencies listed in `pkg/debian/control`,
such as Debian 13 (Trixie). Install those packages and `build-essential` with
your package manager. From the repository root, run:

    $ /usr/bin/python3 package.py

This builds the Qt resources, help, translations, and native extensions from source
and writes the `.deb` to `build/`. No virtual environment, uv install, or separate
application build is needed for this package. The Debian changelog is generated
from `help/changelog`, so that remains the only manually maintained changelog.
Distribution builds with `NO_VENV=yes` use the distro-provided Sphinx/Docutils
without downloading Python or packages. Maintainers must use the distribution's
security-patched packages (including fixes for CVE-2026-144963 and
CVE-2026-144966); this explicit offline mode is not the normal locked developer/CI
build.

## CI packaging and releases

This fork uses [Build artifacts](.github/CI_ARTIFACTS.md) to build unsigned
Windows x64 installers and portable ZIPs plus Linux x64 portable archives with
SHA-256 checksums. The workflow also runs for pull requests; it does not publish
GitHub releases. The upstream `.github/workflows/package.yml` release workflow,
including its macOS signing and tag publishing jobs, is not enabled in this fork.

For distribution maintainers, `package.py --modules-dir` accepts precompiled
Linux extension modules and `--deb-version` overrides the generated Debian
changelog version. The upstream `pkg/rpm/build_rpm.py` helper rebuilds an RPM
from the Debian payload without using `alien`. Runtime dependency names follow
Fedora-oriented RPM packages (`python3-qt5` and `python3-semantic_version`, for
example), which may differ on other RPM distributions.


## Running tests

The complete test suite is run with [tox 4][tox]. If you have it installed system-wide, you
don't even need to set up a virtualenv. Just `cd` into the root project folder and run `tox`.

If you don't have Tox system-wide, install it in your virtualenv with `pip install tox` and then
run `tox`.

To run the tests without tox, activate your virtual environment and run:

    $ uv pip install -r pylock.toml
    $ python build.py --modules
    $ python -m pytest dupeguru/core dupeguru/hscommon

## Updating dependencies

Runtime dependencies and development dependency groups are declared in `pyproject.toml`.
After editing them, regenerate and commit the cross-platform PEP 751 lockfile:

    $ uv --preview-features pylock pip compile --universal --python-version 3.11 --group dev pyproject.toml -o pylock.toml
    $ uv --preview-features pylock pip compile --universal --python-version 3.13 --group docs pyproject.toml -o pylock.docs.toml

Add `--upgrade` to refresh pinned versions within the declared bounds. The first
lock contains runtime/build/test/packaging dependencies for Python 3.11+; the
second contains the modern documentation dependencies and the runtime imports
needed by autodoc. Both root lockfiles are included in the existing
`pip-audit --locked .` security audit.

[dupeguru]: https://dupeguru.voltaicideas.net/
[cross-toolkit]: http://www.hardcoded.net/articles/cross-toolkit-software
[documentation]: http://dupeguru.voltaicideas.net/help/en/
[python]: http://www.python.org/
[pyqt]: http://www.riverbankcomputing.com
[tox]: https://tox.readthedocs.org/en/latest/
[uv]: https://docs.astral.sh/uv/getting-started/installation/
