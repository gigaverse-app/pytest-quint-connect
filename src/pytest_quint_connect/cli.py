"""``pytest-quint-connect``: typecheck models, generate typed driver bases, and report contract receipts."""

import argparse
import difflib
import json
import os
import shlex
import shutil
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .cache import proof_fingerprint, trace_cache_key
from .codegen import CodegenError, compile_ir, default_output, generate_module
from .contract import Contract, ContractError, display_path, load_contract
from .ledger import advance, parse
from .quint import QuintError, QuintTool, resolve_quint, run
from .replay import scratch_directory
from .report import (
    END,
    START,
    ReportError,
    Sign,
    check_readme,
    embed,
    has_markers,
    load,
    receipt_paths,
    render_comment,
    render_readme,
    renderer_version,
)


@contextmanager
def _quint_for(arguments: argparse.Namespace) -> Iterator[tuple[Contract, QuintTool, Path]]:
    """The manifest's contract and its pinned Quint, with a log directory that survives a failure."""
    contract = load_contract(Path(arguments.manifest))
    # Kept when the block fails, so the log an error names still exists.
    with scratch_directory("quint-codegen-", keep_on_failure=True) as logs:
        configured = arguments.quint or os.environ.get("QUINT")
        # On stderr, so `codegen` output and redirected stdout stay as they were.
        tool = resolve_quint(contract.quint_version, logs, configured, lambda line: print(line, file=sys.stderr))
        yield contract, tool, logs


def typecheck(arguments: argparse.Namespace) -> int:
    """Typecheck the model with the contract's pinned Quint; Quint's diagnostic is the error."""
    with _quint_for(arguments) as (contract, tool, logs):
        run([*tool.command, "typecheck", str(contract.model)], logs / "typecheck.log", cwd=contract.directory)
    print(f"{display_path(contract.model, Path.cwd())} typechecks with Quint {tool.version}")
    return 0


def codegen(arguments: argparse.Namespace) -> int:
    with _quint_for(arguments) as (contract, tool, logs):
        ir = compile_ir(contract, tool, logs)
    output = Path(arguments.output) if arguments.output else default_output(contract)
    source = generate_module(contract, ir, output=output, class_name=arguments.class_name)
    if arguments.check:
        if not output.is_file():
            default = "" if arguments.output else f", the default output for module {contract.module}"
            print(
                f"{output} does not exist{default}; generate it by running the same command without --check, "
                "or pass the -o it was generated with",
                file=sys.stderr,
            )
            return 1
        current = output.read_text(encoding="utf-8")
        if current.replace("\r\n", "\n") == source:
            print(f"{output} is up to date")
            return 0
        sys.stdout.writelines(
            difflib.unified_diff(
                current.splitlines(keepends=True), source.splitlines(keepends=True), str(output), "generated"
            )
        )
        print(f"\n{output} is stale; rerun without --check to regenerate it", file=sys.stderr)
        return 1
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(source.encode("utf-8"))
    print(f"wrote {output}")
    return 0


def _announce(message: str, readme: Path, *, level: str, title: str) -> None:
    """Print a README message, and in GitHub Actions also as a workflow annotation, so the run summary shows it
    rather than only the step log."""
    print(message)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::{level} file={readme},title=pytest-quint-connect {title}::{message}")


def _warn_no_block(readme: Path) -> None:
    """A README path without the block is almost always a mistake (README.rst, a typo): say so where it is seen."""
    found = f"has no {START} line" if readme.is_file() else "does not exist"
    message = (
        f"{readme} {found}, so there is no contract block to keep current. Add the {START} and {END} lines "
        "to a Markdown file (beside a README.rst, a contracts/README.md) and pass it with --readme "
        "(the report action's readme input), or set the action's readme-mode to off."
    )
    _announce(message, readme, level="warning", title="README block")


def _unsigned(readme: Path, refresh: str) -> str:
    """Say that a block shows no counter sign, with the command that adds it; return the PR comment's note.

    The report action only checks the block, so a block filled without the sign never gains one by itself.
    """
    repository = os.environ.get("GITHUB_REPOSITORY") or "OWNER/REPO"
    command = (
        f'GITHUB_REPOSITORY={repository} GITHUB_REPOSITORY_ID="$(gh api repos/{repository} --jq .id)" '
        f"{refresh} --counter-sign"
    )
    message = f"{readme}: the block shows no counter sign (optional). To add it, refresh the block with {command}"
    _announce(message, readme, level="notice", title="counter sign")
    return f"<sub>`{readme}` shows no counter sign (optional); add it with `{command}`.</sub>"


