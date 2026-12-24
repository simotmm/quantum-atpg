# Block 3: Quantum Walks with Guided Coins

This directory implements **Block 3**. It compares three modifications of the coined quantum walk on the hypercube using real ATPG miters:

1. **lackadaisical walk** with a weighted loop direction;
2. **static weighted coin** with priorities derived from SCOAP;
3. **position-dependent coin** guided by miter mismatch signals.

Each variant is compared with standard Block 2 SKW and with Grover's exact success probability. The report also includes WalkSAT on the miter CNF. Quantum simulation is classical propagation of amplitude states and does not execute circuits on quantum hardware.

## 1. Operational Choices

| Coin variant | Choice implemented |
|---|---|
| Lackadaisical | Loop weight \( \ell=1 \) by default, configurable with CLI |
| Static weighted | SCOAP values from both circuits; weight inversely proportional to mean CC0, CC1, and CO |
| Guided | Score is the number of mismatched outputs; each direction receives a bias based on mismatch increase to its neighbor |

These choices operationalize the proposed variants; they are not prescribed numerical formulas from `b.txt`. They are not evidence of guaranteed improvement.

## 2. Setup and Run

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_3
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
cd C:\Users\Studio\Desktop\tesi\atpg\atpg_rust
cargo test
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_3
.\venv\Scripts\python.exe .\run_pipeline3.py
```

The default run uses C17, all faults, and all three variants.

Run one variant:

```powershell
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 --variant guided
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 --variant static_weighted
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 --variant lackadaisical
```

The benchmark may be an ISCAS converted-circuit number or a `.bench` path. Fault numbers start at 1. Omitting the fault analyzes all faults.

## 3. Common Model

For fault \(f\), let

\[
L=|\texttt{miter.good.inputs}|,\qquad N=2^L,\qquad
S_f=\{x:g_f(x)=1\},\qquad K=|S_f|.
\]

The SKW coin marking is

\[
C_{\mathrm{walk}}(x)=
\begin{cases}
-I_C,&x\in S_f,\\
2|w_x\rangle\langle w_x|-I_C,&x\notin S_f,
\end{cases}
\qquad U_f=S C_f.
\]

The flip-flop shift moves by direction \(d\):

\[
S|d,x\rangle=|d,x\oplus e_d\rangle.
\]

The measured success probability is

\[
P_f(t)=\sum_{x\in S_f}\sum_d|\psi_t[x,d]|^2.
\]

For the first two variants the initial state is uniform in position and prepared in the selected coin state. The position-dependent variant uses the uniform SKW coin as a common initial state.

## 4. Lackadaisical Variant

A coin index \(d=L\) represents the loop and leaves the position unchanged. For loop weight \(\ell>0\), the coin state is

\[
|w_\ell\rangle=
\frac1{\sqrt{L+\ell}}
\left(\sum_{d=0}^{L-1}|d\rangle+\sqrt{\ell}|L\rangle\right).
\]

The unmarked coin is

\[
G_\ell=2|w_\ell\rangle\langle w_\ell|-I_{L+1}.
\]

The loop shifts onto itself, while the other \(L\) directions execute \(x\mapsto x\oplus e_d\). CLI option:

```powershell
--loop-weight 1
```

## 5. Static SCOAP Weighted Coin

For each circuit, the code calculates controllability `CC0`, `CC1`, and observability `CO` on cone wires. Primary inputs begin with `CC0=CC1=1`. Standard AND/OR, complemented, NOT/BUF, constant, and XOR/XNOR recurrences are applied topologically.

For input \(d\), aggregate difficulty is

\[
D_d=\frac16\sum_{C'\in\{C,C_f\}}
\left(CC0_{C'}(d)+CC1_{C'}(d)+CO_{C'}(d)\right).
\]

The weight and coin are

\[
\rho_d=\frac1{1+D_d},\qquad
w_d=\sqrt{\frac{\rho_d}{\sum_j\rho_j}},\qquad
G_C^w=2|w\rangle\langle w|-I_C.
\]

The same coin vector is used at every vertex. Infinite SCOAP metrics are replaced, for weight calculation only, with a finite value larger than the observed maximum.

## 6. Position-Dependent Guided Coin

For assignment \(x\), the miter mismatch count is

\[
m(x)=\sum_{j=1}^{q}[C_j(x)\ne C_{f,j}(x)].
\]

The ATPG condition is \(m(x)>0\). At an unmarked vertex and direction \(d\), the score is

\[
q_d(x)=1+\max(0,m(x\oplus e_d)-m(x)),
\qquad
w_d(x)=\sqrt{\frac{q_d(x)}{\sum_rq_r(x)}}.
\]

Marked vertices retain the SKW \(-I_C\) coin. Guided coins are used only at unmarked vertices. Computing mismatch scores requires evaluating the miter over the complete \(2^L\) input space, so precomputation is exponential.

This is a reproducible local heuristic. It does not claim that mismatch bits are CNF clauses or that the runner builds a controlled reversible coin circuit.

## 7. Baselines and Comparison

For every fault, over the same horizon \(t=0,\ldots,T\), the report compares:

- **SKW:** `simulate_skw`, reused from Block 2;
- **Grover:** exact probability \(P_G(t)=\sin^2((2t+1)\theta)\), where \(\theta=\arcsin\sqrt{K/N}\);
- **WalkSAT:** CNF-Tseitin baseline built from both circuits and the at-least-one-output-difference condition.

WalkSAT uses reproducible initial assignments and random choices controlled by `--seed`. It reports success, flips, variables, and clauses.

The quantum comparison reports maximum observed probability within `--max-steps`. Equal gate or T-count comparison is performed in Block 4.

## 8. Pipeline and Code

For each fault:

1. Resolve the benchmark and export only the miter.
2. Enumerate solutions with iterative Grover and exhaustive oracle completion if needed.
3. Reuse Block 2 maximal test cubes and solution geometry.
4. Calculate SKW, Grover, and WalkSAT baselines.
5. Run the lackadaisical, static-weighted, or guided coin.
6. Without `--variant`, run all variants and write the comparison JSON.

| Operation | Code |
|---|---|
| Rust miter export | [`atpg_rust_bridge.py`](../blocco_1/atpg_rust_bridge.py) |
| Output mismatch evaluation | [`evaluate_miter_output_mismatches`](../blocco_1/miter_oracle.py) |
| Test cubes and solution graph | [`test_cube_analysis.py`](../blocco_2/test_cube_analysis.py) |
| SKW and Grover baselines | [`skw_analysis.py`](../blocco_2/skw_analysis.py), [`run_pipeline3.py`](./run_pipeline3.py) |
| Coin states and three dynamics | [`guided_walks.py`](./guided_walks.py) |
| CNF and WalkSAT | [`walksat_baseline.py`](./walksat_baseline.py) |

## 9. CLI and JSON

| Argument | Default | Meaning |
|---|---:|---|
| `benchmark` | `17` | ISCAS number or `.bench` path |
| `fault` | all | Fault number starting at 1 |
| `--variant` | all | `lackadaisical`, `static_weighted`, or `guided` |
| `--loop-weight` | `1.0` | Lackadaisical loop weight |
| `--max-walk-inputs` | `12` | Skip state-vector walks above this size |
| `--max-steps` | `100` | Maximum common walk horizon |
| `--walksat-trials` | `16` | WalkSAT trials per fault |
| `--walksat-noise` | `0.2` | Random-literal probability |
| `--seed` | `0` | Reproducibility seed |
| `--output-dir` | `blocco_3/risultati` | JSON output directory |

Example:

```powershell
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 `
  --variant guided `
  --max-steps 100 `
  --walksat-trials 32 `
  --walksat-noise 0.2 `
  --seed 7
```

Without `--variant`, the pipeline creates lackadaisical, static-weighted, guided, and comparison JSON reports. The comparison JSON summarizes maximum probabilities and WalkSAT statistics.

Exhaustive completion can require up to \(2^L\) queries. Above the walk-input threshold, state-vector walk fields report `walk_input_limit`; Grover's analytical formula and WalkSAT continue to run.

## 10. Tests

```powershell
.\venv\Scripts\python.exe -m unittest discover -s .\tests -v
```

Tests cover coin normalization and dynamics, guided-bias orientation, mismatch evaluation, Tseitin-CNF ATPG equivalence, and CLI defaults.
