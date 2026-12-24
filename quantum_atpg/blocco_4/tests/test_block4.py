from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from qiskit.quantum_info import Statevector

BLOCK_4_DIR = Path(__file__).resolve().parents[1]
BLOCK_1_DIR = BLOCK_4_DIR.parent / "blocco_1"
BLOCK_2_DIR = BLOCK_4_DIR.parent / "blocco_2"
BLOCK_3_DIR = BLOCK_4_DIR.parent / "blocco_3"
for import_dir in (BLOCK_1_DIR, BLOCK_2_DIR, BLOCK_3_DIR, BLOCK_4_DIR):
    if str(import_dir) not in sys.path:
        sys.path.insert(0, str(import_dir))

from miter_oracle import (
    BooleanCircuit,
    LogicGate,
    evaluate_miter_assignment,
    required_miter_ancillas,
)
from circuit_compilation import (
    _build_grover_iteration,
    _build_walk_step,
    compile_fault_resources,
)
from guided_walks import lackadaisical_coin_state, simulate_coin_walk
from resource_estimation import (
    VARIANTS,
    classify_b54_outcomes,
    equal_t_budget_comparison,
    estimate_fault_resources,
)
from run_pipeline3 import FaultExport
from run_pipeline4 import _analyze_fault, get_arguments


