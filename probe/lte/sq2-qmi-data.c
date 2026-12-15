/* SC8180X IPA embedded endpoint 1 / QMAPv4 mux 1 data session.
 * Keep each QMI client socket for its entire session; stop only our own handle.
 * APN is supplied by the unit's private configuration, never written to NV.
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <sys/socket.h>
#include <linux/qrtr.h>
#include <poll.h>
#include <unistd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <time.h>
#include <signal.h>
#include <sys/prctl.h>
static unsigned g16(const unsigned char*p){return p[0]|(unsigned)p[1]<<8;}
static unsigned g32(const unsigned char*p){return g16(p)|g16(p+2)<<16;}
static void p16(unsigned char*p,unsigned v){p[0]=v;p[1]=v>>8;}
static void p32(unsigned char*p,unsigned v){p16(p,v);p16(p+2,v>>16);}
static long now_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000L+t.tv_nsec/1000000;}
struct reply {const unsigned char *v[256];unsigned z[256];};
static int decode(const unsigned char*b,int n,unsigned txn,unsigned msg,struct reply*r){
 memset(r,0,sizeof(*r));if(n<7||b[0]!=2||g16(b+1)!=txn||g16(b+3)!=msg||g16(b+5)!=(unsigned)n-7)return -1;
 for(int p=7;p<n;){if(n-p<3)return -1;unsigned t=b[p],z=g16(b+p+1);p+=3;if(z>(unsigned)(n-p)||r->v[t])return -1;r->v[t]=b+p;r->z[t]=z;p+=z;}
 if(r->z[2]!=4)return -1;
 printf("QMI msg=%04x result=%u error=%u\n",msg,g16(r->v[2]),g16(r->v[2]+2));
 return g16(r->v[2])||g16(r->v[2]+2)?1:0;
}
static int open_port(const char *text){char*e;errno=0;unsigned long port=strtoul(text,&e,10);if(errno||*e||!port||port>=QRTR_PORT_CTRL)return -1;
 int fd=socket(AF_QIPCRTR,SOCK_DGRAM|SOCK_CLOEXEC,0);if(fd<0)return -1;struct sockaddr_qrtr d={.sq_family=AF_QIPCRTR,.sq_node=0,.sq_port=port};
 if(connect(fd,(void*)&d,sizeof(d))){close(fd);return -1;}return fd;
}
static int exchange(int fd,unsigned msg,const unsigned char*tlv,unsigned len,unsigned char*b,struct reply*r){
 memset(r,0,sizeof(*r));
 static unsigned txn;txn=(txn%65535)+1;unsigned char q[512]={0};if(len>sizeof(q)-7)return -1;
 p16(q+1,txn);p16(q+3,msg);p16(q+5,len);if(len)memcpy(q+7,tlv,len);
 if(send(fd,q,len+7,0)!=(ssize_t)(len+7))return -1;
 long end=now_ms()+15000;
 for(;;) {
  long remaining=end-now_ms();
  if(remaining<=0)return -1;
  struct pollfd f={fd,POLLIN,0};
  int v=poll(&f,1,(int)remaining);
  if(v<0&&errno==EINTR)continue;
  if(v<=0 || !(f.revents&POLLIN))return -1;
 int n=recv(fd,b,16384,MSG_TRUNC);if(n<7||n>16384)return -1;if(b[0]!=2||g16(b+1)!=txn||g16(b+3)!=msg)continue;return decode(b,n,txn,msg,r);}
 return -1;
}
static int selftest(void){unsigned char b[]={2,1,0,0x21,0,7,0,2,4,0,0,0,0,0};struct reply r;
 if(decode(b,sizeof(b),1,0x21,&r)||!decode(b,sizeof(b)-1,1,0x21,&r))return 1;
 b[12]=52;if(decode(b,sizeof(b),1,0x21,&r)!=1)return 1;
 unsigned char d[21];memcpy(d,b,14);memcpy(d+14,b+7,7);p16(d+5,14);if(decode(d,21,1,0x21,&r)!=-1)return 1;
 puts("PASS QMI bounds, duplicates, result and transaction");return 0;}
static volatile sig_atomic_t stopped;
static void on_signal(int sig){(void)sig;stopped=1;}
static unsigned tlv(unsigned char*b,unsigned pos,unsigned type,const void*v,unsigned z){if(pos+3+z>400)abort();b[pos]=type;p16(b+pos+1,z);memcpy(b+pos+3,v,z);return pos+3+z;}
static unsigned integer(unsigned char*b,unsigned pos,unsigned type,unsigned value,unsigned size){unsigned char v[4];p32(v,value);return tlv(b,pos,type,v,size);}
static void ipout(const char*name,unsigned v){printf("%s=%u.%u.%u.%u\n",name,v>>24,(v>>16)&255,(v>>8)&255,v&255);}
static void format(const struct reply*r){for(unsigned t=0x10;t<=0x16;t++)if(r->v[t]&&(r->z[t]==1||r->z[t]==4))printf("WDA type=%02x value=%u\n",t,r->z[t]==1?*r->v[t]:g32(r->v[t]));}
static int valid_apn(const char *s){size_t n=strlen(s);if(!n||n>100)return 0;for(size_t i=0;i<n;i++)if(!((s[i]>='a'&&s[i]<='z')||(s[i]>='A'&&s[i]<='Z')||(s[i]>='0'&&s[i]<='9')||s[i]=='.'||s[i]=='-'))return 0;return 1;}
/* Packet-service indications have no result TLV. Reject truncation/duplicates. */
enum { WDS_DISCONNECTED=1, WDS_CONNECTED=2, WDS_SUSPENDED=3, WDS_AUTHENTICATING=4 };
static int packet_status(const unsigned char*b,int n,int*reconfigure){
 *reconfigure=0;
 if(n<7||b[0]!=4||g16(b+3)!=0x22||g16(b+5)!=(unsigned)n-7)return -1;
 int status=-1;unsigned char seen[256]={0};
 for(int p=7;p<n;){if(n-p<3)return -1;unsigned t=b[p],z=g16(b+p+1);p+=3;if(z>(unsigned)(n-p)||seen[t]++)return -1;
  if(t==1){if(z!=2)return -1;status=b[p];*reconfigure=b[p+1]!=0;}p+=z;}
 return status;
}
int main(int argc,char**argv){
 if(argc==2&&!strcmp(argv[1],"selftest")){unsigned char b[400];if(integer(b,0,0x19,4,1)!=4||memcmp(b,"\x19\x01\x00\x04",4))return 1;
  unsigned char ind[]={4,0,0,0x22,0,5,0,1,2,0,1,0};
  int reconfigure;
  if(packet_status(ind,sizeof(ind),&reconfigure)!=WDS_DISCONNECTED || reconfigure)return 1;
  ind[10]=WDS_CONNECTED;ind[11]=1;
  if(packet_status(ind,sizeof(ind),&reconfigure)!=WDS_CONNECTED || !reconfigure)return 1;
  if(packet_status(ind,sizeof(ind)-1,&reconfigure)!=-1||!valid_apn("apn.example")||valid_apn("a;cmd")||valid_apn(""))return 1;
  return selftest();}
 if(argc!=5||!valid_apn(argv[4]))return 2;
 setvbuf(stdout,NULL,_IOLBF,0);signal(SIGINT,on_signal);signal(SIGTERM,on_signal);signal(SIGHUP,on_signal);
 /* Java Process.destroy closes stdout before our graceful QMI teardown. */
 signal(SIGPIPE,SIG_IGN);
 pid_t parent=getppid();if(parent==1||prctl(PR_SET_PDEATHSIG,SIGTERM)||getppid()!=parent)return 1;
 int dpm=open_port(argv[1]),wda=open_port(argv[2]),wds=open_port(argv[3]);if(dpm<0||wda<0||wds<0)return 1;
 unsigned char b[16384],q[400],ep[8];p32(ep,4);p32(ep+4,1);struct reply r;int ret=1,opened=0;unsigned handle=0,n;
 unsigned char hw[17]={1};p32(hw+1,4);p32(hw+5,1);p32(hw+9,2);p32(hw+13,11);
 n=tlv(q,0,0x11,hw,sizeof(hw));puts("STEP=DPM_OPEN embedded1 RX2 TX11");
 if(exchange(dpm,0x20,q,n,b,&r))goto done;opened=1;
 n=tlv(q,0,0x10,ep,sizeof(ep));puts("STEP=WDA_GET_BEFORE");
 if(exchange(wda,0x21,q,n,b,&r))goto done;format(&r);
 n=integer(q,0,0x10,0,1);n=integer(q,n,0x11,2,4);n=integer(q,n,0x12,8,4);n=integer(q,n,0x13,8,4);n=integer(q,n,0x15,32,4);n=integer(q,n,0x16,8192,4);n=tlv(q,n,0x17,ep,sizeof(ep));puts("STEP=WDA_MAPV4");
 if(exchange(wda,0x20,q,n,b,&r))goto done;format(&r);
 n=tlv(q,0,0x10,ep,sizeof(ep));if(exchange(wda,0x21,q,n,b,&r))goto done;format(&r);
 if(r.z[0x11]!=4||g32(r.v[0x11])!=2||r.z[0x12]!=4||g32(r.v[0x12])!=8||r.z[0x13]!=4||g32(r.v[0x13])!=8){puts("FORMAT_MISMATCH");goto done;}
 n=tlv(q,0,0x10,ep,sizeof(ep));n=integer(q,n,0x11,1,1);puts("STEP=WDS_BIND_MUX1");if(exchange(wds,0xa2,q,n,b,&r))goto done;
 n=integer(q,0,1,4,1);puts("STEP=WDS_IPV4");if(exchange(wds,0x4d,q,n,b,&r))goto done;
 n=tlv(q,0,0x14,argv[4],strlen(argv[4]));n=integer(q,n,0x19,4,1);puts("STEP=WDS_START_NETWORK");
 if(exchange(wds,0x20,q,n,b,&r)){if(r.z[0x10]==2)printf("CALL_END_REASON=%u\n",g16(r.v[0x10]));if(r.z[0x11]==4)printf("VERBOSE_CALL_END_TYPE=%u REASON=%u\n",g16(r.v[0x11]),g16(r.v[0x11]+2));goto done;}
 if(r.z[1]!=4||!(handle=g32(r.v[1])))goto done;
 puts("BEARER_STARTED=1");n=integer(q,0,0x10,(1u<<4)|(1u<<8)|(1u<<9)|(1u<<13)|(1u<<15),4);
 if(exchange(wds,0x2d,q,n,b,&r))goto done;
 const unsigned ids[]={0x1e,0x20,0x21,0x15,0x16};const char*names[]={"IP_ADDRESS","IP_GATEWAY","IP_NETMASK","DNS1","DNS2"};
 for(unsigned i=0;i<5;i++)if(r.z[ids[i]]==4)ipout(names[i],g32(r.v[ids[i]]));
 if(r.z[0x29]==4)printf("MTU=%u\n",g32(r.v[0x29]));
 if(r.z[0x1e]!=4||!g32(r.v[0x1e]))goto done;
 puts("BEARER_READY=1");ret=0;
 /* Sleep until a modem event or a termination signal. Blocking the stop
  * signals before checking stopped and restoring the mask in ppoll avoids a
  * shutdown race without a periodic one-second wakeup. */
 sigset_t term,original;
 sigemptyset(&term);
 sigaddset(&term,SIGTERM);sigaddset(&term,SIGINT);sigaddset(&term,SIGHUP);
 if(sigprocmask(SIG_BLOCK,&term,&original)){ret=1;goto done;}
 long transient_deadline=0;
 while(!stopped){
  struct pollfd f={wds,POLLIN,0};
  struct timespec timeout,*wait=NULL;
  if(transient_deadline){
   long left=transient_deadline-now_ms();
   if(left<=0){puts("BEARER_TRANSITION_TIMEOUT");ret=1;break;}
   timeout=(struct timespec){left/1000,(left%1000)*1000000L};
   wait=&timeout;
  }
  int ready=ppoll(&f,1,wait,&original);
  if(ready<0 && errno==EINTR)continue;
  if(ready==0){puts("BEARER_TRANSITION_TIMEOUT");ret=1;break;}
  if(ready<0 || (f.revents&(POLLERR|POLLHUP|POLLNVAL))){ret=1;break;}
  int z=recv(wds,b,sizeof(b),MSG_TRUNC|MSG_DONTWAIT);
  if(z<0 && (errno==EAGAIN || errno==EINTR))continue;
  if(z<7 || z>(int)sizeof(b)){ret=1;break;}
  if(b[0]!=4 || g16(b+3)!=0x22)continue;
  int reconfigure;
  int status=packet_status(b,z,&reconfigure);
  if(reconfigure){puts("BEARER_RECONFIGURE_REQUIRED");ret=1;break;}
  if(status==WDS_CONNECTED){transient_deadline=0;continue;}
  if(status==WDS_SUSPENDED || status==WDS_AUTHENTICATING){
   /* A brief mobility transition is not a disconnect. Bound the grace
    * period so a missing resume cannot keep a stale address forever. */
   if(!transient_deadline)transient_deadline=now_ms()+30000;
   continue;
  }
  printf("BEARER_DISCONNECTED=%d\n",status);ret=1;break;
 }
 if(sigprocmask(SIG_SETMASK,&original,NULL))ret=1;
 done:
 if(handle){n=integer(q,0,1,handle,4);puts("STEP=WDS_STOP_OWN_HANDLE");if(exchange(wds,0x21,q,n,b,&r))ret=1;}
 if(opened){puts("STEP=DPM_CLOSE_OWN_SESSION");if(exchange(dpm,0x21,NULL,0,b,&r))ret=1;}
 close(dpm);close(wda);close(wds);printf("DATA_SESSION_EXIT=%d\n",ret);return ret;
}
