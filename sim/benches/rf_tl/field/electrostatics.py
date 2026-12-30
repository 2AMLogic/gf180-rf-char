# SPDX-License-Identifier: Apache-2.0
"""Three-dimensional electrostatic capacitance on a rectilinear finite-volume mesh."""

import math
from itertools import pairwise

import numpy as np
import pyamg
from scipy import sparse
from scipy.sparse.linalg import cg

EPSILON_0_F_PER_M = 8.8541878128e-12
RESIDUAL_LIMIT = 1e-9


def mesh_axis(cuts, spacing, growth):
    """Put nodes on every conductor face and grade the spacing into each interval."""
    cuts = sorted(set(cuts))
    nodes = [cuts[0]]
    for lo, hi in pairwise(cuts):
        half_steps = math.ceil(math.log1p((hi - lo) * (growth - 1) / (2 * spacing)) / math.log(growth))
        weights = growth ** np.arange(half_steps)
        lengths = np.r_[weights, weights[::-1]].cumsum()
        interval = lo + (hi - lo) * lengths / lengths[-1]
        interval[-1] = hi  # Keep the exact face coordinate when indexing the solid.
        nodes.extend(interval)
    return np.array(nodes)


def mesh(solids, spacing, growth, padding):
    axes = []
    for axis in range(3):
        faces = {box[axis + offset] for boxes in solids.values() for box in boxes for offset in (0, 3)}
        lower = 0 if axis == 2 else min(faces) - padding
        axes.append(mesh_axis([lower, *faces, max(faces) + padding], spacing, growth))
    return axes


def conductance_matrix(axes):
    """Conductance of each edge is its transverse dual-face area divided by its length."""
    mass, stiffness = [], []
    for axis in axes:
        widths = np.diff(axis)
        dual_widths = (np.r_[widths, 0] + np.r_[0, widths]) / 2
        weights = 1 / widths
        diagonal = np.r_[weights, 0] + np.r_[0, weights]
        mass.append(sparse.diags(dual_widths, format="csr"))
        stiffness.append(sparse.diags((-weights, diagonal, -weights), (-1, 0, 1), format="csr"))

    def product(x, y, z):
        return sparse.kron(x, sparse.kron(y, z, format="csr"), format="csr")

    return (
        product(stiffness[0], mass[1], mass[2])
        + product(mass[0], stiffness[1], mass[2])
        + product(mass[0], mass[1], stiffness[2])
    )


def solve(solids, axes, boundary, eps_r):
    """Hold the line at 1 V and the substrate and all shields at 0 V. Return charge at 1 V."""
    fixed = np.full(tuple(map(len, axes)), np.nan)
    if boundary == "grounded":
        for face in (0, -1):
            fixed[face, :, :] = fixed[:, face, :] = fixed[:, :, face] = 0
    elif boundary != "insulating":
        raise ValueError(f"unknown outer boundary {boundary!r}")
    fixed[:, :, 0] = 0
    for conductor, boxes in solids.items():
        value = {"line": 1.0, "shield": 0.0}[conductor]
        for box in boxes:
            region = tuple(
                slice(np.searchsorted(axis, lo), np.searchsorted(axis, hi) + 1)
                for axis, lo, hi in zip(axes, box[:3], box[3:])
            )
            old = fixed[region]
            if np.any(np.isfinite(old) & (old != value)):
                raise ValueError("overlapping conductors at different potentials")
            fixed[region] = value

    G = conductance_matrix(axes)
    voltage = fixed.ravel().copy()
    free = np.isnan(voltage)
    signal = voltage == 1
    voltage[free] = 0
    A = G[free, :][:, free]
    b = -(G @ voltage)[free]
    # Diagonally scale the anisotropic mesh before algebraic multigrid.
    scale = 1 / np.sqrt(A.diagonal())
    S = sparse.diags(scale)
    A = (S @ A @ S).tocsr()
    b *= scale
    hierarchy = pyamg.ruge_stuben_solver(A)
    iterations = 0

    def count(_):
        nonlocal iterations
        iterations += 1

    x, status = cg(
        A, b, M=hierarchy.aspreconditioner(), rtol=RESIDUAL_LIMIT, atol=0, maxiter=750, callback=count
    )
    if status:
        raise RuntimeError(f"conjugate gradient did not converge (status {status})")
    residual = np.linalg.norm(A @ x - b) / np.linalg.norm(b)
    voltage[free] = scale * x
    flux = G @ voltage
    # G uses µm. Multiply by 1e-6 m/µm and 1e15 fF/F. At 1 V, Q=C and 2U=C.
    factor = EPSILON_0_F_PER_M * eps_r * 1e9
    charge_ff = float(flux[signal].sum() * factor)
    energy_ff = float((voltage @ flux) * factor)
    if not (0 < charge_ff and abs(energy_ff / charge_ff - 1) < 1e-6 and residual <= 1.01 * RESIDUAL_LIMIT):
        raise RuntimeError("field-energy, electrode-charge or residual check failed")
    if not (voltage.min() >= -1e-6 and voltage.max() <= 1 + 1e-6):
        raise RuntimeError("potential exceeded the electrode range")
    return {
        "capacitance_fF": charge_ff,
        "twice_energy_at_1V_fJ": energy_ff,
        "grid_shape": list(fixed.shape),
        "free_nodes": int(free.sum()),
        "cg_iterations": iterations,
        "relative_residual": float(residual),
    }
