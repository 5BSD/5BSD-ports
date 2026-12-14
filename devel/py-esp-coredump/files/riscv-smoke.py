import struct

from esp_coredump.corefile.elf import ElfSegment
from esp_coredump.corefile.riscv import get_exc_frame_csrs

registers = [0x2F080040] + list(range(1, 32))
csr_values = [0x11881, 0x2F000003, 1, 0x2F080040, 0]
frame = struct.pack("<37I", *(registers + csr_values))
segment = ElfSegment(0x1000, frame + bytes(16), ElfSegment.PF_R | ElfSegment.PF_W)
assert get_exc_frame_csrs([segment], registers) == {
    "mstatus": 0x11881,
    "mtvec": 0x2F000003,
    "mcause": 1,
    "mtval": 0x2F080040,
    "mhartid": 0,
}
