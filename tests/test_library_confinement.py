# SPDX-FileCopyrightText: 2026 Dan Halbert for Adafruit Industries
#
# SPDX-License-Identifier: MIT

"""Check that a build reads only files that belong to the library being built.

Each test makes its library in a temporary directory, so no symlinks are
stored in this repository.
"""

import os
import pathlib
import subprocess
import zipfile

import pytest
from click.testing import CliRunner

from circuitpython_build_tools import build
from circuitpython_build_tools.scripts import build_bundles

PREFIXES = ["adafruit_"]

# Stands for the contents of a file that must not appear in any build output.
CANARY = "canary-7f3a91c2-must-not-be-published"
# Stands for library contents that must appear in the build output.
MARKER = "marker-52d0e8b6-must-be-published"


def git(path, *args):
    subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", *args],
        cwd=path,
        check=True,
        capture_output=True,
    )


def commit_and_tag(path):
    """Make `path` a git repository with one tagged commit. The build needs the tag."""
    git(path, "init", "-q")
    git(path, "remote", "add", "origin", "https://github.com/adafruit/Adafruit_CircuitPython_X.git")
    git(path, "add", "-A")
    git(path, "commit", "-q", "--allow-empty", "-m", "initial")
    git(path, "tag", "1.0.0")


def make_library(lib, pyproject='[tool.setuptools]\npackages = ["adafruit_x"]\n'):
    """Make a library that has one package and one example. No git repository yet."""
    (lib / "adafruit_x").mkdir(parents=True)
    (lib / "adafruit_x" / "__init__.py").write_text(f'"""{MARKER}"""\n')
    (lib / "examples").mkdir()
    (lib / "examples" / "x_simpletest.py").write_text("import adafruit_x\n")
    (lib / "requirements.txt").write_text("Adafruit-Blinka\n")
    if pyproject is not None:
        (lib / "pyproject.toml").write_text(pyproject)


@pytest.fixture
def outside(tmp_path):
    """Files outside the library, which hold the canary."""
    directory = tmp_path / "outside"
    directory.mkdir()
    (directory / "secret.txt").write_text(CANARY + "\n")
    (directory / "secret.py").write_text(f'"""{CANARY}"""\n')
    (directory / "pyproject.toml").write_text(f'[project]\ndescription = "{CANARY}"\n')
    return directory


@pytest.fixture
def lib(tmp_path):
    path = tmp_path / "bundle" / "libraries" / "drivers" / "x"
    make_library(path)
    return path


# Each function adds one symlink to the library. Between them, they cover every
# place where the build reads a library file.


def link_package_file(lib, outside):
    (lib / "adafruit_x" / "data.py").symlink_to(outside / "secret.py")


def link_package_directory(lib, outside):
    (lib / "adafruit_x" / "sub").symlink_to(outside, target_is_directory=True)


def link_whole_package(lib, outside):
    (lib / "adafruit_y").symlink_to(outside, target_is_directory=True)
    (lib / "pyproject.toml").write_text('[tool.setuptools]\npackages = ["adafruit_y"]\n')


def link_module(lib, outside):
    (lib / "adafruit_z.py").symlink_to(outside / "secret.py")
    (lib / "pyproject.toml").write_text('[tool.setuptools]\npy-modules = ["adafruit_z"]\n')


def link_example_file(lib, outside):
    (lib / "examples" / "notes.txt").symlink_to(outside / "secret.txt")


def link_example_directory(lib, outside):
    (lib / "examples" / "more").symlink_to(outside, target_is_directory=True)


def link_examples(lib, outside):
    (lib / "examples" / "x_simpletest.py").unlink()
    (lib / "examples").rmdir()
    (lib / "examples").symlink_to(outside, target_is_directory=True)


def link_requirements(lib, outside):
    (lib / "requirements.txt").unlink()
    (lib / "requirements.txt").symlink_to(outside / "secret.txt")


def link_pyproject(lib, outside):
    (lib / "pyproject.toml").unlink()
    (lib / "pyproject.toml").symlink_to(outside / "pyproject.toml")


