"""Exercise native tty I/O through a disposable pseudo-terminal."""
import os
import pty
import select

import serial

master, slave = pty.openpty()
try:
    with serial.Serial(os.ttyname(slave), 115200, timeout=1, write_timeout=1) as port:
        os.write(master, b'board-to-host')
        assert port.read(13) == b'board-to-host'
        assert port.write(b'host-to-board') == 13
        assert select.select([master], [], [], 2)[0], 'no serial output'
        assert os.read(master, 13) == b'host-to-board'
finally:
    os.close(master)
    os.close(slave)
print('Native serial pseudo-terminal transfer passed')
