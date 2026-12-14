"""Pinned external toolchain: one manifest, read by the code and the release gate.

The manifest (toolchain/manifest.json at the repository root) holds the
host-independent pins (versions, revisions) and, per host, the local path of
each tool.  Nothing else in the repository names a host path.

Overrides, most specific first:

* PLAIN2METTA_TOOL_<NAME>=<path>      one tool (e.g. PLAIN2METTA_TOOL_Z3);
* PLAIN2METTA_TOOLCHAIN_HOST=<name>   which host profile to use
  (default: this machine's hostname);
* PLAIN2METTA_TOOLCHAIN=<file>        a different manifest file.

"python -m specatom_hs.toolchain check" verifies every tool (presence and
pinned version) and prints one line per tool; it exits non-zero and names the
missing or mismatched tool otherwise.  "prepare-lean" links the kernel package
to the pinned mathlib so a fresh clone builds from the pre-built cache.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = REPO_ROOT / "toolchain" / "manifest.json"
LEAN_PACKAGE = REPO_ROOT / "lean" / "Plain2MeTTaSemanticKernel"
SCHEMA = "plain2metta-toolchain/v1"
TOOLS = ("lean", "mathlib", "java", "tla2tools", "z3", "hypothesis_python", "metta")


class ToolchainError(RuntimeError):
    """A pinned tool is missing, misconfigured, or not at its pinned version."""

    def __init__(self, message: str, tool: str | None = None):
        super().__init__(message)
        self.tool = tool


def require_file(name: str, path: str | Path | None) -> Path:
    """The tool's path if it names an existing regular file; else a ToolchainError naming the tool."""
    if not path:
        raise ToolchainError(f"tool {name}: no executable configured", tool=name)
    candidate = Path(path)
    if not candidate.is_file():
        raise ToolchainError(f"tool {name}: executable not found at {candidate}", tool=name)
    return candidate


def manifest_path() -> Path:
    override = os.environ.get("PLAIN2METTA_TOOLCHAIN")
    return Path(override).expanduser() if override else DEFAULT_MANIFEST


def load_manifest(path: str | Path | None = None) -> dict[str, Any]:
    path = Path(path) if path is not None else manifest_path()
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ToolchainError(f"toolchain manifest not found: {path}") from None
    except json.JSONDecodeError as error:
        raise ToolchainError(f"toolchain manifest is not valid JSON: {path}: {error}") from None
    if value.get("schema") != SCHEMA:
        raise ToolchainError(f"toolchain manifest {path} has schema {value.get('schema')!r}, expected {SCHEMA!r}")
    missing = [name for name in TOOLS if name not in value.get("pins", {})]
    if missing:
        raise ToolchainError(f"toolchain manifest {path} has no pin for: {', '.join(missing)}")
    return value


def host_name() -> str:
    return os.environ.get("PLAIN2METTA_TOOLCHAIN_HOST") or socket.gethostname()


def _resolve(raw: str, base: Path) -> Path | None:
    """A bare command name is looked up on PATH; other relative paths are
    relative to the manifest file."""
    if "/" not in raw:
        found = shutil.which(raw)
        return Path(found) if found else None
    path = Path(os.path.expanduser(raw))
    return path if path.is_absolute() else (base / path)


def raw_value(name: str) -> str | None:
    """The tool's value as written (env override, else this host's profile)."""
    profile = load_manifest().get("hosts", {}).get(host_name(), {})
    return os.environ.get("PLAIN2METTA_TOOL_" + name.upper()) or profile.get(name)


def configured_paths(manifest: Mapping[str, Any] | None = None) -> dict[str, Path | None]:
    """Each tool's configured path for this host (None when unconfigured)."""
    source = manifest_path()
    manifest = manifest if manifest is not None else load_manifest(source)
    profile = manifest.get("hosts", {}).get(host_name(), {})
    paths: dict[str, Path | None] = {}
    for name in TOOLS:
        raw = os.environ.get("PLAIN2METTA_TOOL_" + name.upper()) or profile.get(name)
        paths[name] = _resolve(raw, source.resolve().parent) if raw else None
        if raw and paths[name] is None:
            paths[name] = Path(raw)  # bare name not on PATH; tool() reports it missing
    return paths