def report(arguments: argparse.Namespace) -> int:
    """Render receipts as a PR comment, and write or check the README block. Exit 1 only on a stale block."""
    paths = receipt_paths(arguments.receipts)
    evidence = load(paths)
    note, status = "", 0
    if arguments.readme:
        readme = Path(arguments.readme)
        document = readme.read_text(encoding="utf-8") if readme.is_file() else ""
        # Refresh with this exact renderer, so the committed block matches what the check renders.
        version = renderer_version()
        package = f"pytest-quint-connect=={version}" if version != "unknown" else "pytest-quint-connect"
        refresh = (
            f"uvx --from {shlex.quote(package)} pytest-quint-connect report {shlex.join(arguments.receipts)} "
            f"--readme {shlex.quote(str(readme))}"
        )
        if not has_markers(document):
            _warn_no_block(readme)
        elif arguments.check:
            # The check never asks for the counter sign: it is not evidence, and a block filled locally has none.
            result = check_readme(document, evidence, name=str(readme))
            if result.state == "stale":
                sys.stdout.write(result.diff)
                print(f"\n{readme}: the contract block is stale; run `{refresh}` and commit it", file=sys.stderr)
                note = f"> [!WARNING]\n> The contract block in `{readme}` is stale. Refresh it with `{refresh}`."
                status = 1
            elif result.state == "unverifiable":
                hint = f" with `{refresh}`" if result.refresh else ""
                print(f"{readme}: not checked: {result.reason}{hint}")
                note = f"<sub>`{readme}` contract block not checked: {result.reason}{hint}.</sub>"
            elif result.reason:
                print(f"{readme}: the contract block is current: {result.reason} with `{refresh}`")
                note = f"<sub>`{readme}` contract block is current: {result.reason} with `{refresh}`.</sub>"
            else:
                print(f"{readme}: the contract block is current")
            if arguments.counter_sign and Sign.found(document) is None:
                unsigned = _unsigned(readme, refresh)
                note = "\n\n".join(part for part in (note, unsigned) if part)
        else:
            # The repository's counter sign: requested by the action (its id and name are in the environment),
            # otherwise kept as the block already shows it, so a local refresh changes nothing.
            repository_id, repository = os.environ.get("GITHUB_REPOSITORY_ID"), os.environ.get("GITHUB_REPOSITORY")
            if arguments.counter_sign and repository_id and repository:
                sign: Sign | None = Sign.of(repository_id, repository)
            else:
                sign = Sign.found(document)
                if arguments.counter_sign and sign is None:
                    # Asked for a sign with no repository to key it from: say so rather than write a block without it.
                    print(
                        f"{readme}: --counter-sign needs GITHUB_REPOSITORY_ID and GITHUB_REPOSITORY; "
                        "writing the block without a counter sign",
                        file=sys.stderr,
                    )
                    _unsigned(readme, refresh)
            updated = embed(document, render_readme(evidence, sign))
            if updated != document:
                readme.write_bytes(updated.encode("utf-8"))
                print(f"updated {readme}")
            else:
                print(f"{readme} is up to date")
    ledger = None
    if arguments.ledger is not None:
        # The previous comment's ledger, extended by this run; a missing file starts the pull request's first.
        previous = Path(arguments.ledger)
        text = previous.read_text(encoding="utf-8") if previous.is_file() else ""
        ledger = advance(parse(text), evidence, head=arguments.head or "local")
    comment = render_comment(
        evidence,
        repository=Path(arguments.repository_root),
        title=arguments.title,
        head=arguments.head,
        run_url=arguments.run_url,
        readme_note=note,
        assets=arguments.assets,
        ledger=ledger,
        pull=arguments.pull.lstrip("#"),
    )
    if arguments.comment:
        Path(arguments.comment).write_bytes(comment.encode("utf-8"))
    elif not arguments.readme:
        sys.stdout.write(comment)
    if arguments.status_file:
        Path(arguments.status_file).write_text(evidence.status or "none", encoding="utf-8")
    if arguments.artifact_dir:
        # Each receipt's whole directory: its traces, logs and mismatch files explain a failure.
        for index, receipt in enumerate(paths, start=1):
            name = "-".join(part for part in receipt.parent.parts if part not in (".", "..", receipt.anchor))
            shutil.copytree(receipt.parent, Path(arguments.artifact_dir) / f"{index}-{name}", dirs_exist_ok=True)
    return status


