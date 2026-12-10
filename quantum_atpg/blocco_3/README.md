# Block 3: quantum walks with guided coins

This folder implements **Block 3** of the work plan: it compares three modifications to coined quantum walks on the hypercube using real ATPG miters:

1. **Lackadaisical** walk, with a weighted loop direction;
2. walk with a **static weighted coin**, with priorities derived from **SCOAP**;
3. walk with a **position-dependent coin**, guided by miter output
   mismatches.

Each variant is compared over the same time window with the SKW walk from Block 2 and the exact theoretical Grover probability. The report also includes a WalkSAT baseline on the miter CNF. The quantum simulation is a classical propagation of the amplitude state; it does not execute a circuit on quantum hardware.

## 1. Specification and operational choices

The qualitative description of the three variants does not specify the loop weight, the aggregation formula for SCOAP values, or a numerical rule for converting miter bits into directional weights. To make the code reproducible, this Block defines these choices explicitly:

| Coin variant | Operational choice in this code |
|---|---|
| Lackadaisical | Default loop weight $\ell=1$, configurable via CLI |
| Static weighted | SCOAP on both circuits; weight inversely proportional to the mean of `CC0`, `CC1`, and `CO` |
| Guided | The signal is the number of differing outputs between the fault-free and faulty circuits; each direction receives a bias based on its increase at the neighboring vertex |

These rules are an **operationalization** of the proposed variants, not numerical formulas specified previously. They are not interpreted as evidence of improvement: the output measures results on the analyzed instances and may show a negative outcome.

## 2. Getting started

From PowerShell, prepare the environment and check Rust:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_3
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
cd C:\Users\Studio\Desktop\tesi\atpg\atpg_rust
cargo test
```

The command with no arguments uses C17, analyzes all faults, and runs all
three variants:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_3
.\venv\Scripts\python.exe .\run_pipeline3.py
```

