# Copyright (C) 2026 Ian Curington, Thames 3D Research
#
#    prc_ply_rw is free software: you can redistribute it and/or modify it
#    under the terms of the GNU Affero General Public License as published by
#    the Free Software Foundation, either version 3 of the License, or (at
#    your option) any later version.
#
#    prc_ply_rw is distributed in the hope that it will be useful, but
#    WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU Affero
#    General Public License for more details.
#
#    You should have received a copy of the GNU Affero General Public License
#    along with prc_ply_rw. If not, see <https://www.gnu.org/licenses/>.
#
#    A commercial licence is also available -- see README.md.
"""Sizes of three plain PLY baselines for one mesh, to set beside PRC compressed tessellation.

  python -I mesh2ply/ply_baselines.py MESH.ply --quant-tolerance F [--quant-tolerance F ...]
                                      [--colours] [--write-quantised OUT.ply]
                                      [--write-dequantised OUT.ply] [--csv OUT.csv]

Needs numpy and the standard library's zlib; no scipy. Input must be in mesh2ply's binary PLY layout
(with or without `--clean`, old or sized type names), triangles only, as `mesh_topology.py` reads it.
The mesh is measured as given: nothing is welded, cleaned or reordered. Run `mesh2ply --clean` first.

For each tolerance F (the importers' `--quant-tolerance`, a fraction of the bounding-box diagonal),
three files are built in memory:
  - B1, binary PLY: positions as float32 x y z (the bytes read), faces as a uchar count and three
    int32 indices (the bytes read). 12 V + 13 T bytes plus the header.
  - B2, B1 through zlib at level 6.
  - B3, quantised PLY through zlib at level 6: positions rounded to a global grid of step tau, stored
    as unsigned 16-bit integers (32-bit if a value passes 65535), faces as in B1. Two header comments
    give the step and the origin, so the file can be decoded: p = origin + q tau.
`--colours` keeps uchar `red green blue` (and `alpha`) in B1 and B3; without it they are dropped.
Normals, texture coordinates and any other property are always dropped.

Definitions, matching nanoPRC's compressed tessellation writer (checked against nanoPRC main c0581d2):
  - bounding box: over every stored vertex, used or not, in double precision, and the diagonal as the
    square root of the sum of the squared extents (prc_write_compress_tess.c lines 235-257);
  - tau = F x diagonal, raised to at least diagonal x 2^-28 (prc_write_tol_resolve, prc_write_common.c
    lines 153-179); `tau_floor_applied` says when the floor was used;
  - rounding half away from zero, as llround (prc_encode_quantize, prc_write_compress_tess.c line
    1459); the grid values are not negative, so q = floor((p - min) / tau + 0.5) per axis;
  - grid origin: the bounding box's minimum corner;
  - deflate: zlib.compress(file, 6), a zlib stream with window bits 15 and memory level 8, as
    nanoPRC's deflateInit(&strm, Z_DEFAULT_COMPRESSION) (prc_write_file_structure.c line 453).
    nanoPRC vendors zlib 1.3.2.1-motley; Python's zlib may be another version, so each row records
    zlib_runtime_version.
So the error per axis is at most tau / 2, as for PRC.

V is the number of vertices used by a triangle (as mesh_topology.py and vertex_distance.py count
them); bits per vertex are bytes x 8 / V. Every stored vertex is still written, and a warning is
given when some are unused. `equiv_bits` is log2(largest extent / tau). `grid_shared_vertices` counts
used vertices whose grid point another used vertex shares, and `grid_degenerate_triangles` the
triangles with two or three corners on one grid point (they are written anyway).

`--csv` appends one row per tolerance, writing the header when the file is new; without it the rows
go to stdout as CSV with a header. `--write-quantised` writes B3 (before deflate), and
`--write-dequantised` its positions decoded back to float32 in mesh2ply's layout, for
vertex_distance.py; both need a single tolerance.

Exit codes: 0 done; 1 usage (a missing or non-positive tolerance, --write-* with several tolerances,
--colours on a mesh without uchar colours); 2 input refused (not mesh2ply's layout, no triangles,
zero extent, a grid value beyond 2^32 - 1).
"""
import csv, io, math, os, sys, zlib

