# Quantum ATPG: overview of the four blocks

This folder contains four work blocks that study the application of Grover and coined quantum walks to automatic test pattern generation (ATPG). The workflow starts from ISCAS circuits in `.bench` format, analyzes stuck-at faults, and uses the **miter** between the fault-free and faulty circuits to identify input assignments that detect each fault.

## The four blocks

### Block 1 — ATPG pipeline and quantum search

Reads the benchmark and fault list through the shared Rust project, selects a fault, and reduces the circuit to its observable cone. It exports the reversible miter and uses it as an oracle for Grover and the SKW quantum walk. Measured assignments are verified classically; full solution enumeration is optional.

For details and commands: [Block 1 README](./blocco_1/README.md).

### Block 2 — Test-cube geometry

Enumerates the assignments that detect each fault and groups them into maximal test cubes. It analyzes the size, adjacency, and geometry of solutions on the hypercube, then compares the secular-equation prediction with the numerical simulation of the SKW walk.

For details and commands: [Block 2 README](./blocco_2/README.md).

### Block 3 — Quantum-walk variants

Compares three variants of the SKW walk on ATPG miters: lackadaisical (with a loop), with a static coin weighted using SCOAP, and with a position-dependent coin guided by miter mismatches. It compares them with SKW and Grover and includes WalkSAT as a classical baseline.

For details and commands: [Block 3 README](./blocco_3/README.md).

### Block 4 — Resource estimation

Estimates the resources per iteration for Grover, SKW, and the three variants from Block 3: qubits, gates, T-count, and depth. It compiles circuits with Qiskit when possible; above the configured threshold it uses an analytical logical estimate. It also compares probabilities at equal T budgets and evaluates the outcomes defined in the work plan.

For details and commands: [Block 4 README](./blocco_4/README.md).

## How the blocks fit together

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
        +--> Block 4: circuits, resource estimation, and equal-T-budget comparison
```

The miter and the Python bridge to Rust are shared; where indicated in their respective READMEs, later blocks also reuse the test-cube analyses and SKW dynamics. Generated reports are saved in each block's `risultati/` folder.

## Quick start

Each block has its own `requirements.txt` and complete instructions in its README. In general, Python and Rust/Cargo are required; the shared Rust project is in the sibling folder `atpg/atpg_rust`. From a block's folder, create the environment and install its dependencies with:

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

The runners are `run_pipeline.py`, `run_pipeline2.py`, `run_pipeline3.py`, and `run_pipeline4.py` in their respective folders. Blocks 2, 3, and 4 use C17 and all faults by default; for Block 1, see the options and interactive behavior described in its README.

## Interpretation note

The walk and Grover simulations are numerical/classical simulations of amplitudes, not executions on quantum hardware. The estimates and compilations in Block 4 describe the model documented in its README and do not include noise, hardware routing, or error correction.
