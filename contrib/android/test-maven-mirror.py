#!/usr/bin/env python3
"""Regression test for the Maven Central rate limit in the Android build.

`make_barcode_scanner.sh` clones three third-party Android projects and builds
their AARs with Gradle. Their build files name `mavenCentral()`, and a shared CI
runner gets HTTP 429 from repo.maven.apache.org. Gradle reports that as an
unresolved dependency, which reads like a broken build file:

    Could not resolve org.jetbrains.kotlin:kotlin-gradle-plugin
    > Could not GET 'https://repo.maven.apache.org/maven2/...' 429

Two things have to hold, and both were broken once already:

1. A retry loop alone is not enough. Measured on run 48847557686 (2026-12-11):
   three attempts, every one failed on a burst of 429s for protobuf-java,
   dagger, slf4j, asm, jdom2 and others. The limit is bound to the runner's IP,
   so waiting does not help — the run needs a different host.
2. The mirror may only take effect when the environment asks for it. Rewriting
   `mavenCentral()` unconditionally changes the cache identity of every
   artifact and breaks `--offline`; that was measured in the mobile
   repositories, where a fixed rewrite failed with "No cached version available
   for offline mode".

Run with:  python3 -I contrib/android/test-maven-mirror.py
"""

import pathlib
import sys

BASE = pathlib.Path(__file__).resolve().parent.parent.parent
SCRIPT = BASE / "contrib" / "android" / "make_barcode_scanner.sh"
INIT = BASE / "contrib" / "android" / "maven-mirror.init.gradle"

failures = []


def check(name, condition, detail=""):
    if condition:
        print(f"ok   {name}")
    else:
        print(f"FAIL {name}{': ' + detail if detail else ''}")
        failures.append(name)


def strip_comments(text):
    """Drop whole-line # comments so a rule is checked against code, not prose."""
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def main():
    missing = [p.name for p in (SCRIPT, INIT) if not p.exists()]
    if missing:
        print(f"FAIL missing files: {', '.join(missing)}", file=sys.stderr)
        return 1

    script = strip_comments(SCRIPT.read_text(encoding="utf-8"))
    init = INIT.read_text(encoding="utf-8")

    # 1. The script must point the run at a mirror. Without this the retry loop
    #    is the only defence, and that was measured to fail.
    check(
        "the script sets a Maven Central mirror",
        "ELEKTRON_MAVEN_CENTRAL_MIRROR" in script,
        "a retry alone does not survive an IP-bound limit",
    )
    check(
        "the mirror is opt-out, not hardcoded",
        '${ELEKTRON_MAVEN_CENTRAL_MIRROR-' in script,
        "a caller must be able to point the run at another host",
    )

    # 2. Every Gradle call must carry the init script, or one of the three
    #    cloned projects resolves against the rate-limited host again.
    gradle_calls = [
        line for line in script.splitlines()
        if "./gradlew" in line and "--init-script" not in line
    ]
    check(
        "every gradlew call uses the init script",
        not gradle_calls,
        f"{len(gradle_calls)} call(s) without it: " + "; ".join(
            line.strip()[:70] for line in gradle_calls[:3]
        ),
    )
    check(
        "the retry helper is still a retry",
        "for attempt in" in script and "sleep" in script,
        "the mirror does not make a transient error permanent",
    )

    # 3. The init script must cover plugin resolution as well as dependencies:
    #    `kotlin-gradle-plugin` is resolved by pluginManagement, before any
    #    project exists.
    check(
        "the init script rewrites plugin repositories",
        "pluginManagement" in init,
        "kotlin-gradle-plugin is resolved there, before the first project",
    )
    check(
        "the init script rewrites dependency repositories",
        "dependencyResolutionManagement" in init and "project.repositories" in init,
        "the cloned projects declare repositories in both places",
    )
    check(
        "the init script knows both Central host names",
        "repo.maven.apache.org" in init and "repo1.maven.org" in init,
        "older build files still use the repo1 name",
    )
    check(
        "the init script does nothing without the variable",
        "if (mirror)" in init,
        "an unconditional rewrite breaks --offline (measured in the app repos)",
    )

    if failures:
        print(f"{len(failures)} check(s) failed", file=sys.stderr)
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
