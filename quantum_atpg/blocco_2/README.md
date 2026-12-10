# Block 2: geometry of ATPG test cubes

This folder implements **Block 2** of the work plan. It builds on the ATPG pipeline from Block 1 and characterizes the
geometry of assignments that detect each fault: test cubes, adjacency on the hypercube, and a comparison between the secular prediction and the SKW quantum-walk dynamics.

The workflow is:

```text
netlist ISCAS (.bench)
    -> selected fault (or all faults)
    -> Rust miter reduced to the cone
    -> classical enumeration of detecting assignments
    -> maximal test cubes and adjacency graph
    -> rank-K secular equation
    -> numerical SKW simulation on the actual solution set
    -> per-fault JSON report
```

For response parsing and the miter model, the runner reuses
[`atpg_rust_bridge.py`](../blocco_1/atpg_rust_bridge.py) and [`miter_oracle.py`](../blocco_1/miter_oracle.py) from Block 1 rather than duplicating them in this folder. The SKW part of Block 2 does not build a Qiskit circuit with the miter ancilla: it directly simulates the position-coin register, applying the classical set of relevant patterns as the marking predicate in the simulation.

## 1. Notation and scope

For a fault $f$, the miter compares the fault-free circuit $C$ with the
faulty circuit $C_f$. The detection predicate is

$$
g_f(x)=\bigvee_{j=1}^{q}
       \left(C_j(x)\oplus C_{f,j}(x)\right).
$$

The Rust pipeline removes primary inputs outside the fault cone. In
this folder:

- $L$ is the number of primary inputs in the **reduced cone**;
- $N=2^L$ is the number of vertices in the search space;
- $S_f=\{x\in\{0,1\}^L:g_f(x)=1\}$ is the set of assignments that detect
  the fault;
- $K=|S_f|$ is the number of marked vertices;
- $c$ is the number of don't-care inputs in a test cube.

$L$ should not be confused with the number of inputs in the full netlist. Assignment
strings and cube patterns follow the input order in
`miter.good.inputs`: the character at position zero corresponds to the first
cone input, which is also the least significant bit in the
integer representation used by the bridge.

The fault entered in the CLI is numbered starting from **1**; Rust receives an
index starting from **0**. If the `fault` argument is omitted, the runner attempts to
analyze all faults in the benchmark. A fault that does not reach any
primary output is reported as unobservable; other export errors
are not ignored.

## 2. Getting started and structure

Open PowerShell and change to `blocco_2`:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_2
```

Prepare the Python environment and check that Rust/Cargo is available:

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
cd C:\Users\Studio\Desktop\tesi\atpg\atpg_rust
cargo test
```

To run the default configuration without arguments:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_2
.\venv\Scripts\python.exe .\run_pipeline2.py
```

The runner selects C17 (`17`) and analyzes all faults. It uses the default limits
`--max-walk-inputs 12`, `--max-secular-solutions 64`, and
`--max-steps 1000`; the step limit is a maximum, while the
effective horizon is normally determined by the secular prediction. The report is
written to
`blocco_2\risultati\c17_to_iscas89_atlanta_all_blocco2.json`.

The bridge runs `cargo run` and uses the Rust miter exporter. To analyze
fault 1 of C17:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_2
.\venv\Scripts\python.exe .\run_pipeline2.py 17 1
```

The first argument, if provided, can be the number of a converted ISCAS
benchmark or a path to a `.bench` file. If omitted, C17 is used.
If the fault is omitted, the runner attempts to analyze all faults:

```powershell
.\venv\Scripts\python.exe .\run_pipeline2.py 17
.\venv\Scripts\python.exe .\run_pipeline2.py C:\dati\circuito.bench 4
```

The main files are:

| File | Role |
|---|---|
| [`run_pipeline2.py`](./run_pipeline2.py) | CLI, per-fault orchestration, and report writing |
| [`atpg_rust_bridge.py`](../blocco_1/atpg_rust_bridge.py) | Rust invocation, JSON decoding, and miter validation (reused) |
| [`miter_oracle.py`](../blocco_1/miter_oracle.py) | Boolean miter model and predicate evaluation (reused) |
| [`test_cube_analysis.py`](./test_cube_analysis.py) | maximal-cube enumeration and adjacency statistics |
| [`skw_analysis.py`](./skw_analysis.py) | free spectrum, secular equation, and SKW simulation |
| [`tests/test_block2.py`](./tests/test_block2.py) | unit tests for cubes, walk, and secular roots |

