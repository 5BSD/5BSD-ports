#!/usr/bin/env python3.12
"""Check receiver-side workload-probe HTTP logs for a unique request token."""
import ipaddress
import re


def verify_receiver_source(log_text, token, expected_ip):
    if not isinstance(token,str) or not re.fullmatch(r'[a-f0-9]{32}',token):
        raise ValueError('unique 128-bit lowercase hexadecimal token required')
    address=ipaddress.IPv4Address(expected_ip)
    records=[]
    for line in log_text.splitlines():
        match=re.fullmatch(r'request path=/([a-f0-9]{32}) peer=([0-9.]+):([0-9]+)',line)
        if match and match.group(1)==token:
            peer=ipaddress.IPv4Address(match.group(2)); port=int(match.group(3))
            if not 1<=port<=65535: raise ValueError('invalid receiver peer port')
            records.append(peer)
    if len(records)!=1 or records[0]!=address:
        raise ValueError('receiver observation missing, duplicated or source IP mismatch')
    return {'result':'RECEIVER_SOURCE_MATCH','expected_ip':str(address),'token':token,
            'scope':'one supplied receiver log observation only; caller must bind log and expected IP to observed pod identities'}
