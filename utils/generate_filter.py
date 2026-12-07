# SPDX-License-Identifier: BSD-2-Clause
#
# Copyright (C) 2023, Raspberry Pi Ltd
#
# generate_filter.py - Resample filter kernel generation
#
# Refer to the PiSP specification, for the register details

import numpy as np
import argparse
from fractions import Fraction


# Lanczos kernel, support +-order.
# Order is typically 2 or 3
def lanczos(order):
    return lambda x: np.where(np.abs(x) < order, np.sinc(x) * np.sinc(x / order), 0.0)


# Mitchell - Netravali kernel, support +-2.
# B,C = (1,0) is the cubic B-spline
# B,C = (1/3,1/3) is a good compromise
# B,C = (0, 0.5) for Catmull-Rom
def mitchell(B, C):
    def k(x):
        ax = np.abs(x)
        return np.where(
            ax < 1,
            (
                (12 - 9 * B - 6 * C) * ax**3
                + (-18 + 12 * B + 6 * C) * ax**2
                + (6 - 2 * B)
            )
            / 6,
            np.where(
                ax < 2,
                (
                    (-B - 6 * C) * ax**3
                    + (6 * B + 30 * C) * ax**2
                    + (-12 * B - 48 * C) * ax
                    + (8 * B + 24 * C)
                )
                / 6,
                0.0,
            ),
        )

    return k


# Bicubic spline (Keys) kernel, support +-2.
# a is typically set to -0.5 (Catmull-Rom) or -0.75
def bicubic_spline(a):
    def k(x):
        ax = np.abs(x)
        return np.where(
            ax <= 1,
            (a + 2) * ax**3 - (a + 3) * ax**2 + 1,
            np.where(ax < 2, a * ax**3 - 5 * a * ax**2 + 8 * a * ax - 4 * a, 0.0),
        )

    return k


# Fixed-point coefficients, one row per phase. Phase p is a sub-pixel offset of
# p / phases and tap t multiplies input sample n + t - (taps / 2 - 1), so phase 0
# of an interpolating kernel is the identity. Each phase is normalised to sum to 1
# before rounding; the rounding remainder goes on its largest tap.
def polyphase(kernel, phases, taps, precision):
    t = np.arange(taps) - (taps // 2 - 1)
    h = np.array([kernel(t - p / phases) for p in range(phases)], dtype=np.float64)
    h /= h.sum(axis=1, keepdims=True)
    ppf = np.rint(h * (1 << precision)).astype(np.int32)
    for i in range(phases):
        ppf[i, np.argmax(ppf[i])] += (1 << precision) - ppf[i].sum()
    return ppf


def main():
    parser = argparse.ArgumentParser(formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument(
        "--phases", metavar="P", type=int, help="Number of phases.", default=16
    )
    parser.add_argument(
        "--taps",
        metavar="T",
        type=int,
        help="Number of filter taps per phase.",
        default=6,
    )
    parser.add_argument(
        "--precision",
        metavar="PR",
        type=int,
        help="Filter precision required.",
        default=10,
    )
    parser.add_argument(
        "--filter",
        type=str,
        metavar="F",
        help="Filter type and parameters, e.g.: \n"
        '"Mitchell, b = 1/3, c = 1/3"\n'
        '"Lanczos, order = 3"\n'
        '"bicubic_spline, a=-0.5"',
        required=True,
    )

    args = parser.parse_args()

    phases = args.phases
    taps = args.taps
    precision = args.precision

    # Parse the filter string and pick out the needed parameters.
    filt = args.filter.split(",")
    params = {"a": 0.0, "b": 0.0, "c": 0.0, "order": 0}
    for param in filt[1:]:
        p = param.replace(" ", "").split("=")
        params[p[0]] = type(params[p[0]])(Fraction(p[1]))

    # Generate the filter.
    name = filt[0].strip().lower()
    if name == "mitchell":
        filter = f'"Mitchell - Netravali (B = {params["b"]:.3f}, C = {params["c"]:.3f})": [\n'
        kernel, support = mitchell(params["b"], params["c"]), 4
    elif name == "lanczos":
        filter = f'"Lanczos order {params["order"]}": [\n'
        kernel, support = lanczos(params["order"]), 2 * params["order"]
    elif name == "bicubic_spline":
        filter = f'"Bicubic-spline (a = {params["a"]:.3f})": [\n'
        kernel, support = bicubic_spline(params["a"]), 4
    else:
        parser.error(f"invalid filter {filt[0]!r}")
    if taps < support:
        print(f"Warning: {taps} taps truncate a kernel {support} samples wide")

    ppf = polyphase(kernel, phases, taps, precision)

    nl = "\n"
    for i in range(phases):
        phase = ", ".join([f"{c:>4}" for c in ppf[i, :]])
        filter += f"    {phase}{nl + ']' if i == phases - 1 else ',' + nl}"

    print(filter)


if __name__ == "__main__":
    main()
