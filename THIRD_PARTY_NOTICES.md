# Third-party notices

Analysis2Module's own code and examples are covered by the root `LICENSE`. The development validation set contains the following upstream sources. These files are not relicensed under the project license; their original notices are preserved in `licenses/` and in the source files themselves.

## Biopython

- Upstream: https://github.com/biopython/biopython
- Commit: `6d10469bcf30ac31721e04bb9462142a4c933191`
- Included file: `Bio/SeqUtils/__init__.py`, stored as `validation/cases/biopython-gc/SeqUtils.py`
- SHA-256: `7420a48a60fb6d699742b711f32b5817d4dbabb31981a977db8128fb082d4013`
- License: the repository's `LICENSE` states the Biopython License Agreement; some files, including the source header, permit a choice of that agreement or BSD 3-Clause. The full upstream notices are concatenated in `licenses/Biopython.txt` from the pinned commit's `LICENSE` and `LICENSE.rst`.

## emcee

- Upstream: https://github.com/dfm/emcee
- Commit: `ff3dc94006167397e4ee2814fea9cb9532caeecc`
- Included file: `docs/tutorials/line.ipynb`, stored as `validation/cases/emcee-line/line.ipynb`
- SHA-256: `6ceff62fc7a2975c5c1dcf86dfee98f60a62ef35f10f9277e3baa5246109d320`
- License: MIT; copyright Daniel Foreman-Mackey and contributors. See `licenses/emcee.txt` from the pinned commit.

## TheAlgorithms/Python

- Upstream: https://github.com/TheAlgorithms/Python
- Commit: `9059f70e80e3be3c987b9e7c20d63f5053b0d440`
- Included file: `graphs/dijkstra.py`, stored as `validation/cases/algorithms-dijkstra/dijkstra.py`
- SHA-256: `eebe79cba9ede0138a97bd21d3bcce7ca8749b5e05b735859fa22b4d1077552a`
- License: MIT; copyright TheAlgorithms and contributors. See `licenses/TheAlgorithms.txt` from the pinned commit.

No WDL, Nextflow, Docker, HPC, Biomni, or Seqera source code is bundled in this distribution.
