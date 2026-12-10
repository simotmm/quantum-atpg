# Block 1: Quantum ATPG — operational guide and implementations

## Part I — Operational guide

This part describes the **Block 1** pipeline:

```text
netlist ISCAS (.bench)
    -> parser/DAG Rust
    -> fault list
    -> selected fault and reduced cone
    -> reversible miter
    -> Grover and SKW quantum walk
    -> sampled candidate and verification
```

In the text and code, the mathematical symbol $N$ denotes the size of the search space; in the CLI, however, the first argument `17`, `432`, or `880` identifies the ISCAS benchmark.

The parser, fault generation, DAG, and Boolean simulation are reused from [`atpg_rust`](../../atpg/atpg_rust/README.md). Python adapts the JSON produced by Rust and builds the quantum oracle; it does not repeat ISCAS parsing or ATPG simulation.

### 1. Prerequisites and getting started

Open PowerShell and change to the `blocco_1` folder:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_1
```

If you have not created the Python environment yet:

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

Check that Rust/Cargo is available and that the Rust project builds:

```powershell
cargo --version
cd C:\Users\Studio\Desktop\tesi\atpg\atpg_rust
cargo test
```

The bridge runs `cargo run` automatically. The first run may therefore
compile the binary; subsequent runs reuse the local build.

### 2. Pipeline steps

1. **Loading and parsing**: The Rust command reads a `.bench` file in the ISCAS/Atalanta format already supported by the Rust parser and builds the `Netlist`.
2. **DAG and fault list**: Rust builds the DAG and generates the stuck-at fault list, including wire faults and branch faults (`src->dst`).
3. **Fault selection**: A fault is selected from the list. The number shown by `fault_list` starts at **1**; the miter command and Python functions expect a zero-based index. Thus, `fault number 1` corresponds to `fault_index=0`.
4. **Fault injection and cone**: Rust injects the fault and identifies the reachable primary outputs. It traces back from these outputs to find the cone needed to build the two miter circuits; unused primary inputs are excluded from the search space.
5. **Miter export**: Rust exports the gates of the fault-free and faulty circuits as JSON. A stuck-at wire is represented as a constant (`CONST0` or `CONST1`). For a branch fault, a proxy wire is created so that the fault affects only the specified connection.
6. **Detecting assignments (optional)**: With `--enumerate-solutions`, the Rust PPSFP simulator enumerates the cone inputs and returns those for which the outputs differ. Without the flag, Rust does not perform this enumeration and the JSON field is `null`.
7. **Quantum oracle**: [`miter_oracle.py`](./miter_oracle.py) reversibly synthesizes the computation of the two circuits, the XORs on the outputs, and the final OR. The oracle marks an assignment if it detects the fault.
8. **Search**: [`grover.py`](./grover.py) applies Grover; [`qw_skw.py`](./qw_skw.py) applies the SKW walk and the coin-state marking required by the algorithm.

### The miter

For a selected fault $f$, the miter compares the fault-free circuit $C$ and the faulty circuit $C_f$, applying the same assignment $x$ to the cone inputs of both. For each output, it compares the values with an XOR and takes the OR of the results:
$$
g_f(x)=\bigvee_{j=1}^{q}\left(C_j(x)\oplus C_{f,j}(x)\right).
$$

If $g_f(x)=1$, at least one output differs and $x$ detects the fault; if it is zero, that pattern does not detect it. The miter is therefore the Boolean detection predicate, not a search algorithm and not the list of solutions.

#### Miter construction
Rust selects the fault, injects it, and reduces the circuits to the cone; the exporter [`miter_export.rs`](../../atpg/atpg_rust/miter_export.rs) writes the `good` and `faulty` circuits, their inputs, and their outputs to JSON. The bridge [`atpg_rust_bridge.py`](./atpg_rust_bridge.py) reconstructs them as [`BooleanCircuit`](./miter_oracle.py#L84); [`run_pipeline.py`](./run_pipeline.py) passes the same miter to Grover and the SKW quantum walk.

#### How it works
Python translates the predicate into a reversible oracle with [`append_miter_phase_oracle`](./miter_oracle.py#L297): it computes both circuits in ancilla, compares the outputs, applies a phase to relevant patterns, and uncomputes the temporary calculations. [`run_grover_miter`](./grover.py#L437) uses the oracle in the iteration followed by the diffuser; SKW uses it in the marked coin through [`_applica_coin_marcata_skw_miter`](./qw_skw.py#L333), applying the marking to the coin state required by the algorithm. The oracle determines which patterns are solutions, while amplification and measurement are performed by Grover or SKW.

When $K$ is unknown, [`evaluate_miter_assignment`](./miter_oracle.py#L168) classically verifies a single measured pattern (and SKW also checks its distance-1 neighbors); this verification is not equivalent to enumerating all solutions. The complete list
`solution_assignments` is produced by Rust only with `--enumerate-solutions`: it is used by the analysis path where $K$ is known, but is not needed to build the miter or its oracle.

Enumeration is disabled by default to avoid an exponential classical scan. Without knowing $K$, both runners use Boyer's schedule: they start with the interval $[0,m-1]$ for $m=1$, sample $t$ uniformly, and, if the candidate is invalid, increase $m$ up to the algorithm's limit.
The code implements Boyer's version with growth $m\leftarrow\lceil6m/5\rceil$.
For Grover, the limit is $\lceil\sqrt{N}\rceil$;
for SKW, it is the estimate for a single solution, $\lceil(\pi/2)\sqrt{N/2}\rceil$. After each measurement, the pattern is verified classically; SKW also checks its $L$ distance-1 neighbors, following the implemented search procedure. There is no limit on the number of attempts: the search repeats until it finds an assignment that detects the fault. If $K=0$, it does not terminate.

Without enumeration, $K$ and the exact success probability are not reported. `--enumerate-solutions` enables the exact mode, which is useful for analysis and validation on small instances.
Statevector simulation remains exponential: avoiding Rust enumeration does not automatically make a large quantum circuit practical, because the number of ancilla and gates also matters.

### 3. Choosing a circuit and fault

The converted benchmarks already available are in [`benchmarks/converted_to_atlanta_iscas89`](../../atpg/atpg_rust/benchmarks/converted_to_atlanta_iscas89/):

| `N` | `.bench` file | Primary inputs in the full circuit |
|---:|---|---:|
| 17 | `c17_to_iscas89_atlanta.bench` | 5 |
| 432 | `c432_to_iscas89_atlanta.bench` | 36 |
| 880 | `c880_to_iscas89_atlanta.bench` | 60 |

To view the fault list for a standard benchmark, from the Rust directory:

```powershell
cargo run -- fault_list 17
cargo run -- fault_list 432
cargo run -- fault_list 880
```

The command also prints a list saved in `results/fault_lists`. Use the number shown in the list as the `fault number`; the Python code subtracts 1 to obtain `fault_index`.

To directly test the JSON export for a fault:
```powershell
cargo run -- miter_json "benchmarks\converted_to_atlanta_iscas89\c17_to_iscas89_atlanta.bench" 0
```

The `miter_json` command takes a **`.bench` path** and a **zero-based** fault index.
To also calculate the exact solution list, add
`--enumerate-solutions`:

```powershell
cargo run -- miter_json "benchmarks\converted_to_atlanta_iscas89\c17_to_iscas89_atlanta.bench" 0 --enumerate-solutions
```

The 20-input limit applies only to optional enumeration; without the flag, Rust also exports the miter for larger cones.

The JSON uses `format_version: 2` and distinguishes between these two cases:

```json
"solution_assignments": null
```

means that enumeration was not performed; `[]` means that enumeration was performed and found no solutions. The bridge also continues to accept `format_version: 1` exports containing `total_faults` and the list.

### 4. Running Grover and SKW on a user-selected `N`

Return to the `quantum_atpg\blocco_1` directory and run:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_1
.\venv\Scripts\python.exe .\run_pipeline.py
```

