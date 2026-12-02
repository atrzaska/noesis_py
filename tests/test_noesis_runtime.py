"""Ported from openoesis' test_noesis_runtime.py: noesis registration, options, tools, module instances, prompts, paths and the hardware/UI
fallbacks (handles, return types and error messages from the noesis.*.c decompiles)."""
import json
import os
import struct

import pytest

import noesis
import rapi


# --- logging / exceptions ---

def test_logging(capsys):
    assert noesis.logOutput("out\n") is None
    assert noesis.logError("err\n") is None
    assert noesis.logFlush() is None
    assert noesis.logPopup() is None
    captured = capsys.readouterr()
    assert captured.out == "out\n" and captured.err == "err\n"


def test_do_exception():
    with pytest.raises(RuntimeError, match="^custom message$"):
        noesis.doException("custom message")


# --- registration ---

def test_register_returns_int_handles(clean_state):
    a = noesis.register("Format A", ".fa")
    b = noesis.register("Format B", ".fb;.fc")
    assert type(a) is int and (a, b) == (0, 1)
    assert clean_state.plugins[b].extensions == [".fb", ".fc"]


SETTERS = ["setHandlerTypeCheck", "setHandlerLoadModel", "setHandlerWriteModel", "setHandlerWriteAnim",
           "setHandlerLoadRGBA", "setHandlerWriteRGBA", "setHandlerExtractArc"]


@pytest.mark.parametrize("setter", SETTERS)
def test_set_handler(clean_state, setter):
    h = noesis.register("Format", ".fmt")

    def fn(*args):
        return 1

    assert getattr(noesis, setter)(h, fn) is None
    attr = setter[len("setHandler"):]
    attr = attr[0].lower() + attr[1:]
    assert getattr(clean_state.plugins[h], attr) is fn


def test_format_extension_flags(clean_state):
    assert noesis.getFormatExtensionFlags(".fmt") == 0
    h = noesis.register("Format", ".fmt")
    assert noesis.getFormatExtensionFlags(".fmt") == 0
    noesis.setHandlerLoadModel(h, lambda data, mdlList: 1)
    noesis.setHandlerWriteRGBA(h, lambda data, w, h, bs: 1)
    assert noesis.getFormatExtensionFlags(".fmt") == noesis.NFORMATFLAG_MODELREAD | noesis.NFORMATFLAG_IMGWRITE
    h2 = noesis.register("Other", ".fmt;.oth")
    noesis.setHandlerExtractArc(h2, lambda *a: 1)
    noesis.setHandlerLoadRGBA(h2, lambda *a: 1)
    noesis.setHandlerWriteModel(h2, lambda *a: 1)
    noesis.setHandlerWriteAnim(h2, lambda *a: 1)
    assert noesis.getFormatExtensionFlags(".fmt") == 0x3f
    assert noesis.getFormatExtensionFlags(".OTH") == 0x3f & ~(noesis.NFORMATFLAG_MODELREAD | noesis.NFORMATFLAG_IMGWRITE)
    assert (noesis.NFORMATFLAG_ARCREAD, noesis.NFORMATFLAG_IMGREAD, noesis.NFORMATFLAG_IMGWRITE,
            noesis.NFORMATFLAG_MODELREAD, noesis.NFORMATFLAG_MODELWRITE, noesis.NFORMATFLAG_ANIMWRITE) == (
        1, 2, 4, 8, 16, 32)


def test_supported_extension_and_loadable(clean_state, tmp_path):
    h = noesis.register("Format", ".fmt")
    noesis.setHandlerTypeCheck(h, lambda data: data[:4] == b"GOOD")
    noesis.setHandlerLoadModel(h, lambda data, mdlList: 1)
    assert noesis.isSupportedFileExtension("model.FMT") is True
    assert noesis.isSupportedFileExtension("model.xyz") is False
    good, bad = tmp_path / "a.fmt", tmp_path / "b.fmt"
    good.write_bytes(b"GOOD")
    bad.write_bytes(b"BAD!")
    assert noesis.fileIsLoadable(str(good)) is True
    assert noesis.fileIsLoadable(str(bad)) is False
    assert noesis.fileIsLoadable(str(tmp_path / "missing.fmt")) is False


