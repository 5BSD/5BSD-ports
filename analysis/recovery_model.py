"""Executable protocol model only; no OS, journal, CNI or kernel implementation.
Atomic operations are assumptions to discharge via a future ABI and IPAM fence.
Never install or use this model for cleanup.
"""
from dataclasses import dataclass,replace
@dataclass(frozen=True)
class State:
 generation:int=0
 receipt:bool=False
 link:bool=False
 lease:bool=False
 deleting:bool=False
def step(s,op,generation):
 if op=='begin':
  if s.receipt or s.link or s.lease or generation!=s.generation+1:return s
  return State(generation,True,False,False,False)
 if generation!=s.generation or not s.receipt:return s
 if op=='create':
  if s.deleting or s.link:return s
  return replace(s,link=True)
 if op=='allocate':
  if s.deleting or not s.link or s.lease:return s
  return replace(s,lease=True)
 if op=='delete':return replace(s,deleting=True)
 if op=='retire':
  if not s.deleting:return s
  return replace(s,link=False) # Assumes atomic claim-conditioned retirement.
 if op=='release':
  if not s.deleting or s.link:return s
  return replace(s,lease=False) # Assumes atomic generation-fenced IPAM.
 if op=='forget':
  if not s.deleting or s.link or s.lease:return s
  return replace(s,receipt=False,deleting=False)
 if op=='crash':return s
 raise ValueError('unknown operation')