import numpy as np

FIELDS = ["mesh", "colours", "vertices_stored", "vertices_used", "triangles", "diagonal", "quant_tolerance",
          "tau", "tau_floor_applied", "equiv_bits", "q_max", "q_type", "ply_bytes", "ply_deflate_bytes",
          "qply_header_bytes", "qply_bytes", "qply_deflate_bytes", "ply_bpv", "ply_deflate_bpv", "qply_bpv",
          "qply_deflate_bpv", "grid_shared_vertices", "grid_degenerate_triangles", "zlib_level",
          "zlib_runtime_version"]

ZLIB_LEVEL = 6
TOL_FLOOR_FRACTION = 1.0 / 268435456.0   # 2^-28, PRC_WRITE_TOL_FLOOR_FRACTION in nanoPRC
KINDS = {"float": "<f4", "float32": "<f4", "uchar": "u1", "uint8": "u1"}
COLOUR_NAMES = ("red", "green", "blue", "alpha")
FACE_REC = np.dtype([("n", "u1"), ("i", "<i4", (3,))])


class Refused(Exception):
    """The input is not a mesh this tool measures (exit 2)."""


class Usage(Exception):
    """The command line, or --colours on a mesh without colours (exit 1)."""


def read_mesh(path):
    """mesh2ply's layout, with the checks of mesh_topology.read_l7, keeping the raw records.

    Returns (vertex records, face bytes, face indices as int64 (T, 3), names of the uchar colours)."""
    data = open(path, "rb").read()
    try:
        end = data.index(b"end_header\n") + len(b"end_header\n")
        lines = data[:end].decode("ascii").split("\n")
    except (ValueError, UnicodeDecodeError):
        raise Refused("no binary PLY header")
    if lines[0] != "ply" or "format binary_little_endian 1.0" not in lines:
        raise Refused("not binary little-endian PLY")
    nv = nf = None
    props = []
    for ln in lines:
        t = ln.split()
        if t[:2] == ["element", "vertex"] and len(t) == 3:
            nv = int(t[2])
        elif t[:2] == ["element", "face"] and len(t) == 3:
            nf = int(t[2])
        elif t[:1] == ["element"]:
            raise Refused(f"element other than vertex and face: {ln}")
        elif t[:1] == ["property"] and nf is None and len(t) == 3:
            props.append((t[2], t[1]))
        elif t[:2] == ["property", "list"] and nf is not None:
            if t[2] not in ("uchar", "uint8") or t[3] not in ("int", "int32"):
                raise Refused("face list is not a uchar count and int indices")
    if nv is None or nf is None:
        raise Refused("no vertex or no face element")
    if any(ty not in KINDS for _, ty in props):
        raise Refused("vertex properties other than float and uchar")
    names = [n for n, _ in props]
    types = dict(props)
    if any(a not in types or KINDS[types[a]] != "<f4" for a in "xyz"):
        raise Refused("vertex has no float x y z")
    vrec = np.dtype([(name, KINDS[ty]) for name, ty in props])
    fstart = end + nv * vrec.itemsize
    if len(data) - fstart != nf * FACE_REC.itemsize:
        raise Refused("not an all-triangle mesh2ply layout file")
    if nf == 0:
        raise Refused("no triangles")
    verts = np.frombuffer(data, dtype=vrec, count=nv, offset=end)
    faces = np.frombuffer(data, dtype=FACE_REC, count=nf, offset=fstart)
    if not (faces["n"] == 3).all():
        raise Refused("not all faces are triangles")
    F = np.ascontiguousarray(faces["i"]).astype(np.int64)
    if F.min() < 0 or F.max() >= nv:
        raise Refused("a face index is out of range")
    colours = [c for c in COLOUR_NAMES if c in names and types[c] in ("uchar", "uint8")]
    if colours[:3] != ["red", "green", "blue"]:
        colours = []
    return verts, memoryview(data)[fstart:], F, colours


