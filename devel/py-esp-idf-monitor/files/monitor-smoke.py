from queue import Queue

from esp_idf_monitor.base.command_reader import CommandReader
from esp_idf_monitor.base.console_parser import ConsoleParser
from esp_idf_monitor.base.constants import CMD_STOP, TAG_CMD, TAG_KEY

queue = Queue()
reader = CommandReader(queue, ConsoleParser("CRLF"))
assert reader._handle_line("send status") is True
assert queue.get_nowait() == (TAG_KEY, "status\r\n")
assert reader._handle_line("exit") is False
assert queue.get_nowait() == (TAG_CMD, CMD_STOP)
