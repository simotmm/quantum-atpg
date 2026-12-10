# quantum-atpg

Repository of tools and experiments for **Automatic Test Pattern Generation (ATPG)** on ISCAS/Atalanta combinational circuits. The project brings together a classical ATPG generator in Rust, Atalanta tools for validation, and experiments studying Grover and quantum walks to find patterns that detect stuck-at faults.

## Componenti

| Path | Description |
|---|---|
| [`atpg/atpg_rust/`](atpg/atpg_rust/) | Rust ATPG engine: netlist parsing, fault generation and simulation, pseudo-random patterns, SAT search, and pattern-set minimization. Includes benchmarks and tests. |
| [`atpg/atpg_atlanta/`](atpg/atpg_atlanta/) | Source code and versions from the Atalanta family, also used to compare and validate generated patterns. |
| [`atpg/commutations_maximizer/`](atpg/commutations_maximizer/) | Standalone Rust utility that searches for pairs of assignments with many signal transitions (up to 5 inputs). |
| [`atpg/scripts/`](atpg/scripts/) | Windows `.bat` scripts for running Rust ATPG, Atalanta, and comparison and fault-list generation workflows. |
| [`atpg/validation_results/`](atpg/validation_results/) | Undetected-fault lists produced for the validation benchmarks. |
| [`quantum_atpg/`](quantum_atpg/) | Python experiments organized into four blocks: Grover/SKW pipeline, test-cube geometry, quantum-walk variants, and resource estimation. |

## Workflow

The classical workflow starts from a `.bench` netlist, generates test patterns, and checks which stuck-at faults they detect. For the remaining faults, the Rust engine uses SAT formulas to search for assignments that distinguish the outputs of the fault-free circuit from those of the faulty circuit. Results can be compared with Atalanta.

The `quantum_atpg` part reuses the parser and miter export from the Rust project. For each fault, the miter expresses whether at least one output differs between the fault-free and faulty circuits; the runners use it to analyze Grover, the SKW quantum walk, and the variants described in each block's README.

## Quick start

### Rust ATPG

Rust and Cargo are required. From PowerShell, at the repository root:

```powershell
cd .\atpg\atpg_rust
cargo test
cargo build --release
cargo run --release -- -h
```

See [`atpg/atpg_rust/README.md`](atpg/atpg_rust/README.md) for details on options, algorithms, formats, and outputs.

### Quantum pipelines

Python is required; dependencies are specific to each block and are listed in its `requirements.txt`. For example, for Block 1:

```powershell
cd .\quantum_atpg\blocco_1
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe .\run_pipeline.py
```

The other blocks have their own runners and instructions:

- [Block 1 — ATPG, Grover, and SKW pipeline](quantum_atpg/blocco_1/README.md)
- [Block 2 — test cubes and solution geometry](quantum_atpg/blocco_2/README.md)
- [Block 3 — quantum-walk variants](quantum_atpg/blocco_3/README.md)
- [Block 4 — resource estimation and comparison](quantum_atpg/blocco_4/README.md)

The blocks use C17 and analyze all faults by default; their READMEs describe how to select a specific benchmark or fault. Cargo must be available to run the bridges to Rust.

### Validation scripts

The scripts in `atpg\scripts\` are Windows batch files and should be run from the repository root. For example:

```powershell
.\atpg\scripts\run_atpg_rust.bat 3
.\atpg\scripts\run_atalanta_with_rust_inputs.bat 3
```

The number selects a benchmark according to the mapping defined in the script. For current commands and prerequisites, see [`atpg/README.md`](atpg/README.md).

## Note on the quantum experiments

The Grover and quantum-walk curves in the blocks are obtained through numerical/classical simulations of states or amplitudes. They do not represent executions on quantum hardware. The resource estimates in Block 4 are model-dependent and do not include noise, hardware routing, or error correction.
