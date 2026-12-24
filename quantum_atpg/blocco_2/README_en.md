# Block 2: ATPG Test-Cube Geometry

This directory implements **Block 2** of the work plan. It starts from the Block 1 ATPG pipeline and characterizes the assignments that detect each fault: maximal test cubes, hypercube adjacency, secular-equation predictions, and numerical SKW dynamics.

Pipeline:

```text
ISCAS netlist (.bench)
    -> selected fault (or all faults)
    -> Rust cone miter
    -> complete detection-assignment enumeration
    -> maximal test cubes and adjacency graph
    -> rank-K secular equation
    -> numerical SKW simulation
    -> JSON report
```

The miter and Rust bridge are reused from Block 1. The SKW portion simulates the position/coin state directly and applies the real solution set as the classical marking predicate; it does not build a Qiskit miter circuit with ancillas.

## 1. Notation

For fault \(f\), the miter compares the correct circuit \(C\) with the faulty circuit \(C_f\):

\[
g_f(x)=\bigvee_{j=1}^{q}\left(C_j(x)\oplus C_{f,j}(x)\right).
\]

- \(L\): number of inputs in the reduced cone;
- \(N=2^L\): number of search vertices;
- \(S_f=\{x:g_f(x)=1\}\): assignments detecting the fault;
- \(K=|S_f|\): number of marked vertices;
- \(c\): number of don't-care inputs in a test cube.

CLI fault numbers start at 1, while Rust receives a zero-based index. Without a fault argument, the runner analyzes all faults. Faults not reaching a primary output are reported explicitly.

