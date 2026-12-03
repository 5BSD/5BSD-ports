#!/usr/local/bin/python3.12
"""Ownership and object construction for a disposable native DNS API smoke.

Not an executable live test: integration must additionally prove runtime image,
credentials, CRI/IPAM cleanup, and authenticated API access before use.
"""
import re

TOKEN_LABEL = '5bsd.io/dns-smoke-token'


def make_objects(namespace, token, node, image, service_account):
    if not re.fullmatch(r'[a-f0-9]{24}', token):
        raise ValueError('unpredictable 96-bit token required')
    for value in (namespace, node, service_account):
        if not re.fullmatch(r'[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?', value):
            raise ValueError('invalid Kubernetes name')
    if not re.fullmatch(r'[^\s@]+@sha256:[a-f0-9]{64}', image):
        raise ValueError('digest-qualified native image required')
    name = '5bsd-native-dns-' + token
    labels = {TOKEN_LABEL: token}
    metadata = lambda: {'name': name, 'namespace': namespace, 'labels': labels.copy()}
    # Individual Corefile; nothing selects or modifies the shared kube-dns service.
    corefile = '.:1053 {\n bind 0.0.0.0\n kubernetes cluster.local {\n  pods disabled\n }\n ready :8181\n}\n'
    config = {'apiVersion':'v1','kind':'ConfigMap','metadata':metadata(), 'immutable':True, 'data':{'Corefile':corefile}}
    pod = {'apiVersion':'v1','kind':'Pod','metadata':metadata(), 'spec':{
        'nodeName':node, 'serviceAccountName':service_account, 'automountServiceAccountToken':True,
        'restartPolicy':'Never', 'containers':[{'name':'coredns','image':image,'imagePullPolicy':'Never',
        'args':['-conf','/etc/coredns/Corefile'], 'ports':[{'containerPort':1053,'protocol':'UDP'}, {'containerPort':1053,'protocol':'TCP'}],
        'readinessProbe':{'httpGet':{'path':'/ready','port':8181}},
        'volumeMounts':[{'name':'config','mountPath':'/etc/coredns','readOnly':True}]}],
        'volumes':[{'name':'config','configMap':{'name':name}}]}}
    service = {'apiVersion':'v1','kind':'Service','metadata':metadata(), 'spec':{
        'selector': {TOKEN_LABEL:token}, 'ports':[{'name':'probe','protocol':'TCP','port':4242,'targetPort':4242}]}}
    dns_service = {'apiVersion':'v1','kind':'Service','metadata':{'name':name+'-dns','namespace':namespace,'labels':labels.copy()}, 'spec':{
        'selector': {TOKEN_LABEL:token}, 'ports':[{'name':'dns-udp','protocol':'UDP','port':1053,'targetPort':1053}, {'name':'dns-tcp','protocol':'TCP','port':1053,'targetPort':1053}]}}
    return config, pod, service, dns_service


def owned_uid(obj, name, namespace, token):
    m = obj.get('metadata') or {}
    if (m.get('name') != name or m.get('namespace') != namespace or
        (m.get('labels') or {}).get(TOKEN_LABEL) != token or not m.get('uid')):
        raise ValueError('ownership or UID verification failed')
    return m['uid']


def delete_options(uid):
    if not uid: raise ValueError('UID required')
    return {'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':uid},'gracePeriodSeconds':0}


def recover_create(fetch, name, namespace, token):
    """One observation only: callers must retain indeterminate outcomes and retry."""
    return owned_uid(fetch(), name, namespace, token)