Enumeration is disabled by default. To reproduce the exact measurements and lists shown in the examples, explicitly enable it:

```powershell
.\venv\Scripts\python.exe .\run_pipeline.py 17 1 --enumerate-solutions
```

If not provided as arguments, the script prompts for the circuit number `N` and the fault number from the Rust list. For standard benchmarks, it automatically looks for `cN_to_iscas89_atlanta.bench`; if the file does not exist, it prompts for the `.bench` file path. The entered fault number starts at 1: the script converts it to the zero-based index required by the bridge.

The bridge exports the miter once and passes it to Grover and SKW. With the flag, Rust also adds the exact solution list; without it, the runners use increasing intervals to choose $t$, measure a candidate, and verify it. SKW also checks distance-1 neighbors. The search continues until a verified candidate detects the fault; in this latter mode, the exact success probability is unavailable.
The comparison between Grover and SKW measures the complete execution of their respective runners (circuit construction, statevector simulations, and post-processing) on the current computer.

These times are actual CPU simulation results, but they are neither execution-time measurements on quantum hardware nor, by themselves, a verification of theoretical speedup: they depend on the CPU, software, circuit size, and number of simulations required by the runners. Rust runtime is reported separately and is not included in the Grover/SKW ratio.

### 5. Block 1 examples