`run_pipeline2.py` adds the `blocco_1` folder to the import path and uses the shared modules listed above. There is no need to duplicate `grover.py` or the Block 1 runner here, because this block studies test-cube geometry and SKW dynamics rather than comparing circuit executions of Grover and SKW.

## 3. Pipeline steps

The entry point is
[`run_pipeline`](./run_pipeline2.py), launched by `main`.

1. **Benchmark resolution.** `get_benchmark` accepts a `.bench` path or the number of a benchmark in the Rust folder `benchmarks/converted_to_atlanta_iscas89`.
2. **Fault-miter export.** `_load_fault` calls
   `load_miter_from_atpg_rust` with `enumerate_solutions=True`. Rust builds the fault list, selects the requested fault, injects it, finds the cone reaching observable outputs, and returns the `good` and `faulty` circuits and cone inputs in JSON.
3. **Pattern enumeration.** Enumeration is
   intentional: `solution_assignments` contains every $x$ for which
   $g_f(x)=1$. Rust rejects enumeration if the cone has more than 20 inputs. This is a limit of the Rust exporter; it does not mean that simulating a walk with 20 inputs is practical.
4. **Cube extraction.** `enumerate_test_cubes` starts from the relevant assignments and iteratively combines sibling cubes, which are identical except for one fixed bit, replacing that bit with `-`. It retains cubes that cannot be generalized further: the **maximal cubes** (prime implicants) entirely contained in $S_f$.
5. **Geometry.** `analyze_solution_geometry` builds the graph induced by $S_f$ on the hypercube and derives degrees, edges, connected components, and isolated vertices. It also calculates overlaps and adjacencies between maximal cubes.
6. **Secular prediction.** `secular_prediction` builds the Fourier blocks of the free walk, numerically solves the secular equation associated with the actual set of $K$ marked vertices, and derives the first relevant positive phase.
7. **SKW simulation.** `simulate_skw` propagates amplitudes over time and measures the total probability of being in $S_f$ at every iteration. The horizon extends up to twice the predicted number of iterations, with a minimum of 10 steps, and is limited by `--max-steps`.
8. **Report.** For each fault, the inputs, solutions, cubes, geometric statistics, secular roots, and simulation results are saved to a JSON file.

## 4. Test cube: definition and code mapping

A partial pattern $q\in\{0,1,-\}^L$ defines the cube

$$
Q(q)=\{x\in\{0,1\}^L:
       x_i=q_i\ \text{for every position }i\text{ where }q_i\ne-\}.
$$

The symbol `-` indicates a don't-care input: at that position, the value
can be either 0 or 1 and is not fixed by the pattern.

The pattern is a test cube for fault $f$ if every extension detects the
fault:

$$
Q(q)\subseteq S_f.
$$

If $c$ positions are `-`, the cube has dimension $c$ and contains $2^c$
assignments:

$$
c(q)=|\{i:q_i=-\}|,\qquad |Q(q)|=2^{c(q)}.
$$

The code represents a cube as the integer pair `(value, fixed_mask)`.
A bit set to 1 in `fixed_mask` is fixed; a bit set to 0 is a don't-care. The cube contains $x$ when

$$
(x\mathbin{\&}\texttt{fixed\_mask})=\texttt{value}.
$$

The iterative algorithm in `enumerate_test_cubes` is a form of
Quine--McCluskey: two patterns with the same mask are combined when they differ in exactly one fixed bit. The resulting cubes are deduplicated at every level. A cube that was not combined at the last reachable level is maximal. The runner also verifies that the union of maximal cubes covers all assignments in $S_f$.

Maximal cubes **can overlap**. Therefore, the sum of their cardinalities is not necessarily $K$ and should not be interpreted as a count of unique solutions. `solution_count` reports $K$, while each element of `test_cubes` describes a cube with its pattern, dimension, cardinality, and names of don't-care inputs.

## 5. Geometry and reciprocal adjacency

Solutions are vertices of the Boolean hypercube $Q_L$. Two vertices are
adjacent if they differ in exactly one bit. The graph induced by the solutions is

$$
G_f=(S_f,E_f),\qquad
E_f=\{\{x,y\}:x,y\in S_f,\ d_H(x,y)=1\},
$$

