#!/usr/local/bin/python3.12
import os,sys,time,socket,array
args=sys.argv
pidfile=args[args.index('--pid-file')+1]
pid=os.fork()
if pid==0:
 if os.environ.get('CASE')=='delayed': time.sleep(0.25)
 os._exit(37)
with open(pidfile,'w') as f: f.write(str(pid))
if os.environ.get('CASE')=='early': time.sleep(0.15)
if '--console-socket' in args:
 master,slave=os.openpty()
 sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
 sock.connect(args[args.index('--console-socket')+1])
 sock.sendmsg([b'pty\0'],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[master]))])
 sock.close(); os.close(master); os.close(slave)
os._exit(0)
