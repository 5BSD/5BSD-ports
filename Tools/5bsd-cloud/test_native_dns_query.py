import socket,struct,threading,unittest
import native_dns_query as d

class Tests(unittest.TestCase):
 def setUp(self):
  self.ident=12;self.name='svc.ns.svc.cluster.local';q=d.query_packet(self.name,self.ident)
  self.good=struct.pack('!HHHHHH',self.ident,0x8180,1,1,0,0)+q[12:]+b'\xc0\x0c'+struct.pack('!HHIH',1,1,30,4)+bytes([10,97,0,9])
 def test_correct_compressed_a(self):self.assertEqual(d.validate_a(self.good,12,self.name,'10.97.0.9'),['10.97.0.9'])
 def test_wrong_values_and_truncation_fail(self):
  for payload,ident,name,ip in [(self.good,13,self.name,'10.97.0.9'),(self.good,12,'bad.example','10.97.0.9'),(self.good,12,self.name,'10.97.0.10'),(self.good[:-1],12,self.name,'10.97.0.9'),(self.good[:2]+b'\x83\x80'+self.good[4:],12,self.name,'10.97.0.9')]:
   with self.assertRaises(ValueError):d.validate_a(payload,ident,name,ip)
 def test_real_udp_and_tcp_exchange(self):
  for protocol in ('udp','tcp'):
   listener=socket.socket(socket.AF_INET,socket.SOCK_DGRAM if protocol=='udp' else socket.SOCK_STREAM)
   listener.bind(('127.0.0.1',0));listener.settimeout(5);port=listener.getsockname()[1]
   if protocol=='tcp':listener.listen(1)
   def server():
    try:
     if protocol=='udp':q,peer=listener.recvfrom(4096)
     else:
      conn,_=listener.accept();conn.settimeout(5)
      with conn:
       prefix=conn.recv(2);n=struct.unpack('!H',prefix)[0];q=b''
       while len(q)<n:q+=conn.recv(n-len(q))
       response=q[:2]+struct.pack('!HHHHH',0x8180,1,1,0,0)+q[12:]+b'\xc0\x0c'+struct.pack('!HHIH',1,1,30,4)+bytes([10,97,0,9])
       conn.sendall(struct.pack('!H',len(response))+response)
      return
     response=q[:2]+struct.pack('!HHHHH',0x8180,1,1,0,0)+q[12:]+b'\xc0\x0c'+struct.pack('!HHIH',1,1,30,4)+bytes([10,97,0,9]);listener.sendto(response,peer)
    finally:listener.close()
   thread=threading.Thread(target=server);thread.start()
   self.assertEqual(d.ask('127.0.0.1',port,self.name,'10.97.0.9',protocol),['10.97.0.9'])
   thread.join(5);self.assertFalse(thread.is_alive())
 def test_pointer_loop_rejected(self):
  with self.assertRaises(ValueError):d.name_at(b'\xc0\x00',0)
if __name__=='__main__':unittest.main()