def test_type_export_options_and_shared_flags(clean_state):
    h = noesis.register("Format", ".fmt")
    assert noesis.setTypeExportOptions(h, "-opt") is None
    assert noesis.setTypeSharedModelFlags(h, noesis.NMSHAREDFL_FLATWEIGHTS) is None
    assert clean_state.plugins[h].exportOptions == "-opt"
    assert clean_state.plugins[h].sharedModelFlags == noesis.NMSHAREDFL_FLATWEIGHTS


def test_disable_format_by_description(clean_state):
    noesis.register("Keep", ".k")
    noesis.register("Drop", ".d")
    noesis.disableFormatByDescription("Drop")
    assert [h.name for h in clean_state.plugins] == ["Keep"]


# --- tools ---

def test_tools(clean_state):
    def method(handle):
        return 0

    t = noesis.registerTool("My Tool", method, "help text")
    t2 = noesis.registerTool("Other Tool", method)
    assert type(t) is int and (t, t2) == (0, 1)
    tool = clean_state.tools[t]
    assert (tool.name, tool.method, tool.helpText) == ("My Tool", method, "help text")
    assert clean_state.tools[t2].helpText is None
    assert noesis.getToolFlags(t) == 0
    assert noesis.setToolFlags(t, noesis.NTOOLFLAG_CONTEXTITEM) is None
    assert noesis.getToolFlags(t) == noesis.NTOOLFLAG_CONTEXTITEM
    assert noesis.checkToolMenuItem(t, 1) is None
    assert tool.checked == 1
    assert noesis.setToolSubMenuName(t, "Sub") is None
    assert tool.subMenuName == "Sub"

    def visible(handle, selectedFile):
        return True

    assert noesis.setToolVisibleCallback(t, visible) is None
    assert tool.visibleCallback is visible


# --- module instances / rapi contexts ---


def test_preview_module_rapi():
    assert noesis.isPreviewModuleRAPIValid() == 0
    with pytest.raises(RuntimeError):
        noesis.setPreviewModuleRAPI()


def test_preview_view_data_and_geometry_target():
    # there is no preview view state to export or import, and no geometry target
    assert rapi.getInternalViewData() is None
    assert rapi.setInternalViewData(b"view") is False
    assert rapi.isGeometryTarget() == 0


# --- prompts ---

def test_user_prompt_non_interactive(monkeypatch):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert noesis.userPrompt(noesis.NOEUSERVAL_STRING, "Title", "Prompt", "abc") == "abc"
    r = noesis.userPrompt(noesis.NOEUSERVAL_INT, "Title", "Prompt", "12")
    assert type(r) is int and r == 12
    r = noesis.userPrompt(noesis.NOEUSERVAL_FLOAT, "Title", "Prompt", "0.5")
    assert type(r) is float and r == 0.5
    assert noesis.userPrompt(noesis.NOEUSERVAL_BOOL, "Title", "Prompt", "1") is True
    assert noesis.userPrompt(noesis.NOEUSERVAL_FILEPATH, "Title", "Prompt", "/x/y") == "/x/y"
    assert noesis.userPrompt(noesis.NOEUSERVAL_STRING) is None  # no default: cancelled
    assert noesis.userPrompt(noesis.NOEUSERVAL_INT, "T", "P", "notanint") is None


def test_message_and_modal_status(capsys):
    assert noesis.messagePrompt("hello") is None
    assert noesis.pumpModalStatus("working", 1.0) is None
    assert noesis.clearModalStatus() is None
    captured = capsys.readouterr()
    assert "hello" in captured.out and "working" in captured.err


# --- paths and environment ---

def test_paths():
    for fn in (noesis.getMainPath, noesis.getScenesPath, noesis.getPluginsPath):
        assert type(fn()) is str and os.path.isabs(fn())
    assert noesis.getScenesPath().endswith(os.sep) and noesis.getPluginsPath().endswith(os.sep)
    v = noesis.getAPIVersion()
    assert type(v) is int and v == noesis.NOESIS_PLUGINAPI_VERSION


# --- hardware and UI fallbacks ---

# --- options ---

def test_add_option_returns_none(clean_state):
    h = noesis.register("Format", ".fmt")
    assert noesis.addOption(h, "-flag", "a flag", 0) is None
    assert noesis.addOption(h, "-witharg", "takes an argument", noesis.OPTFLAG_WANTARG) is None
    assert [o.name for o in clean_state.plugins[h].options] == ["-flag", "-witharg"]


