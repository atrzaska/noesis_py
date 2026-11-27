"""rapi file-name helpers, paired files and lastCheckedPartialChecksum (Noesis_CheckFileExt,
Noesis_GetDirForFilePath, Noesis_GetExtensionlessName, Noesis_GetLocalFileName, ...)."""
import os
import zlib

import pytest

import rapi



@pytest.fixture
def checked(tmp_path):
    """Pretend tmp_path/model.mdl is the file being loaded."""
    saved = (rapi.this.inputName, rapi.this.lastCheckedName)
    path = tmp_path / "model.mdl"
    path.write_bytes(bytes(range(100)))
    rapi.this.inputName = rapi.this.lastCheckedName = str(path)
    yield tmp_path
    rapi.this.inputName, rapi.this.lastCheckedName = saved


def test_check_file_ext():
    assert rapi.checkFileExt("a/b/model.DDS", ".dds") == 1
    assert rapi.checkFileExt("model.dds", ".png") == 0
    # only the last extension counts, and the dot is part of it
    assert rapi.checkFileExt("a.tar.gz", ".gz") == 1
    assert rapi.checkFileExt("a.tar.gz", ".tar.gz") == 0
    assert rapi.checkFileExt("model.dds", "dds") == 0
    assert rapi.checkFileExt("modeldds", "dds") == 0
    # the search stops at a path separator
    assert rapi.checkFileExt("dir.dds/file", ".dds") == 0
    assert rapi.checkFileExt("dir.x\\file", ".x") == 0


def test_get_dir_for_file_path():
    assert rapi.getDirForFilePath("a/b/c.txt") == "a/b/"
    # separators are kept as given
    assert rapi.getDirForFilePath("C:\\data\\c.txt") == "C:\\data\\"
    assert rapi.getDirForFilePath("a\\b/c") == "a\\b/"
    assert rapi.getDirForFilePath("c.txt") == ""
    # the first character is never taken as the separator
    assert rapi.getDirForFilePath("/c.txt") == ""
    assert rapi.getDirForFilePath("a/b/") == "a/b/"


def test_get_extensionless_name():
    assert rapi.getExtensionlessName("a/b/c.txt") == "a/b/c"
    assert rapi.getExtensionlessName("a.tar.gz") == "a.tar"
    assert rapi.getExtensionlessName("noext") == "noext"
    # the last '.' anywhere, directories included
    assert rapi.getExtensionlessName("dir.v2/file") == "dir"
    assert rapi.getExtensionlessName(".hidden") == ""


def test_get_local_file_name():
    assert rapi.getLocalFileName("a/b/c.txt") == "c.txt"
    assert rapi.getLocalFileName("C:\\x\\y.dds") == "y.dds"
    assert rapi.getLocalFileName("/c") == "c"
    assert rapi.getLocalFileName("plain") == "plain"


def test_check_file_exists_and_load(checked):
    path = str(checked / "model.mdl")
    assert rapi.checkFileExists(path) == 1
    assert rapi.checkFileExists(str(checked / "missing")) == 0
    assert rapi.checkFileExists(str(checked)) == 0
    data = rapi.loadIntoByteArray(path)
    assert type(data) is bytearray and data == bytearray(range(100))


def test_paired_files(checked):
    (checked / "model.tex").write_bytes(b"texture")
    out = rapi.loadPairedFile("texture file", ".tex")
    assert type(out) is bytearray and out == bytearray(b"texture")
    assert rapi.loadPairedFileOptional("texture file", ".tex") == bytearray(b"texture")
    data, path = rapi.loadPairedFileGetPath("texture file", ".tex")
    assert data == bytearray(b"texture") and os.path.samefile(path, str(checked / "model.tex"))
    assert rapi.loadPairedFileOptional("skeleton", ".skl") is None
    assert rapi.loadPairedFileGetPath("skeleton", ".skl") is None
    with pytest.raises(RuntimeError, match="Unable to load required paired file."):
        rapi.loadPairedFile("skeleton", ".skl")


def test_last_checked_partial_checksum(checked):
    data = bytes(range(100))
    assert rapi.lastCheckedPartialChecksum(10, 20) == zlib.crc32(data[10:30])
    assert rapi.lastCheckedPartialChecksum(0, 100) == zlib.crc32(data)
    assert rapi.lastCheckedPartialChecksum(90, 20) is None
    rapi.this.lastCheckedName = str(checked / "missing")
    assert rapi.lastCheckedPartialChecksum(0, 1) is None
