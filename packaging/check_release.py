"""Read-only checks for pull request titles and Origo's next stable release."""
import argparse
import re
import subprocess
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TITLE = re.compile(
    r"(?P<kind>feat|fix|perf|docs|refactor|test|ci|build|chore|style|revert)"
    r"(?:\([a-z0-9][a-z0-9_.-]*\))?(?P<breaking>!)?: \S.*"
)


def version(text):
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", text):
        raise ValueError("Use a stable major.minor.patch version without leading zeroes.")
    return tuple(map(int, text.split(".")))


def next_version(current, messages):
    major, minor, patch = version(current)
    result = None
    for message in messages:
        subject, _, body = message.partition("\n")
        match = TITLE.fullmatch(subject)
        if (match and match["breaking"]) or re.search(r"^BREAKING[ -]CHANGE: \S", body, re.M):
            return f"{major + 1}.0.0"
        if match and match["kind"] == "feat":
            result = f"{major}.{minor + 1}.0"
        elif match and match["kind"] in ("fix", "perf", "revert") and not result:
            result = f"{major}.{minor}.{patch + 1}"
    return result


def check_changelog(text, candidate):
    headers = re.findall(rf"^## \[{re.escape(candidate)}\] - ([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})$", text, re.M)
    if len(headers) != 1:
        raise ValueError(f"Add one dated ## [{candidate}] - YYYY-MM-DD section to CHANGELOG.md.")
    date.fromisoformat(headers[0])
    repo = "https://github.com/owenlol12/origo"
    for link in (f"[Unreleased]: {repo}/compare/v{candidate}...HEAD", f"[{candidate}]: {repo}/releases/tag/v{candidate}"):
        if link not in text.splitlines():
            raise ValueError(f"Update the link in CHANGELOG.md to {link}")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def check_release(candidate):
    source = (ROOT / "origo/__init__.py").read_text()
    current = re.search(r'^__version__ = "([^"]+)"$', source, re.M)[1]
    major, minor, patch = version(current)
    if f'/refs/tags/v{current}.tar.gz"' not in (ROOT / "Formula/origo.rb").read_text():
        raise ValueError("The Homebrew formula and app disagree on the current version.")
    tag = f"v{current}"
    if git("rev-parse", "--is-shallow-repository") == "true" or tag not in git("tag", "--merged", "HEAD").splitlines():
        raise ValueError(f"Fetch full history and tags through {tag} first.")
    messages = git("log", "-z", "--format=%B", f"refs/tags/{tag}..HEAD").split("\0")
    proposed = next_version(current, messages)
    if candidate is None:
        print(f"Next stable version is {proposed}." if proposed else "No release indicated by the commits.")
        return
    allowed = {(major + 1, 0, 0), (major, minor + 1, 0), (major, minor, patch + 1)}
    if version(candidate) not in allowed or git("tag", "--list", f"v{candidate}"):
        raise ValueError(f"Choose an unused major, minor or patch increment from {current}.")
    if proposed and version(candidate) < version(proposed):
        raise ValueError(f"The commits since {tag} require at least {proposed}.")
    check_changelog((ROOT / "CHANGELOG.md").read_text(), candidate)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--title", help="check a proposed squash commit title")
    options.add_argument("--release", help="validate a stable version and changelog before publishing")
    args = parser.parse_args()
    if args.title is not None:
        if not TITLE.fullmatch(args.title):
            parser.error("Follow CONTRIBUTING.md, for example 'fix(zip): keep empty folders'.")
        return
    try:
        check_release(args.release)
    except (ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
