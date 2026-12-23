"""Builds the headset app: python scripts/build-app.py [--sdk <Android SDK>] [--loader out/loader] [--out out/app]

Needs the loader that build-loader.ps1 made, a JDK (11 or newer), and an Android SDK with build-tools 30 or newer and an
android.jar of API 30 or newer. No Gradle and nothing is downloaded. build-tools older than 34 can't read what a JDK of 21
or newer makes: pass Google's r8.jar with --r8 then (h3loader/online.py has the address and SHA-256 of a good one). The key that signs the app is made the first time and
kept in <home>/.h3loader. Keep a copy: only an app signed with the same key can update an installed one.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
from h3loader import __version__  # noqa: E402


def newest(folder: Path, need: str) -> Path:
    found = [d for d in folder.glob("*") if (d / need).is_file()]
    if not found:
        sys.exit(f"No {need} in {folder}. Install it with Android's SDK manager, or pass --sdk.")
    return max(found, key=lambda d: [int(n) for n in d.name.replace("android-", "").split(".") if n.isdigit()])


def run(*args) -> None:
    subprocess.run([str(a) for a in args], check=True)


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--sdk", type=Path, default=os.environ.get("ANDROID_HOME"))
    a.add_argument("--loader", type=Path, default=ROOT / "out" / "loader")
    a.add_argument("--out", type=Path, default=ROOT / "out" / "app")
    a.add_argument("--key", type=Path, default=Path.home() / ".h3loader" / "app-signing.p12")
    a.add_argument("--r8", type=Path, help="a newer r8.jar than the one in build-tools")
    args = a.parse_args()
    if not args.sdk:
        sys.exit("Pass the Android SDK's folder with --sdk, or set ANDROID_HOME.")
    if not (args.loader / "lib" / "libfusion.so").is_file():
        sys.exit(f"No loader in {args.loader}. Run scripts\\build-loader.ps1 first.")
    exe = ".exe" if os.name == "nt" else ""
    tools = newest(args.sdk / "build-tools", f"aapt2{exe}")
    android = newest(args.sdk / "platforms", "android.jar") / "android.jar"
    src = ROOT / "android"
    args.out.mkdir(parents=True, exist_ok=True)
    folder = tempfile.TemporaryDirectory(prefix="h3app")
    work = Path(folder.name)
    for d in ("classes", "dex", "assets/loader/lib"):
        (work / d).mkdir(parents=True)
    shutil.copy(ROOT / "h3loader" / "games.json", work / "assets")
    for name in ("BepInEx-arm64.zip", "dotnet-arm64.zip"):
        shutil.copy(args.loader / name, work / "assets/loader")
    for lib in (args.loader / "lib").glob("*.so"):
        shutil.copy(lib, work / "assets/loader/lib")
    notices = work / "assets/licenses"
    shutil.copytree(ROOT / "licenses", notices)
    for name in ("LICENSE", "THIRD-PARTY.md"):
        shutil.copy(ROOT / name, notices)

    code = sum(int(n) * f for n, f in zip(__version__.split("."), (10000, 100, 1)))
    run(tools / f"aapt2{exe}", "compile", "--dir", src / "res", "-o", work / "res.zip")
    run(tools / f"aapt2{exe}", "link", "-o", work / "app.apk", "-I", android, "--manifest", src / "AndroidManifest.xml",
        "-A", work / "assets", "--min-sdk-version", 29, "--target-sdk-version", 32, "--version-code", code, "--version-name",
        __version__, "--java", work / "gen", work / "res.zip")
    java = [*(src / "src").rglob("*.java")]
    run("javac", "-source", "8", "-target", "8", "-Xlint:-options", "-encoding", "utf-8", "-bootclasspath", android, "-cp",
        tools / "core-lambda-stubs.jar", "-d", work / "classes", *java)
    with zipfile.ZipFile(work / "classes.jar", "w") as z:
        for c in sorted((work / "classes").rglob("*.class")):
            z.write(c, c.relative_to(work / "classes").as_posix())
    run("java", "-cp", args.r8 or tools / "lib/d8.jar", "com.android.tools.r8.D8", "--release", "--min-api", 29, "--lib", android, "--output",
        work / "dex", work / "classes.jar")
    # written anew: aapt2's file headers don't match its index, which zipalign warns about
    with zipfile.ZipFile(work / "app.apk") as old, zipfile.ZipFile(work / "clean.apk", "w") as z:
        entries = {i.filename: (i.compress_type, old.read(i)) for i in old.infolist()}
        entries["classes.dex"] = (zipfile.ZIP_DEFLATED, (work / "dex/classes.dex").read_bytes())
        for name, (kind, data) in entries.items():
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.compress_type = kind
            z.writestr(info, data)
    run(tools / f"zipalign{exe}", "-f", "-p", 4, work / "clean.apk", work / "aligned.apk")

    secret = args.key.with_suffix(".txt")
    if not args.key.is_file():
        args.key.parent.mkdir(parents=True, exist_ok=True)
        secret.write_text(secrets.token_urlsafe(24))
        run("keytool", "-genkeypair", "-keystore", args.key, "-storetype", "PKCS12", "-storepass:file", secret, "-alias", "app",
            "-keyalg", "RSA", "-keysize", 3072, "-validity", 14600, "-dname", "CN=STALKER H3Loader")
        print(f"Made a new signing key: {args.key} (its password is next to it). Keep a copy, and never publish it.")
    out = args.out / f"H3Loader-{__version__}.apk"
    signer = ["java", "-jar", tools / "lib/apksigner.jar"]
    run(*signer, "sign", "--ks", args.key, "--ks-pass", f"file:{secret}", "--out", out, work / "aligned.apk")
    run(*signer, "verify", "--min-sdk-version", 29, out)
    for extra in args.out.glob("*.idsig"):
        extra.unlink()
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    Path(f"{out}.sha256").write_text(f"{digest}  {out.name}\n", "utf-8", newline="\n")
    folder.cleanup()
    print(f"{out} ({out.stat().st_size:,} bytes)\nSHA-256 {digest}")


if __name__ == "__main__":
    main()
