from esp_idf_panic_decoder.gdb_panic_server import parse_idf_riscv_panic_output

panic = """Core 0 register dump:
MEPC : 0x42001234 RA : 0x42005678 SP : 0x3fc93a80
Stack memory:
3fc93a80: 0x12345678 0xdeadbeef
"""
info = parse_idf_riscv_panic_output(panic)
assert info.core_id == 0
assert info.regs["MEPC"] == 0x42001234
assert info.regs["SP"] == 0x3FC93A80
assert info.stack_base_addr == 0x3FC93A80
assert info.stack_data == bytes.fromhex("78563412efbeadde")
