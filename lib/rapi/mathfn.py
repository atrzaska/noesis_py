"""rapi's math helpers (ported from openoesis' data.rs): rapi.swapEndianArray is the same
function as noesis.swapEndianArray; the Beckmann/Blinn-Phong conversions compute in double
and return through a C float, like Noesis_BeckmannToBlinnPhong/BlinnPhongToBeckmann."""
import math

from noesis import pyarg
from noesis.mathops import swapEndianArray  # noqa: F401 (re-exported by rapi)


def beckmannToBlinnPhong(alpha):
    """2 / m^2 - 2"""
    m = pyarg.f32(pyarg.double(alpha))
    try:
        return pyarg.f32(2.0 / (m * m) - 2.0)
    except ZeroDivisionError:
        return math.inf


def blinnPhongToBeckmann(exponent):
    """sqrt(2 / (|n| + 2)), one minus that for negative (or NaN) exponents."""
    n = pyarg.f32(pyarg.double(exponent))
    m = math.sqrt(2.0 / (abs(n) + 2.0)) if abs(n) + 2.0 > 0 else math.nan
    return pyarg.f32(m if n >= 0.0 else 1.0 - m)