#### C17 (`N = 17`)

File:

```text
atpg\atpg_rust\benchmarks\converted_to_atlanta_iscas89\c17_to_iscas89_atlanta.bench
```

In the file currently available, the first entry in the list is
`N23 /0`: use `fault_number=1` at the prompt, corresponding to `fault_index=0` in the bridge.
The following `run_pipeline.py` execution therefore uses fault `index=0`,
wire `N23`, stuck-at-0. The cone has 4 inputs, one output, and 9 detecting
assignments:

```text
1000, 1100, 1010, 0001, 1001, 0101, 1101, 0011, 1011
```

Statevector simulation results:

| Algorithm | Best iteration | Success probability | Best assignment | Wall-clock time |
|---|---:|---:|---|---:|
| Grover | 0 | 0.5625000000000001 | `1000` | 0.083176 s |
| SKW | 2 | 0.5625000000000223 | `1101` | 0.490158 s |

These results are reproducible with `--enumerate-solutions`; without the flag,
the increasing-interval schedule for unknown $K$ is used and the exact
success probability is not reported.

The Rust miter export took **0.142683 s**. In this single
run, Grover was **5.89x faster** than SKW, with a difference
of **0.406982 s**; the success probabilities are practically identical.
These are observed CPU simulation times on this computer, not execution
times on quantum hardware. They vary by environment and do not, on their
own, measure theoretical algorithmic speedup.

#### C432 (`N = 432`)

File:

```text
atpg\atpg_rust\benchmarks\converted_to_atlanta_iscas89\c432_to_iscas89_atlanta.bench
```

The full circuit has 36 inputs. The current list contains 472 faults:
`fault_index=0` produces a 36-input cone. Exact enumeration is rejected by the 20-input limit. A check of indices 0--471 found 468 faults with 36-input cones and 2 cones with 27 inputs; indices 401 and 402 did not complete export within 30 seconds. Without `--enumerate-solutions`, the miter can still be exported, but a statevector for 36 inputs is likely impractical.

To repeat the check for a selected fault, run:

```powershell
$FAULT_INDEX = 0
cargo run -- miter_json "benchmarks\converted_to_atlanta_iscas89\c432_to_iscas89_atlanta.bench" $FAULT_INDEX --enumerate-solutions
```

Replace `0` with the zero-based index of the fault you want to check.

#### C880 (`N = 880`)

File:

```text
atpg\atpg_rust\benchmarks\converted_to_atlanta_iscas89\c880_to_iscas89_atlanta.bench
```

An already-exported example is `fault_index=948` (number 949 in the current list of 949 faults): branch fault `N17->N270`, stuck-at-1. The cone has 7 inputs, 8 gates on the fault-free side, 8 on the faulty side, and 8 detecting assignments (computed with `--enumerate-solutions`). To try it in the preceding prompt, enter `N=880` and `fault_number=949`.

This example also illustrates a practical limitation: despite having only 7 inputs, the miter requires 18 ancilla. SKW also adds the coin register; the statevector may therefore require several GB of memory. If execution runs out of memory or takes too long, choose a fault with a smaller cone/graph.

### 6. Limits and interpretation of results

