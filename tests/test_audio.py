"""rapi ADPCM decoding and PCM wave output."""
import struct
import wave

import pytest

import rapi


def pcm(data):
    return list(struct.unpack("<%dh" % (len(data) // 2), data))


def test_decode_adpcm_block_shift_and_filter():
    # 4-bit samples +1, -1 (low nibble first), shifted by 12, no prediction
    out = rapi.decodeADPCMBlock(bytes([0xF1]), 4, 2, 12, 0, [0.0], [0.0], [0, 0])
    assert type(out) is bytearray
    assert pcm(out) == [4096, -4096]
    # filter 0: old * f0 + sample + older * f1; the history list is updated in place
    hist = [0, 0]
    out = rapi.decodeADPCMBlock(bytes([0x11]), 4, 2, 10, 1, [0.0, 0.5], [0.0, 0.25], hist)
    assert pcm(out) == [1024, 1024 + 512]
    assert hist == [1536.0, 1024.0]
    # output clamps to +-32767
    hist = [40000.0, 0.0]
    assert pcm(rapi.decodeADPCMBlock(bytes(1), 4, 1, 0, 0, [1.0], [0.0], hist)) == [32767]
    # scale, bit offset and stride: one sample every 8 bits starting at bit 4
    out = rapi.decodeADPCMBlock(bytes([0x30, 0x20]), 4, 2, 0, 0, [0.0], [0.0], [0, 0], 4, 8, 2.0)
    assert pcm(out) == [6, 4]


def test_decode_adpcm_block_errors():
    with pytest.raises(RuntimeError, match="filter tables must be lists"):
        rapi.decodeADPCMBlock(bytes(4), 4, 2, 0, 0, [0.0], [0.0, 1.0], [0, 0])
    with pytest.raises(RuntimeError, match="filter index is out of range"):
        rapi.decodeADPCMBlock(bytes(4), 4, 2, 0, 1, [0.0], [0.0], [0, 0])
    with pytest.raises(RuntimeError, match="oldsamples should be a list of 2"):
        rapi.decodeADPCMBlock(bytes(4), 4, 2, 0, 0, [0.0], [0.0], [0])
    with pytest.raises(RuntimeError, match="Not enough bytes in source data bytearray: 2 vs 1."):
        rapi.decodeADPCMBlock(bytes(1), 4, 4, 0, 0, [0.0], [0.0], [0, 0])


def test_decode_xbox_adpcm_block():
    # header: sample 100, step index 0; nibbles 0 add step >> 3 (= 0 at index 0), nibble 4 adds 7
    block = struct.pack("<hH", 100, 0) + bytes(32)
    out = rapi.decodeXboxADPCMBlock(block, 1)
    assert type(out) is bytearray and len(out) == 65 * 2
    assert pcm(out) == [100] * 65
    block = struct.pack("<hH", 0, 0) + struct.pack("<I", 0x4) + bytes(28)
    s = pcm(rapi.decodeXboxADPCMBlock(block, 1))
    # first nibble 4: diff = (7 >> 3) + 7 = 7, index 0 + 2 -> step 9; then nibble 0: 9 >> 3 = 1
    assert s[:3] == [0, 7, 8]
    # stereo interleaves the channels, headers first
    block = struct.pack("<hHhH", 1, 0, -1, 0) + bytes(64)
    s = pcm(rapi.decodeXboxADPCMBlock(block, 2))
    assert len(s) == 130 and s[:4] == [1, -1, 1, -1]
    with pytest.raises(RuntimeError, match="Invalid channel count."):
        rapi.decodeXboxADPCMBlock(block, 7)
    with pytest.raises(RuntimeError, match="Not enough bytes"):
        rapi.decodeXboxADPCMBlock(block[:40], 2)


def test_create_pcm_wave_header():
    hdr = rapi.createPCMWaveHeader(1000, 16, 22050, 2)
    assert type(hdr) is bytearray and len(hdr) == 44
    assert struct.unpack("<4sI4s4sIHHIIHH4sI", hdr) == (
        b"RIFF", 1036, b"WAVE", b"fmt ", 16, 1, 2, 22050, 22050 * 4, 4, 16, b"data", 1000)
    # Noesis_FillOutPCMWaveHeader: byte rate (bits * channels * rate) >> 3, block align
    # bits * channels / 8, so 4-bit mono still has a byte rate
    hdr = rapi.createPCMWaveHeader(10, 4, 8000, 1)
    assert struct.unpack_from("<IH", hdr, 28) == (4000, 0)


def test_write_pcm_wave_file(tmp_path):
    samples = struct.pack("<4h", 0, 1000, -1000, 32767)
    path = tmp_path / "out.wav"
    # returns None like the original
    assert rapi.writePCMWaveFile(str(path), samples, 16, 11025, 1) is None
    with wave.open(str(path)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 11025, 4)
        assert w.readframes(4) == samples
    with pytest.raises(RuntimeError, match="Failed to write PCM wave file."):
        rapi.writePCMWaveFile(str(tmp_path / "missing" / "x.wav"), samples, 16, 11025, 1)
