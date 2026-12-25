"""Exercise a documented codeword and error-correction boundaries."""
from importlib import metadata

from reedsolo import RSCodec, ReedSolomonError

assert metadata.version('reedsolo') == '1.7.0'
codec = RSCodec(10)
message = b'hello world'
codeword = b'hello world\xed%T\xc4\xfd\xfd\x89\xf3\xa8\xaa'
assert codec.encode(message) == codeword
assert codec.decode(codeword)[0] == message
assert codec.decode(b'hXXXo worXd\xed%T\xc4\xfdX\x89\xf3\xa8\xaa')[0] == message
try:
    codec.decode(b'hXXXo worXd\xed%T\xc4\xfdXX\xf3\xa8\xaa')
except ReedSolomonError:
    pass
else:
    raise AssertionError('uncorrectable codeword was accepted')

# Espressif's RISC-V eFuse format encodes 32 data bytes with 12 parity bytes.
efuse = bytes(range(32))
efuse_codec = RSCodec(12)
encoded = efuse_codec.encode(efuse)
assert len(encoded) == 44
for pos in range(6):
    encoded[pos] ^= 0x80
assert efuse_codec.decode(encoded)[0] == efuse
