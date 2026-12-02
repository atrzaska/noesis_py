"""Official functions openoesis leaves out on purpose (its spec/unimplemented.json): they exist,
so plugins import and register fine, but calling one raises RuntimeError with the reason."""
import pytest

import rapi


@pytest.mark.parametrize("name", ["imageJaguarDecodeBPEG", "imageJaguarGetBPEGSize", "imageTileAMDR600",
                                  "imageUntileAMDR600", "imageTileAMDRDNA", "imageUntileAMDRDNA",
                                  "imageCalculateAMDRDNAMipInfo"])
def test_unimplemented_image_functions_raise(name):
    # left out on purpose, as in openoesis (spec/unimplemented.json): the reason is in the error
    with pytest.raises(RuntimeError, match=r"rapi\.%s is not implemented in noesis_py \(.*not ported\)" % name):
        getattr(rapi, name)(b"\0" * 16, 4, 4)