def header(nv, nf, pos_type, colours, comments=()):
    """mesh2ply's header: \\n line endings, the comments straight after the format line."""
    h = ["ply", "format binary_little_endian 1.0"]
    h += [f"comment {c}" for c in comments]
    h += [f"element vertex {nv}"] + [f"property {pos_type} {a}" for a in "xyz"]
    h += [f"property uchar {c}" for c in colours]
    h += [f"element face {nf}", "property list uchar int vertex_indices", "end_header", ""]
    return "\n".join(h).encode("ascii")


def vertex_block(xyz, verts, colours, pos_dtype):
    """Vertex records: positions in pos_dtype, then the colour bytes as read."""
    rec = np.dtype([(a, pos_dtype) for a in "xyz"] + [(c, "u1") for c in colours])
    out = np.empty(len(verts), rec)
    for k, a in enumerate("xyz"):
        out[a] = xyz[:, k] if xyz is not None else verts[a]
    for c in colours:
        out[c] = verts[c]
    return out.tobytes()


def grid(P, ftol):
    """Bounding box, diagonal, tau (with nanoPRC's floor) and the grid values, all in float64."""
    lo, hi = P.min(axis=0), P.max(axis=0)
    ext = [float(hi[k]) - float(lo[k]) for k in range(3)]
    diag = math.sqrt(ext[0] * ext[0] + ext[1] * ext[1] + ext[2] * ext[2])
    if not diag > 0.0:
        raise Refused("the mesh has no extent")
    floor = diag * TOL_FLOOR_FRACTION
    tau = ftol * diag
    floor_applied = not (tau >= floor)
    if floor_applied:
        tau = floor
    q = np.floor((P - lo) / tau + 0.5)
    return lo, ext, diag, tau, floor_applied, q


def baselines(path, tolerances, use_colours=False):
    """One row per tolerance; also the B1 bytes, and the B3 bytes and grid of the last tolerance."""
    verts, face_bytes, F, colours = read_mesh(path)
    if use_colours and not colours:
        raise Usage("--colours given, but the mesh has no uchar red green blue")
    colours = colours if use_colours else []
    nv, nf = len(verts), len(F)
    used = np.zeros(nv, bool)
    used[F.reshape(-1)] = True
    V = int(used.sum())
    if V != nv:
        print(f"ply_baselines: {path}: {nv - V} of {nv} stored vertices are not used by a triangle; "
              "all are written, bits per vertex are over the used ones", file=sys.stderr)
    P = np.stack([verts["x"], verts["y"], verts["z"]], axis=1).astype(np.float64)
    b1 = header(nv, nf, "float", colours) + vertex_block(None, verts, colours, "<f4") + face_bytes
    b1_deflate = len(zlib.compress(b1, ZLIB_LEVEL))
    rows, last = [], None
    for ftol in tolerances:
        lo, ext, diag, tau, floor_applied, q = grid(P, ftol)
        q_max = int(q.max())
        if q_max > 0xFFFFFFFF:
            raise Refused(f"a grid value ({q_max}) is beyond 2^32 - 1 at --quant-tolerance {ftol!r}")
        q_type, pos = ("uint16", "<u2") if q_max <= 0xFFFF else ("uint32", "<u4")
        comments = [f"ply_baselines step {tau:.17g}",
                    "ply_baselines origin " + " ".join(f"{float(v):.17g}" for v in lo)]
        h3 = header(nv, nf, "ushort" if q_type == "uint16" else "uint", colours, comments)
        b3 = h3 + vertex_block(q, verts, colours, pos) + face_bytes
        b3_deflate = len(zlib.compress(b3, ZLIB_LEVEL))
        # grid points shared by used vertices, and triangles with corners on one grid point
        qi = q.astype(np.int64)
        _, gid, cnt = np.unique(qi[used], axis=0, return_inverse=True, return_counts=True)
        gid = gid.reshape(-1)
        shared = int((cnt[gid] > 1).sum())
        vg = np.full(nv, -1, np.int64)
        vg[used] = gid
        g = vg[F]
        degenerate = int(((g[:, 0] == g[:, 1]) | (g[:, 1] == g[:, 2]) | (g[:, 0] == g[:, 2])).sum())
        bpv = lambda n: f"{n * 8 / V:.3f}"
        rows.append(dict(
            mesh=os.path.basename(path), colours="+".join(colours) if colours else "none",
            vertices_stored=nv, vertices_used=V, triangles=nf, diagonal=f"{diag:.9g}",
            quant_tolerance=repr(ftol), tau=f"{tau:.9g}", tau_floor_applied=int(floor_applied),
            equiv_bits=f"{math.log2(max(ext) / tau):.4f}", q_max=q_max, q_type=q_type,
            ply_bytes=len(b1), ply_deflate_bytes=b1_deflate, qply_header_bytes=len(h3), qply_bytes=len(b3),
            qply_deflate_bytes=b3_deflate, ply_bpv=bpv(len(b1)), ply_deflate_bpv=bpv(b1_deflate),
            qply_bpv=bpv(len(b3)), qply_deflate_bpv=bpv(b3_deflate), grid_shared_vertices=shared,
            grid_degenerate_triangles=degenerate, zlib_level=ZLIB_LEVEL,
            zlib_runtime_version=zlib.ZLIB_RUNTIME_VERSION))
        last = dict(b3=b3, h3_len=len(h3), lo=lo, tau=tau, q=q)
    return rows, dict(b1=b1, verts=verts, face_bytes=face_bytes, colours=colours, nf=nf, **last)