def link_legacy_package_file(lib, outside):
    (lib / "pyproject.toml").unlink()
    (lib / "adafruit_x" / "data.py").symlink_to(outside / "secret.py")


def link_legacy_module(lib, outside):
    (lib / "pyproject.toml").unlink()
    (lib / "adafruit_x" / "__init__.py").unlink()
    (lib / "adafruit_x").rmdir()
    (lib / "adafruit_x.py").symlink_to(outside / "secret.py")


def link_relative(lib, outside):
    (lib / "examples" / "notes.txt").symlink_to(
        os.path.relpath(outside / "secret.txt", lib / "examples")
    )


def link_through_inward_link(lib, outside):
    """An inward link whose target is itself an outward link."""
    (lib / "adafruit_x" / "data.py").symlink_to(outside / "secret.py")
    (lib / "examples" / "copy.py").symlink_to("../adafruit_x/data.py")


OUTWARD_LINKS = [
    link_package_file,
    link_package_directory,
    link_whole_package,
    link_module,
    link_example_file,
    link_example_directory,
    link_examples,
    link_requirements,
    link_pyproject,
    link_legacy_package_file,
    link_legacy_module,
    link_relative,
    link_through_inward_link,
]


@pytest.mark.parametrize("add_link", OUTWARD_LINKS)
def test_outward_symlink_is_rejected(lib, outside, add_link):
    add_link(lib, outside)
    commit_and_tag(lib)
    with pytest.raises(ValueError, match="symlink"):
        build.get_package_info(str(lib), PREFIXES)


@pytest.mark.parametrize(
    "link, target",
    [
        ("examples/config.txt", "../.git/config"),
        ("examples/git", "../.git"),
        ("adafruit_x/head.py", "../.git/HEAD"),
        ("requirements.txt", ".git/config"),
        # On a file system that ignores case, .GIT is .git.
        ("examples/config.txt", "../.GIT/config"),
        ("examples/git", "../.Git"),
        ("examples/all", ".."),
        ("adafruit_x/all", ".."),
    ],
)
def test_symlink_to_git_or_top_directory_is_rejected(lib, link, target):
    commit_and_tag(lib)
    (lib / link).unlink(missing_ok=True)
    (lib / link).symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        build.get_package_info(str(lib), PREFIXES)


def test_examples_symlink_to_top_directory_is_rejected(lib):
    (lib / "examples" / "x_simpletest.py").unlink()
    (lib / "examples").rmdir()
    (lib / "examples").symlink_to(".")
    commit_and_tag(lib)
    with pytest.raises(ValueError, match="symlink"):
        build.get_package_info(str(lib), PREFIXES)


def test_symlink_loop_is_not_read(lib):
    """Python before 3.13 cannot resolve a link to itself, so the library is rejected.

    Later versions resolve it to a path inside the library, and it is not a file to read.
    """
    (lib / "examples" / "loop.txt").symlink_to("loop.txt")
    commit_and_tag(lib)
    try:
        info = build.get_package_info(str(lib), PREFIXES)
    except ValueError as e:
        assert "symlink" in str(e)
    else:
        assert [path.name for path in info["example_files"]] == ["x_simpletest.py"]


def test_dangling_inward_symlink_is_accepted(lib):
    (lib / "examples" / "missing.txt").symlink_to("../adafruit_x/missing.txt")
    commit_and_tag(lib)
    build.get_package_info(str(lib), PREFIXES)


def test_library_without_symlinks_is_accepted(lib):
    commit_and_tag(lib)
    info = build.get_package_info(str(lib), PREFIXES)
    assert info["module_name"] == "adafruit_x"
    assert [path.name for path in info["package_files"]] == ["__init__.py"]
    assert [path.name for path in info["example_files"]] == ["x_simpletest.py"]


def test_inward_symlinks_are_accepted(lib):
    (lib / "adafruit_x" / "sub").mkdir()
    (lib / "adafruit_x" / "sub" / "real.py").write_text("\n")
    (lib / "adafruit_x" / "alias").symlink_to("sub")
    (lib / "examples" / "real.py").symlink_to("../adafruit_x/sub/real.py")
    commit_and_tag(lib)
    info = build.get_package_info(str(lib), PREFIXES)
    # Whether files under the linked directory "alias" are listed depends on the Python version.
    assert {path.name for path in info["example_files"]} == {"x_simpletest.py", "real.py"}


