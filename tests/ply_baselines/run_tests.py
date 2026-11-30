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
"""Test ply_baselines.py on small meshes with known answers.

  python tests/ply_baselines/run_tests.py

Needs numpy, and scipy for the one case that checks the dequantised file with vertex_distance.py. The
meshes are written to a temporary folder and removed afterwards. The zlib cross-check against nanoPRC's
own zlib (T9 of the specification) is manual and not run here.
"""
import csv, math, os, random, struct, subprocess, sys, tempfile, zlib

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MESH2PLY = os.path.join(HERE, "..", "..", "mesh2ply")
SCRIPT = os.path.join(MESH2PLY, "ply_baselines.py")
sys.path.insert(0, MESH2PLY)
import ply_baselines as PB   # noqa: E402

CUBE_V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
CUBE_F = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
          (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
# B1's header for 8 vertices and 12 triangles, written out
CUBE_B1_HEADER = (b"ply\nformat binary_little_endian 1.0\nelement vertex 8\nproperty float x\n"
                  b"property float y\nproperty float z\nelement face 12\n"
                  b"property list uchar int vertex_indices\nend_header\n")

failures = 0


def check(label, got, want, tol=None):
    global failures
    ok = (abs(float(got) - float(want)) <= tol) if tol is not None else got == want
    if not ok:
        failures += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


def write_ply(path, V, F, colours=None, sized=False, face_sizes=None):
    """mesh2ply's layout; colours is a list of (r, g, b) bytes; sized=True uses float32 / uint8 / int32."""
    fl, uc, it = ("float32", "uint8", "int32") if sized else ("float", "uchar", "int")
    h = (f"ply\nformat binary_little_endian 1.0\nelement vertex {len(V)}\n"
         f"property {fl} x\nproperty {fl} y\nproperty {fl} z\n")
    if colours:
        h += f"property {uc} red\nproperty {uc} green\nproperty {uc} blue\n"
    h += f"element face {len(F)}\nproperty list {uc} {it} vertex_indices\nend_header\n"
    with open(path, "wb") as f:
        f.write(h.encode("ascii"))
        for k, v in enumerate(V):
            f.write(struct.pack("<3f", *v))
            if colours:
                f.write(struct.pack("<3B", *colours[k]))
        for t in F:
            f.write(struct.pack(f"<B{len(t)}i", len(t), *t))


def run(*args):
    p = subprocess.run([sys.executable, "-I", SCRIPT, *args], capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def rows_of(text):
    return list(csv.DictReader(text.splitlines()))


def body_after_header(b):
    return b[b.index(b"end_header\n") + len(b"end_header\n"):]


def main():
    with tempfile.TemporaryDirectory() as d:
        cube = os.path.join(d, "cube.ply")
        write_ply(cube, CUBE_V, CUBE_F)

        # T1 sizes
        rows, built = PB.baselines(cube, [0.25])
        r = rows[0]
        check("T1 B1 header", built["b1"][:len(CUBE_B1_HEADER)], CUBE_B1_HEADER)
        check("T1 ply_bytes", r["ply_bytes"], 12 * 8 + 13 * 12 + len(CUBE_B1_HEADER))
        tau = 0.25 * math.sqrt(3)
        b3_header = (b"ply\nformat binary_little_endian 1.0\n"
                     + f"comment ply_baselines step {tau:.17g}\n".encode()
                     + b"comment ply_baselines origin 0 0 0\nelement vertex 8\nproperty ushort x\n"
                       b"property ushort y\nproperty ushort z\nelement face 12\n"
                       b"property list uchar int vertex_indices\nend_header\n")
        check("T1 qply header", built["b3"][:r["qply_header_bytes"]], b3_header)
        check("T1 qply_header_bytes", r["qply_header_bytes"], len(b3_header))
        check("T1 qply_bytes", r["qply_bytes"], 6 * 8 + 13 * 12 + len(b3_header))
        check("T1 ply_bpv", r["ply_bpv"], f"{r['ply_bytes'] * 8 / 8:.3f}")
        check("T1 qply_bpv", r["qply_bpv"], f"{r['qply_bytes'] * 8 / 8:.3f}")
        check("T1 vertices", (r["vertices_stored"], r["vertices_used"], r["triangles"]), (8, 8, 12))
        check("T1 q_type", r["q_type"], "uint16")
        check("T1 tau", r["tau"], f"{tau:.9g}")
        # the unit cube's corners are 0 or 1 / tau = 2.31 steps from the origin: every corner its own
        # grid point
        check("T1 grid_shared_vertices", r["grid_shared_vertices"], 0)
        check("T1 equiv_bits", r["equiv_bits"], f"{math.log2(1 / tau):.4f}")

        # T2 B1 byte identity
        check("T2 B1 body", body_after_header(built["b1"]), body_after_header(open(cube, "rb").read()))

        # T3 grid by hand: box 4 x 3 x 12, diagonal 13; F = 0.25 gives tau = 3.25 exactly. x = 1.625 is
        # exactly half a step and must round up
        tet = os.path.join(d, "tet.ply")
        write_ply(tet, [(0, 0, 0), (4, 0, 0), (0, 3, 0), (1.625, 1.5, 12)],
                  [(0, 1, 2), (0, 3, 1), (0, 2, 3), (1, 3, 2)])
        qf = os.path.join(d, "tet_q.ply")
        code, out, err = run(tet, "--quant-tolerance", "0.25", "--write-quantised", qf)
        check("T3 exit", code, 0)
        r = rows_of(out)[0]
        check("T3 diagonal", r["diagonal"], "13")
        check("T3 tau", r["tau"], "3.25")
        q = np.frombuffer(body_after_header(open(qf, "rb").read()), "<u2", count=12).reshape(4, 3).tolist()
        check("T3 grid values", q, [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 0, 4]])
        check("T3 q_max", r["q_max"], "4")
        check("T3 header comments", open(qf, "rb").read().split(b"\n")[2:4],
              [b"comment ply_baselines step 3.25", b"comment ply_baselines origin 0 0 0"])
        # vertices 0, 1 and 3 share grid x 0 or 1 but not whole points: none shared, none degenerate
        check("T3 grid_shared_vertices", r["grid_shared_vertices"], "0")

        # T4 bound, on a random mesh
        rng = random.Random(20261130)
        V = [(rng.uniform(-3, 5), rng.uniform(10, 11), rng.uniform(-0.5, 0.5)) for _ in range(300)]
        # every vertex used, so vertex_distance.py's diagonal (over used vertices) is this tool's
        F = [(3 * j, 3 * j + 1, 3 * j + 2) for j in range(100)] + [tuple(rng.sample(range(300), 3))
                                                                   for _ in range(400)]
        rnd = os.path.join(d, "random.ply")
        write_ply(rnd, V, F)
        P = np.array(V, np.float32).astype(np.float64)
        for ftol in (1e-2, 1e-3):
            lo, ext, diag, tau, floor_applied, q = PB.grid(P, ftol)
            err = np.abs(lo + q * tau - P)
            check(f"T4 bound F={ftol}", bool((err <= tau / 2 + 1e-12 * diag).all()), True)
            check(f"T4 largest error above 0.45 tau F={ftol}", bool(err.max() > 0.45 * tau), True)
            check(f"T4 floor not applied F={ftol}", floor_applied, False)
        # a tolerance below 2^-28 is raised to it
        lo, ext, diag, tau, floor_applied, q = PB.grid(P, 1e-12)
        check("T4 floor applied", (floor_applied, tau), (True, diag / 268435456.0))

        # T5 dequantised file, checked with vertex_distance.py
        try:
            import vertex_distance as VD   # needs scipy
            import mesh_topology as MT
        except ImportError:
            print("SKIP T5 (scipy not installed)")
        else:
            dq = os.path.join(d, "random_dq.ply")
            code, out, err = run(rnd, "--quant-tolerance", "0.01", "--write-dequantised", dq)
            check("T5 exit", code, 0)
            nv, Fd, Pd = MT.read_l7(dq)
            check("T5 read_l7", (nv, len(Fd)), (300, 500))
            r = VD.compare(rnd, dq, 0.01)
            check("T5 over_bound", r["over_bound"], 0)

        # T6 deflate
        rows, built = PB.baselines(rnd, [1e-3])
        r = rows[0]
        for name, buf, key in (("B1", built["b1"], "ply_deflate_bytes"), ("B3", built["b3"], "qply_deflate_bytes")):
            z = zlib.compress(buf, 6)
            check(f"T6 {name} deflated size", r[key], len(z))
            check(f"T6 {name} inflates back", zlib.decompress(z) == buf, True)
        qf = os.path.join(d, "random_q.ply")
        run(rnd, "--quant-tolerance", "1e-3", "--write-quantised", qf)
        check("T6 written B3 is the measured one", open(qf, "rb").read() == built["b3"], True)
        check("T6 zlib columns", (r["zlib_level"], r["zlib_runtime_version"]), (6, zlib.ZLIB_RUNTIME_VERSION))

        # T7 sweep and CSV
        out_csv = os.path.join(d, "sweep.csv")
        tols = ["1e-2", "1e-3", "1e-4"]
        args = [rnd] + [x for t in tols for x in ("--quant-tolerance", t)] + ["--csv", out_csv]
        check("T7 first call", run(*args)[0], 0)
        check("T7 second call", run(*args)[0], 0)
        text = open(out_csv, encoding="utf-8").read()
        check("T7 one header", text.count("mesh,colours,"), 1)
        rows = rows_of(text)
        check("T7 rows", len(rows), 6)
        check("T7 columns", list(rows[0].keys()), PB.FIELDS)
        qm = [int(x["q_max"]) for x in rows[:3]]
        check("T7 q_max grows as F shrinks", qm[0] < qm[1] < qm[2], True)
        check("T7 tolerances", [x["quant_tolerance"] for x in rows[:3]], ["0.01", "0.001", "0.0001"])

        # T8 refusals
        quad = os.path.join(d, "quad.ply")
        write_ply(quad, [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [(0, 1, 2, 3)])
        flat = os.path.join(d, "point.ply")
        write_ply(flat, [(1, 2, 3)] * 3, [(0, 1, 2)])
        for label, a, want in (
                ("zero tolerance", [cube, "--quant-tolerance", "0"], 1),
                ("negative tolerance", [cube, "--quant-tolerance", "-1e-3"], 1),
                ("no tolerance", [cube], 1),
                ("--write-quantised with two tolerances",
                 [cube, "--quant-tolerance", "1e-2", "--quant-tolerance", "1e-3", "--write-quantised",
                  os.path.join(d, "x.ply")], 1),
                ("--colours without colours", [cube, "--quant-tolerance", "1e-2", "--colours"], 1),
                ("quad face", [quad, "--quant-tolerance", "1e-2"], 2),
                ("zero extent", [flat, "--quant-tolerance", "1e-2"], 2)):
            code, out, err = run(*a)
            check(f"T8 {label} exit", code, want)
            check(f"T8 {label} message", err.startswith("ply_baselines: "), True)
        check("T8 nothing written", os.path.exists(os.path.join(d, "x.ply")), False)

        # colours: the layout ply_colourise writes (x y z float, then red green blue uchar)
        cols = [(10 * k, 255 - 10 * k, 3 * k) for k in range(8)]
        cc = os.path.join(d, "cube_colours.ply")
        write_ply(cc, CUBE_V, CUBE_F, colours=cols)
        rows, built = PB.baselines(cc, [0.25], use_colours=True)
        r = rows[0]
        check("colours column", r["colours"], "red+green+blue")
        b1_header = CUBE_B1_HEADER.replace(b"property float z\n", b"property float z\nproperty uchar red\n"
                                           b"property uchar green\nproperty uchar blue\n")
        check("colours B1 header", built["b1"][:len(b1_header)], b1_header)
        check("colours B1 size", len(built["b1"]), 15 * 8 + 13 * 12 + len(b1_header))
        check("colours ply_bytes", r["ply_bytes"], len(built["b1"]))
        check("colours B3 size", r["qply_bytes"], 9 * 8 + 13 * 12 + r["qply_header_bytes"])
        b1v = np.frombuffer(body_after_header(built["b1"]), [("p", "<f4", 3), ("c", "u1", 3)], count=8)
        b3v = np.frombuffer(body_after_header(built["b3"]), [("q", "<u2", 3), ("c", "u1", 3)], count=8)
        check("colours B1 bytes", b1v["c"].tolist(), [list(c) for c in cols])
        check("colours B3 bytes", b3v["c"].tolist(), [list(c) for c in cols])
        # without --colours the colours are dropped and the sizes are as for the plain cube
        rows, built = PB.baselines(cc, [0.25])
        check("colours dropped", rows[0]["ply_bytes"], 12 * 8 + 13 * 12 + len(CUBE_B1_HEADER))

        # the sized type names (ply_export's output) give the same row
        cs = os.path.join(d, "cube_sized.ply")
        write_ply(cs, CUBE_V, CUBE_F, sized=True)
        a, b = PB.baselines(cube, [0.25])[0][0], PB.baselines(cs, [0.25])[0][0]
        check("sized names", {k: v for k, v in a.items() if k != "mesh"}, {k: v for k, v in b.items() if k != "mesh"})

        # grid sharing and degenerate triangles: two vertices 0.1 tau apart share a grid point
        sh = os.path.join(d, "shared.ply")
        write_ply(sh, [(0, 0, 0), (10, 0, 0), (0, 10, 0), (0.01, 0, 0)], [(0, 1, 2), (3, 1, 2)])
        r = PB.baselines(sh, [0.01])[0][0]   # tau = 0.01 x 14.14 = 0.141
        check("grid_shared_vertices", r["grid_shared_vertices"], 2)
        check("grid_degenerate_triangles", r["grid_degenerate_triangles"], 0)
        sh2 = os.path.join(d, "shared2.ply")
        write_ply(sh2, [(0, 0, 0), (10, 0, 0), (0, 10, 0), (0.01, 0, 0)], [(0, 1, 2), (0, 3, 2)])
        r = PB.baselines(sh2, [0.01])[0][0]
        check("grid_degenerate_triangles, two corners on one point", r["grid_degenerate_triangles"], 1)

        # an unused vertex is written, warned about, and left out of V
        un = os.path.join(d, "unused.ply")
        write_ply(un, CUBE_V + [(0.5, 0.5, 0.5)], CUBE_F)
        code, out, err = run(un, "--quant-tolerance", "0.25")
        r = rows_of(out)[0]
        check("unused exit", code, 0)
        check("unused counts", (r["vertices_stored"], r["vertices_used"]), ("9", "8"))
        check("unused warning", "not used by a triangle" in err, True)
        check("unused bpv over V used", r["ply_bpv"], f"{int(r['ply_bytes']) * 8 / 8:.3f}")

    print("ply_baselines tests:", "all passed" if failures == 0 else f"{failures} failed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
