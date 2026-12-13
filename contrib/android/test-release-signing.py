#!/usr/bin/env python3
"""Contract test: a tag builds a *signed* APK, a branch build stays debug.

Background
----------
The first electrum release (v4.0.4-e1) shipped
``ElektronElectrum-4.0.4-arm64-v8a-debug.apk``, signed with the public debug
keystore that is checked into ``contrib/android/android_debug.keystore``
(certificate ``4aa1d5fd...8470``). It installs, but it is not the project's
release key (``5b06161d...d902``) and anybody can sign with it.

The CI built ``build.sh qml <arch> debug`` unconditionally, so no tag could
ever produce a product APK. This test pins the three places that have to agree:

  1. ``builds.yml`` builds ``release`` on a tag and ``debug`` elsewhere, and
     checks the certificate before uploading.
  2. ``build.sh`` mounts the keystore for ``release`` and refuses to start
     without one.
  3. ``make_apk.sh`` takes the alias from the environment instead of hardcoding
     upstream's ``electrum`` alias (this fork signs as ``elektron-release``).
"""

import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "builds.yml"
BUILD_SH = ROOT / "contrib" / "android" / "build.sh"
MAKE_APK = ROOT / "contrib" / "android" / "make_apk.sh"

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))


def code_only(text):
    """Drop comment lines so an explanatory comment cannot satisfy a check."""
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def step_by_name(steps, name):
    for step in steps:
        if step.get("name") == name:
            return step
    return None


