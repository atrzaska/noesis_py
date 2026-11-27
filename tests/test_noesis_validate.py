"""noesis.validateListType(s) and the *Validate functions (noesis.validateListType.c etc.).

validateListType compares `type(item)` with the class exactly (subclasses are rejected); the
*Validate functions accept an object with the storage attribute (vec3, vec4, quat, mat43,
mat44) or a bare list/tuple of the right length, without checking the elements' types.
"""
import pytest

import noesis
from inc_noesis import NoeAngles, NoeMat43, NoeMat44, NoeQuat, NoeQuat3, NoeVec3, NoeVec4


class SubVec3(NoeVec3):
    pass


def test_validate_list_type_accepts():
    assert noesis.validateListType([NoeVec3(), NoeVec3()], NoeVec3) is None
    assert noesis.validateListType((NoeVec3(),), NoeVec3) is None
    assert noesis.validateListType([], NoeVec3) is None
    assert noesis.validateListType((), NoeVec3) is None
    assert noesis.validateListType(None, NoeVec3) is None
    assert noesis.validateListType([1, 2], int) is None


def test_validate_list_type_is_exact():
    with pytest.raises(RuntimeError, match=r"^Undesirable object type at index 1 in list$"):
        noesis.validateListType([NoeVec3(), SubVec3()], NoeVec3)
    with pytest.raises(RuntimeError, match=r"^Undesirable object type at index 0 in list$"):
        noesis.validateListType([True], int)
    with pytest.raises(RuntimeError, match=r"^Undesirable object type at index 2 in list$"):
        noesis.validateListType([NoeVec3(), NoeVec3(), [0, 0, 0]], NoeVec3)


@pytest.mark.parametrize("value", [5, "abc", {}, b"", NoeVec3()])
def test_validate_list_type_needs_list_or_tuple(value):
    with pytest.raises(RuntimeError, match=r"^Type is not a list$"):
        noesis.validateListType(value, NoeVec3)


def test_validate_list_types():
    assert noesis.validateListTypes([NoeVec3(), NoeVec4()], (NoeVec3, NoeVec4)) is None
    assert noesis.validateListTypes((NoeVec4(),), [NoeVec3, NoeVec4]) is None
    assert noesis.validateListTypes([], (NoeVec3,)) is None
    assert noesis.validateListTypes(None, NoeVec3) is None  # None is accepted before the class list check
    with pytest.raises(RuntimeError, match=r"^Undesirable object type at index 1 in list$"):
        noesis.validateListTypes([NoeVec3(), NoeQuat()], (NoeVec3, NoeVec4))
    with pytest.raises(RuntimeError, match=r"^Undesirable object type at index 0 in list$"):
        noesis.validateListTypes([SubVec3()], (NoeVec3, NoeVec4))
    with pytest.raises(RuntimeError, match=r"^Undesirable object type at index 0 in list$"):
        noesis.validateListTypes([NoeVec3()], ())


def test_validate_list_types_errors():
    with pytest.raises(RuntimeError, match=r"^Type is not a list$"):
        noesis.validateListTypes(3, (NoeVec3,))
    with pytest.raises(RuntimeError, match=r"^Class list is not a list$"):
        noesis.validateListTypes([], NoeVec3)  # checked even for an empty list


VEC3_MSG = r"^vec3 failed validation \(expected list with 3 entries\)$"
VEC4_MSG = r"^vec4 failed validation \(expected list with 4 entries\)$"
QUAT_MSG = r"^quat failed validation \(expected list with 4 entries\)$"
MAT43_MSG = r"^mat43 failed validation \(expected list of 4 vec3's\)$"
MAT44_MSG = r"^mat44 failed validation \(expected list of 4 vec4's\)$"


@pytest.mark.parametrize("fn", [noesis.vec3Validate, noesis.anglesValidate, noesis.quat3Validate])
def test_vec3_validate(fn):
    for ok in ([1, 2, 3], (1, 2, 3), ["a", None, 3], NoeVec3(), NoeAngles(), NoeQuat3()):
        assert fn(ok) is None
    for bad in ([1, 2], (1, 2, 3, 4), 5, None, "abc", NoeVec4(), NoeQuat()):
        with pytest.raises(RuntimeError, match=VEC3_MSG):
            fn(bad)


def test_vec4_validate():
    for ok in ([1, 2, 3, 4], (1, 2, 3, 4), NoeVec4()):
        assert noesis.vec4Validate(ok) is None
    for bad in ([1, 2, 3], NoeVec3(), NoeQuat(), 7):
        with pytest.raises(RuntimeError, match=VEC4_MSG):
            noesis.vec4Validate(bad)


def test_quat_validate():
    for ok in ([0, 0, 0, 1], (0, 0, 0, 1), NoeQuat()):
        assert noesis.quatValidate(ok) is None
    for bad in ([1, 2, 3], NoeVec4(), NoeVec3(), 7):
        with pytest.raises(RuntimeError, match=QUAT_MSG):
            noesis.quatValidate(bad)


def test_mat43_validate():
    rows = [[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 0]]
    for ok in (rows, tuple(rows), [NoeVec3()] * 4, NoeMat43(), [NoeAngles()] * 4):
        assert noesis.mat43Validate(ok) is None
    for bad in (rows[:3], rows + [[0, 0, 0]], rows[:3] + [[0, 0]], [NoeVec4()] * 4, NoeMat44(), 5):
        with pytest.raises(RuntimeError, match=MAT43_MSG):
            noesis.mat43Validate(bad)


def test_mat44_validate():
    rows = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    for ok in (rows, tuple(rows), [NoeVec4()] * 4, NoeMat44()):
        assert noesis.mat44Validate(ok) is None
    for bad in (rows[:3], rows[:3] + [[0, 0, 0]], [NoeVec3()] * 4, NoeMat43(), 5):
        with pytest.raises(RuntimeError, match=MAT44_MSG):
            noesis.mat44Validate(bad)


@pytest.mark.parametrize("cls, bad, msg", [
    (NoeVec3, [1, 2], VEC3_MSG), (NoeAngles, [1], VEC3_MSG), (NoeQuat3, [], VEC3_MSG),
    (NoeVec4, [1, 2, 3], VEC4_MSG), (NoeQuat, [1, 2, 3], QUAT_MSG),
    (NoeMat43, [[1, 2, 3]] * 3, MAT43_MSG), (NoeMat44, [[1, 2, 3, 4]] * 3, MAT44_MSG),
])
def test_constructors_validate(cls, bad, msg):
    with pytest.raises(RuntimeError, match=msg):
        cls(bad)
