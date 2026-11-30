#!/usr/bin/env python3.12
"""IPv4 UDP echo fixture and persistent-source-tuple client for lab Service tests.

The client consumes JSON lines: {"phase":"ready", "expect":"reply", "tag":"A"}
or {"phase":"removed", "expect":"timeout"}. One socket survives all phases.
Only operators of an authorized disposable lab should launch the server.
"""
import argparse
import ipaddress
import json
import socket
import sys
import time
import uuid


def ipv4(value):
    return str(ipaddress.IPv4Address(value))


def port(value):
    value = int(value)
    if not 1 <= value <= 65535:
        raise argparse.ArgumentTypeError('port must be in 1..65535')
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    server = sub.add_parser('serve')
    server.add_argument('--address', type=ipv4, required=True)
    server.add_argument('--port', type=port, required=True)
    server.add_argument('--tag', required=True, choices=['A', 'B'])
    client = sub.add_parser('client')
    client.add_argument('--destination', type=ipv4, required=True)
    client.add_argument('--port', type=port, required=True)
    client.add_argument('--source-address', type=ipv4, required=True)
    client.add_argument('--source-port', type=port, required=True)
    client.add_argument('--timeout', type=float, default=5.0)
    args = parser.parse_args()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        if args.mode == 'serve':
            sock.bind((args.address, args.port))
            print(json.dumps({'event': 'listening', 'address': sock.getsockname(), 'tag': args.tag}), flush=True)
            while True:
                request, peer = sock.recvfrom(4096)
                sock.sendto(args.tag.encode() + b' ' + request, peer)
        if not 0 < args.timeout <= 120:
            parser.error('timeout must be in (0, 120] seconds')
        sock.bind((args.source_address, args.source_port))
        destination = (args.destination, args.port)
        probes, failures = 0, 0
        for line in sys.stdin:
            command = json.loads(line)
            if not isinstance(command.get('phase'), str) or not command['phase']:
                raise ValueError('nonempty phase required')
            expectation = command.get('expect')
            if expectation not in ('reply', 'timeout'):
                raise ValueError('expect must be reply or timeout')
            if expectation == 'reply' and command.get('tag') not in ('A', 'B'):
                raise ValueError('reply requires tag A or B')
            token = uuid.uuid4().hex.encode()
            result = {'phase': command['phase'], 'source': sock.getsockname(),
                      'destination': destination, 'token': token.decode(),
                      'expect': expectation, 'expected_tag': command.get('tag'),
                      'ignored_datagrams': [], 'timeout_seconds': args.timeout}
            started = time.monotonic()
            try:
                sock.sendto(token, destination)
                deadline = started + args.timeout
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise socket.timeout()
                    sock.settimeout(remaining)
                    payload, peer = sock.recvfrom(4096)
                    # A current-token response proves backend reachability even
                    # if reverse translation produced the wrong source address.
                    if payload in (b'A ' + token, b'B ' + token) and peer != destination:
                        result.update(observed='unexpected_reply', tag=payload[:1].decode(),
                                      peer=peer, payload_hex=payload.hex(),
                                      error='current-token reply from unexpected peer')
                        break
                    # Delayed datagrams from previous phases cannot satisfy this
                    # request. Record them rather than mistaking them for proof.
                    if payload not in (b'A ' + token, b'B ' + token):
                        result['ignored_datagrams'].append({'peer': peer, 'payload_hex': payload.hex()})
                        if len(result['ignored_datagrams']) >= 32:
                            result.update(observed='unexpected_datagrams',
                                          error='too many unexpected datagrams')
                            break
                        continue
                    result.update(observed='reply', tag=payload[:1].decode(), peer=peer)
                    break
            except socket.timeout:
                result['observed'] = 'timeout'
            except OSError as error:
                result.update(observed='socket_error', error=str(error), errno=error.errno)
            result['elapsed_seconds'] = time.monotonic() - started
            result['result'] = 'PASS' if (result['observed'] == expectation and
                (expectation == 'timeout' or result.get('tag') == command['tag'])) else 'FAIL'
            failures += result['result'] != 'PASS'
            probes += 1
            print(json.dumps(result), flush=True)
        print(json.dumps({'event': 'summary', 'probes': probes, 'failures': failures,
                          'result': 'PASS' if probes and not failures else 'FAIL'}), flush=True)
        return int(not probes or bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
