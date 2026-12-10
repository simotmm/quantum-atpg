
"""Load Rust-generated fault miters and run quantum search algorithms.

Example:
    exported = load_miter_from_atpg_rust("c17.bench", fault_index=0)

    print(exported.total_faults)
"""

from __future__ import annotations

import json
import subprocess

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple

from miter_oracle import (
    BooleanCircuit,
    LogicGate,
    validate_miter_solutions,
)


@dataclass(frozen=True)
class RustMiter:
    good: BooleanCircuit
    faulty: BooleanCircuit
    solution_assignments: Tuple[int, ...] | None
    fault: Dict[str, object]
    total_faults: int


def _string_tuple(payload: object, field: str) -> Tuple[str, ...]:
    if not isinstance(payload, list) or any(
        not isinstance(value, str) for value in payload
    ):
        raise ValueError(f"Campo JSON non valido: {field}.")

    return tuple(payload)


def _circuit_from_json(
    payload: object,
    field: str,
) -> BooleanCircuit:

    if not isinstance(payload, dict):
        raise ValueError(f"Campo JSON non valido: {field}.")

    inputs = _string_tuple(
        payload.get("inputs"),
        f"{field}.inputs",
    )

    outputs = _string_tuple(
        payload.get("outputs"),
        f"{field}.outputs",
    )

    raw_gates = payload.get("gates")

    if not isinstance(raw_gates, list):
        raise ValueError(f"Campo JSON non valido: {field}.gates.")

    gates = []

    for index, raw_gate in enumerate(raw_gates):

        gate_field = f"{field}.gates[{index}]"

        if not isinstance(raw_gate, dict):
            raise ValueError(f"Campo JSON non valido: {gate_field}.")

        op = raw_gate.get("op")
        output = raw_gate.get("output")

        if not isinstance(op, str) or not isinstance(output, str):
            raise ValueError(f"Campo JSON non valido: {gate_field}.")

        gate_inputs = _string_tuple(
            raw_gate.get("inputs"),
            f"{gate_field}.inputs",
        )

        gates.append(
            LogicGate(op, gate_inputs, output)
        )

    return BooleanCircuit(
        inputs,
        tuple(gates),
        outputs,
    )


def _decode_export_payload(payload: object) -> RustMiter:

    format_version = (
        payload.get("format_version")
        if isinstance(payload, dict)
        else None
    )
    if (
        not isinstance(payload, dict)
        or not isinstance(format_version, int)
        or isinstance(format_version, bool)
        or format_version not in (1, 2)
    ):
        raise ValueError(
            "Formato JSON miter non valido o non supportato."
        )

    # Numero totale di fault generati da Rust.
    total_faults = payload.get("total_faults")

    if (
        not isinstance(total_faults, int)
        or isinstance(total_faults, bool)
        or total_faults < 1
    ):
        raise ValueError(
            "Campo JSON non valido: total_faults."
        )

    fault = payload.get("fault")

    if not isinstance(fault, dict):
        raise ValueError(
            "Il JSON miter non contiene i metadati del fault."
        )

    good = _circuit_from_json(
        payload.get("good"),
        "good",
    )

    faulty = _circuit_from_json(
        payload.get("faulty"),
        "faulty",
    )

    raw_solutions = payload.get("solution_assignments")
    if raw_solutions is None:
        if format_version != 2 or "solution_assignments" not in payload:
            raise ValueError(
                "Campo JSON non valido: solution_assignments."
            )
        validated = None
    elif isinstance(raw_solutions, list):
        n_inputs = len(good.inputs)
        solutions = []

        for index, assignment in enumerate(raw_solutions):
            if (
                not isinstance(assignment, str)
                or len(assignment) != n_inputs
                or any(bit not in "01" for bit in assignment)
            ):
                raise ValueError(
                    "Assegnazione di rilevamento JSON non valida "
                    f"all'indice {index}."
                )

            solutions.append(
                sum(
                    1 << bit
                    for bit, value in enumerate(assignment)
                    if value == "1"
                )
            )

        validated = validate_miter_solutions(
            good,
            faulty,
            solutions,
        )
    else:
        raise ValueError(
            "Campo JSON non valido: solution_assignments."
        )

    return RustMiter(
        good=good,
        faulty=faulty,
        solution_assignments=(
            tuple(validated) if validated is not None else None
        ),
        fault=fault,
        total_faults=total_faults,
    )


