"""Libraries with known security holes, from the public list osv.dev."""

import concurrent.futures
import functools
import json
import os
import re
import tempfile
import tomllib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import yaml
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from .core import CheckError, Problem, run

SERVICE = "https://api.osv.dev/v1"
LIST = "bundled-libraries.yml"
BUNDLED = f".github/{LIST}"
SERIOUS = ("MALICIOUS", "CRITICAL", "HIGH", "MODERATE")

REQUIREMENTS = ("requirements*.txt", "requirements/*.txt", "**/requirements/*.txt", "**/requirements/*.in")
# Files with the tools of developers, tests and these checks: their holes never reach a user of the platform.
FOR_DEVELOPERS = re.compile(r"^\.github/|(test|quality|dev|doc)[\w-]*\.(in|txt)$")


@dataclass(frozen=True)
class Use:
    """Where the repository asks for a library, and whether people who use the platform get it."""

    file: str
    line: int = 1
    for_developers: bool = False


def libraries(repo):
    """Everything the repository asks for: Python and Node packages, and files copied into it."""
    used = {}
    for library, use in _all(repo):
        if library not in used or used[library].for_developers:
            used[library] = use
    for library, found in _ask(list(used)).items():
        _, name, version = library
        use = used[library]
        for hole in found:
            text = f"{name} {version}: {hole['summary']} ({hole['name']}, {hole['severity'].lower()})."
            fixed = f"Use {name} {hole['fixed']} or newer." if hole["fixed"] else "There is no safe version yet."
            # A package made to do harm is as bad in a tool as in the product.
            harmless = hole["severity"] not in SERIOUS or (use.for_developers and hole["severity"] != "MALICIOUS")
            yield Problem(use.file, use.line, "known-hole", text, fixed, key=f"{name} {hole['name']}", hint=harmless)


def _all(repo):
    for path in repo.files(*REQUIREMENTS):
        yield from _python(repo, path)
    for path in repo.files("pyproject.toml"):
        yield from _project(repo, path)
    for path in repo.files("package-lock.json"):
        yield from _node(repo, path)
    for entry in copied_ones(repo):
        yield ("npm", entry["name"], str(entry["version"])), Use(entry["path"])


def copied(repo):
    """The list of the libraries copied into the repository tells the truth."""
    for entry in copied_ones(repo):
        path, version = entry["path"], str(entry["version"])
        if not (repo.root / path).is_file():
            text = f"{entry['name']}: {path} does not exist."
        elif version not in repo.read(path):
            text = f"{entry['name']}: {path} is not version {version}."
        else:
            continue
        yield Problem(BUNDLED, 1, "list-of-libraries", text, "Write the version the file names.", key=path)


def versions(repo):
    """Requirements that accept versions nobody has looked at. What the platform itself brings has a fixed version."""
    platform = _platform_versions()
    for path in repo.files(*REQUIREMENTS):
        for number, requirement in _requirements(repo.read(path)):
            if path.endswith("constraints.txt") or FOR_DEVELOPERS.search(path) or requirement.url:
                continue
            if canonicalize_name(requirement.name) in platform:
                continue
            if not any(rule.operator in ("==", "===", "~=", "<", "<=") for rule in requirement.specifier):
                text = f"{requirement.name}: any newer version is installed without anyone looking at it."
                fix = f"Write {requirement.name}==<version>, or at least a limit such as <2."
                yield Problem(path, number, "version-not-fixed", text, fix, key=requirement.name)


def _requirements(source):
    for number, line in enumerate(source.splitlines(), 1):
        text = re.sub(r"\s+#.*$", "", line).strip().removesuffix("\\").strip()
        if text and not text.startswith(("#", "-")):
            try:
                yield number, Requirement(text)
            except InvalidRequirement:
                continue


def _python(repo, path):
    """The versions a server would install today, with everything these libraries bring along."""
    asked = {canonicalize_name(found.name): line for line, found in _requirements(repo.read(path))}
    if not asked or path.endswith("constraints.txt"):
        return
    yield from _resolved(repo, repo.root / path, path, asked)


def _project(repo, path):
    project = tomllib.loads(repo.read(path)).get("project", {})
    needed = project.get("dependencies", [])
    if not needed:
        return
    source = repo.read(path)
    asked = {canonicalize_name(Requirement(text).name): source[: source.index(text)].count("\n") + 1 for text in needed}
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "needed.in"
        file.write_text("\n".join(needed), encoding="utf-8")
        yield from _resolved(repo, file, path, asked)