- The exporter enumerates cone patterns in the Rust PPSFP simulator only with `--enumerate-solutions`; this mode rejects cones with more than 20 inputs. This limit does not guarantee that a statevector of that size is practical.
- The input count is the number **after** cone reduction, not the total number of netlist inputs.
- Without enumeration, the search assumes that at least one detecting assignment exists. If $K=0$, the schedule keeps retrying and does not terminate; it does not classically determine that the fault is undetectable.
- The exact success probability is available only with enumeration. None of these probabilities is a measurement on quantum hardware.

## Part II — Grover: from the ATPG predicate to Python functions

This part follows the implementation actually called by [`run_pipeline.py`](./run_pipeline.py): Grover searches for inputs that detect the fault in the reversible miter.

### 2.1 Search space and predicate

$p$ is the number of primary inputs in the full circuit. Rust reduces the problem to the fault cone: let $L\le p$ be the inputs remaining in the cone. Excluded inputs do not affect detection; Python therefore searches over $L$ bits, with $N=2^L$ vertices. In the full space, each cone solution has $2^{p-L}$ completions, so $K_{\mathrm{full}}=2^{p-L}K_{\mathrm{cone}}$ and the ratio $N/K$ remains unchanged.

A Tseitin CNF encoding adds internal variables $z$; here, we denote their number by $r$ to distinguish it from $q$, the number of outputs. Searching directly over $(x,z)$ would expand the register to $2^{p+r}$ states; since each $x$ corresponds to one consistent $z$, the number of solutions remains $K$ and the ideal cost increases from $\sqrt{2^p/K}$ to $2^{r/2}\sqrt{2^p/K}$. The pipeline avoids this factor: internal wires are ancilla reversibly computed by the miter, not search variables. The position register contains only the $L$ cone inputs.

For each output $j$, the miter compares the fault-free circuit $C$ with the faulty circuit $C_f$:

$$
g_f(x)=\bigvee_{j=1}^{q}\big(C_j(x)\oplus C_{f,j}(x)\big).
$$

If at least one output differs, $g_f(x)=1$ and the pattern detects the fault.
The set $\mathcal S=\{x:g_f(x)=1\}$ has cardinality $K$.

In `run_grover_miter`, `n_vars` is $L$ and `n_states` is $N$. If `--enumerate-solutions` is enabled, `solution_assignments` contains $\mathcal S$,
exported by Rust and validated by `validate_miter_solutions`; it is used to determine
$K$ and calculate the exact probabilities. By default, it is `None`: the runner uses Boyer's increasing-interval schedule, samples an input, and verifies it classically, repeating the search if it does not detect the fault. In both modes, the quantum oracle reversibly computes $g_f$; the classical list is not part of it.

### Quick map: formulas and implementation

The table maps the formulas to the Python code actually run by the pipeline. The theoretical formulas do not imply that the solution list must be enumerated: the predicate is computed by the reversible oracle.