where $d_H$ is the Hamming distance. Edges are undirected, so
adjacency is reciprocal. For each solution $x$, the degree is

$$
\deg_f(x)=|\{i\in\{0,\ldots,L-1\}:x\oplus 2^i\in S_f\}|.
$$

`geometry.solution_graph` reports:

- number of vertices $K$ and undirected edges;
- number of connected components and isolated vertices;
- average degree and degree distribution.

For a pair of cubes, the code records:

- an **overlap** if they share at least one assignment from $S_f$;
- an **adjacency** if there is an edge $\{x,y\}\in E_f$ with $x$ covered by
  the first cube and $y$ by the second, or vice versa.

Cube adjacencies are therefore derived from the solution graph, not
from the distance between pattern strings alone. `dimension_distribution`
counts maximal cubes by value of $c$; it is not a partition of the
solutions.

## 6. SKW walk: operators and simulation

The position register has $N=2^L$ vertices $x\in\{0,1\}^L$; the coin register
has $L$ directions $d\in\{0,\ldots,L-1\}$. The uniform coin state is

$$
|s_C\rangle=\frac{1}{\sqrt L}\sum_{d=0}^{L-1}|d\rangle,
$$

and the Grover coin is

$$
G_C=2|s_C\rangle\langle s_C|-I_C.
$$

Acting on the directional amplitudes $\alpha_{d,x}$ at a vertex, this coin
performs an inversion about the local mean:

$$
\alpha_{d,x}\longmapsto 2\bar\alpha_x-\alpha_{d,x},\qquad
\bar\alpha_x=\frac1L\sum_d\alpha_{d,x}.
$$

The flip-flop shift moves the vertex in the direction indicated by the coin:

$$
S|d,x\rangle=|d,x\oplus e_d\rangle,\qquad S^2=I.
$$

Let

$$
\Pi_f=\sum_{x\in S_f}|x\rangle\langle x|
$$

be the projector onto solution positions. The SKW marked coin applies $G_C$
to unmarked positions and $-I_C$ to marked positions:

$$
C_f=G_C\otimes(I_P-\Pi_f)-I_C\otimes\Pi_f,\qquad
U_f=S\,C_f.
$$

Defining $|\mu_x\rangle=|s_C\rangle|x\rangle$ and the free walk
$U_0=S(G_C\otimes I_P)$, the same evolution can be written as

$$
U_f=U_0\left(I-2\sum_{x\in S_f}|\mu_x\rangle\langle\mu_x|\right).
$$

The phase changes only on the uniform-coin component of marked
positions; this is the SKW marking, not a phase applied indiscriminately
to all coin components.

`simulate_skw` stores the amplitudes in an array $\psi[x,d]$, initialized
uniformly:

$$
\psi_0[x,d]=\frac{1}{\sqrt{NL}}.
$$

Each iteration performs the following two steps:

1. **Marked coin.** If $x\notin S_f$, apply the local inversion about
   the mean. If $x\in S_f$, change the sign of all directions:

   $$
   \psi'[x,d]=
   \begin{cases}
   2\bar\psi_x-\psi[x,d],&x\notin S_f,\\
   -\psi[x,d],&x\in S_f.
   \end{cases}
   $$

2. **Shift.** For each direction $d$, move the amplitude from $x$ to
   $x\oplus e_d$:

   $$
   \psi_{\mathrm{nuova}}[x\oplus e_d,d]=\psi'[x,d].
   $$

The success probability measured at iteration $t$ is

$$
P_f(t)=\sum_{x\in S_f}\sum_{d=0}^{L-1}|\psi_t[x,d]|^2.
$$

The code evaluates $P_f(t)$ for $t=0,\ldots,T$ and reports the maximum observed
within the window, not the global maximum if the window was truncated.
This is a numerical simulation of position-coin dynamics; it is not
a measurement on quantum hardware and does not construct the ancilla of the
reversible miter circuit.

## 7. Secular equation and prediction

### 7.1 Single rank-one reflection

Let the free walk be diagonalized as

$$
U_0=\sum_j e^{i\varphi_j}|v_j\rangle\langle v_j|
$$

and let $|\mu\rangle$ be a normalized marked state with spectral weights
$w_j=|\langle v_j|\mu\rangle|^2$. For
$U=U_0(I-2|\mu\rangle\langle\mu|)$, the secular condition is