def load_miter_from_atpg_rust(
    netlist_path: str | Path,
    fault_index: int,
    rust_manifest: str | Path | None = None,
    enumerate_solutions: bool = False,
) -> RustMiter:
    """Invoke Rust and adapt its JSON export.

    fault_index is zero-based.
    enumerate_solutions is retained for manual diagnostics only; pipeline
    entry points must always leave it disabled.
    """

    netlist = Path(netlist_path).expanduser().resolve()

    if rust_manifest is None:
        manifest = (
            Path(__file__).resolve().parents[2]
            / "atpg"
            / "atpg_rust"
            / "Cargo.toml"
        )
    else:
        manifest = Path(rust_manifest).expanduser().resolve()

    if not netlist.is_file():
        raise FileNotFoundError(
            f"Netlist ISCAS non trovato: {netlist}"
        )

    if not manifest.is_file():
        raise FileNotFoundError(
            f"Cargo.toml di atpg_rust non trovato: {manifest}"
        )

    if (
        not isinstance(fault_index, int)
        or isinstance(fault_index, bool)
        or fault_index < 0
    ):
        raise ValueError(
            "fault_index deve essere un intero non negativo."
        )

    command = [
        "cargo",
        "run",
        "--quiet",
        "--manifest-path",
        str(manifest),
        "--",
        "miter_json",
        str(netlist),
        str(fault_index),
    ]
    if enumerate_solutions:
        command.append("--enumerate-solutions")

    completed = subprocess.run(
        command,
        cwd=manifest.parent,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )

    if completed.returncode != 0:

        detail = (
            completed.stderr.strip()
            or completed.stdout.strip()
        )

        raise RuntimeError(
            "Esportazione miter da atpg_rust fallita "
            f"(exit code {completed.returncode}): {detail}"
        )

    try:
        payload = json.loads(completed.stdout)

    except json.JSONDecodeError as error:
        raise RuntimeError(
            "atpg_rust non ha restituito JSON valido."
        ) from error

    return _decode_export_payload(payload)


def run_grover_miter_from_atpg_rust(
    netlist_path: str | Path,
    fault_index: int,
    simulator: str = "aer",
    aer_method: str = "statevector",
    rust_manifest: str | Path | None = None,
) -> Dict[str, object]:
    """Export only the miter from Rust and run Grover without enumerating."""

    from grover import run_grover_miter

    exported = load_miter_from_atpg_rust(
        netlist_path,
        fault_index,
        rust_manifest,
        enumerate_solutions=False,
    )

    result = run_grover_miter(
        exported.good,
        exported.faulty,
        exported.solution_assignments,
        simulator=simulator,
        aer_method=aer_method,
    )

    result["fault"] = exported.fault
    result["total_faults"] = exported.total_faults

    return result


def run_skw_miter_from_atpg_rust(
    netlist_path: str | Path,
    fault_index: int,
    simulator: str = "aer",
    aer_method: str = "statevector",
    rust_manifest: str | Path | None = None,
) -> Dict[str, object]:
    """Export only the miter from Rust and run SKW without enumerating."""

    from qw_skw import run_skw_miter

    exported = load_miter_from_atpg_rust(
        netlist_path,
        fault_index,
        rust_manifest,
        enumerate_solutions=False,
    )

    result = run_skw_miter(
        exported.good,
        exported.faulty,
        exported.solution_assignments,
        simulator=simulator,
        aer_method=aer_method,
    )

    result["fault"] = exported.fault
    result["total_faults"] = exported.total_faults

    return result
