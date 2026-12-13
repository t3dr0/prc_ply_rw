# prc_ply_rw

Convert PLY (Stanford polygon format) to PRC / 3D PDF and back, using
[nanoPRC](https://github.com/CascadiaVoxel/nanoPRC).

PRC (ISO 14739) is the 3D format embedded in 3D PDF files. This repository holds two command-line
tools built on nanoPRC's public C API. Both read and write all three PLY encodings — ASCII, binary
little-endian and binary big-endian — through [RPly](http://w3.impa.br/~diego/software/rply/).
Two further utilities prepare PLY meshes for them and need no nanoPRC: `mesh2ply` brings any mesh
to one fixed PLY layout, and `ply_colourise` adds synthetic vertex colours to a mesh in that layout.

| Tool | Direction | What it does |
|---|---|---|
| `nano_prc_ply_import` | PLY → PRC and PDF | Reads a PLY mesh with its normals, colours and texture coordinates, and writes a `.prc` file and a minimal 3D PDF |
| `nano_prc_ply_export` | PRC or PDF → PLY | Extracts the tessellated surfaces as one PLY mesh, with textures as PNG |
| `mesh2ply` | OFF or PLY → PLY | Converts a mesh to one fixed binary PLY layout, losslessly or with a counted clean-up; needs no nanoPRC. See [mesh2ply/README.md](mesh2ply/README.md) |
| `ply_colourise` | PLY → PLY | Adds one colour per vertex, from its coordinate along x, y or z (default y) in Moreland's Smooth Cool Warm colour map, to a mesh in mesh2ply's layout; geometry unchanged; needs no nanoPRC. See [ply_colourise/README.md](ply_colourise/README.md) |
| `ply_baselines.py` | PLY → CSV (and PLY) | Sizes of three plain PLY baselines for a mesh in mesh2ply's layout, at the same tolerances as PRC: float PLY, the same after deflate, and positions quantised on nanoPRC's grid after deflate; Python with numpy, needs no nanoPRC. See [mesh2ply/README.md](mesh2ply/README.md#ply_baselinespy) |

## ply_import

```
nano_prc_ply_import <input.ply> [output.prc] [output.pdf]
                    [--triangles] [--no-normals] [--no-colors] [--no-texture]
                    [--quant-tolerance F]
```

What it reads:

| PLY | Becomes |
|---|---|
| `vertex`: `x y z` | positions |
| `vertex`: `nx ny nz` | normals; without them the reader computes normals |
| `vertex`: `red green blue [alpha]`, bytes or floats 0..1 | vertex colours |
| `face`: `red green blue [alpha]` | face colours (used when vertices have none) |
| `vertex`: `s t`, `u v`, `texture_u texture_v` or `texture_s texture_t` | texture coordinates |
| `face`: `texcoord` list (`2n` values) | per-corner texture coordinates, as MeshLab writes them |
| `face`: `texnumber` | which texture a face uses |
| `face`: `vertex_indices` (or `vertex_index`) | polygons, triangulated by ear clipping |
| `tristrips`: `vertex_indices`, `-1` restarting a strip | triangles |
| `comment TextureFile <image>` | the texture image, PNG or JPEG, found in the PLY's folder (see below) |

- A PLY file has no parts, so the model is one part named after the file. It holds one tessellation,
  or one per texture when a file names several.
- Geometry is written as PRC compressed tessellation, textured, coloured or neither. `--triangles`
  writes plain triangles instead. Coloured meshes need a nanoPRC that writes compressed colours.
- `--quant-tolerance` sets the compressed encoding's tolerance as a fraction of the bounding-box
  diagonal (default `1e-6`).
- A coloured mesh is given a white material, so its colours show as they are.
- Build against a nanoPRC that includes its pull requests #153, #157 and #168. Older versions can
  write files that Adobe Acrobat shows with an empty model tree, depending on where a section of the
  file happens to end; that is why earlier versions of this tool warned about PNG textures of 256
  pixels or more and suggested trying another tolerance.
- Faces of fewer than three corners, faces that index a missing vertex and triangles with a repeated
  vertex are skipped and counted.
- Texture images are only ever read from the PLY's folder and its subfolders. A plain relative path
  down from the PLY (`tex/wood.png`) is used as written. Any other path, such as
  `C:\Users\me\wood.png` from another machine or `../shared/wood.png`, is reduced to its file name,
  which is looked for in the PLY's folder and then in its subfolders, nearest first (four levels
  down at most, alphabetically within a folder, an exact name before one that differs only in
  letter case). Each substitution is reported, and an image not found that way is left out. Links
  are not followed.
- A header with a list of lists (`property list list ...`) is refused: RPly 1.1.4 accepts it and then
  crashes reading it (CVE-2026-115722).

## ply_export

```
nano_prc_ply_export <input.pdf|input.prc> <output.ply>
                    [--ascii | --big-endian] [--no-normals] [--no-colors] [--no-texture]
                    [--quality fast|medium|exact] [--exact-geom-only]
```

Writes binary little-endian PLY by default. Every surface tessellation goes into one indexed mesh,
with vertices shared as the reader gives them.

- Each vertex carries `x y z`, `nx ny nz`, `red green blue` (and `alpha` when any vertex is not
  opaque), and `s t` when any face is textured. A vertex the file gives no normal gets the
  area-weighted average of its triangles' normals.
- Colours follow nanoPRC's viewer demo: a vertex's own material colour when the tessellation styles
  each vertex, otherwise the face's material colour times the vertex colour. A mesh coloured only by
  nanoPRC's default material, the terracotta it writes for items that have none, is written without
  colours, so a PLY without colours comes back without them.
- Textures are written beside the PLY as `<name>_tex_<n>.png`, each distinct image once, named by
  `comment TextureFile` lines. With more than one texture each face also carries `texnumber`. A
  texture larger than 2^28 bytes, or with other than 1 to 4 channels, is not written: the PNG writer,
  stb_image_write v1.16, does not check its size arithmetic (CVE-2026-102805).
- Exact geometry: a part that has no stored tessellation is made from its exact geometry (the B-rep) by
  nanoPRC and goes into the same mesh, placed by the model tree, with its face colours. `--quality` says
  how finely it is tessellated: `fast` (the default), `medium` (about twice the triangles) or `exact`
  (the finest and slowest). `--exact-geom-only` makes every part from its exact geometry and ignores the
  stored tessellations; if that fails, or gives no triangles, nothing has been written yet and the stored
  tessellations are used instead, with a warning. The wire edges of a body are not written.
- Positions are written in each tessellation's own coordinates, as `obj_export` writes them: part
  placement transforms are not applied. Wire and markup tessellations are not exported.

## Building

nanoPRC is required for `ply_import` and `ply_export`. Without `NANOPRC_SOURCE_DIR`, only
`mesh2ply` and `ply_colourise` are built. Build either way:

**Inside a nanoPRC checkout**, where this repository is a submodule, nanoPRC's own CMake build
includes it.

**On its own**, pointing at a nanoPRC checkout:

```
git clone https://github.com/t3dr0/prc_ply_rw
cmake -S prc_ply_rw -B build -DNANOPRC_SOURCE_DIR=/path/to/nanoPRC
cmake --build build --config Release
```

RPly is vendored in `thirdparty/rply` (it has no git repository to take as a submodule), so no
submodule step is needed.

All four are C99. Before opening a pull request, run the C99 check and the tests:

```
python tests/check_c99.py --nanoprc /path/to/nanoPRC
bash tests/roundtrip.sh build/bin/Release roundtrip_out
python tests/mesh2ply/run_tests.py build/bin/Release/mesh2ply.exe
python tests/mesh_stats/run_tests.py
python tests/ply_baselines/run_tests.py
bash tests/ply_colourise/run_tests.sh build/bin/Release/ply_colourise.exe ply_colourise_test
```

(Without `.exe` on Linux and macOS, and `build/bin` for single-configuration generators.) Run them
from a scratch folder or give them one: the tools write their outputs to the current folder or the
folder named.

| Test | What it checks |
|---|---|
| `tests/roundtrip.sh` | Takes each file in `tests/data` through PRC and PDF and all three PLY encodings, and compares the result with the original triangle by triangle: positions, winding, colours and texture coordinates. `tests/make_test_data.py` regenerates `tests/data`. |
| `tests/mesh2ply/run_tests.py` | mesh2ply's fixtures against golden outputs, the lossless round trip, the three PLY encodings of one cube, and mutated inputs that must each exit cleanly. See [mesh2ply/README.md](mesh2ply/README.md#tests). |
| `tests/ply_colourise/run_tests.sh` | ply_colourise on mesh2ply's unit cube along each axis, the hand-checked rounding case of its specification, `--replace`, the report and the refusals, against values written out in the script. See [ply_colourise/README.md](ply_colourise/README.md#tests). |
| `tests/mesh_stats/run_tests.py` | `mesh_topology.py` and `vertex_distance.py` on small meshes with known answers. Needs numpy and scipy. See [mesh2ply/README.md](mesh2ply/README.md#tests). |
| `tests/ply_baselines/run_tests.py` | `ply_baselines.py`: exact sizes, B1's bytes, a grid worked out by hand, the tau / 2 bound, deflate, the CSV sweep, the refusals and colours, against values written out in the script. Needs numpy (and scipy for one case). See [mesh2ply/README.md](mesh2ply/README.md#tests). |

The continuous-integration build runs the round trip, the mesh2ply and the ply_colourise tests on
Linux, macOS and Windows, the two Python test scripts on all three (with numpy and scipy installed),
and the C99 check on Linux.

## Licence

Copyright (C) 2026 Ian Curington, Thames 3D Research.

prc_ply_rw is licensed under the GNU Affero General Public License v3.0; see [LICENSE](LICENSE).
Third-party components are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

### Commercial licensing

A commercial licence is available on request for uses where the AGPLv3 is not suitable. Contact
info@thames3.org.

prc_ply_rw links nanoPRC, which is licensed separately by its owner. A closed-source product built
with prc_ply_rw also needs a commercial nanoPRC licence; see nanoPRC's README.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Contributions require agreement to [CLA.md](CLA.md).