| Formula | Meaning | Python implementation |
|---|---|---|
| $g_f(x)=\bigvee_j(C_j(x)\oplus C_{f,j}(x))$ | A pattern detects the fault if at least one output changes. | [miter_oracle.py](./miter_oracle.py): `evaluate_miter_assignment` checks a pattern classically; `append_miter_phase_oracle` computes the predicate reversibly. |
| $O(\sqrt{N/K})$ | Ideal oracle-query complexity, not CPU time; in the runner, $N=2^L$ after cone reduction. | [grover.py](./grover.py): each `_append_grover_miter_iteration` includes the miter cost. Statevector simulation and wall-clock time add further costs. |
| Uniform state and phase oracle | All patterns start with equal amplitude; the predicate applies phase $-1$ to solutions. | [grover.py](./grover.py): `_initial_miter_circuit`, `_append_grover_miter_iteration`; [miter_oracle.py](./miter_oracle.py): `append_miter_phase_oracle`. |
| Structural CNF oracle: $U_C^\dagger O_\land U_C$ | Compute clauses, mark their conjunction, uncompute. | [grover.py](./grover.py): `_compute_clauses`, `_mark_all_clauses`, `_phase_oracle_cnf`. This is the standalone DIMACS path, not the miter used by `run_pipeline.py`. |
| $D=2\ket{s}\bra{s}-I$ and $Q=DO_f$ | Diffuser and Grover iteration. | [grover.py](./grover.py): `_diffuser` and `_append_grover_miter_iteration`; the circuit uses $-D$, a global phase irrelevant to probabilities. |
| $P_k=\sin^2((2k+1)\theta)$, $\sin^2\theta=K/N$, and $k_{\mathrm{opt}}=\lfloor\pi/(4\theta)\rfloor$ | Optimal iterations when $K$ is known. | [grover.py](./grover.py): the `run_grover_miter` branch with the solution list; it computes $K$, simulates through `optimal_iterations`, and reports probabilities. |
| Boyer search for unknown $K$ | Samples $t$ from increasing intervals, measures and verifies the pattern, then repeats if needed. | [miter_oracle.py](./miter_oracle.py): `_search_unknown_k`, called by Grover and SKW. The factor $6/5$ is the schedule implementation used in the code. |
| Marked coin and shift $S\ket{d,x}=\ket{d,x\oplus e_d}$, $U_F=SC_F$ | SKW applies the Grover coin outside the solutions and $-I$ on solutions, then shifts by one bit. | [qw_skw.py](./qw_skw.py): `_grover_coin`, `_applica_coin_marcata_skw_miter`, `_applica_shift`, `_circuit_at_miter_iteration`. |
| SKW search evolution | Spectral estimate of SKW steps; with unknown $K$, increasing intervals and position/neighbor verification. | [qw_skw.py](./qw_skw.py): `run_skw_miter`; the non-enumeration branch checks the pattern and its $L$ neighbors, while the enumeration branch uses the scan described in section 3.4. |

**Two distinct Python paths:** `run_pipeline.py` calls `run_grover_miter` and `run_skw_miter`, which use the miter exported by Rust and accept `solution_assignments=None` for the unknown-$K$ mode.
The DIMACS functions `run_grover` and `run_skw` are standalone comparison runners: they call `_soluzioni` and classically enumerate assignments to determine $K$. They are not called by the ATPG pipeline and are not controlled by the Rust `--enumerate-solutions` flag. Structural construction of the CNF oracle does not itself enumerate the truth table; it is the DIMACS runners' calculation of $K$ that enumerates solutions.

### 2.2 Uniform state

The uniform state is

$$
|s\rangle=H^{\otimes L}|0^L\rangle
       =\frac{1}{\sqrt N}\sum_{x\in\{0,1\}^L}|x\rangle.
$$

`_initial_miter_circuit` applies a Hadamard to each of the first `n_vars` qubits. The miter work qubits remain initialized to $|0\rangle$; therefore, before the search, every pattern has amplitude $1/\sqrt N$ and probability $1/N$.

### 2.3 Phase oracle: reversible miter, marking, and cleanup

The theoretical oracle is

$$
O_f|x\rangle=(-1)^{g_f(x)}|x\rangle
       =(I-2\Pi_f)|x\rangle,
\qquad
\Pi_f=\sum_{x\in\mathcal S}|x\rangle\langle x|.
$$

Its implementation in the ATPG path is `append_miter_phase_oracle` in [`miter_oracle.py`](./miter_oracle.py), called by `_append_grover_miter_iteration` in [`grover.py`](./grover.py).
The steps correspond to reversible computation of the predicate and the phase oracle:

1. **Compute both circuits.** The gates in `good` and `faulty` are traversed in topological order. Each gate output is computed into a new work ancilla.
`_append_compute_gate` translates the logic gates into reversible operations:
   - `BUF` into **CNOT**;
   - `NOT` into **X** and **CNOT**;
   - `AND`, `NAND`, `OR`, and `NOR` into **MCX**, with optional **X** gates on controls or target;
   - `XOR` and `XNOR` into **CNOT** and, for XNOR, a **target inversion**.
   - Constants are left at zero (`CONST0`) or set using **X** (`CONST1`).
  
2. **Output XOR.** For each corresponding output pair, two CNOT gates compute the value $C_j(x)\oplus C_{f,j}(x)$ into the `difference` ancilla.
3. **Detection OR.** An additional `detection_flag` ancilla receives the OR of all `difference` bits. It therefore contains exactly $g_f(x)$.
4. **Phase marking.** With no coin controls, `qc.z(detection_flag)` multiplies branches with a flag of one by $-1$. This implements $O_f|x\rangle=(-1)^{g_f(x)}|x\rangle$ without measuring the flag.
5. **Uncompute.** The OR and output XORs are undone, and the gates of both circuits are applied in reverse order. The phase remains on the input register, while all ancilla return to $|0\rangle$.

