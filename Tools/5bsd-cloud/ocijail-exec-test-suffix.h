int main(int argc,char**argv){
 if(argc!=3)return 90;scenario=argv[1];event_path=fs::path(argv[2])/"events";
 alarm(20);
 Exec e;e.process_=fs::path(argv[2])/"process.json";
 {std::ofstream f(e.process_);f<<"{}";}
 if(scenario=="foreground" || scenario=="foreground-replaced")e.detach_=false;
 if(scenario=="pidfile-fail")e.pid_file_=fs::path(argv[2])/"missing/pid";
 if(scenario=="ignored-sigchld")signal(SIGCHLD,SIG_IGN);
 try{e.run();return 91;}catch(const std::exception& x){std::cerr<<"caught: "<<x.what()<<'\n';return 70;}
}