It produces three JSON files, one per variant, and a fourth JSON file with the final comparison in the `blocco_3\risultati\` folder. It also prints a summary.

To run only one variant:

```powershell
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 --variant guided
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 --variant static_weighted
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 --variant lackadaisical
```

The benchmark can be specified by its converted ISCAS number or by a `.bench` path. Faults are numbered starting at 1; if omitted, all faults in the circuit are analyzed. A fault that is unobservable at the primary outputs is reported explicitly.

## 3. Common model

For fault $f$, the miter compares the outputs of the fault-free circuit $C$ and the faulty circuit $C_f$. The inputs are those in the reduced cone:

$$
L=|\texttt{miter.good.inputs}|,\qquad N=2^L,\qquad
S_f=\{x:g_f(x)=1\},\qquad K=|S_f|.
$$

The SKW marking remains the one from Block 2:

$$
C_{\mathrm{walk}}(x)=
\begin{cases}
-I_C,&x\in S_f,\\
2|w_x\rangle\langle w_x|-I_C,&x\notin S_f,
\end{cases}
\qquad
U_f=S\,C_f.
$$

For a normalized directional coin $|w_x\rangle$, the unmarked coin is a reflection. The flip-flop shift moves the vertex in direction $d$:

$$
S|d,x\rangle=|d,x\oplus e_d\rangle.
$$

In the numerical implementations, the state is stored as complex amplitudes `psi[x, d]`. Each iteration applies the local coin and then the shift; the report measures

$$
P_f(t)=\sum_{x\in S_f}\sum_d|\psi_t[x,d]|^2.
$$

The initial state for the first two variants is uniform over positions and prepared in the chosen coin state.
For the position-dependent coin, the uniform SKW coin is instead used as the shared initial state, so that no vertex-specific information is prepared in advance.

## 4. Lackadaisical variant

An additional coin index $d=L$ represents the loop: its shift leaves the position unchanged. The parameter $\ell>0$ is the loop weight. The coin state used for reflection and initialization is

$$
|w_\ell\rangle=
\frac{1}{\sqrt{L+\ell}}
\left(\sum_{d=0}^{L-1}|d\rangle+\sqrt{\ell}|L\rangle\right).
$$

The coin at unmarked vertices is

$$
G_\ell=2|w_\ell\rangle\langle w_\ell|-I_{L+1}.
$$

The loop shifts to itself, while the other $L$ directions perform $x\mapsto x\oplus e_d$. The CLI uses `--loop-weight 1` by default; other values change both the reflection and the initial probability on the loop.

## 5. Static coin weighted by SCOAP

For each circuit (fault-free and faulty), the code computes the SCOAP controllability costs `CC0`, `CC1`, and observability cost `CO` on the cone wires. Primary inputs start with `CC0=CC1=1`; the standard recurrences for `AND`/`OR` gates and their complements, `NOT`/`BUF`, constants, and `XOR`/`XNOR` are applied in topological order. `CO` starts at zero at the outputs and is propagated backward, adding the costs of non-controlling values on side inputs.

For an input $d$, the aggregated difficulty is the mean of the six `CC0`, `CC1`, and `CO` values from both circuits:

$$
D_d=\frac{1}{6}\sum_{C'\in\{C,C_f\}}
       \big(CC0_{C'}(d)+CC1_{C'}(d)+CO_{C'}(d)\big).
$$

The weight and coin are:

$$
\rho_d=\frac{1}{1+D_d},\qquad
w_d=\sqrt{\frac{\rho_d}{\sum_j\rho_j}},\qquad
G_C^w=2|w\rangle\langle w|-I_C.
$$

The same vector $|w\rangle$ is used at every vertex and initialized in the coin register; therefore, the free walk maintains the product state that is uniform over positions and has $|w\rangle$ in the coin register. If a SCOAP metric is infinite
for a structurally unobservable input, the code replaces it, only for calculating the weights, with a finite value greater than the maximum observed value.

The definition of `D_d` and the inverse transformation are choices made by this code: the text identifies the cone/SCOAP as a possible source of weights but does not specify this particular aggregation.

## 6. Position-guided coin

The miter exposes one mismatch bit for each pair of outputs. For an assignment $x$, define the classical number of mismatches:

$$
m(x)=\sum_{j=1}^{q}[C_j(x)\ne C_{f,j}(x)].
$$

The ATPG condition is $m(x)>0$. For each unmarked vertex and direction $d$, the chosen directional score is:

$$
q_d(x)=1+\max\left(0,m(x\oplus e_d)-m(x)\right),\qquad
w_d(x)=\sqrt{\frac{q_d(x)}{\sum_rq_r(x)}}.
$$

The unit term keeps the weight nonzero even in directions that do not increase the number of mismatches. At marked vertices, the SKW coin $-I_C$ remains active; the guided coin is used at unmarked vertices. The rows of `coin_states` are normalized even at marked vertices, although there the reflection replaces the guided coin.
This rule is a reproducible local heuristic: no cost function or rule for quantitatively distributing the bias is specified. In particular, the miter's output mismatches are used as available signals; they are not claimed to be CNF clauses, and the runner does not claim to construct a reversible controlled circuit for the coin.

## 7. Baselines and comparison

For each fault and over the same window $t=0,\ldots,T$, the report compares:

- **SKW walk**: `simulate_skw` simulation reused from Block 2, using the   actual miter solutions;
- **Grover**: probability calculated from the exact formula   $P_G(t)=\sin^2((2t+1)\theta)$, where   $\theta=\arcsin\sqrt{K/N}$;
- **WalkSAT**: classical baseline. `walksat_baseline.py` builds a Tseitin CNF equivalent to the two circuits and the condition that at least one output differs, then runs WalkSAT with an initial assignment and random choices reproducible from the seed. It reports success, average flips, and the number of CNF variables and clauses.

The quantum comparison reports the maximum probability observed within `--max-steps`; it does not compare the coins at equal gate or T-count cost (this is done in Block 4). WalkSAT results are reported in terms of success and classical flips: a WalkSAT flip does not have the same cost as a quantum iteration.

## 8. Pipeline and code mapping

For each fault:

1. `get_benchmark` resolves the circuit number or `.bench` path.
2. `load_fault_exports` calls Rust once with    `enumerate_solutions=True`; the same miter is then reused by all variants.
3. `enumerate_test_cubes` and `analyze_solution_geometry` reuse Block 2 to report maximal cubes and solution adjacency.
4. `_base_fault_report` computes the SKW, Grover, and WalkSAT baselines.
5. `main_lackadaisical`, `main_static_weighted`, or `main_guided` runs the corresponding coin and produces a report for that variant.
6. Without `--variant`, `main` calls all three entry points, writes the three reports, and generates the comparison JSON.

| Operation | Code |
|---|---|
| Rust miter JSON export | [`atpg_rust_bridge.py`](../blocco_1/atpg_rust_bridge.py) |
| Mismatch bit for each output | [`evaluate_miter_output_mismatches`](../blocco_1/miter_oracle.py) |
| Test-cube enumeration and solution graph | [`test_cube_analysis.py`](../blocco_2/test_cube_analysis.py) |
| SKW walk and Grover probability | [`skw_analysis.py`](../blocco_2/skw_analysis.py), `run_pipeline3.py` |
| Coin states, SCOAP, and dynamics for the three variants | [`guided_walks.py`](./guided_walks.py) |
| Tseitin CNF and WalkSAT baseline | [`walksat_baseline.py`](./walksat_baseline.py) |
| CLI, three `main_*` functions, JSON, and summaries | [`run_pipeline3.py`](./run_pipeline3.py) |

## 9. CLI, limits, and JSON files

The main options are:

| Argument | Default | Meaning |
|---|---:|---|
| `benchmark` | `17` | ISCAS number or `.bench` path |
| `fault` | all | Fault numbered from 1; if omitted, all faults are analyzed |
| `--variant` | all | `lackadaisical`, `static_weighted`, or `guided` |
| `--loop-weight` | `1.0` | Positive lackadaisical loop weight $\ell$ |
| `--max-walk-inputs` | `12` | Above this $L$, skips the two state-vector quantum walks; analytical Grover and WalkSAT are still computed |
| `--max-steps` | `100` | Shared maximum horizon for quantum walks and WalkSAT |
| `--walksat-trials` | `16` | WalkSAT trials per fault |
| `--walksat-noise` | `0.2` | Probability of choosing a random literal in the unsatisfied clause |
| `--seed` | `0` | Seed for reproducible WalkSAT trials |
| `--output-dir` | `blocco_3/risultati` | Folder for JSON reports |

Example for C17, fault 1, guided variant only:

```powershell
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 `
  --variant guided `
  --max-steps 100 `
  --walksat-trials 32 `
  --walksat-noise 0.2 `
  --seed 7
```

Without `--variant`, the following files are created for each fault selection:

- `..._lackadaisical_blocco3.json`;
- `..._static_weighted_blocco3.json`;
- `..._guided_blocco3.json`;
- `..._comparison_blocco3.json`.

Each variant JSON contains the configuration, fault, $L$, $N$, $K$, detecting assignments, test cubes, geometry, coin metadata, per-iteration probabilities, best probabilities for each walk, and baselines.
The `comparison` JSON summarizes the quantum variant with the maximum probability per fault, SKW/Grover probabilities, and WalkSAT statistics.
The on-screen summary shows the same main comparisons.

Rust limits explicit enumeration to cones with at most 20 inputs. The default of 12 inputs is a configurable practical limit for the memory and runtime of the two exact quantum walks; above the threshold, the corresponding fields report
`walk_input_limit`, while the Grover formula and WalkSAT baseline are still computed.
The simulation does not include the reversible miter circuit's ancilla.

## 10. Tests

From the `blocco_3` folder:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s .\tests -v
```

The tests verify coin normalization and dynamics, the orientation of the guided bias, output mismatches, equivalence between the Tseitin CNF projection and the ATPG predicate, and the CLI defaults.
