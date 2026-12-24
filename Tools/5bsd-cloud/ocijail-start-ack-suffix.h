int main(int argc,char** argv) {
 if(argc!=3)return 90;
 scenario=argv[1];root=argv[2];alarm(20);
 if(scenario=="closed-writer") {
  int fds[2];if(pipe(fds)<0)return 100;close(fds[0]);
  struct sigaction before{},after{};
  if(sigaction(SIGPIPE,nullptr,&before)<0)return 101;
  bool failed=false;
  try{release_init(fds[1]);}catch(const std::system_error& e){failed=e.code().value()==EPIPE;}
  close(fds[1]);
  if(sigaction(SIGPIPE,nullptr,&after)<0)return 102;
  return failed && before.sa_handler==after.sa_handler ? 0 : 103;
 }
 waitable_children guard;
 if(scenario=="regular-fifo") {std::ofstream(root/"start_wait")<<"";}
 else if(mkfifo((root/"start_wait").c_str(),0600)<0)return 91;
 int ready[2];if(pipe(ready)<0)return 92;
 init_pid=fork();if(init_pid<0)return 93;
 if(init_pid==0){
  alarm(15);close(ready[0]);
  int fd=scenario=="no-reader"?-1:open((root/"start_wait").c_str(),O_RDWR);
  char x='r';if(write(ready[1],&x,1)!=1)_exit(94);close(ready[1]);
  if(scenario=="no-reader" || scenario=="regular-fifo")for(;;)pause();
  if(read(fd,&x,1)!=1)_exit(95);close(fd);
  if(scenario=="exec-fail")_exit(127);
  execl("/usr/bin/true","true",nullptr);_exit(126);
 }
 close(ready[1]);char x;if(read(ready[0],&x,1)!=1)return 96;close(ready[0]);
 int result=0;try{Start s;s.run();}catch(const std::exception& e){std::cerr<<e.what()<<'\n';result=70;}
 // Exact owned child only, never a persisted process identity.
 int status;pid_t got=waitpid(init_pid,&status,WNOHANG);
 if(got==0){kill(init_pid,SIGKILL);if(waitpid(init_pid,&status,0)!=init_pid)return 97;}
 else if(got!=init_pid)return 98;
 return result;
}
