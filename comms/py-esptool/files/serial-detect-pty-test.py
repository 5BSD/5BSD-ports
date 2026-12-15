"""Exercise supported RISC-V chip detection and simulated flash transfers."""
import os
import pty
import queue
import select
import struct
import threading

from esptool import cmds, loader

# IDs and revision-register addresses are checked independently of the
# detected class. H21 and H4 are preview targets in ESP-IDF 6.1.
CASES = (
    ('ESP32-C2', 12, 0x60008844),
    ('ESP32-C3', 5, None),
    ('ESP32-C5', 23, None),
    ('ESP32-C6', 13, None),
    ('ESP32-C61', 20, None),
    ('ESP32-H2', 16, None),
    ('ESP32-H21', 25, None),
    ('ESP32-H4', 28, None),
    ('ESP32-P4', 18, 0x5012D04C),
    ('ESP32-S31', 32, None),
)


def exercise(chip_name, chip_id, revision_register):
    master, slave = pty.openpty()
    errors = queue.Queue()
    security_requests = []
    revision_reads = []
    flash_events = []
    flash_offset = 0x10000
    flash_data = bytes(range(16)) + b'\xc0\xdb'

    def frame(data):
        return b'\xc0' + data.replace(b'\xdb', b'\xdb\xdd').replace(b'\xc0', b'\xdb\xdc') + b'\xc0'

    def reply(op, value, payload=b''):
        body = payload + b'\x00\x00'
        return frame(struct.pack('<BBHI', 1, op, len(body), value) + body)

    def responder():
        try:
            packet = bytearray()
            started = False
            while not flash_events or flash_events[-1] != 'end':
                if not select.select([master], [], [], 15)[0]:
                    raise TimeoutError(f'{chip_name}: no ROM command received')
                for byte in os.read(master, 512):
                    if byte == 0xC0:
                        if started and packet:
                            request = bytes(packet).replace(b'\xdb\xdc', b'\xc0').replace(b'\xdb\xdd', b'\xdb')
                            direction, op, size, checksum = struct.unpack('<BBHI', request[:8])
                            assert direction == 0 and len(request) == size + 8
                            if op == 0x08:  # ROM SYNC returns eight responses.
                                os.write(master, reply(op, 1) * 8)
                            elif op == 0x14:  # GET_SECURITY_INFO
                                payload = struct.pack('<IBBBBBBBBII', 0, 0, 0, 0, 0, 0, 0, 0, 0, chip_id, 1)
                                os.write(master, reply(op, 0, payload))
                                security_requests.append(op)
                            elif op == 0x0A:  # C2/P4 read the revision after detection.
                                address, = struct.unpack('<I', request[8:])
                                assert revision_register is not None and address == revision_register
                                revision_reads.append(address)
                                os.write(master, reply(op, 0))
                            elif op == 0x02:  # FLASH_BEGIN
                                erase, blocks, block_size, offset, encrypted = struct.unpack('<IIIII', request[8:])
                                assert erase >= len(flash_data) and blocks == 1
                                assert block_size >= len(flash_data) and offset == flash_offset and encrypted == 0
                                flash_events.append('begin')
                                os.write(master, reply(op, 0))
                            elif op == 0x03:  # FLASH_DATA
                                length, sequence, zero1, zero2 = struct.unpack('<IIII', request[8:24])
                                payload = request[24:]
                                assert (length, sequence, zero1, zero2) == (len(flash_data), 0, 0, 0)
                                assert payload == flash_data
                                expected = 0xEF
                                for item in payload:
                                    expected ^= item
                                assert checksum == expected
                                flash_events.append('data')
                                os.write(master, reply(op, 0))
                            elif op == 0x04:  # FLASH_END without reboot
                                assert struct.unpack('<I', request[8:])[0] == 1
                                flash_events.append('end')
                                os.write(master, reply(op, 0))
                            else:
                                raise AssertionError(f'{chip_name}: unexpected ROM command {op:#x}')
                            packet.clear()
                        started = True
                    elif started:
                        packet.append(byte)
        except BaseException as error:
            errors.put(error)

    try:
        worker = threading.Thread(target=responder, daemon=True)
        worker.start()
        chip = cmds.detect_chip(port=os.ttyname(slave), connect_mode='no-reset', connect_attempts=1)
        try:
            assert chip.CHIP_NAME == chip_name
            assert chip.get_chip_id() == chip_id
            assert not chip.secure_download_mode
            assert chip.flash_begin(len(flash_data), flash_offset, logging=False) == 1
            chip.flash_block(flash_data, 0)
            chip.flash_finish(reboot=False)
        finally:
            chip._port.close()
        worker.join(timeout=16)
        assert not worker.is_alive(), f'{chip_name}: ROM responder did not finish'
        if not errors.empty():
            raise errors.get()
        assert len(security_requests) == 2
        assert revision_reads == ([revision_register, revision_register] if revision_register is not None else [])
        assert flash_events == ['begin', 'data', 'end']
    finally:
        os.close(master)
        os.close(slave)
    print(f'{chip_name}: simulated detection and flash block passed', flush=True)


loader.SYNC_TIMEOUT = 5  # Allow scheduling delays on loaded native builders.
for case in CASES:
    exercise(*case)
