# Quantum ATPG: Overview of the Four Blocks

This directory contains four implementation blocks that study Grover and coined quantum walks for automatic test pattern generation (ATPG). The workflow starts with ISCAS circuits in `.bench` format, analyzes stuck-at faults, and uses a **miter** between the correct circuit and the faulty circuit to identify input assignments that detect each fault.

## The Four Blocks

### Block 1 - ATPG Pipeline and Quantum Search

Reads the benchmark and fault list through the shared Rust project, selects a fault, and reduces the circuit to the observable cone. It exports a reversible miter and uses it as an oracle for a Grover runner and an SKW runner. Measured assignments are verified classically. Exact mode uses counting/amplitude amplification for Grover and explicitly reports when SKW exactness is not provable.

Details and commands: [Block 1 README](./blocco_1/README_en.md).

### Block 2 - Test-Cube Geometry

Obtains the assignments that detect each fault through iterative search and exhaustive completion using the oracle, then groups them into maximal test cubes. It analyzes solution dimensions, adjacency, and geometry on the hypercube, and compares the secular-equation prediction with a numerical SKW simulation. Completion can require up to \(2^L\) queries and is not a quantum search with a speedup.

Details and commands: [Block 2 README](./blocco_2/README_en.md).

### Block 3 - Quantum-Walk Variants

Compares three SKW-walk variants on ATPG miters: lackadaisical (with a loop), static weighted coin using SCOAP priorities, and position-dependent coin guided by miter mismatches. It compares them with standard SKW, Grover, and WalkSAT. The guided coin is a heuristic simulation that precomputes information over the complete space and is not a scalable construction of a quantum oracle.

Details and commands: [Block 3 README](./blocco_3/README_en.md).

### Block 4 - Resource Estimation

Estimates resources per iteration for Grover, SKW, and the three Block 3 variants: qubits, gates, T-count, and depth. When possible, circuits are compiled with Qiskit; beyond a configured threshold, an analytical logical estimate is used. The pipeline also compares probabilities at equal T-count budgets and evaluates the outcomes defined in the work plan.

Details and commands: [Block 4 README](./blocco_4/README_en.md).

## How the Blocks Connect

```text
ISCAS circuit (.bench)
        |
        v
Rust: parsing, fault list, fault injection, and cone miter
        |
        +--> Block 1: reversible oracle, Grover, and SKW
        |
        +--> Block 2: solutions, test cubes, and geometry
        |
        +--> Block 3: walk variants and WalkSAT baseline
        |
        +--> Block 4: circuits, resource estimates, and equal-T comparison
```

The miter and Python-to-Rust bridge are shared. Subsequent blocks reuse test-cube analysis and SKW dynamics where indicated in their respective README files. Generated reports are stored in each block's `risultati/` directory.

## Quick Start

Each block has its own `requirements.txt` and complete instructions in its README. Python and Rust/Cargo are generally required. The shared Rust project is in the sibling directory `atpg/atpg_rust`. From a block directory, create the environment and install dependencies with:

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

The runners are `run_pipeline.py`, `run_pipeline2.py`, `run_pipeline3.py`, and `run_pipeline4.py`, respectively. Blocks 2, 3, and 4 default to C17 and all faults. For Block 1, consult its README for interactive options and behavior.

## Interpretation

Grover and walk simulations use classical numerical propagation of amplitudes; they are not executions on quantum hardware. Exhaustive completion used to obtain complete solution sets in Blocks 2-4 is not a quantum search procedure and can cost \(O(2^L)\). Block 4 estimates and compilations describe the model documented in its README and do not include noise, hardware routing, or error correction.