def main():
    for path in (WORKFLOW, BUILD_SH, MAKE_APK):
        check(f"{path.name} exists", path.exists(), str(path))
    if not all(ok for _, ok, _ in results):
        return report()

    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = doc["jobs"]["android"]["steps"]
    names = [s.get("name") for s in steps]

    release_step = step_by_name(steps, "Build APK (release, signed)")
    debug_step = step_by_name(steps, "Build APK (debug)")
    signing_step = step_by_name(steps, "Prepare signing")
    cert_step = step_by_name(steps, "Check the signing certificate")

    check("android job has a release build step", release_step is not None, ", ".join(names))
    check("android job still has the debug build step", debug_step is not None)

    tag_cond = "startsWith(github.ref, 'refs/tags/v')"
    if release_step:
        check(
            "the release build runs on a tag",
            tag_cond in (release_step.get("if") or ""),
            release_step.get("if"),
        )
        run = release_step.get("run") or ""
        check(
            "the release build asks build.sh for release mode",
            "release" in run and "debug" not in run.split("build.sh")[-1],
            run.strip().splitlines()[-1] if run.strip() else "",
        )
        check(
            "the release build passes the keystore password",
            "ELEKTRON_KEYSTORE_PASSWORD" in run,
            "p4a exits 1 when the password is empty",
        )
    if debug_step:
        check(
            "the debug build is skipped on a tag",
            tag_cond in (debug_step.get("if") or "")
            and "!" in (debug_step.get("if") or ""),
            debug_step.get("if"),
        )

    if signing_step:
        env = signing_step.get("env") or {}
        for secret in (
            "ELEKTRON_KEYSTORE_BASE64",
            "ELEKTRON_KEYSTORE_PASSWORD",
            "ELEKTRON_KEY_ALIAS",
        ):
            check(
                f"prepare signing reads {secret}",
                secret in (env.get(secret) or env.get("KEYSTORE_BASE64") or "")
                or secret in str(signing_step),
                str(env),
            )
        run = signing_step.get("run") or ""
        check(
            "prepare signing writes the keystore where build.sh mounts it",
            "$HOME/.keystore" in run,
            "build.sh mounts $HOME/.keystore as ~/.keystore in the container",
        )
        check(
            "prepare signing exports the alias for make_apk.sh",
            "P4A_RELEASE_KEYALIAS" in run,
        )
        check(
            "a tag without secrets fails instead of shipping a debug APK",
            "::error::" in run and "exit 1" in run,
        )

    if cert_step:
        run = cert_step.get("run") or ""
        check(
            "the certificate is checked before upload",
            "apksigner" in run and "ELEKTRON_RELEASE_CERT_SHA256" in str(cert_step.get("env")),
        )
        # apksigner only exists inside the builder image: the runner has no
        # ANDROID_HOME and no /usr/local/lib/android/sdk, so looking there
        # fails with "apksigner not found" right after a successful signed
        # build. The tool has to be reached through the image that made it.
        check(
            "the certificate check finds apksigner in the builder image",
            "electrum-android-builder-img" in run,
            "the runner has no ANDROID_HOME; apksigner lives at "
            "/opt/android/android-sdk inside the builder image",
        )
        check(
            "the certificate check does not probe the host SDK",
            "${ANDROID_HOME:-" not in run,
            "that path does not exist on the runner",
        )
        check(
            "a wrong certificate fails the job",
            "::error::" in run and "exit 1" in run,
        )
        check(
            "an unsigned APK fails the job",
            "No signing certificate" in run,
        )

    # The release build has to come before the upload, or the artifact is the
    # debug APK even when the release step ran.
    order = ["Build APK (debug)", "Build APK (release, signed)",
             "Check the signing certificate", "Upload Android APK"]
    positions = [names.index(n) for n in order if n in names]
    check(
        "the certificate check runs before the upload",
        positions == sorted(positions),
        str(positions),
    )

    build_sh = code_only(BUILD_SH.read_text(encoding="utf-8"))
    check(
        "build.sh mounts a keystore for release mode",
        "P4A_RELEASE_KEYSTORE" in build_sh,
        "hardcoding $HOME/.keystore breaks a CI runner that keeps it elsewhere",
    )
    check(
        "build.sh refuses release mode without a keystore",
        "needs a keystore" in build_sh,
    )
    # `docker run` starts from the image's environment, not the host's. The
    # alias was exported on the host, so make_apk.sh inside the container fell
    # back to its default "electrum" and the signing step died with
    # "No key with alias 'electrum' found in keystore" - after a 40 minute
    # build. Only a -e flag carries it across.
    check(
        "build.sh passes the alias into the container",
        "-e P4A_RELEASE_KEYALIAS" in build_sh,
        "a host-side export is invisible to `docker run`; pass it with -e",
    )

    make_apk = code_only(MAKE_APK.read_text(encoding="utf-8"))
    check(
        "make_apk.sh takes the alias from the environment",
        "P4A_RELEASE_KEYALIAS:-" in make_apk,
        "upstream's alias is 'electrum', this fork signs as 'elektron-release'",
    )
    check(
        "make_apk.sh does not hardcode upstream's alias",
        'P4A_RELEASE_KEYALIAS=electrum' not in make_apk,
    )

    # The release job assembles every platform's artifact into one directory
    # and checksums it. `sha256sum ./*` dies on the first directory it meets,
    # and the Android tarball job leaves one behind - so v4.0.4-e4 had five
    # green builds and no release.
    release_steps = doc["jobs"]["release"]["steps"]
    checksum_step = step_by_name(release_steps, "Checksums")
    if checksum_step is None:
        check("the release job writes a checksum file", False, "no Checksums step")
    else:
        run = code_only(checksum_step.get("run") or "")
        check(
            "the checksum step does not glob blindly",
            'sha256sum ./*' not in run,
            "`./*` includes directories; the artifact set contains one",
        )
        check(
            "the checksum step selects regular files",
            "-type f" in run,
        )
        check(
            "the checksum step refuses an empty asset set",
            "no release assets to checksum" in run,
            "an empty SHA256SUMS.txt looks verifiable and verifies nothing",
        )
        check(
            "the checksum file is proven to cover every asset",
            "does not cover every asset" in run,
        )

    return report()


def report():
    failures = 0
    for name, ok, detail in results:
        mark = "ok  " if ok else "FAIL"
        if not ok:
            failures += 1
        line = f"[{mark}] {name}"
        if detail and not ok:
            line += f"  ({detail})"
        print(line)
    print(f"\n{len(results) - failures}/{len(results)} checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