def tool(name: str) -> Path:
    """The configured path of one tool; raises ToolchainError naming it if absent."""
    if name not in TOOLS:
        raise ToolchainError(f"unknown tool: {name}")
    path = configured_paths()[name]
    if path is None:
        raise ToolchainError(f"tool {name}: no path configured for host {host_name()!r} in {manifest_path()} "
                             f"(add hosts.{host_name()}.{name} or set PLAIN2METTA_TOOL_{name.upper()})", tool=name)
    if not path.exists():
        raise ToolchainError(f"tool {name}: configured path does not exist: {path}", tool=name)
    return path


def optional_tool(name: str) -> str:
    """The tool's path as a string, or "" when it is unavailable on this host.

    For tests that skip when a pinned tool is absent; the release gate runs
    "check" first, so it fails closed instead of skipping.
    """
    try:
        return str(tool(name))
    except ToolchainError:
        return ""


def lean_binaries() -> tuple[str, str]:
    root = tool("lean")
    return str(root / "lean"), str(root / "lake")


def tlc_binaries() -> tuple[str, str]:
    return str(tool("java")), str(tool("tla2tools"))


def prepare_lean_package(package: str | Path = LEAN_PACKAGE) -> Path:
    """Point the kernel package's toolchain/mathlib4 link at the pinned mathlib.

    The lakefile requires mathlib from that link and takes its dependency
    packages from the pinned checkout's already-built .lake/packages, so a
    fresh clone neither clones nor rebuilds mathlib's dependencies.
    """
    target = tool("mathlib").resolve()
    link_dir = Path(package) / "toolchain"
    link_dir.mkdir(exist_ok=True)
    link = link_dir / "mathlib4"
    if link.is_symlink() and Path(os.readlink(link)) == target:
        return link
    if link.exists() and not link.is_symlink():
        raise ToolchainError(f"tool mathlib: {link} exists and is not a link; remove it")
    if link.is_symlink():
        link.unlink()
    link.symlink_to(target, target_is_directory=True)
    return link


def _run(argv: list[str]) -> str:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ToolchainError(f"could not run {argv[0]}: {error}") from None
    return (done.stdout + done.stderr).strip()


def _observe(name: str, path: Path, pin: Mapping[str, Any]) -> str:
    """Return the observed version line; raise ToolchainError on mismatch."""
    if name == "lean":
        for binary in ("lean", "lake"):
            if not os.access(path / binary, os.X_OK):
                raise ToolchainError(f"tool lean: {path / binary} is missing or not executable")
        out = _run([str(path / "lean"), "--version"])
        expected = f"version {pin['version']}"
    elif name == "mathlib":
        if not (path / "lakefile.lean").is_file() or not (path / ".lake" / "packages").is_dir():
            raise ToolchainError(f"tool mathlib: {path} is not a built mathlib4 checkout (lakefile.lean and .lake/packages required)")
        out = _run(["git", "-C", str(path), "rev-parse", "HEAD"])
        expected = pin["revision"]
    elif name == "java":
        out = _run([str(path), "-version"])
        expected = '"' + pin["version"].split("+")[0]
    elif name == "tla2tools":
        out = _run([str(tool("java")), "-cp", str(path), "tlc2.TLC", "-version"])
        expected = f"TLC2 Version {pin['engine']}"
    elif name == "z3":
        out = _run([str(path), "--version"])
        expected = f"Z3 version {pin['version']}"
    elif name == "hypothesis_python":
        out = _run([str(path), "-I", "-c", "import hypothesis; print(hypothesis.__version__)"])
        expected = pin["version"]
    elif name == "metta":
        out = _run([str(path), "--version"])
        expected = pin["version"]
    else:  # pragma: no cover - TOOLS is closed
        raise ToolchainError(f"unknown tool: {name}")
    lines = [line.strip() for line in out.splitlines() if expected in line]
    if not lines:
        first = out.splitlines()[0] if out else "<no output>"
        raise ToolchainError(f"tool {name}: expected {expected!r} from {path}, got {first!r}")
    return lines[0]