def write_dequantised(path, built):
    """B3's positions decoded back, origin + q tau, as float32 in mesh2ply's layout."""
    xyz = built["lo"] + built["q"] * built["tau"]
    with open(path, "wb") as f:
        f.write(header(len(built["verts"]), built["nf"], "float", built["colours"]))
        f.write(vertex_block(xyz, built["verts"], built["colours"], "<f4"))
        f.write(built["face_bytes"])


def parse(argv):
    opts = dict(tol=[], colours=False, wq=None, wd=None, csv=None)
    rest = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--quant-tolerance", "--write-quantised", "--write-dequantised", "--csv"):
            if i + 1 >= len(argv):
                raise Usage(f"{a} needs a value")
            v = argv[i + 1]
            i += 2
            if a == "--quant-tolerance":
                try:
                    f = float(v)
                except ValueError:
                    raise Usage(f"--quant-tolerance {v!r} is not a number")
                if not (f > 0.0 and math.isfinite(f)):
                    raise Usage(f"--quant-tolerance must be > 0, not {v}")
                opts["tol"].append(f)
            else:
                opts[{"--write-quantised": "wq", "--write-dequantised": "wd", "--csv": "csv"}[a]] = v
        elif a == "--colours":
            opts["colours"] = True
            i += 1
        elif a.startswith("--"):
            raise Usage(f"unknown option {a}")
        else:
            rest.append(a)
            i += 1
    if len(rest) != 1:
        raise Usage("give one mesh")
    if not opts["tol"]:
        raise Usage("give at least one --quant-tolerance")
    if (opts["wq"] or opts["wd"]) and len(opts["tol"]) != 1:
        raise Usage("--write-quantised and --write-dequantised need a single --quant-tolerance")
    return rest[0], opts


def main(argv):
    mesh = argv[0] if argv and not argv[0].startswith("--") else "-"
    try:
        mesh, o = parse(argv)
        rows, built = baselines(mesh, o["tol"], o["colours"])
    except Usage as e:
        print(f"ply_baselines: {mesh}: {e}\n\n{__doc__.splitlines()[2]}", file=sys.stderr)
        return 1
    except (Refused, OSError) as e:
        print(f"ply_baselines: {mesh}: {e}", file=sys.stderr)
        return 2
    if o["wq"]:
        with open(o["wq"], "wb") as f:
            f.write(built["b3"])
    if o["wd"]:
        write_dequantised(o["wd"], built)
    if o["csv"]:
        new = not os.path.exists(o["csv"])
        with open(o["csv"], "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, FIELDS)
            if new:
                w.writeheader()
            w.writerows(rows)
    else:
        s = io.StringIO()
        w = csv.DictWriter(s, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        sys.stdout.write(s.getvalue())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
