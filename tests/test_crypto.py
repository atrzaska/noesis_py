"""rapi.encryptAES / decryptAES against the FIPS-197 and SP 800-38A test vectors."""
import pytest

import rapi

H = bytes.fromhex

# FIPS-197 appendix C
PLAIN = H("00112233445566778899aabbccddeeff")
ECB_VECTORS = [
    (H("000102030405060708090a0b0c0d0e0f"), H("69c4e0d86a7b0430d8cdb78070b4c55a")),
    (H("000102030405060708090a0b0c0d0e0f1011121314151617"), H("dda97ca4864cdfe06eaf70a0ec0d7191")),
    (H("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"), H("8ea2b7ca516745bfeafc49904b496089")),
]


@pytest.mark.parametrize("key,cipher", ECB_VECTORS)
def test_aes_ecb_fips197(key, cipher):
    out = rapi.encryptAES(PLAIN, key)
    assert type(out) is bytearray and out == bytearray(cipher)
    assert rapi.decryptAES(cipher, key) == bytearray(PLAIN)
    # blocks are independent without an IV
    assert rapi.encryptAES(PLAIN * 3, key) == bytearray(cipher * 3)
    assert rapi.decryptAES(cipher, key, None) == bytearray(PLAIN)


# SP 800-38A F.2.1 / F.2.2 (CBC-AES128)
CBC_KEY = H("2b7e151628aed2a6abf7158809cf4f3c")
CBC_IV = H("000102030405060708090a0b0c0d0e0f")
CBC_PLAIN = H("6bc1bee22e409f96e93d7e117393172a" "ae2d8a571e03ac9c9eb76fac45af8e51"
              "30c81c46a35ce411e5fbc1191a0a52ef" "f69f2445df4f9b17ad2b417be66c3710")
CBC_CIPHER = H("7649abac8119b246cee98e9b12e9197d" "5086cb9b507219ee95db113a917678b2"
               "73bed6b8e3c1743b7116e69e22229516" "3ff1caa1681fac09120eca307586e1a7")


def test_aes_cbc_sp800_38a():
    out = rapi.encryptAES(CBC_PLAIN, CBC_KEY, CBC_IV)
    assert type(out) is bytearray and out == bytearray(CBC_CIPHER)
    out = rapi.decryptAES(CBC_CIPHER, CBC_KEY, CBC_IV)
    assert type(out) is bytearray and out == bytearray(CBC_PLAIN)
    # bytearray inputs work too, and the inputs are not modified
    data = bytearray(CBC_CIPHER)
    rapi.decryptAES(data, bytearray(CBC_KEY), bytearray(CBC_IV))
    assert data == bytearray(CBC_CIPHER)


def test_aes_bad_key():
    with pytest.raises(RuntimeError):
        rapi.encryptAES(PLAIN, bytes(10))
    with pytest.raises(RuntimeError):
        rapi.decryptAES(PLAIN, CBC_KEY, bytes(8))