def _resolved(repo, file, path, asked):
    options = ["--quiet", "--no-header", "--no-annotate", "--python-version", "3.12"]
    chosen = {canonicalize_name(found.name) for _, found in _requirements(file.read_text()) if found.specifier}
    fixed = {name: version for name, version in _platform_versions().items() if name not in chosen}
    with tempfile.TemporaryDirectory() as folder:
        limits = Path(folder) / "platform.txt"
        limits.write_text("\n".join(f"{name}=={version}" for name, version in fixed.items()), encoding="utf-8")
        try:
            answer = run(["uv", "pip", "compile", *options, "--constraint", limits, file], cwd=repo.root)
        except CheckError:  # it does not fit together with the platform's versions: look at the newest ones
            answer = run(["uv", "pip", "compile", *options, file], cwd=repo.root)
    for _, found in _requirements(answer):
        name = canonicalize_name(found.name)
        version = next((rule.version for rule in found.specifier), None)
        if version:
            yield ("PyPI", name, version), Use(path, asked.get(name, 1), bool(FOR_DEVELOPERS.search(path)))


@functools.lru_cache(maxsize=1)
def _platform_versions():
    """The versions the platform installs."""
    file = Path(os.environ.get("PLATFORM", "")) / "requirements" / "edx" / "base.txt"
    if not file.is_file():
        return {}
    rows = _requirements(file.read_text(encoding="utf-8"))
    return {canonicalize_name(found.name): next(iter(found.specifier)).version for _, found in rows if found.specifier}


def _node(repo, path):
    lock = json.loads(repo.read(path))
    for place, package in lock.get("packages", {}).items():
        if "node_modules/" in place and "version" in package and not package.get("link"):
            name = package.get("name") or place.rsplit("node_modules/", 1)[1]
            for_developers = bool(package.get("dev") or package.get("devOptional"))
            yield ("npm", name, package["version"]), Use(path, 1, for_developers)


def copied_ones(repo):
    """
    Libraries copied into the repository, listed by hand. The version before the pull request had those too that are
    only listed now.
    """
    file = repo.root / BUNDLED
    own = (yaml.safe_load(file.read_text(encoding="utf-8")) if file.exists() else None) or []
    paths = {entry["path"] for entry in own}
    listed = repo.settings.file(LIST) or []
    late = [one for one in listed if one["path"] not in paths and (repo.root / one["path"]).is_file()]
    return [entry for entry in own + late if entry.get("version")]


def _ask(used):
    """The known holes of each library."""
    ids = {}
    for start in range(0, len(used), 500):
        part = used[start : start + 500]
        queries = [
            {"package": {"ecosystem": system, "name": name}, "version": version} for system, name, version in part
        ]
        answers = _call("/querybatch", {"queries": queries})["results"]
        for library, answer in zip(part, answers):
            if answer.get("vulns"):
                ids[library] = [hole["id"] for hole in answer["vulns"]]
    names = sorted({name for found in ids.values() for name in found})
    with concurrent.futures.ThreadPoolExecutor(12) as pool:
        details = dict(zip(names, pool.map(lambda name: _call(f"/vulns/{name}"), names)))
    return {library: _merge(library, [details[name] for name in names]) for library, names in ids.items()}


def _merge(library, holes):
    """One entry per hole: the list often has the same one under two names."""
    known, merged = set(), []
    for hole in sorted(holes, key=lambda found: not found["id"].startswith("GHSA")):
        names = {hole["id"], *hole.get("aliases", [])}
        if names & known or hole.get("withdrawn"):
            continue
        known |= names
        merged.append(
            {
                "name": next((name for name in sorted(names) if name.startswith("CVE")), hole["id"]),
                "summary": (hole.get("summary") or hole.get("details", "")).split("\n")[0][:140].rstrip("."),
                "severity": _severity(hole),
                "fixed": _fixed(hole, library),
            }
        )
    return merged


def _severity(hole):
    if hole["id"].startswith("MAL-"):
        return "MALICIOUS"
    return hole.get("database_specific", {}).get("severity") or "UNKNOWN"


def _fixed(hole, library):
    """The lowest safe version above the one in use."""
    system, name, version = library
    found = []
    for affected in hole.get("affected", []):
        package = affected.get("package", {})
        if package.get("ecosystem") == system and package.get("name", "").lower() == name.lower():
            for span in affected.get("ranges", []):
                found += [event["fixed"] for event in span.get("events", []) if "fixed" in event]
    newer = [text for text in found if _number(text) > _number(version)]
    return min(newer, key=_number) if newer else ""


def _number(version):
    return tuple(int(part) for part in re.findall(r"\d+", version)[:4])


def _call(path, question=None):
    data = json.dumps(question).encode() if question else None
    request = urllib.request.Request(SERVICE + path, data=data, headers={"Content-Type": "application/json"})
    for attempt in (1, 2, 3):
        try:
            with urllib.request.urlopen(request, timeout=40) as answer:
                return json.load(answer)
        except OSError as error:
            if attempt == 3:
                raise CheckError(f"osv.dev did not answer: {error}") from error
    return {}