def fingerprint(arguments: argparse.Namespace) -> int:
    """Print a contract's proof fingerprint, trace cache key, and tracked input files."""
    manifest_path = Path(arguments.manifest)
    if manifest_path.is_dir():
        manifest_path = manifest_path / "quint-connect.json"
    contract = load_contract(manifest_path)
    digest, files = proof_fingerprint(contract, mutant_mode=arguments.mutant_mode)
    cache_key = trace_cache_key(contract, contract.quint_version)
    if arguments.json:
        payload = {
            "contract": contract.name,
            "proof_fingerprint": digest,
            "trace_cache_key": cache_key,
            "quint_version": contract.quint_version,
            "mutant_mode": arguments.mutant_mode,
            "files": files,
        }
        print(json.dumps(payload, indent=2))
    else:
        print(f"contract:          {contract.name}")
        print(f"proof_fingerprint: {digest}")
        print(f"trace_cache_key:   {cache_key}")
        print(f"inputs ({len(files)}):")
        for rel, sha in files.items():
            print(f"  {sha[:12]}  {rel}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pytest-quint-connect", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    summary = commands.add_parser(
        "report", help="render results.json receipts as a pull-request comment and a README block"
    )
    summary.add_argument("receipts", nargs="+", help="results.json files or recursive globs (quote them)")
    summary.add_argument("--comment", help="write the pull-request comment Markdown here (default: stdout)")
    summary.add_argument("--readme", help=f"keep the block between {START} and {END} in this document current")
    summary.add_argument("--check", action="store_true", help="with --readme: exit 1 if the block is stale")
    summary.add_argument("--title", default="", help="names this lane or session in the comment")
    summary.add_argument("--head", default="", help="commit the receipts were produced from")
    summary.add_argument("--run-url", default="", help="link to the run that produced the receipts")
    summary.add_argument("--pull", default="", help="number of the pull request the comment is for")
    summary.add_argument(
        "--repository-root", default=".", help="sessions under this directory get a cd line in reproduce commands"
    )
    summary.add_argument("--status-file", help="write the worst contract status here")
    summary.add_argument(
        "--counter-sign",
        action="store_true",
        help="show this repository's sign from the global counter in the README block (key from GITHUB_REPOSITORY_ID)",
    )
    summary.add_argument(
        "--ledger",
        help="previous ledger (a file holding the last comment, or empty): count disagreements across pushes",
    )
    summary.add_argument("--assets", default="", help="URL of the action's docs/assets, to show its banner")
    summary.add_argument("--artifact-dir", help="copy each receipt's directory (traces, mismatches) here")
    summary.set_defaults(handler=report)
    generate = commands.add_parser("codegen", help="generate a typed driver base class from a contract's Quint model")
    generate.add_argument("manifest", help="the contract's quint-connect.json")
    generate.add_argument("-o", "--output", help="module to write (default: MODULE_driver.py beside the manifest)")
    generate.add_argument("--class-name", help="name of the generated base class (default: <Contract>Driver)")
    generate.add_argument("--quint", help="Quint executable (default: QUINT or the locked install)")
    generate.add_argument(
        "--check", action="store_true", help="exit 1 if the module differs from what would be written"
    )
    generate.set_defaults(handler=codegen)
    check = commands.add_parser("typecheck", help="typecheck a contract's Quint model with the pinned Quint")
    check.add_argument("manifest", help="the contract's quint-connect.json")
    check.add_argument("--quint", help="Quint executable (default: QUINT or the locked install)")
    check.set_defaults(handler=typecheck)
    fp = commands.add_parser(
        "fingerprint",
        help="print a contract's proof fingerprint, trace cache key, and tracked inputs",
    )
    fp.add_argument("manifest", help="the contract's quint-connect.json")
    fp.add_argument("--mutant-mode", choices=("full", "fast"), default="full", help="mutant mode to include in proof")
    fp.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    fp.set_defaults(handler=fingerprint)
    arguments = parser.parse_args(argv)
    try:
        return arguments.handler(arguments)
    except (CodegenError, ContractError, QuintError, ReportError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