The number of ancilla required by `required_miter_ancillas` is
$$
|G|+|G_f|+q+1,
$$
that is, one for each gate in the two miters, one for each output XOR, and one for the flag. Thus, it is the reversible computation, not the search, that depends on the number of gates in the miter.

The structural CNF oracle
$O_F^{\mathrm{str}}=U_C^\dagger O_\land U_C$. In `grover.py`, it is implemented by the separate path for DIMACS formulas:
`_compute_clauses` computes each clause into an ancilla, `_mark_all_clauses` applies the controlled marking of their conjunction, and `_phase_oracle_cnf` performs compute–mark–uncompute. **`run_pipeline.py` does not use this path**: instead, it marks the ATPG predicate through the miter described above.

In the DIMACS path, the steps correspond in more detail to
$O_F^{\mathrm{str}}=U_C^\dagger O_\land U_C$:

1. `_clause_false_pattern` derives from the clause syntax the unique
   configuration that makes it false: a positive literal $x_i$ is false
   when $x_i=0$, and a negative literal $\neg x_i$ is false when $x_i=1$.
2. `_compute_clauses` applies X to controls that must be zero and an
   MCX to the corresponding ancilla. Since `_initial_circuit` prepares the ancilla
   in $|1^m\rangle$, the target becomes
   $1\oplus\neg C_j(x)=C_j(x)$. The X gates on the controls are then undone.
3. `_mark_all_clauses` applies Z if there is only one clause; with multiple
   clauses, it uses H–MCX–H to apply a negative phase only when all
   ancilla are one, that is, when $F(x)=\bigwedge_j C_j(x)=1$.
4. `_phase_oracle_cnf` repeats `_compute_clauses` to undo the intermediate
   results. The gates used are self-inverse, so this second
   application is $U_C^\dagger=U_C$. The phase
   $(-1)^{F(x)}$ remains, while the ancilla return to $|1^m\rangle$.

### 2.4 Diffuser and iteration

The mathematical diffuser is

$$
D=2|s\rangle\langle s|-I.
$$

`_diffuser` synthesizes it using Hadamard and X gates on each search qubit, an MCZ (H–MCX–H on the last qubit), and the inverse X and Hadamard gates. With this decomposition, the circuit implements $I-2|s\rangle\langle s|=-D$, i.e. the diffuser up to a global phase of $-1$. A global phase does not change measured probabilities.

`_append_grover_miter_iteration` applies the oracle first and then the diffuser:

$$
Q=DO_f.
$$

This is the mathematical iteration; the Python circuit uses $Q_{\mathrm{impl}}=(-D)O_f=-Q$. The factor $-1$ is a global phase per iteration, so even after $k$ iterations it changes the statevector only by $(-1)^k$, without changing any probabilities. The sequence therefore implements the same two reflections: the oracle changes the sign of marked amplitudes; the diffuser reflects them about the mean and amplifies them.
Let
$$
\sin\theta=\sqrt{K/N}.
$$
The ideal probability after $k$ iterations is
$$
P_k=\sin^2((2k+1)\theta),
\qquad
k_{\mathrm{opt}}=\left\lfloor\frac{\pi}{4\theta}\right\rfloor.
$$
`run_grover_miter` computes `theta` and this iteration limit, then simulates the states for $k=0,\ldots,k_{\mathrm{opt}}$ and stores the `best_iteration` with the highest observed probability. If $K=0$ or $K=N$,
it sets the iteration count to zero: there is no search to amplify.

### 2.5 Returned probability and assignment

`_success_probability` sums the probabilities of basis states whose input register corresponds to an element of $\mathcal S$. The ancilla are returned to zero by uncomputation; calculating the marginal probability over positions makes the grouping of basis states by assignment explicit. The code masks the $L$ least significant bits of the statevector, which Qiskit uses here for the input qubits; the returned string follows the input order in `good.inputs`. Then `run_grover_miter` calculates the probability of each solution and returns the most probable one as `best_assignment`.