class ResourceEstimationTests(unittest.TestCase):
    def setUp(self):
        self.good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("AND", ("a", "b"), "y"),),
            ("y",),
        )
        self.faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("OR", ("a", "b"), "y"),),
            ("y",),
        )

    def test_estimates_all_variants_and_includes_miter_ancillas(self):
        report = estimate_fault_resources(self.good, self.faulty)

        self.assertEqual(report["common"]["miter_workspace_qubits"], 4)
        self.assertEqual(report["baseline"]["grover"]["qubits"], 6)
        self.assertEqual(set(report["variants"]), set(VARIANTS))
        self.assertGreater(
            report["variants"]["guided"]["t_count_estimate"],
            report["variants"]["static_weighted"]["t_count_estimate"],
        )
        for variant in VARIANTS:
            resources = report["variants"][variant]
            self.assertGreater(resources["qubits"], 0)
            self.assertGreater(resources["logical_gate_count"], 0)
            self.assertGreater(resources["t_count_estimate"], 0)
            self.assertGreater(resources["serial_depth_upper_bound"], 0)

    def test_nary_xor_cnf_workspace_is_used_by_walk_compilation_and_estimation(self):
        circuit = BooleanCircuit(
            ("a", "b", "c"),
            (LogicGate("XOR", ("a", "b", "c"), "y"),),
            ("y",),
        )
        workspace = required_miter_ancillas(circuit, circuit)
        coin_state = np.array(
            [1 / np.sqrt(3), 1 / np.sqrt(3), 1 / np.sqrt(3), 0.0]
        )

        walk = _build_walk_step(
            circuit,
            circuit,
            "static_weighted",
            coin_state,
            n_directions=3,
        )
        state = Statevector.from_instruction(walk)
        work_start = 3 + 2
        work_mask = (1 << workspace) - 1
        dirty_work_probability = sum(
            probability
            for basis_state, probability in enumerate(state.probabilities())
            if ((basis_state >> work_start) & work_mask) != 0
        )

        report = estimate_fault_resources(circuit, circuit)
        self.assertEqual(workspace, 6)
        self.assertEqual(walk.num_qubits, 3 + 2 + workspace)
        self.assertAlmostEqual(float(dirty_work_probability), 0.0)
        self.assertEqual(
            report["common"]["miter_workspace_qubits"],
            workspace,
        )

    def test_analysis_uses_quantum_assignments_from_fault_export(self):
        miter = SimpleNamespace(
            good=self.good,
            faulty=self.faulty,
            fault={"wire": "N1", "stuck_at": 0},
        )
        export = FaultExport(
            1,
            miter,
            0.0,
            "exported",
            solution_assignments=(1, 2),
            quantum_enumeration={
                "quantum_search_calls": 1,
                "exact_completion_queries": 0,
                "exact_completion_evaluations": 3,
            },
            quantum_enumeration_seconds=0.1,
        )

        report = _analyze_fault(
            export,
            max_steps=2,
            max_walk_inputs=0,
            max_compile_inputs=0,
            loop_weight=1.0,
            rotation_precision=1e-8,
        )

        self.assertEqual(report["solution_count"], 2)
        self.assertEqual(report["solution_assignments"], ["10", "01"])
        self.assertEqual(
            report["solution_source"],
            "single_grover_with_exhaustive_classical_completion",
        )
        self.assertEqual(
            report["quantum_enumeration"]["quantum_search_calls"],
            1,
        )

    def test_undetectable_fault_is_reported_without_t_budget_division(self):
        identical = BooleanCircuit(
            ("a", "b"),
            (),
            ("a",),
        )
        miter = SimpleNamespace(
            good=identical,
            faulty=identical,
            fault={"wire": "a", "stuck_at": 0},
        )
        export = FaultExport(
            1,
            miter,
            0.0,
            "exported",
            solution_assignments=(),
        )

        report = _analyze_fault(
            export,
            max_steps=2,
            max_walk_inputs=2,
            max_compile_inputs=0,
            loop_weight=1.0,
            rotation_precision=1e-8,
        )

        self.assertEqual(report["status"], "analyzed")
        self.assertEqual(report["detectability"], "undetectable")
        self.assertEqual(report["solution_count"], 0)
        self.assertEqual(report["test_cube_count"], 0)
        self.assertEqual(
            report["equal_t_budget_comparison"]["status"],
            "unavailable_zero_grover_t_count",
        )

    def test_equal_t_budget_limits_iterations_by_step_cost(self):
        result = equal_t_budget_comparison(
            {
                "grover": [0.2, 0.5, 0.1],
                "guided": [0.2, 0.6, 0.8],
            },
            {"grover": 10, "guided": 20},
            max_reference_steps=2,
        )

        self.assertEqual(result["budget_t_count"], 20)
        self.assertEqual(
            result["by_algorithm"]["guided"]["steps_within_budget"],
            1,
        )
        self.assertEqual(
            result["by_algorithm"]["guided"]["best_success_probability"],
            0.6,
        )

    def test_equal_t_budget_handles_zero_t_cost_variants(self):
        result = equal_t_budget_comparison(
            {
                "grover": [0.2, 0.5],
                "free_variant": [0.1, 0.3, 0.7],
            },
            {"grover": 2, "free_variant": 0},
            max_reference_steps=1,
        )

        self.assertEqual(
            result["by_algorithm"]["free_variant"]["steps_within_budget"],
            2,
        )
        self.assertEqual(
            result["by_algorithm"]["free_variant"]["best_success_probability"],
            0.7,
        )

    def test_qiskit_compiles_a_complete_iteration_for_each_coin(self):
        coin_states = {
            "lackadaisical": lackadaisical_coin_state(2),
            "static_weighted": np.array([1 / np.sqrt(2), 1 / np.sqrt(2)]),
            "guided": np.full((4, 2), 1 / np.sqrt(2)),
        }
        report = compile_fault_resources(
            self.good,
            self.faulty,
            coin_states,
        )

        self.assertIn("cx", report["baseline"]["grover"]["gate_counts"])
        self.assertGreater(
            report["baseline"]["grover"]["compiled_depth"],
            0,
        )
        self.assertEqual(set(report["variants"]), set(VARIANTS))
        self.assertTrue(
            all(
                item["t_count_from_compiled_clifford_t_gates"] >= 0
                and item["arbitrary_rotation_count"] >= 0
                for item in report["variants"].values()
            )
        )

    def test_compiled_position_dependent_step_matches_block3_dynamics(self):
        coin_states = np.array(
            [
                [1.0, 0.0],
                [0.0, 1.0],
                [0.6, 0.8],
                [0.8, 0.6],
            ]
        )
        circuit = _build_walk_step(
            self.good,
            self.faulty,
            "guided",
            coin_states,
            n_directions=2,
        )
        n_variables = len(self.good.inputs)
        coin_width = 1
        workspace = required_miter_ancillas(self.good, self.faulty)
        initial = np.zeros(
            1 << (n_variables + coin_width + workspace),
            dtype=np.complex128,
        )
        for assignment in range(1 << n_variables):
            for direction in range(coin_states.shape[1]):
                basis_state = assignment | (
                    direction << n_variables
                )
                initial[basis_state] = (
                    1 / np.sqrt(1 << n_variables)
                    / np.sqrt(coin_states.shape[1])
                )
        compiled_state = Statevector(initial).evolve(circuit).probabilities()
        detected_assignments = {
            assignment
            for assignment in range(1 << n_variables)
            if evaluate_miter_assignment(
                self.good,
                self.faulty,
                assignment,
            )
        }
        compiled_probability = sum(
            probability
            for basis_state, probability in enumerate(compiled_state)
            if basis_state & ((1 << n_variables) - 1)
            in detected_assignments
        )
        expected_probability = simulate_coin_walk(
            n_variables,
            detected_assignments,
            1,
            coin_states,
        )[1]

        self.assertAlmostEqual(
            float(compiled_probability),
            expected_probability,
            places=10,
        )

    def test_compiled_grover_iteration_matches_analytic_probability(self):
        n_variables = len(self.good.inputs)
        workspace = required_miter_ancillas(self.good, self.faulty)
        initial = np.zeros(
            1 << (n_variables + workspace),
            dtype=np.complex128,
        )
        initial[: 1 << n_variables] = 1 / np.sqrt(1 << n_variables)
        compiled_state = Statevector(initial).evolve(
            _build_grover_iteration(self.good, self.faulty)
        )
        detected_assignments = {
            assignment
            for assignment in range(1 << n_variables)
            if evaluate_miter_assignment(
                self.good,
                self.faulty,
                assignment,
            )
        }
        compiled_probability = sum(
            probability
            for basis_state, probability in enumerate(
                compiled_state.probabilities()
            )
            if basis_state & ((1 << n_variables) - 1)
            in detected_assignments
        )

        self.assertAlmostEqual(float(compiled_probability), 0.5, places=10)

    def test_b54_reports_minimum_and_positive_outcomes_from_evidence(self):
        fault = {
            "fault_number": 1,
            "status": "analyzed",
            "test_cube_count": 1,
            "resources": {"variants": {variant: {} for variant in VARIANTS}},
            "equal_t_budget_comparison": {
                "by_algorithm": {
                    "grover": {"best_success_probability": 0.4},
                    "skw": {"best_success_probability": 0.3},
                    "guided": {"best_success_probability": 0.5},
                    "static_weighted": {"best_success_probability": 0.2},
                    "lackadaisical": {"best_success_probability": 0.3},
                }
            },
        }
        outcomes = classify_b54_outcomes([fault], total_faults=1)

        self.assertEqual(
            outcomes["minimum_outcome"]["status"],
            "achieved",
        )
        self.assertEqual(
            outcomes["minimum_outcome"]["equal_t_budget_baseline"]["status"],
            "negative",
        )
        self.assertEqual(
            outcomes["positive_outcome"]["status"],
            "achieved",
        )
        self.assertEqual(
            outcomes["positive_outcome"][
                "constraint_guided_variant_status"
            ],
            "achieved",
        )
        self.assertEqual(
            outcomes["positive_outcome"][
                "fault_variant_improvements_over_skw"
            ]["guided"],
            1,
        )

    def test_b54_does_not_claim_complete_result_without_skw_coverage(self):
        fault = {
            "status": "analyzed",
            "test_cube_count": 1,
            "resources": {"variants": {variant: {} for variant in VARIANTS}},
            "equal_t_budget_comparison": {"by_algorithm": {"grover": {}}},
        }
        outcomes = classify_b54_outcomes([fault], total_faults=1)

        self.assertEqual(
            outcomes["minimum_outcome"]["status"],
            "incomplete",
        )
        self.assertEqual(
            outcomes["positive_outcome"]["status"],
            "not_verifiable",
        )
        self.assertEqual(
            outcomes["positive_outcome"][
                "constraint_guided_variant_status"
            ],
            "not_verifiable",
        )

    def test_runner_defaults_to_c17_all_faults_and_variants(self):
        args = get_arguments([])

        self.assertEqual(args.benchmark, "17")
        self.assertIsNone(args.fault)
        self.assertEqual(args.max_steps, 100)
        self.assertEqual(args.max_compile_inputs, 6)
        self.assertEqual(args.rotation_precision, 1e-8)


if __name__ == "__main__":
    unittest.main()
