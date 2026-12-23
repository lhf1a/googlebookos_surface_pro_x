// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include "adaptive-noise.hpp"
#include "tap-runtime.hpp"
#include <atomic>
#include <chrono>
#include <fstream>
#include <cstdio>
#include <thread>
#include <mutex>
#include <optional>
#ifdef __linux__
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <sched.h>
#include <sys/inotify.h>
#include <sys/stat.h>
#include <unistd.h>
#endif
namespace surface_touch {
class NoiseRuntime {
    TapRuntime tap;AdaptiveNoise learner;Profile active;std::string device,nonce,last,lastStatus;
    long probeUntil=0;long published=0;const std::string root="/run/iptsd-noise/";
    std::thread worker;std::mutex mutex;bool stopping=false;
    std::atomic<bool> fastProcess{false},fastTap{false},learningAtomic{false};
    bool noiseBypass=false,tapBypass=false,baselineProbe=false;
    int vendor=0,product=0,rows=0,cols=0;
#ifdef __linux__
    int inotifyFd=-1,inotifyWd=-1,stopPipe[2]={-1,-1};
    static std::string trimSlash(const std::string &p){return p.size()>1 && p.back()=='/'?p.substr(0,p.size()-1):p;}
    void initWatch(){
        if(::pipe2(stopPipe,O_NONBLOCK|O_CLOEXEC)!=0){stopPipe[0]=stopPipe[1]=-1;}
        std::string dir=trimSlash(root);
        ::mkdir(dir.c_str(),0755);
        inotifyFd=::inotify_init1(IN_NONBLOCK|IN_CLOEXEC);
        if(inotifyFd>=0){
            inotifyWd=::inotify_add_watch(inotifyFd,dir.c_str(),IN_CLOSE_WRITE|IN_MOVED_TO|IN_CREATE);
            if(inotifyWd<0){::close(inotifyFd);inotifyFd=-1;}
        }
    }
    void closeWatch(){
        if(inotifyFd>=0){::close(inotifyFd);inotifyFd=-1;inotifyWd=-1;}
        if(stopPipe[0]>=0){::close(stopPipe[0]);stopPipe[0]=-1;}
        if(stopPipe[1]>=0){::close(stopPipe[1]);stopPipe[1]=-1;}
    }
    void notifyWorkerStop(){
        if(stopPipe[1]>=0){const char b=1;ssize_t n=::write(stopPipe[1],&b,1);(void)n;}
    }
    void drainInotify(){
        if(inotifyFd<0)return;
        char buf[4096] __attribute__((aligned(__alignof__(struct inotify_event))));
        for(;;){
            ssize_t n=::read(inotifyFd,buf,sizeof(buf));
            if(n<=0)break;
        }
    }
    void waitNextEvent(long timeNow){
        int timeoutMs=-1;
        {
            std::lock_guard<std::mutex> l(mutex);
            if(stopping)return;
            if(learner.learning)timeoutMs=1000;
            else if(probeUntil>0)timeoutMs=std::clamp<int>(int(probeUntil-timeNow),1,600000);
        }
        if(inotifyFd<0){
            std::this_thread::sleep_for(std::chrono::milliseconds(timeoutMs<0?200:std::min(timeoutMs,200)));
            return;
        }
        struct pollfd pfds[2]{};
        nfds_t nfds=0;
        pfds[nfds++]={inotifyFd,POLLIN,0};
        if(stopPipe[0]>=0)pfds[nfds++]={stopPipe[0],POLLIN,0};
        for(;;){
            int rc=::poll(pfds,nfds,timeoutMs);
            if(rc<0 && errno==EINTR)continue;
            if(rc>0 && (pfds[0].revents & POLLIN))drainInotify();
            break;
        }
    }
#endif
    void syncFastFlags(){
        learningAtomic.store(learner.learning,std::memory_order_relaxed);
        fastProcess.store(learner.learning || (!noiseBypass && !active.empty()),std::memory_order_release);
        fastTap.store(tap.needProcess(tapBypass),std::memory_order_release);
    }
    static long now(){return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();}
    static std::string read(const std::string &p){std::ifstream f(p);std::string s((std::istreambuf_iterator<char>(f)),{});return s.size()<=Profile::MAX_TEXT?s:"";}
    static void write(const std::string &p,const std::string &s){std::ofstream f(p+".new");if(f){f<<s;f.close();std::rename((p+".new").c_str(),p.c_str());}}
    void tick(long time) {
        const std::string command=read(root+"command");
        if(!command.empty() && command!=last){
            last=command;std::istringstream in(command);std::string op,id,n,extra;
            if(in>>op>>id>>n && !(in>>extra) && identity(id) && n.size()<=64 && !n.empty() && n.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789-")==std::string::npos){
                std::optional<Profile> nextProfile;bool profileError=false;
                std::optional<TapPolicy> nextTap;bool tapError=false;
                if(op=="reload"){
                    try{std::string s=read(root+"active");if(!s.empty())nextProfile=Profile::parse(s,id);}
                    catch(...){profileError=true;}
                }
                if(op=="reload" || op=="tapreload"){
                    try{std::string ts=read(root+"tap-active");if(!ts.empty())nextTap=TapPolicy::parse(ts,id);}
                    catch(...){tapError=true;}
                }
                if(op=="learn" || op=="slide" || op=="learn-test" || op=="slide-test")std::remove((root+"candidate").c_str());
                TapRuntime::CommandOutcome tapOutcome;
                {
                    std::lock_guard<std::mutex> l(mutex);
                    device=id;nonce=n;
                    tapOutcome=tap.commandState(op,id,n,nextTap?&*nextTap:nullptr,tapError);
                    if(op=="taplearn"){noiseBypass=tapBypass=baselineProbe=false;probeUntil=time+600000;learner.learning=false;}
                    if(op=="tapreload")tapBypass=false;
                    try {
                        if(op=="learn" || op=="slide" || op=="learn-test" || op=="slide-test") {
                            probeUntil=time+600000;baselineProbe=noiseBypass=tapBypass=false; // Learn residuals with all accepted rules active.
                            learner.begin(id,vendor,product,rows,cols,time,op=="slide"||op=="slide-test");
                        }
                        else if(op=="reload"){
                            if(profileError)throw std::runtime_error("profile");
                            probeUntil=0;noiseBypass=tapBypass=baselineProbe=false;learner.learning=false;
                            active=nextProfile?std::move(*nextProfile):Profile{};learner.state="applied";
                        }
                    }catch(...){learner.learning=false;learner.state="error";}
                    syncFastFlags();
                }
                tap.commitOutcome(tapOutcome);
            }
        }
        bool needExpireTapReload=false;std::string expireDev,expireNonce;
        {
            std::lock_guard<std::mutex> l(mutex);
            if(probeUntil && time>=probeUntil){
                probeUntil=0;noiseBypass=tapBypass=baselineProbe=false;learner.learning=false;learner.state="expired";
                needExpireTapReload=true;expireDev=device;expireNonce=nonce;
                syncFastFlags();
            }
        }
        if(needExpireTapReload){
            std::optional<TapPolicy> nextTap;bool tapError=false;
            try{std::string ts=read(root+"tap-active");if(!ts.empty())nextTap=TapPolicy::parse(ts,expireDev);}
            catch(...){tapError=true;}
            TapRuntime::CommandOutcome tapOutcome;
            {
                std::lock_guard<std::mutex> l(mutex);
                tapOutcome=tap.commandState("tapreload",expireDev,expireNonce,nextTap?&*nextTap:nullptr,tapError);
                syncFastFlags();
            }
            tap.commitOutcome(tapOutcome);
            std::remove((root+"candidate").c_str());
        }
        bool publishCandidate=false,removeCandidate=false,publishStatus=false;
        std::string candidateText,statusText;
        {
            std::lock_guard<std::mutex> l(mutex);
            learner.finish(time);
            const std::string status=nonce+" "+learner.state;
            // Control-file/timer worker only, never HID IO. No idle status rewrite loop.
            if(!nonce.empty() && (status!=lastStatus || (learner.learning && time-published>=1000))){
                if(learner.state=="ready" || (learner.state=="line_noise"&&learner.result.band())){
                    try{auto candidate=AdaptiveNoise::refine(active,learner.result);
                        candidateText=candidate.encode();publishCandidate=true;
                    }catch(...){learner.state="unresolved";removeCandidate=true;}
                }
                statusText=nonce+" "+learner.state+" "+std::to_string(learner.frames)+" "+std::to_string(learner.result.cells.size())+"\n"+learner.diagnostics()+"probe_mode="+(baselineProbe?"baseline":"candidate")+"\n";
                lastStatus=nonce+" "+learner.state;published=time;publishStatus=true;
            }
            syncFastFlags();
        }
        if(publishCandidate)write(root+"candidate",candidateText);
        else if(removeCandidate)std::remove((root+"candidate").c_str());
        if(publishStatus)write(root+"status",statusText);
    }
public:
    NoiseRuntime()=default;
    NoiseRuntime(const NoiseRuntime&)=delete;NoiseRuntime& operator=(const NoiseRuntime&)=delete;
    ~NoiseRuntime(){
        if(worker.joinable()){
            {std::lock_guard<std::mutex> l(mutex);stopping=true;}
#ifdef __linux__
            notifyWorkerStop();
#endif
            worker.join();
        }
#ifdef __linux__
        closeWatch();
#endif
    }
    template<class Info> void configure(const Info &info) {
        if(!info.is_touchscreen() || !info.meta.has_value() || worker.joinable())return;
        vendor=info.vendor;product=info.product;rows=info.meta->rows;cols=info.meta->columns;tap.configure(info);
        write(root+"version","7\n");
#ifdef __linux__
        initWatch();
#endif
        worker=std::thread([this]{
#ifdef __linux__
            struct sched_param sp{};
            sp.sched_priority=0;
            (void)pthread_setschedparam(pthread_self(),SCHED_OTHER,&sp);
#endif
            for(;;){
                {
                    std::lock_guard<std::mutex> l(mutex);
                    if(stopping)break;
                }
                const long t=now();
                tick(t);
#ifdef __linux__
                waitNextEvent(t);
#else
                std::this_thread::sleep_for(std::chrono::milliseconds(200));
#endif
            }
        });
    }
    template<class Info,class Image,class Contacts,class Config> void repair_contacts(const Info &info,const Image &im,Contacts &contacts,const Config &cfg) {
        if(!fastTap.load(std::memory_order_acquire))return;
        std::lock_guard<std::mutex> l(mutex);
        tap.process(info,im,contacts,cfg,now(),tapBypass);
    }
    template<class Info,class Image> void process(const Info &info,Image &im) {
        if(!info.is_touchscreen() || !fastProcess.load(std::memory_order_acquire))return;
        std::lock_guard<std::mutex> l(mutex);
        if(!noiseBypass)AdaptiveNoise::apply(active,device,info.vendor,info.product,im);
        // Retest the remaining signal, not the already repaired raw defect.
        learner.observe(im,now());
    }
};
}
