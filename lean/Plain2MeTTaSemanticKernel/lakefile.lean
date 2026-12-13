import Lake
open Lake DSL

-- mathlib comes from the pinned toolchain (toolchain/manifest.json at the
-- repository root).  `python -m specatom_hs.toolchain prepare-lean` makes
-- toolchain/mathlib4 a link to that pre-built checkout; dependency packages
-- are taken from its already-built .lake/packages, so a fresh clone neither
-- clones nor rebuilds them.
package "Plain2MeTTaSemanticKernel" where
  packagesDir := "toolchain/mathlib4/.lake/packages"

require mathlib from "toolchain/mathlib4"

@[default_target]
lean_lib Plain2MeTTaSemanticKernel where