def _code_pins() -> dict[str, str]:
    """The versions the backends themselves pin; the manifest must agree."""
    from .evaluation_sandbox import METTA_RUNTIME_VERSION
    from .hypothesis_backend import HYPOTHESIS_VERSION
    from .lean_backend import LEAN_VERSION, MATHLIB_REVISION
    from .smt_backend import Z3_VERSION
    from .tlc_backend import TLC_ENGINE_VERSION, TLC_VERSION
    return {"lean.version": LEAN_VERSION, "mathlib.revision": MATHLIB_REVISION,
            "tla2tools.version": TLC_VERSION, "tla2tools.engine": TLC_ENGINE_VERSION,
            "z3.version": Z3_VERSION, "hypothesis_python.version": HYPOTHESIS_VERSION,
            "metta.version": METTA_RUNTIME_VERSION}


def _code_hashes() -> dict[str, tuple[str, str]]:
    """Binaries whose content hash the backends pin: tool -> (file inside it, hash)."""
    from .lean_backend import LAKE_SHA256, LEAN_SHA256
    from .smt_backend import Z3_SHA256
    from .tlc_backend import JAVA_SHA256, TLC_JAR_SHA256
    return {"lean": (("lean", LEAN_SHA256), ("lake", LAKE_SHA256)), "java": (("", JAVA_SHA256),),
            "tla2tools": (("", TLC_JAR_SHA256),), "z3": (("", Z3_SHA256),)}


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def check(stream=sys.stdout) -> list[dict[str, str]]:
    """Verify every pinned tool; print and return one record per tool."""
    manifest = load_manifest()
    pins = manifest["pins"]
    for key, value in _code_pins().items():
        name, field = key.split(".")
        if pins[name].get(field) != value:
            raise ToolchainError(f"tool {name}: manifest pins {field} {pins[name].get(field)!r} but the code pins {value!r}")
    hashes = _code_hashes()
    print(f"toolchain: manifest {manifest_path()} host {host_name()}", file=stream, flush=True)
    records = []
    for name in TOOLS:
        path = tool(name)
        for inner, expected in hashes.get(name, ()):
            target = path / inner if inner else path
            if not target.is_file() or _file_hash(target) != expected:
                raise ToolchainError(f"tool {name}: {target} does not match the pinned hash {expected}")
        observed = _observe(name, path, pins[name])
        pin = pins[name].get("version") or pins[name].get("revision")
        records.append({"tool": name, "pin": pin, "observed": observed, "path": str(path)})
        print(f"toolchain: {name} {pin} ok ({observed}) at {path}", file=stream, flush=True)
    return records


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command = argv[0] if argv else "check"
    try:
        if command == "check":
            check()
        elif command == "prepare-lean":
            print(f"toolchain: lean package mathlib link {prepare_lean_package()} -> {tool('mathlib')}")
        elif command == "path" and len(argv) == 2:
            print(tool(argv[1]))
        elif command == "lean-warmup-timeout":
            print(int(os.environ.get("PLAIN2METTA_LEAN_WARMUP_TIMEOUT") or load_manifest()["lean_warmup_timeout_seconds"]))
        else:
            print("usage: python -m specatom_hs.toolchain [check|prepare-lean|path TOOL|lean-warmup-timeout]", file=sys.stderr)
            return 2
    except ToolchainError as error:
        print(f"toolchain: FAILED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
