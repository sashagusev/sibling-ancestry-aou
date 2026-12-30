# sibling-ancestry-aou

Within-family and population associations of African ancestry with traits in the All of Us Research Program.
Six notebooks take the released Controlled Tier files to every estimate, table and figure.

**Read the notebooks with their output:** https://sashagusev.github.io/sibling-ancestry-aou/

| # | Notebook | What it does |
|---|---|---|
| 1 | `01_samples_and_ancestry.ipynb` | Identify and extract the target populations |
| 2 | `02_traits_and_covariates.ipynb` | Identify, extract, and harmonize the traits to be analyzed |
| 3 | `03_trait_scan.ipynb` | Test each trait for ancestry effects and aggregate |
| 4 | `04_robustness_checks.ipynb` | Re-estimate the ancestry income relationship with robustness checks and measured confounders |
| 5 | `05_simulation.ipynb` | Use simulations to identify selection parameters that reproduce the observed estimates |
| 6 | `06_figures.ipynb` | Generate the main and supplementary figures |

## Contents

- `notebooks/`: the six notebooks, without output, and `run_package.py`, which runs them in order from a terminal.
- `docs/`: each notebook as run, as a web page (the link above).
- `results/tables/`, `results/figures/`: the tables and figures the run wrote. They hold estimates and standard errors,
  and no counts of participants.
- `inputs/`: the two inputs that are not All of Us data, and the scripts that make them.
  - `nlsy79_sibling_income_pairs.csv`: counts of sibling pairs by income bracket in the public-use NLSY79
    (`make_nlsy79_table.py`).
  - `prepare_admixture_reference.py`: builds the ADMIXTURE reference panel (1000 Genomes and HGDP individuals from the
    public AADR v66.p1 resource, GRCh38).

## Running

Requires a workspace on the All of Us Researcher Workbench with Controlled Tier access (release v9, `C2025Q4R6`).
No participant-level data is in this repository.

1. Upload the six notebooks and `run_package.py` to one folder of the workspace.
2. Make the work folder `~/ancestry_within_family/` and upload to it `nlsy79_sibling_income_pairs.csv` and the four
   reference files that `prepare_admixture_reference.py` writes (`admixture_reference_hg38.bed`, `.bim`, `.fam` and
   `admixture_reference_populations.tsv`).
3. `plink2` must be on the PATH. KING, snipar, ADMIXTURE and PheTK are installed by the notebooks, each in its own
   environment. One row of notebook 4 uses `gcta64` (1.94.3 or later) and is left out if it is not found.
4. Raise the app's idle auto-stop, then start the run:

       nohup python run_package.py > run_package.out 2>&1 &
       python run_package.py --status

Run order is 1, 2, then 3 to 5 in any order, then 6. In our run notebook 1 took 13 h 36 min, notebook 2 8 min,
notebook 3 5 min, notebook 4 under 1 min, notebook 5 9 min and notebook 6 under 1 min.

Everything is written to `~/ancestry_within_family/`. Files with a row per person or per pair go to its
`not_for_export/` folder and must stay in the workspace. The last cell of notebook 6 packs the masked tables, the
figures and the executed notebooks into `reproduction_export.zip`.

## License

Code (`notebooks/`, `inputs/*.py`): MIT, see `LICENSE`.
Text, tables, figures and pages (`README.md`, `docs/`, `results/`, `inputs/*.csv`): CC BY 4.0, see `LICENSE-CC-BY-4.0.md`.