$$
\sum_j w_j\cot\left(\frac{\omega-\varphi_j}{2}\right)=0,
\qquad e^{i\omega}\notin\operatorname{spec}(U_0).
$$

When the search phase is small, the text uses the approximation

$$
\omega\simeq2\sqrt{\frac{w_0}{\Lambda}},\qquad
\Lambda=\sum_{\varphi_j\ne0}
       \frac{w_j}{\sin^2(\varphi_j/2)}.
$$

For $w_0=K/N$, the first-order time and success probability are

$$
t^\star\simeq\frac{\pi}{2\omega}
       \simeq\frac{\pi}{4}\sqrt{\frac{N\Lambda}{K}},
\qquad
p^\star\simeq\frac1\Lambda.
$$

These are spectral estimates: in particular, $p^\star\simeq1/\Lambda$ is not an exact formula for an arbitrary set of solutions.

### 7.2 Actual set of $K$ solutions

With multiple marked positions, the SKW reflection acts on the subspace spanned by all states $|\mu_x\rangle$, not on a single vector. Let

$$
V=\big[|\mu_{x_1}\rangle\ \cdots\ |\mu_{x_K}\rangle\big],
\qquad
U_f=U_0(I-2VV^\dagger),
$$

then the secular condition becomes matrix-valued. If $P_j$ is the projector
onto the eigenspace of $U_0$ with phase $\varphi_j$, define

$$
M_{ab}(\omega)=
\sum_j\cot\left(\frac{\omega-\varphi_j}{2}\right)
       \langle\mu_{x_a}|P_j|\mu_{x_b}\rangle.
$$

For a phase that is not in the free spectrum, the relevant roots
satisfy

$$
\det M(\omega)=0.
$$

This is the rank-$K$ extension used in the code to avoid replacing
the actual solution set with an isolated solution or a single
cube. For $K=1$, it reduces to the previous scalar sum. The matrix is
constructed using the Fourier blocks of the hypercube:

$$
|\chi_k\rangle=\frac1{\sqrt N}
       \sum_x(-1)^{k\cdot x}|x\rangle,\qquad
U_{0,k}=D_kG_C,\qquad
(D_k)_{dd}=(-1)^{k_d}.
$$

The block eigenvectors provide the phases $\varphi_j$ and the elements
$\langle\mu_{x_a}|P_j|\mu_{x_b}\rangle$. The code evaluates the eigenvalues of the Hermitian matrix $M(\omega)$ in intervals bounded by the free-walk phases and finds the zeros by bisection. `roots` in the JSON reports the phases found and the overlap of the root vector with the uniform
combination of solutions; the time is estimated from the first positive phase with nonzero overlap.

The conversion from phase to an integer number of iterations is:

$$
t_{\mathrm{pred}}=
\operatorname{round}\left(\frac{\pi}{2\omega_{\min}}\right).
$$

To compare the small-phase estimate with the simulated dynamics, the code
also reports

$$
\Lambda_{\mathrm{eff}}=\frac{4K}{N\omega_{\min}^2},
\qquad
p_{\mathrm{pred}}\simeq\frac{1}{\Lambda_{\mathrm{eff}}}.
$$

This $\Lambda_{\mathrm{eff}}$ is derived from the first-order relation
between $\omega$, $K/N$, and $\Lambda$; for large sets or irregular geometries
it may poorly describe the actual maximum. Comparing it with
$P_f(t_{\mathrm{pred}})$ and the numerical maximum is precisely the check
required by Block 2, not a guarantee that the estimate is accurate.

### 7.3 Cubes as a reference geometric case

If the marked set is a single subcube of dimension $c$, then
$K=2^c$. As a spectral reference,

$$
\Lambda_c=
\frac{K}{N}\sum_{w=1}^{L-c}
       \binom{L-c}{w}\frac{L}{w}
\simeq\frac{2L}{L-c},
\qquad c<L.
$$

This approximation gives

$$
t^\star\simeq\frac{\pi}{4}
       \sqrt{\frac{2L}{L-c}\frac{N}{K}},
\qquad
p^\star\simeq\frac1{\Lambda_c}.
$$

Block 2 does not, however, replace the actual set with this single-cube formula: different cubes can overlap, and their vertices can be adjacent. The rank-$K$ secular matrix and the simulation use the actual union of relevant assignments.

## 8. Mapping between formulas and code