def test_options_invoked(clean_state):
    h = noesis.register("Format", ".fmt")
    noesis.addOption(h, "-flag", "a flag", 0)
    noesis.addOption(h, "-witharg", "takes an argument", noesis.OPTFLAG_WANTARG)
    assert noesis.optWasInvoked("-flag") == 0
    assert noesis.optGetArg("-witharg") == ""  # registered, not given
    clean_state.invokedOptions["-flag"] = None
    clean_state.invokedOptions["-witharg"] = "value"
    r = noesis.optWasInvoked("-flag")
    assert type(r) is int and r == 1
    assert noesis.optGetArg("-flag") == ""
    assert noesis.optGetArg("-witharg") == "value"


def test_option_names_are_case_insensitive(clean_state):
    # Noesis stores and looks up option names lowercased
    h = noesis.register("Format", ".fmt")
    noesis.addOption(h, "-MyOpt", "mixed case", noesis.OPTFLAG_WANTARG)
    clean_state.invokedOptions["-myopt"] = "x"
    assert noesis.optWasInvoked("-MYOPT") == 1
    assert noesis.optGetArg("-MyOpt") == "x"


def test_opt_get_arg_unknown_option(clean_state):
    with pytest.raises(RuntimeError, match=r"^Option does not exist\.$"):
        noesis.optGetArg("-nosuchoption")
    assert noesis.optWasInvoked("-nosuchoption") == 0


def test_user_prompt_value_types(monkeypatch):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    r = noesis.userPrompt(noesis.NOEUSERVAL_FLOAT, "Title", "Prompt", "0.1")
    assert r == struct.unpack("f", struct.pack("f", 0.1))[0]  # the dialog returns a C float
    for bad in (0, 16, -1):
        with pytest.raises(RuntimeError, match="^noesis.userPrompt called with invalid data type$"):
            noesis.userPrompt(bad, "T", "P", "x")
    with pytest.raises(RuntimeError, match=r"^noesis.userPrompt called with unsupported value type\.$"):
        noesis.userPrompt(8, "T", "P", "x")



# --- hardware and UI (openoesis' tests: Noesis' failure values where noesis_py has no backend) ---

def test_ui_registrations():
    fn = lambda: None  # noqa: E731
    assert type(noesis.registerVrMenuItem("vr", fn)) is int
    assert noesis.enterCustomVrMenuState(fn, fn, fn) is None
    assert noesis.setCustomVrMenuItem(0) is None
    assert type(noesis.registerDebuggerDataHandler("dbg", fn)) is int
    assert type(noesis.registerDebuggerTickCallback(fn)) is int


def test_debugger_fallbacks():
    assert noesis.debuggerReadData(0, 4) is None
    assert noesis.debuggerWriteData(0, b"\0") is False


def test_desktop_capture_fallbacks():
    assert noesis.desktopCapStart(0, 0, 0, 0) is False
    assert noesis.desktopCapGetOldestBuffer() is None
    assert noesis.desktopCapAvailableBufferCount() == 0
    assert noesis.desktopCapEnd() is None
    assert noesis.desktopCapClearOldestBuffer() is None
    assert noesis.desktopCapClearOldestBufferIfAvailable(1) is None


def test_com_port_paths_shape():
    paths = noesis.comGetPortPaths()
    assert type(paths) is list
    for i, entry in enumerate(paths):
        assert type(entry) is tuple and len(entry) == 2
        assert entry[0] == i and type(entry[1]) is str


def test_com_unknown_handle():
    # an unknown or closed port handle is not an error
    assert noesis.comOpenPort(10 ** 6) == -1
    assert noesis.comGetInfo(12345) is None
    assert noesis.comGetTimeouts(12345) is None
    assert noesis.comRead(12345, 4) is None
    assert noesis.comWrite(12345, b"x") == 0
    assert noesis.comSetInfo(12345, 9600, 8, 0, 0) is None
    assert noesis.comSetTimeouts(12345, 0, 0, 0, 0, 0) is None
    assert noesis.comClosePort(12345) is None
    with pytest.raises(RuntimeError, match=r"^Invalid data\.$"):
        noesis.comWrite(12345, "x")


