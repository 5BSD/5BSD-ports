"""Exercise the staged cryptography extension against known answers."""
import sys
from importlib import metadata

import cryptography
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

assert cryptography.__version__ == sys.argv[1]
files = metadata.distribution("cryptography").files
assert files is not None
assert not any(path.parts[0] in {"tests", "docs"} for path in files)
digest = hashes.Hash(hashes.SHA256())
digest.update(b"abc")
assert digest.finalize().hex() == (
    "ba7816bf8f01cfea414140de5dae2223"
    "b00361a396177a9cb410ff61f20015ad"
)

cipher = AESGCM(bytes(16))
nonce = bytes(12)
plaintext = bytes(16)
expected = bytes.fromhex(
    "0388dace60b6a392f328c2b971b2fe78"
    "ab6e47d42cec13bdf53a67b21257bddf"
)
assert cipher.encrypt(nonce, plaintext, None) == expected
assert cipher.decrypt(nonce, expected, None) == plaintext
try:
    cipher.decrypt(nonce, expected[:-1] + bytes([expected[-1] ^ 1]), None)
except InvalidTag:
    pass
else:
    raise AssertionError("corrupted AES-GCM tag was accepted")

# ESP-IDF NVS uses AES-XTS; exercise both directions with distinct keys.
key = bytes(range(32))
tweak = bytes(16)
message = bytes(range(32))
encryptor = Cipher(algorithms.AES(key), modes.XTS(tweak)).encryptor()
ciphertext = encryptor.update(message) + encryptor.finalize()
decryptor = Cipher(algorithms.AES(key), modes.XTS(tweak)).decryptor()
assert decryptor.update(ciphertext) + decryptor.finalize() == message