| Quantity or step | Implementation |
|---|---|
| $g_f(x)$ and relevant assignments $S_f$ | Rust miter JSON; decoding in [`atpg_rust_bridge.py`](../blocco_1/atpg_rust_bridge.py) |
| $K=|S_f|$, $N=2^L$ | `analyze_fault` in [`run_pipeline2.py`](./run_pipeline2.py) |
| $Q(q)\subseteq S_f$ and $c=|\{i:q_i=-\}|$ | [`enumerate_test_cubes`](./test_cube_analysis.py) |
| $G_f=(S_f,E_f)$ and $d_H(x,y)=1$ | [`analyze_solution_geometry`](./test_cube_analysis.py) |
| $G_C=2|s_C\rangle\langle s_C|-I$ and $S|d,x\rangle=|d,x\oplus e_d\rangle$ | [`simulate_skw`](./skw_analysis.py) |
| $U_f=U_0(I-2VV^\dagger)$ and $\det M(\omega)=0$ | [`secular_prediction`](./skw_analysis.py) |
| $P_f(t)=\sum_{x\in S_f,d}|\psi_t[x,d]|^2$ | `simulate_skw` and `analyze_skw` in [`skw_analysis.py`](./skw_analysis.py) |
| Per-fault processing and final JSON | [`run_pipeline`](./run_pipeline2.py) and `main` |

## 9. CLI, limits, and interpretation of results

The CLI exposes three numerical limits and the output path:

```powershell
.\venv\Scripts\python.exe .\run_pipeline2.py 17 1 `
  --max-walk-inputs 12 `
  --max-secular-solutions 64 `
  --max-steps 1000 `
  --output .\risultati\c17_fault1.json
```

| Option | Default | Effect |
|---|---:|---|
| `benchmark` | `17` (C17) | Circuit number or `.bench` path; defaults to C17 if omitted |
| `fault` | all | Fault to analyze, numbered from 1; if omitted, all faults are analyzed |
| `--max-walk-inputs` | 12 | Above $L$, the runner retains cubes and geometry but does not run the SKW simulation |
| `--max-secular-solutions` | 64 | Above $K$, it does not build/diagonalize the dense secular matrix; the simulation can still run |
| `--max-steps` | 1000 | Limits simulated steps; the reported maximum is only for the window actually computed |
| `--output` | automatic | JSON file, defaulting to `blocco_2/risultati/` |

Rust enumeration is exponential and limited to 20 inputs in the cone. The
SKW simulation stores $L2^L$ complex amplitudes; the default of 12 is a
practical safeguard and can be changed with memory requirements in mind.
The secular equation is solved using a dense $K\times K$ matrix, hence the
configurable limit on $K$. A reached limit is recorded in the
report status rather than silently replaced with an estimate.

The default JSON contains `format_version`, the benchmark, fault count, and one entry for each fault:

- `fault`, `fault_number`, `status`, and `miter_seconds`;
- `n_variables`, `n_positions`, `solution_count`, and
  `solution_assignments`;
- `test_cubes`, with `pattern`, `dimension`, `size`, and `dont_care_inputs`;
- `geometry.solution_graph` and `geometry.test_cubes`;
- `skw.secular_prediction`, with `roots`, phase, iterations, and estimated
  probability;
- `skw.simulation`, with horizon, best iteration in the window,
  maximum observed probability, and probability at the predicted time.

At the end, the runner prints a summary with the benchmark, counts of reported/analyzed/unobservable faults, JSON path, and one line per fault. The table shows status, $K$, number of cubes, secular status, iteration of the maximum observed probability, and $P_{\max}$; for unanalyzed faults, it shows the status and marks the other columns as not applicable.

For $K=0$, there are no cubes and the simulated success probability is zero.
For $K=N$, all positions are marked and the case is returned
directly. If the fault does not reach primary outputs, the status is
`not_observable_at_primary_outputs`.

The JSON contains the results of classical geometry analysis and numerical
simulation of SKW dynamics; it is not a hardware measurement. The simulation does not
measure the gate or ancilla cost of the reversible miter. Guided-coin
variants are implemented separately in **Block 3**; resource estimation is covered in **Block 4**.

## 10. Tests

From the `blocco_2` folder:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s .\tests -v
```

The tests verify cube coverage and size, reciprocal adjacencies, the $K=0$ and $K=N$ cases, SKW dynamics, and correspondence between secular roots and the explicit spectrum on small hypercubes.
