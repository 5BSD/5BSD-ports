#!/usr/local/bin/python3.12
import os,sys,socket,array,tty,time
args=sys.argv; master,slave=os.openpty(); pid=os.fork()
if pid==0:
 os.close(master); tty.setraw(slave)
 while not os.path.exists(os.environ['RELEASE_PATH']): time.sleep(.01)
 data=bytearray()
 while len(data)<262144:
  chunk=os.read(slave,min(8192,262144-len(data)))
  if not chunk: break
  data.extend(chunk)
 with open(os.environ['RESULT_PATH'],'wb') as f: f.write(data)
 os.close(slave); os._exit(37)
with open(args[args.index('--pid-file')+1],'w') as f:f.write(str(pid))
c=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); c.connect(args[args.index('--console-socket')+1]); c.sendmsg([b'pty\0'],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[master]))]); c.close();os.close(master);os.close(slave);os._exit(0)
