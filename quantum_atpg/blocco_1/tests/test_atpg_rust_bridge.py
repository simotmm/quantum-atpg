import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from atpg_rust_bridge import (
    _decode_export_payload,
    load_miter_from_atpg_rust,
)


class AtpgRustBridgeTests(unittest.TestCase):
    def test_decodes_rust_circuits_and_bit_ordered_solutions(self):
        exported = _decode_export_payload(
            {
                "format_version": 1,
                "total_faults": 3,
                "fault": {"index": 2, "wire": "y", "stuck_at": 0, "site": None},
                "good": {
                    "inputs": ["a", "b"],
                    "gates": [
                        {"op": "AND", "inputs": ["a", "b"], "output": "y"}
                    ],
                    "outputs": ["y"],
                },
                "faulty": {
                    "inputs": ["a", "b"],
                    "gates": [
                        {"op": "CONST0", "inputs": [], "output": "y'"},
                    ],
                    "outputs": ["y'"],
                },
                "solution_assignments": ["11"],
            }
        )

        self.assertEqual(exported.good.inputs, ("a", "b"))
        self.assertEqual(exported.good.gates[0].op, "AND")
        self.assertEqual(exported.faulty.gates[0].op, "CONST0")
        self.assertEqual(exported.solution_assignments, (3,))
        self.assertEqual(exported.total_faults, 3)

    def test_decodes_uncomputed_assignments_from_version_two_export(self):
        exported = _decode_export_payload(
            {
                "format_version": 2,
                "total_faults": 1,
                "fault": {"index": 0, "wire": "y", "stuck_at": 0, "site": None},
                "good": {
                    "inputs": ["a"],
                    "gates": [],
                    "outputs": ["a"],
                },
                "faulty": {
                    "inputs": ["a"],
                    "gates": [],
                    "outputs": ["a"],
                },
                "solution_assignments": None,
            }
        )

        self.assertIsNone(exported.solution_assignments)
        self.assertEqual(exported.total_faults, 1)

    def test_rejects_solution_assignments_with_wrong_width(self):
        payload = {
            "format_version": 1,
            "total_faults": 1,
            "fault": {"index": 0, "wire": "y", "stuck_at": 0, "site": None},
            "good": {"inputs": ["a"], "gates": [], "outputs": ["a"]},
            "faulty": {"inputs": ["a"], "gates": [], "outputs": ["a"]},
            "solution_assignments": ["00"],
        }

        with self.assertRaisesRegex(ValueError, "(?i)assegnazione.*non valida"):
            _decode_export_payload(payload)

    def test_bridge_only_requests_enumeration_when_enabled(self):
        payload = {
            "format_version": 2,
            "total_faults": 1,
            "fault": {"index": 0, "wire": "a", "stuck_at": 0, "site": None},
            "good": {"inputs": ["a"], "gates": [], "outputs": ["a"]},
            "faulty": {"inputs": ["a"], "gates": [], "outputs": ["a"]},
            "solution_assignments": None,
        }
        completed = SimpleNamespace(
            returncode=0,
            stdout=json.dumps(payload),
            stderr="",
        )

        with (
            patch.object(Path, "is_file", return_value=True),
            patch(
                "atpg_rust_bridge.subprocess.run",
                return_value=completed,
            ) as run,
        ):
            exported = load_miter_from_atpg_rust(
                "fault.bench",
                0,
                "Cargo.toml",
            )

        self.assertIsNone(exported.solution_assignments)
        command = run.call_args.args[0]
        self.assertNotIn("--enumerate-solutions", command)

        with (
            patch.object(Path, "is_file", return_value=True),
            patch(
                "atpg_rust_bridge.subprocess.run",
                return_value=completed,
            ) as run,
        ):
            load_miter_from_atpg_rust(
                "fault.bench",
                0,
                "Cargo.toml",
                enumerate_solutions=True,
            )

        command = run.call_args.args[0]
        self.assertEqual(command[-1], "--enumerate-solutions")


if __name__ == "__main__":
    unittest.main()
