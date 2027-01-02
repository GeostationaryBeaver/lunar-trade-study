# Tools and plots

Back to the [task index](../../TODOS.md), which explains the format.

## Ready to start

### TOOL-01: Code tidying

**Depends on:** Nothing

**Why:** The `Orbit.summary()` docstring says it feeds design labels, but they use `state_inputs`.

**Where:** `src/orbits.py`

**Steps:**

Correct the docstring. Leave the unused `wrap_phase` import in `constellation.py`; that is a [settled choice](../decisions.md#inherited-code).

**Done when:** Not defined yet.

**Open questions:** None recorded.

## Needs a decision

None.

## Blocked

None.

## Deferred

### TOOL-02: Refactor `plot/`

**Depends on:** Waiting until the project is near its end, by [choice](../decisions.md#inherited-code)

**Why:** The scripts come from the Mars study. **Don't use them on new results: many misread them without an error.** They parse the old `constellation_id` text, and use Mars orbit classes keyed on 17,031 km. For example, `classify_archetypes.py` calls the baseline "Sync Only".

**Where:** `plot/`

**Steps:**

- **Read the CSV's `shell_<n>_*` columns instead.** Affected: `classify_archetypes.py`, `comms_trades.py`, `compare_deterministic_mc.py`, `csv_to_variants.py`, `dte_trades.py`, `mc_analysis.py`, and `pnt_trades.py`, which needs the classes `classify_archetypes.py` adds.
- **Replace the orbit classes** with lunar ones: low orbit, ELFO, frozen, NRHO, L1/L2 halo, DRO. Don't just change the altitude, because no stationary orbit exists around the Moon.
- **`csv_to_variants.py`** also writes the old config format.
- **Labels and axes** also come from the Mars study. Cost labels such as "% of Falcon Heavy Capacity" rest on the launch limits in `cost.py` ([COST-03](spacecraft_and_cost.md#cost-03-deployment-rockets-sweep-them)).
- **Delete `fix_constellation_ids.py`,** which only repairs old IDs.
- **Decide whether to rewrite `plot_lagrange_geometry.py`.** It draws the old Sun–Mars relay study and no longer runs. To see the functions it used, run `git show f9aa19d:src/widest_path_dte.py`.

**Done when:** Not defined yet.

**Open questions:** None recorded.

### TOOL-03: Keep-awake launcher

**Depends on:** Waiting until the project is mature, by [choice](../decisions.md#inherited-code)

**Why:** `src/run_awake.py` stops the computer from sleeping while `main.py` runs, but only on Windows. `run_meliora_phases.bat` calls it with a Mars config that has moved and no longer loads.

**Where:** `src/run_awake.py`, `run_meliora_phases.bat`

**Steps:**

- Refactor `run_awake.py` for the lunar trade study.
- Detect whether the computer is a Mac or Windows, then run that platform's version. The Windows part exists (`SetThreadExecutionState`). On a Mac, the built-in `caffeinate` command is the likely choice.
- Then update `run_meliora_phases.bat` to run the lunar trade study.

**Done when:** Not defined yet.

**Open questions:** None recorded.

### TOOL-04: Remove the dust check (optional)

**Depends on:** Waiting until the end of the project

**Why:** `reject_enabled_dust` only stops old configs that turn on the removed Mars dust model.

**Where:** `src/constellation.py`, `src/monte_carlo.py`

**Steps:**

Remove it at the end, with its tests.

**Done when:** Not defined yet.

**Open questions:** None recorded.
