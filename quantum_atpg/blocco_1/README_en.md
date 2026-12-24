# Block 1: Quantum ATPG - Operational Guide and Implementation

This directory implements **Block 1**:

```text
ISCAS netlist (.bench)
    -> Rust parser/DAG
    -> stuck-at fault list
    -> selected fault and reduced cone
    -> reversible miter
    -> Grover and coined quantum walk SKW
    -> sampled candidate and classical verification
```

The Rust project reuses parsing, fault generation, DAG construction, and Boolean simulation. Python adapts the JSON exported by Rust and constructs the quantum oracle; it does not repeat ISCAS parsing or ATPG simulation.

## 1. Prerequisites

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_1
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
cargo --version
cd C:\Users\Studio\Desktop\tesi\atpg\atpg_rust
cargo test
```

The Python bridge automatically runs `cargo run`; the first run may compile the Rust binary, while later runs reuse the local build.

## 2. Pipeline

1. Rust parses the `.bench` netlist and builds the `Netlist`.
2. Rust builds the DAG and generates stuck-at faults on wires and branches.
3. The fault number in the Rust list starts at 1. Python and Rust miter APIs use a zero-based fault index.
4. Rust injects the fault and determines observable primary outputs.
5. Rust traces backward to the necessary cone and exports only the reduced good and faulty circuits.
6. Python builds the Tseitin-CNF predicate and reversible oracle.
7. [`grover.py`](./grover.py) runs Grover; [`qw_skw.py`](./qw_skw.py) runs the SKW walk.
8. Measured patterns are checked against the miter classically.

The detection predicate for fault \(f\) is

\[
g_f(x)=\bigvee_{j=1}^{q}\left(C_j(x)\oplus C_{f,j}(x)\right).
\]

An assignment \(x\) detects the fault if \(g_f(x)=1\). The miter is not itself a search or a solution list.

## 3. Reversible Oracle

Rust exports the gates of the good and faulty circuits but not the miter solution assignments. Python creates:

- gate variables for the two circuits;
- XOR variables comparing corresponding outputs;
- one detection flag equal to the OR of all mismatch bits.

The internal ancillas are computed reversibly from the cone inputs and restored to zero after marking the result. The search register contains only the \(L\) inputs of the reduced cone.

The implementation uses **compute-mark-uncompute**. Gate constraints are true by construction; the oracle only marks the final detection predicate and clears the intermediates. Searching over both inputs and internal CNF variables would enlarge the search space and alter the SKW graph.

The Rust JSON is decoded by [`atpg_rust_bridge.py`](./atpg_rust_bridge.py). The Boolean model and reversible oracle are in [`miter_oracle.py`](./miter_oracle.py). The pipeline in [`run_pipeline.py`](./run_pipeline.py) sends the same miter to Grover and SKW.

## 4. Grover

Let \(L\) be the number of cone inputs and \(N=2^L\). Let \(K=|\{x:g_f(x)=1\}|\). Grover starts from

\[
|s\rangle=\frac1{\sqrt N}\sum_x|x\rangle
\]

and applies the phase oracle

\[
O_f|x\rangle=(-1)^{g_f(x)}|x\rangle
\]

followed by the diffuser \(D=2|s\rangle\langle s|-I\). If \(K\) is known, the ideal success probability after \(k\) iterations is

\[
P_k=\sin^2((2k+1)\theta),\qquad
\sin^2\theta=K/N.
\]

Block 1 does not know \(K\) in advance. The Grover runner uses quantum counting to estimate it and applies phase matching when the estimate is usable. Counting is finite-confidence: \(K=0\) remains inconclusive and is not classified as undetectable.

For complete enumeration in Blocks 2-4, [`enumerate_miter_solutions_quantum`](./grover.py) makes one Grover attempt and completes the set with exact in-memory Boolean evaluations. Repeating Grover for every witness cannot avoid the full-space scan needed to guarantee a complete list. Completion remains exhaustive and costs \(O(2^L)\) evaluations, but avoids simulating and compiling a reversible-oracle circuit for every assignment; it is not Grover with a quantum speedup. This complete enumeration uses the Statevector simulator instead of Aer.

## 5. SKW Quantum Walk

The hypercube has \(N=2^L\) positions and \(L\) coin directions. The uniform position and coin states are

\[
|\psi_0\rangle=|s\rangle|s_C\rangle,\qquad
|s_C\rangle=\frac1{\sqrt L}\sum_{d=0}^{L-1}|d\rangle.
\]

For non-solutions, the coin is the Grover reflection
\[
G_C=2|s_C\rangle\langle s_C|-I_C.
\]
For marked solutions, it is \(-I_C\). The flip-flop shift is
\[
S|d,x\rangle=|d,x\oplus e_d\rangle,
\]
and each iteration applies \(C_F\), then \(S\).

The implementation is in [`qw_skw.py`](./qw_skw.py). The Qiskit circuit uses position, coin, and miter ancilla registers. For configurations for which the theory does not prove unit success probability, the runner reports `not_proven`.

## 6. Running

From `blocco_1`:

```powershell
.\venv\Scripts\python.exe .\run_pipeline.py
```

The script prompts for the benchmark and Rust fault number unless they are supplied as arguments. Benchmarks already converted are under `atpg/atpg_rust/benchmarks/converted_to_atlanta_iscas89/`.

```powershell
cargo run -- fault_list 17
cargo run -- miter_json "benchmarks\converted_to_atlanta_iscas89\c17_to_iscas89_atlanta.bench" 0
```

For C17, fault 1 is represented by Rust index `0`. The reduced cone has four inputs and one output in the shipped example. The complete solution set for Blocks 2-4 is obtained iteratively or through exhaustive oracle completion; Block 1 searches for only one detected test.

Typical C17 example output:

| Algorithm | Best iteration | Success probability | Assignment |
|---|---:|---:|---|
| Grover | 0 | 0.5625 | `1000` |
| SKW | 2 | 0.5625 | `1101` |

These are statevector simulations and CPU timings, not hardware execution times.

## 7. Search Behavior

Both standard runners use an increasing Boyer-like search interval. They verify each sampled assignment with the miter and, for SKW, also inspect adjacent positions. Grover uses counting and amplitude amplification. SKW reports `not_proven` unless unit success is guaranteed for the particular configuration.

The pipeline never uses Rust solution enumeration. Searching for a single test applies at most a finite Boyer budget, with additional attempts at the final interval. A failed search is not evidence that the fault is undetectable.

## 8. Limitations

- Statevector simulation and counting have exponential time and memory requirements.
- \(L\) is the reduced-cone size, not the total netlist input count.
- Exactness requires a usable \(K\) estimate and a proved walk guarantee.
- Exhaustive completion is exponential and is used only to obtain complete sets in later blocks.
- Miter ancillas and routing cost are not included in hardware performance claims.

## 9. Tests

```powershell
.\venv\Scripts\python.exe -m unittest discover -s .\tests -v
```
