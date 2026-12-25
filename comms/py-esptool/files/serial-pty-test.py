"""Exercise an esptool ROM command over a native pseudo-terminal."""
import os
import pty
import queue
import select
import struct
import threading

import serial
from esptool.loader import ESPLoader

master, slave = pty.openpty()
errors = queue.Queue()
address = 0x40001000
value = 0x12DB34C0  # Exercises both SLIP escape sequences in the response.


def responder():
    try:
        data = bytearray()
        started = False
        while True:
            if not select.select([master], [], [], 10)[0]:
                raise TimeoutError('no ROM command received')
            for byte in os.read(master, 256):
                if byte == 0xC0:
                    if started and data:
                        request = bytes(data).replace(b'\xdb\xdc', b'\xc0').replace(b'\xdb\xdd', b'\xdb')
                        direction, op, size, _ = struct.unpack('<BBHI', request[:8])
                        assert (direction, op, size) == (0, 0x0A, 4)
                        assert struct.unpack('<I', request[8:12])[0] == address
                        response = struct.pack('<BBHI', 1, op, 2, value) + b'\x00\x00'
                        frame = response.replace(b'\xdb', b'\xdb\xdd').replace(b'\xc0', b'\xdb\xdc')
                        os.write(master, b'\xc0' + frame + b'\xc0')
                        return
                    started = True
                    data.clear()
                elif started:
                    data.append(byte)
    except BaseException as error:
        errors.put(error)


try:
    with serial.Serial(os.ttyname(slave), 115200, timeout=10) as port:
        worker = threading.Thread(target=responder, daemon=True)
        worker.start()
        loader = ESPLoader(port)
        assert loader.read_reg(address, timeout=10) == value
        worker.join(timeout=12)
        assert not worker.is_alive(), 'ROM responder did not finish'
        if not errors.empty():
            raise errors.get()
finally:
    os.close(master)
    os.close(slave)
print('esptool ROM register command passed over a native pseudo-terminal')