@pytest.mark.parametrize(
    "setuptools_table",
    [
        'packages = [".."]',
        'packages = ["../outside"]',
        'packages = ["adafruit_x/../../outside"]',
        'packages = ["/etc"]',
        'packages = ["adafruit_x.sub"]',
        'packages = [""]',
        "packages = [1]",
        'packages = "adafruit_x"',
        "packages = {find = {}}",
        'py-modules = ["../outside/secret"]',
        'py-modules = ["/etc/passwd"]',
        'py-modules = "adafruit_x"',
    ],
)
def test_bad_pyproject_name_is_rejected(lib, setuptools_table):
    (lib / "pyproject.toml").write_text(f"[tool.setuptools]\n{setuptools_table}\n")
    commit_and_tag(lib)
    with pytest.raises(ValueError, match="pyproject.toml"):
        build.get_package_info(str(lib), PREFIXES)


# End-to-end tests. They run the bundle build command on a small bundle and
# then search everything it wrote. They would catch a new place that reads a
# library file without the checks above.


def build_bundle(tmp_path, monkeypatch):
    """Build the bundle in tmp_path / "bundle". Return the result and the output directory."""
    bundle = tmp_path / "bundle"
    commit_and_tag(bundle)
    output = tmp_path / "output"
    monkeypatch.chdir(bundle)
    result = CliRunner().invoke(
        build_bundles.build_bundles,
        [
            "--filename_prefix=test-bundle",
            f"--output_directory={output}",
            "--library_location=libraries",
            "--library_depth=2",
            # Skip "mpy", which would download mpy-cross.
            "--only=py",
            "--only=example",
            "--only=json",
        ],
    )
    return result, output


def output_contents(output):
    """Return the contents of every file under `output`, including zip members."""
    contents = []
    for path in pathlib.Path(output).rglob("*"):
        if not path.is_file():
            continue
        contents.append(path.read_bytes())
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as bundle_zip:
                contents.extend(bundle_zip.read(name) for name in bundle_zip.namelist())
    return contents


def test_bundle_build_publishes_library_files(tmp_path, monkeypatch, lib):
    """Show that output_contents() finds file contents, so the canary tests mean something."""
    commit_and_tag(lib)
    result, output = build_bundle(tmp_path, monkeypatch)
    assert result.exit_code == 0, result.output
    assert any(MARKER.encode() in content for content in output_contents(output))


@pytest.mark.parametrize("add_link", OUTWARD_LINKS)
def test_bundle_build_does_not_publish_outside_files(tmp_path, monkeypatch, lib, outside, add_link):
    add_link(lib, outside)
    commit_and_tag(lib)
    result, output = build_bundle(tmp_path, monkeypatch)
    assert result.exit_code != 0
    assert not any(CANARY.encode() in content for content in output_contents(output))
    assert CANARY not in result.output


def test_bundle_build_does_not_publish_git_config(tmp_path, monkeypatch, lib):
    commit_and_tag(lib)
    git(lib, "config", "test.canary", CANARY)
    (lib / "examples" / "config.txt").symlink_to("../.git/config")
    result, output = build_bundle(tmp_path, monkeypatch)
    assert result.exit_code != 0
    assert not any(CANARY.encode() in content for content in output_contents(output))
    assert CANARY not in result.output


def test_bundle_build_checks_all_libraries_first(tmp_path, monkeypatch, lib, outside):
    """A rejected library stops the build before any bundle is written."""
    commit_and_tag(lib)
    # os.listdir() order is arbitrary, so put a bad library on each side of the good one.
    for name in ("a", "z"):
        bad_lib = lib.parent / name
        make_library(bad_lib)
        link_example_file(bad_lib, outside)
        commit_and_tag(bad_lib)
    result, output = build_bundle(tmp_path, monkeypatch)
    assert result.exit_code != 0
    assert isinstance(result.exception, ValueError)
    assert not list(output.rglob("*.zip"))
    assert not list(output.rglob("*.json"))