## 2. Setup and Run

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_2
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
cd C:\Users\Studio\Desktop\tesi\atpg\atpg_rust
cargo test
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_2
.\venv\Scripts\python.exe .\run_pipeline2.py
```

The default run analyzes C17 and all faults:

```powershell
.\venv\Scripts\python.exe .\run_pipeline2.py 17
.\venv\Scripts\python.exe .\run_pipeline2.py 17 1
.\venv\Scripts\python.exe .\run_pipeline2.py C:\data\circuit.bench 4
```

Main files:

| File | Role |
|---|---|
| [`run_pipeline2.py`](./run_pipeline2.py) | CLI, fault orchestration, and report writing |
| [`atpg_rust_bridge.py`](../blocco_1/atpg_rust_bridge.py) | Rust invocation and miter decoding |
| [`miter_oracle.py`](../blocco_1/miter_oracle.py) | Boolean miter model |
| [`test_cube_analysis.py`](./test_cube_analysis.py) | Cube and adjacency analysis |
| [`skw_analysis.py`](./skw_analysis.py) | Secular equation and numerical SKW simulation |
| [`tests/test_block2.py`](./tests/test_block2.py) | Unit tests |

## 3. Pipeline

1. Resolve the benchmark from a `.bench` path or converted benchmark number.
2. Export the fault miter with solution enumeration disabled.
3. Obtain all detected assignments using iterative Grover and, if needed, exhaustive oracle completion. This can require up to \(2^L\) queries and is not a quantum search with a speedup.
4. Extract maximal test cubes.
5. Build the induced solution graph and calculate degrees, components, isolated vertices, cube overlap, and adjacency.
6. Build the secular problem using the real marked set.
7. Simulate SKW amplitudes and evaluate success probability at every step.
8. Write one JSON report with detection, cubes, geometry, roots, and simulation data.

## 4. Test Cubes

A partial pattern \(q\in\{0,1,-\}^L\) defines

\[
Q(q)=\{x:x_i=q_i\text{ for every }i\text{ with }q_i\ne-\}.
\]

It is a test cube for fault \(f\) if every extension detects the fault:

\[
Q(q)\subseteq S_f.
\]

If \(c\) positions are `-`, the cube has size \(2^c\). Internally, cubes are represented as `(value, fixed_mask)`: a fixed bit is 1 in the mask, and a don't-care bit is 0.

`enumerate_test_cubes` uses iterative cube merging similar to Quine-McCluskey. Cubes that cannot be generalized further are maximal. Maximal cubes may overlap, so summing their cardinalities does not necessarily equal \(K\).

## 5. Geometry and Adjacency

Solutions form vertices of the Boolean hypercube \(Q_L\). Two vertices are adjacent if their Hamming distance is 1:

\[
G_f=(S_f,E_f),\qquad
E_f=\{\{x,y\}:x,y\in S_f,\ d_H(x,y)=1\}.
\]

The graph reports vertices, edges, connected components, isolated vertices, mean degree, and degree distribution. Two cubes are adjacent if they are connected by an edge with endpoints covered by the respective cubes. Cube adjacency is therefore derived from the induced solution graph, not only from pattern strings.

## 6. SKW Dynamics

The position register has \(N=2^L\) states and the coin register has \(L\) directions:

\[
|s_C\rangle=\frac1{\sqrt L}\sum_{d=0}^{L-1}|d\rangle,\qquad
G_C=2|s_C\rangle\langle s_C|-I_C.
\]

The flip-flop shift is

\[
S|d,x\rangle=|d,x\oplus e_d\rangle.
\]

On marked positions the coin acts as \(-I_C\); on unmarked positions it applies \(G_C\):

\[
C_f=G_C\otimes(I-\Pi_f)-I_C\otimes\Pi_f,\qquad U_f=SC_f.
\]

`simulate_skw` stores amplitudes as `psi[x,d]`, initially

\[
\psi_0[x,d]=\frac1{\sqrt{NL}}.
\]

Each iteration applies the marked coin and then the shift. The success probability is

\[
P_f(t)=\sum_{x\in S_f}\sum_{d=0}^{L-1}|\psi_t[x,d]|^2.
\]

This is a numerical amplitude simulation, not hardware execution.

## 7. Secular Equation

For a rank-one marked state \(|\mu\rangle\), the secular condition for free-walk eigenphases \(\varphi_j\) is

\[
\sum_j w_j\cot\left(\frac{\omega-\varphi_j}{2}\right)=0.
\]

For multiple solutions, the marked subspace is generated by all \(|\mu_x\rangle\), giving

\[
U_f=U_0(I-2VV^\dagger).
\]

For projectors \(P_j\) of the free walk, the matrix condition is

\[
M_{ab}(\omega)=
\sum_j\cot\left(\frac{\omega-\varphi_j}{2}\right)
\langle\mu_{x_a}|P_j|\mu_{x_b}\rangle,
\qquad
\det M(\omega)=0.
\]

The code constructs the matrix using Fourier blocks of the hypercube and searches for roots. It then converts the first relevant positive phase to a predicted iteration count:

\[
t_{\mathrm{pred}}=\operatorname{round}\left(\frac{\pi}{2\omega_{\min}}\right).
\]

The prediction is compared with the simulated probability. It is not guaranteed to be exact for irregular or overlapping solution geometries.

## 8. CLI and Limits

```powershell
.\venv\Scripts\python.exe .\run_pipeline2.py 17 1 `
  --max-walk-inputs 12 `
  --max-secular-solutions 64 `
  --max-steps 1000 `
  --output .\risultati\c17_fault1.json
```

| Option | Default | Effect |
|---|---:|---|
| `benchmark` | `17` | ISCAS number or `.bench` path |
| `fault` | all | Fault number starting at 1 |
| `--max-walk-inputs` | 12 | Skip SKW simulation above this cone size |
| `--max-secular-solutions` | 64 | Skip dense secular matrix construction above this \(K\) |
| `--max-steps` | 1000 | Maximum simulated walk steps |
| `--output` | automatic | JSON report path |

Exhaustive assignment completion can require up to \(2^L\) oracle queries. SKW stores \(L2^L\) complex amplitudes. The secular matrix is dense and \(K\times K\).

The JSON contains the benchmark, fault status, \(L\), \(N\), \(K\), solution assignments, test cubes, geometry, secular roots, and simulation values. It also records whether solutions came from Grover rounds or exhaustive oracle completion.

For \(K=0\), there are no test cubes and simulated success probability is zero. For \(K=N\), all positions are marked and the result is returned directly. If a fault is absent from primary outputs, the status is `not_observable_at_primary_outputs`.

## 9. Tests

```powershell
.\venv\Scripts\python.exe -m unittest discover -s .\tests -v
```

Tests cover cube coverage and size, reciprocal adjacency, \(K=0\) and \(K=N\), SKW dynamics, and secular roots on small hypercubes.
