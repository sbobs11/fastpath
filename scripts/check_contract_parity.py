"""Automated 1:1 contract parity checker between Pydantic v2 and Zod .strict() schemas."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_TS_PATH = REPO_ROOT / "frontend" / "src" / "types" / "contracts.ts"
FRONTEND_ONLY_ALLOWLIST: frozenset[str] = frozenset({"StrategiesCatalogResponse"})


def _extract_balanced_braces(source: str, open_brace_idx: int) -> tuple[str, int]:
    depth = 0
    for idx in range(open_brace_idx, len(source)):
        char = source[idx]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[open_brace_idx + 1 : idx], idx
    raise ValueError(f"Unbalanced braces starting at offset {open_brace_idx}")


def _parse_top_level_object_keys(body: str) -> set[str]:
    keys: set[str] = set()
    depth = 0
    in_string: str | None = None
    i = 0
    length = len(body)

    while i < length:
        char = body[i]
        if in_string is not None:
            if char == "\\":
                i += 2
                continue
            if char == in_string:
                in_string = None
            i += 1
            continue

        if char in ('"', "'", "`"):
            in_string = char
            i += 1
            continue
        if char in ("{", "(", "["):
            depth += 1
            i += 1
            continue
        if char in ("}", ")", "]"):
            depth -= 1
            i += 1
            continue

        if depth == 0:
            match = re.match(r"([A-Za-z_][A-Za-z0-9_]*)\s*:", body[i:])
            if match:
                prev = body[:i].rstrip()
                if not prev or prev.endswith((",", "\n", "{")):
                    keys.add(match.group(1))
                i += match.end()
                continue
        i += 1

    return keys


def _parse_zod_contracts(ts_source: str) -> tuple[dict[str, set[str]], dict[str, tuple[set[str], bool]], set[str]]:
    enums: dict[str, set[str]] = {}
    for match in re.finditer(
        r"export\s+const\s+([A-Za-z0-9_]+)Schema\s*=\s*z\.enum\(\s*\[(.*?)\]\s*\);",
        ts_source,
        flags=re.DOTALL,
    ):
        name = match.group(1)
        values = set(re.findall(r'"([^"]+)"|\'([^\']+)\'', match.group(2)))
        enums[name] = {a or b for a, b in values}

    objects: dict[str, tuple[set[str], bool]] = {}
    for match in re.finditer(
        r"export\s+const\s+([A-Za-z0-9_]+)Schema\s*=\s*z\s*\.\s*object\(\s*\{",
        ts_source,
    ):
        name = match.group(1)
        open_idx = match.end() - 1
        body, close_idx = _extract_balanced_braces(ts_source, open_idx)
        keys = _parse_top_level_object_keys(body)
        tail_chunk = ts_source[close_idx + 1 :]
        stmt_end = tail_chunk.find(";")
        tail_stmt = tail_chunk if stmt_end == -1 else tail_chunk[:stmt_end]
        is_strict = bool(re.search(r"\.strict\s*\(\s*\)", tail_stmt))
        objects[name] = (keys, is_strict)

    types = set(re.findall(r"export\s+type\s+([A-Za-z0-9_]+)\s*=", ts_source))
    return enums, objects, types


def _collect_python_contracts() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    from backend.core import schemas as schemas_mod

    py_enums: dict[str, set[str]] = {}
    py_models: dict[str, set[str]] = {}

    for name, value in vars(schemas_mod).items():
        if name.startswith("_"):
            continue
        if isinstance(value, type) and issubclass(value, BaseModel) and value is not BaseModel:
            if value.__module__ == schemas_mod.__name__:
                py_models[name] = set(value.model_fields.keys())
        elif get_origin(value) is Literal:
            args: tuple[Any, ...] = get_args(value)
            if all(isinstance(arg, str) for arg in args):
                py_enums[name] = set(args)

    return py_enums, py_models


def check_parity(contracts_path: Path = CONTRACTS_TS_PATH) -> tuple[list[str], dict[str, int]]:
    """Return (errors, stats) verifying 1:1 parity between Pydantic and Zod contracts."""
    ts_source = contracts_path.read_text(encoding="utf-8")
    zod_enums, zod_objects, zod_types = _parse_zod_contracts(ts_source)
    py_enums, py_models = _collect_python_contracts()

    errors: list[str] = []

    for model_name, py_fields in sorted(py_models.items()):
        if model_name not in zod_objects:
            errors.append(f"Missing Zod schema '{model_name}Schema' in contracts.ts")
            continue
        if model_name not in zod_types:
            errors.append(f"Missing TS export type '{model_name}' in contracts.ts")
        zod_fields, is_strict = zod_objects[model_name]
        if not is_strict:
            errors.append(f"Zod schema '{model_name}Schema' is missing .strict()")
        missing_in_zod = sorted(py_fields - zod_fields)
        extra_in_zod = sorted(zod_fields - py_fields)
        if missing_in_zod:
            errors.append(f"{model_name}: missing fields in Zod: {missing_in_zod}")
        if extra_in_zod:
            errors.append(f"{model_name}: extra fields in Zod: {extra_in_zod}")

    for zod_name, (_, is_strict) in sorted(zod_objects.items()):
        if not is_strict:
            errors.append(f"Zod schema '{zod_name}Schema' is missing .strict()")
        if zod_name not in py_models and zod_name not in FRONTEND_ONLY_ALLOWLIST:
            errors.append(
                f"Zod object schema '{zod_name}Schema' has no matching Pydantic model"
            )

    for enum_name, py_vals in sorted(py_enums.items()):
        if enum_name not in zod_enums:
            errors.append(f"Missing Zod enum '{enum_name}Schema' in contracts.ts")
            continue
        if enum_name not in zod_types:
            errors.append(f"Missing TS export type '{enum_name}' in contracts.ts")
        zod_vals = zod_enums[enum_name]
        missing_vals = sorted(py_vals - zod_vals)
        extra_vals = sorted(zod_vals - py_vals)
        if missing_vals:
            errors.append(f"{enum_name}: missing enum values in Zod: {missing_vals}")
        if extra_vals:
            errors.append(f"{enum_name}: extra enum values in Zod: {extra_vals}")

    stats = {
        "pydantic_models": len(py_models),
        "zod_models": len(zod_objects),
        "pydantic_enums": len(py_enums),
        "zod_enums": len(zod_enums),
    }
    return errors, stats


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning 0 on exact parity or 1 on drift."""
    parser = argparse.ArgumentParser(description="Check Pydantic <-> Zod contract parity.")
    parser.add_argument("--quiet", action="store_true", help="Suppress verbose pass output.")
    parser.add_argument("--json", action="store_true", help="Emit JSON report.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    errors, stats = check_parity()
    if args.json:
        print(json.dumps({"ok": len(errors) == 0, "stats": stats, "errors": errors}, indent=2))
    elif errors:
        for err in errors:
            print(f"PARITY ERROR: {err}", file=sys.stderr)
    elif not args.quiet:
        print(
            f"Contract parity OK: {stats['pydantic_models']} models, "
            f"{stats['pydantic_enums']} enums aligned 1:1 with .strict()."
        )
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
