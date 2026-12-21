"""Compare the existing kernel between the Silq interpreter and C emitted by
the slq2c submodule, on the synthetic WAD (no doom1.wad needed).

Skipped unless the submodule is checked out and built (`make slq2c`), and the
Silq interpreter and a C compiler are available.
"""
from __future__ import annotations

import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.embed_wad import Wad, emit_assets
from tests.wad_fixtures import make_wad

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "slq2c" / "tests" / "differential.py"

KERNEL_ENTRIES = ["k1", "k2", "k3", "k4", "k5", "k6", "k7", "k8", "m1", "m2", "m3"]
KERNEL_PROBE = """import src.doom;
def k1()lifted{ return (doomCos(0:uint[10]),doomSin(256:uint[10]),doomCos(700:uint[10])); }
def k2()lifted{ return (widenInt32(-7:int[32]),widenUint8(200:uint[8]),widenUint10(1000:uint[10]),widenUint32(4000000000:uint[32])); }
def k3()lifted{ return (sampleFlat(0:uint[16],0:int[64],0:int[64]),sampleFlat(1:uint[16],-3:int[64],70:int[64])); }
def k4()lifted{ return (sampleTexture(0:uint[16],0:int[64],0:int[64]),sampleTexture(0:uint[16],-1:int[64],9:int[64])); }
def k5()lifted{ return castRay(0:int[32],0:int[32],65536:int[32],0:int[32]); }
def k6()lifted{ return (doomPointAngle(10:int[64],3:int[64]),doomPointAngle(-4:int[64],9:int[64]),doomPointAngle(0:int[64],-5:int[64])); }
def k7()lifted{ return (shadeColor[true](5:uint[8],300:int[64],160:uint[16]),shadeColor[false](5:uint[8],300:int[64],160:uint[16])); }
def k8()lifted{ return renderFrame[4,4,false,true](0:int[32],0:int[32],0:uint[10]); }
def m1()lifted{ return renderFrame[8,6,true,false](20:int[32],-10:int[32],100:uint[10]); }
def m2()lifted{ return renderFrame[6,4,false,true](-40:int[32],30:int[32],700:uint[10]); }
def m3()lifted{ return renderFrameAtTic[5,5,true,true](0:int[32],0:int[32],512:uint[10],17:uint[32]); }
"""


def load_harness():
    if not HARNESS.is_file():
        raise unittest.SkipTest("slq2c submodule not checked out; run `git submodule update --init`")
    spec = importlib.util.spec_from_file_location("slq2c_differential", HARNESS)
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves annotations through sys.modules.
    import sys
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class KernelAgainstCTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.differential = load_harness()
        cls.tools = cls.differential.find_tools()
        cls.temporary_directory = tempfile.TemporaryDirectory(prefix="slq2c-kernel-")
        cls.work = Path(cls.temporary_directory.name)
        cls.project = cls.work / "project"
        (cls.project / "src").mkdir(parents=True)
        (cls.project / "generated").mkdir()
        shutil.copyfile(ROOT / "src" / "doom.slq", cls.project / "src" / "doom.slq")
        source, _ = emit_assets(Wad(make_wad(), "synthetic-test.wad"), "E1M1")
        (cls.project / "generated" / "doom1_assets.slq").write_text(source, encoding="utf-8")
        (cls.project / "kernel_probe.slq").write_text(KERNEL_PROBE, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "temporary_directory"):
            cls.temporary_directory.cleanup()

    def test_existing_kernel_matches_the_interpreter(self):
        self.differential.compare_values(
            self, self.tools, self.work, self.project, "kernel_probe.slq", KERNEL_ENTRIES, "kernel"
        )


if __name__ == "__main__":
    unittest.main()