The ideal complexity is $O(\sqrt{2^p/K_{\mathrm{full}}})$ oracle calls. After cone reduction, the code operates in $O(\sqrt{2^L/K_{\mathrm{cone}}})$; the two ratios coincide when the excluded inputs are don't-cares. This is query complexity, not wall-clock time: the runner reconstructs and simulates circuits, and each query includes the miter computation and uncomputation.

## Part III — SKW quantum walk: hypercube dynamics in Python

The theoretical model is SKW, implemented here in the ATPG pipeline path with a reversible miter oracle, not a generic CNF formula.

### 3.1 Position, coin, and initial state

The position is a pattern $x\in\{0,1\}^L$, i.e. a vertex of the hypercube with $N=2^L$. The coin register selects one of the $L$ directions $d$, each corresponding to flipping an input.
It takes $c=\lceil\log_2 L\rceil$ qubits to encode the directions.
When $L$ is not a power of two, codes from $L$ to $2^c-1$ are unused coin states.

`_grover_coin(L)` constructs the vector
$$
|s_C\rangle=\frac{1}{\sqrt L}\sum_{d=0}^{L-1}|d\rangle
$$
and the reflection
$$
G_C=2|s_C\rangle\langle s_C|-I_C.
$$
The code uses direction indices from 0 to $L-1$. Invalid coin components
are initialized to zero. `_grover_coin` also returns the matrix for $G_C$, but the miter runner uses the vector $|s_C\rangle$ to synthesize the operator using the
conjugation described in section 3.2.

`_prepara_stato_miter` applies Hadamard gates to the positions and `prepare_state` to the coin, obtaining
$$
|\psi_0\rangle=|s\rangle|s_C\rangle,
\qquad
|s\rangle=\frac{1}{\sqrt N}\sum_x|x\rangle.
$$
The miter ancilla are added in the state $|0\rangle$.

The physical order of qubits in Qiskit is position first, then coin; this changes only the index encoding, not the mathematical tensor product of the registers.

### 3.2 SKW marked coin

The solution-controlled coin is defined as:

$$
C_F=G_C\otimes(I-\Pi_F)-I_C\otimes\Pi_F,
\qquad U_F=SC_F.
$$

Thus, at a nonsolution position, the coin acts as $G_C$; at a marked position, it acts as $-I_C$. The `_applica_coin_marcata_skw_miter` function implements this choice with the following sequence:

1. `StatePreparation(coin_state).inverse()` applies $A_C^\dagger$, which maps $|s_C\rangle$ to $|0^c\rangle$.
2. `append_miter_phase_oracle(..., coin_zero_controls=coin_qubits)` applies the ATPG predicate phase **only** if the pattern detects the fault and all coin qubits are zero. Temporary X gates on the coin qubits turn the control on $|0^c\rangle$ into an MCX control on
   $|1^c\rangle$; H–MCX–H on the flag implements the controlled phase.
3. `DiagonalGate` applies $R_0=2|0^c\rangle\langle0^c|-I_C$: phase $+1$ on the zero code and $-1$ on all other codes.
4. `StatePreparation(coin_state)` applies $A_C$ and returns the register to its original basis.

The sequence demonstrates equivalence with the SKW coin. If $x$ is unmarked, step 2 introduces no phase and
$$
A_C R_0 A_C^\dagger
=2|s_C\rangle\langle s_C|-I_C
=G_C.
$$
If $x$ is marked, step 2 adds $-1$ on the zero code, while
$R_0$ equals $+1$ on that code and $-1$ on all others:
the product is $-I_C$. Conjugation by $A_C$ does not change
this identity. Thus, the code implements $G_C$ at unmarked vertices and
$-I_C$ at marked vertices, as in the equation above.

The flag and ancilla used to compute the fault are then uncomputed
inside `append_miter_phase_oracle`: fault information remains
in the branch phase, not in the work registers.

### 3.3 Shift on the hypercube

The mathematical shift is

$$
S|d,x\rangle=|d,x\oplus e_d\rangle,
\qquad
S=\sum_{d=0}^{L-1}|d\rangle\langle d|\otimes X_d.
$$

