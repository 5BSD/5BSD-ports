"""Strict A-record DNS query/response checks for an owned API Service."""
import ipaddress
import secrets
import socket
import struct


def name_at(data, offset):
    labels, seen, end = [], set(), None
    while True:
        if offset >= len(data) or offset in seen: raise ValueError('invalid DNS name')
        seen.add(offset); n=data[offset]; offset+=1
        if n & 0xc0 == 0xc0:
            if offset >= len(data): raise ValueError('short DNS pointer')
            pointer=((n & 0x3f)<<8)|data[offset]
            if end is None: end=offset+1
            offset=pointer; continue
        if n & 0xc0 or n > 63 or offset+n > len(data): raise ValueError('invalid DNS label')
        if n == 0: return '.'.join(labels).lower()+'.', end if end is not None else offset
        try: labels.append(data[offset:offset+n].decode('ascii'))
        except UnicodeDecodeError as e: raise ValueError('non-ASCII DNS label') from e
        offset+=n


def query_packet(name, ident):
    name=name.rstrip('.').lower(); labels=name.split('.')
    if not labels or any(not x or len(x)>63 for x in labels): raise ValueError('invalid DNS name')
    raw=b''.join(bytes([len(x)])+x.encode('ascii') for x in labels)+b'\0'
    if len(raw)>255: raise ValueError('DNS name too long')
    return struct.pack('!HHHHHH',ident,0x0100,1,0,0,0)+raw+struct.pack('!HH',1,1)


def validate_a(data, ident, name, expected):
    if len(data)<12: raise ValueError('short DNS header')
    rid,flags,qd,an,ns,ar=struct.unpack('!HHHHHH',data[:12])
    if rid!=ident or flags & 0x8000 == 0 or flags & 0x0200 or flags & 15 or qd!=1:
        raise ValueError('wrong ID, malformed, truncated or unsuccessful DNS response')
    qname, pos=name_at(data,12)
    if qname!=name.rstrip('.').lower()+'.' or pos+4>len(data) or data[pos:pos+4]!=struct.pack('!HH',1,1):
        raise ValueError('wrong DNS question')
    pos+=4; answers=[]
    for _ in range(an):
        owner,pos=name_at(data,pos)
        if pos+10>len(data): raise ValueError('short DNS answer')
        typ,cls,ttl,size=struct.unpack('!HHIH',data[pos:pos+10]);pos+=10
        if pos+size>len(data):raise ValueError('short DNS rdata')
        if typ==1 and cls==1 and size==4 and owner==qname:answers.append(str(ipaddress.IPv4Address(data[pos:pos+4])))
        pos+=size
    if answers != [str(ipaddress.IPv4Address(expected))]:raise ValueError('unexpected DNS A answers: '+repr(answers))
    return answers


def ask(address, port, name, expected, protocol, timeout=5):
    ipaddress.IPv4Address(address)
    if protocol not in ('udp','tcp'):raise ValueError('unsupported protocol')
    ident=secrets.randbelow(65536); packet=query_packet(name,ident)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if protocol=='udp' else socket.SOCK_STREAM) as s:
        s.settimeout(timeout);s.connect((address,port))
        if protocol=='udp':s.sendall(packet);response=s.recv(65535)
        else:
            def receive(n):
                result=b''
                while len(result)<n:
                    part=s.recv(n-len(result))
                    if not part:raise ValueError('short TCP response')
                    result+=part
                return result
            s.sendall(struct.pack('!H',len(packet))+packet);response=receive(struct.unpack('!H',receive(2))[0])
    return validate_a(response,ident,name,expected)