def test_usb_fallbacks():
    assert noesis.usbOpenDevice("{00000000-0000-0000-0000-000000000000}", "{00000000-0000-0000-0000-000000000000}") == -1
    for call in (lambda: noesis.usbCloseDevice(0), lambda: noesis.usbSetAltInterface(0, 0),
                 lambda: noesis.usbGetEndpointCount(0), lambda: noesis.usbGetEndpointInfo(0, 0),
                 lambda: noesis.usbWriteEndpoint(0, 0, b"x"), lambda: noesis.usbWriteEndpointId(0, 0, b"x"),
                 lambda: noesis.usbReadEndpoint(0, 0, 1), lambda: noesis.usbReadEndpointId(0, 0, 1),
                 lambda: noesis.usbControlTransfer(0, b"", 0, 0, 0, 0),
                 lambda: noesis.usbSetEndpointTimeout(0, 0, 0), lambda: noesis.usbSetEndpointTimeoutId(0, 0, 0)):
        with pytest.raises(RuntimeError, match=r"^Invalid device handle\.$"):
            call()


def test_jaguar_risc_disassemble():
    r = noesis.jaguarRISCDisassemble(bytes([0x00, 0x00]), 0)
    assert type(r) is tuple and r == (2, "add r0,r0")
    assert noesis.jaguarRISCDisassemble(bytearray([0x98, 0x01, 0x34, 0x12, 0x00, 0x00]), 0) == (
        6, "movei #$00003412,r1")
    assert noesis.jaguarRISCDisassemble(b"\x00", 0) is None  # not enough data
    with pytest.raises(RuntimeError, match=r"^Invalid bytes/array type specified\.$"):
        noesis.jaguarRISCDisassemble("ab", 0)


def test_jaguar_risc_formats():
    # openoesis-core jaguar_risc.rs' unit test
    from noesis.jaguar import disassemble

    def one(op, src, dst, gpu):
        w = op << 10 | src << 5 | dst
        return disassemble(struct.pack(">H", w), 1, gpu)[1]

    assert one(0, 1, 2, True) == "add r1,r2"
    assert one(2, 0, 3, True) == "addq #32,r3"
    assert one(24, 4, 3, True) == "shlq #28,r3"
    assert one(31, 0x1f, 3, True) == "cmpq #-1,r3"
    assert one(41, 5, 6, True) == "load (r5),r6"
    assert one(47, 5, 6, True) == "store r6,(r5)"
    assert one(43, 2, 6, True) == "load (r14+8),r6"
    assert one(60, 2, 6, False) == "store r6,(r14+r2)"
    assert one(52, 3, 0x02, True) == "jump z,(r3)"
    assert one(53, 0x1e, 0x15, True) == "jr !z!n,-4"
    assert one(53, 1, 0, True) == "jr 2"
    assert one(57, 0, 0, True) == "nop"
    assert one(63, 1, 4, True) == "unpack r4"
    assert one(63, 1, 4, False) == "addqmod #1,r4"
    assert one(62, 0, 0, False) == "invalid"
    assert disassemble(bytes([0x98, 0x05, 0x56, 0x78, 0x12, 0x34]), 1, True) == (6, "movei #$12345678,r5")
    assert disassemble(bytes([0xe4, 0, 0xe4, 0]), 2, True) == (4, "nop\nnop\n")
    assert disassemble(bytes([0]), 1, True) is None


# --- functions left out on purpose (openoesis' spec/unimplemented.json) ---

UNIMPLEMENTED = [
    ("noesis.jaguarM68KDisassemble", "Noesis uses the Musashi 68k disassembler; not ported"),
    ("rapi.imageTransformTangentSpaceNormals",
     "needs Noesis' software UV-space rasterizer and dilation pass (noesis_misc.dll); not ported"),
]


@pytest.mark.parametrize("qualified, reason", UNIMPLEMENTED)
def test_unimplemented_functions_raise(qualified, reason):
    import sys
    module, name = qualified.split(".")
    fn = getattr(sys.modules[module], name)
    message = "%s is not implemented in noesis_py (%s)" % (qualified, reason)
    with pytest.raises(RuntimeError) as e:
        fn()
    assert str(e.value) == message
    with pytest.raises(RuntimeError):
        fn(b"\0" * 16, 1, 2, 3)
    assert fn.__noesis_stub__ is True and fn.__name__ == name