`_applica_shift` iterates through each valid direction $d$, checks that the coin register contains the binary code for $d$, and applies an MCX to position qubit $d$. Zero-valued controls are implemented with temporary X gates before and after the MCX. For that coin code, exactly the bit $x_d$ is flipped, i.e. $x\mapsto x\oplus e_d$.
The code does not change positions when the coin contains an unused code $d\ge L$; these codes remain unpopulated when starting from $|s_C\rangle$.

### 3.4 Walk step, iterations, and probability

`run_skw_miter` builds the initial state and repeats `_applica_coin_marcata_skw_miter` and `_applica_shift`, in that order. This order corresponds exactly to
$$
|\psi_t\rangle=U_F^t|\psi_0\rangle,
\qquad U_F=SC_F,
$$
because operators act from right to left: first the marked coin $C_F$, then the shift $S$.

The probability of a position $x$ is the sum of probabilities over all coin directions and all ancilla. `_probabilita_soluzioni` extracts this marginal using the $L$ least significant bits of the statevector and sums the terms for which the pattern belongs to $\mathcal S$.
With enumeration enabled, `run_skw_miter` evaluates the total success probability at each iteration and returns the individual solution with the highest probability. Without enumeration, it chooses $t$ using Boyer's increasing-interval schedule, measures a position, and classically verifies that position and its $L$ distance-1 neighbors. If none detects the fault, it retries with a new $t$; it does not return an exact probability.

For isolated solutions, the spectral estimate is
$$
\Lambda_L\simeq2,\qquad
t^\star=\frac{\pi}{4}\sqrt{\frac{N\Lambda_L}{K}}
       \simeq\frac{\pi}{4}\sqrt{\frac{2N}{K}},\qquad
p^\star\simeq\frac{1}{\Lambda_L}\simeq\frac12.
$$
The secular equation `eq:secolare_ipercubo` is not solved, and the code does not calculate $\Lambda_L$. Instead, the two branches of `run_skw_miter` use different methods:

**With `--enumerate-solutions`**, $K$ is known from the Rust list. For $0<K<N$, the runner uses the scale
$$
t_{\mathrm{scale}}=\frac{\pi}{2}\sqrt{\frac{N}{2K}},
\qquad
t_{\max}=\left\lceil1.5\,t_{\mathrm{scale}}\right\rceil.
$$
This window is an implementation choice:
the runner simulates every integer $t$ from zero through `t_max`, calculates the total probability over the list elements, and reports the observed maximum as `best_iteration`. For isolated solutions, it uses the approximation $\Lambda_L\simeq2$; it does not model the specific geometry. For a test cube of dimension $c$, it uses $\Lambda_c\simeq2L/(L-c)$, which can change both the iteration count and probability relative to the isolated-solution model. The code does not calculate $c$ or $\Lambda_c$; test-cube geometry is covered in Block 2. If $K=0$ or $K=N$, the runner skips the formula and sets the iteration count to zero.

**Without enumeration**, $K$ and the exact probability are unavailable: `_search_unknown_k` chooses $t$ from increasing intervals up to $\lceil(\pi/2)\sqrt{N/2}\rceil$, the estimate for $K=1$. At each attempt, `run_skw_miter` measures a position $x$, checks $g_f(x)$ and, if it is not a solution, tries $g_f(x\oplus e_d)$ for all $L$ directions. If none of these checks detects the fault, it chooses a new $t$. The limit comes from the isolated-solution estimate; it is not an estimate of $K$ and does not solve the
secular equation. This mode assumes $K>0$.

In the result without enumeration, `sampled_assignment` is the measured position; `best_assignment` and `detected_assignment` are the pattern that passed classical verification.
For SKW, `sample_detected` indicates whether the measured pattern itself detects the fault; `neighbor_detected` indicates whether it was found among the neighbors. `iteration_interval` reports $[0,m-1]$ for the successful attempt, and `search_attempts` includes the successful attempt.

Finally, `validate_skw` and `_skw_reference` in [`qw_skw.py`](./qw_skw.py) provide an independent comparison of SKW dynamics on small instances: the first function compares the Qiskit statevector with an explicit evolution of the marked coin and shift, while the second directly implements these two transformations. This validates the quantum circuit and is distinct from the Rust simulation that provides the ATPG detecting patterns.
