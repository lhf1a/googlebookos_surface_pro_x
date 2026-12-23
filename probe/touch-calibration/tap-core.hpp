// SPDX-License-Identifier: GPL-2.0-or-later
// Generic, evidence-gated spatial continuity. Never time-only debounce.
#pragma once
#include "adaptive-noise.hpp"
#include <cstdint>
#include <limits>
#include <vector>
namespace surface_touch {
struct TapPolicy {
    std::string device;int vendor=0,product=0,rows=0,cols=0,frames=0;
    std::string encode()const {return "SPXTAP1 "+device+" "+std::to_string(vendor)+" "+std::to_string(product)+" "+std::to_string(rows)+" "+std::to_string(cols)+" "+std::to_string(frames)+"\n";}
    static TapPolicy parse(const std::string &s,const std::string &id){TapPolicy p;std::string tag,extra;std::istringstream in(s);
      if(s.size()>512||!identity(id)||!(in>>tag>>p.device>>p.vendor>>p.product>>p.rows>>p.cols>>p.frames)||tag!="SPXTAP1"||p.device!=id||p.vendor<1||p.vendor>65535||p.product<1||p.product>65535||p.rows<3||p.rows>256||p.cols<3||p.cols>256||p.frames<0||p.frames>6||in>>extra)throw std::runtime_error("tap policy");
      return p;}
};
struct CoreCells : std::vector<int> {
    using std::vector<int>::vector;
    size_t count(int idx)const{return std::find(begin(),end(),idx)!=end()?1:0;}
};
struct Core {CoreCells cells;double x=0,y=0,peak=0;};
namespace detail {
struct CoreScratch {
    std::vector<double> values;
    std::vector<uint8_t> todo;
    std::vector<int> active;
    std::vector<int> queue;
};
template<class Image> inline size_t extractCoresPool(const Image &im,std::vector<Core>&out,CoreScratch &sc){
    size_t count=0;
    const int R=int(im.rows()),C=int(im.cols()),total=R*C;
    if(total<=0)return 0;
    sc.values.clear();sc.values.reserve(size_t(total));
    for(int r=0;r<R;r++)for(int c=0;c<C;c++){double v=im(r,c);if(!std::isfinite(v))return 0;sc.values.push_back(v);}
    const double bg=AdaptiveNoise::medianSpan(sc.values.data(),sc.values.size());
    for(double &v:sc.values)v=std::abs(v-bg);
    const double gate=std::max(60./255.,8*AdaptiveNoise::medianSpan(sc.values.data(),sc.values.size()));
    sc.todo.assign(size_t(total),0);
    sc.active.clear();
    for(int r=0;r<R;r++)for(int c=0;c<C;c++){
        if(im(r,c)-bg>=gate){const int idx=r*C+c;sc.todo[idx]=1;sc.active.push_back(idx);}
    }
    for(int seed:sc.active){
        if(!sc.todo[seed])continue;
        sc.todo[seed]=0;
        if(count>=out.size())out.emplace_back();
        Core &b=out[count++];
        b.cells.clear();
        b.cells.reserve(32);
        b.x=0;b.y=0;b.peak=0;
        b.cells.push_back(seed);
        sc.queue.clear();
        sc.queue.push_back(seed);
        while(!sc.queue.empty()){
            const int i=sc.queue.back();sc.queue.pop_back();
            const int r=i/C,c=i%C;
            b.peak=std::max(b.peak,double(im(r,c)-bg));b.x+=c;b.y+=r;
            constexpr int dr[4]={-1,1,0,0},dc[4]={0,0,-1,1};
            for(int k=0;k<4;k++){
                const int rr=r+dr[k],cc=c+dc[k];
                if(rr>=0&&rr<R&&cc>=0&&cc<C){
                    const int j=rr*C+cc;
                    if(sc.todo[j]){sc.todo[j]=0;b.cells.push_back(j);sc.queue.push_back(j);}
                }
            }
        }
        b.x/=double(b.cells.size());b.y/=double(b.cells.size());
    }
    return count;
}
template<class Image> inline void extractCores(const Image &im,std::vector<Core>&out,CoreScratch &sc){
    out.resize(extractCoresPool(im,out,sc));
}
} // namespace detail
// A single compact high-contrast core is necessary, not sufficient, for repair.
template<class Image> std::vector<Core> cores(const Image &im){
    thread_local detail::CoreScratch sc;
    std::vector<Core> out;
    detail::extractCores(im,out,sc);
    return out;
}
template<class Contact> class CoreContinuity {
    bool tracked=false;Contact last{};Core previous{};int age=0,burst=0;long previousTime=0,burstStart=0;
    detail::CoreScratch scratch;
    std::vector<Core> blobs;
    std::vector<uint8_t> prevMask;
public:
    int observations=0,repairable=0,maxBurst=0,applied=0;
    void reset(){tracked=false;age=burst=0;previousTime=burstStart=0;prevMask.clear();}
    void begin(){reset();observations=repairable=maxBurst=applied=0;}
    template<class Image> bool step(const Image &im,std::vector<Contact>&contacts,long time,int allowed,bool apply,double sizeLimit,double diagonal){
      // Any second reported contact is ambiguous: leave genuine multitouch alone before scanning.
      if(contacts.size()>1){reset();return false;}
      const size_t nBlobs=detail::extractCoresPool(im,blobs,scratch);
      // Any second component/contact is ambiguous: leave genuine multitouch alone.
      if(nBlobs!=1){reset();return false;}
      const Core &b=blobs[0];if(b.cells.size()<2||b.cells.size()>24){reset();return false;}
      int minx=im.cols(),maxx=0,miny=im.rows(),maxy=0;
      for(int j:b.cells){minx=std::min(minx,j%int(im.cols()));maxx=std::max(maxx,j%int(im.cols()));miny=std::min(miny,j/int(im.cols()));maxy=std::max(maxy,j/int(im.cols()));}
      // Keep the existing physical size envelope; never turn a broad palm into a finger.
      double span=std::max(double(maxx-minx+1)/im.cols(),double(maxy-miny+1)/im.rows());
      if(span*diagonal>sizeLimit){reset();return false;}
      bool fresh=!tracked||(time>=previousTime&&time-previousTime<=25);
      int overlap=0;
      const size_t total=size_t(im.rows())*size_t(im.cols());
      if(tracked && prevMask.size()==total)for(int i:b.cells)overlap+=prevMask[size_t(i)];
      bool linked=tracked&&fresh&&overlap>=std::max(1,int(previous.cells.size()+1)/2)&&
          b.cells.size()*2>=previous.cells.size()&&b.cells.size()<=previous.cells.size()*2&&
          std::hypot(b.x-previous.x,b.y-previous.y)<=1.0&&b.peak>=previous.peak*.60;
      bool normal=contacts.size()==1&&contacts[0].index.has_value()&&contacts[0].valid.value_or(true);
      auto commitPrev=[&](const Core &src){
          if(prevMask.size()!=total)prevMask.assign(total,0);
          else for(int idx:previous.cells)if(size_t(idx)<total)prevMask[size_t(idx)]=0;
          previous=src;
          for(int idx:previous.cells)if(size_t(idx)<total)prevMask[size_t(idx)]=1;
      };
      if(normal){
        if(!linked){age=0;burst=0;}
        if(contacts[0].stable.value_or(true)){last=contacts[0];tracked=true;}
        if(tracked){age++;observations++;}commitPrev(b);previousTime=time;burst=0;return false;
      }
      // No old coordinates are retained unless this exact frame supports the same core.
      if(!linked||age<2||!last.index.has_value()||allowed<1||
         (!contacts.empty()&&contacts[0].index!=last.index)){reset();return false;}
      if(burst==0)burstStart=time;
      if(++burst>allowed||time-burstStart>60){reset();return false;}
      Contact restored=last;restored.mean.x()+=(b.x-previous.x)/double(im.cols()-1);restored.mean.y()+=(b.y-previous.y)/double(im.rows()-1);restored.valid=true;restored.stable=true;
      if(!std::isfinite(restored.mean.x())||!std::isfinite(restored.mean.y())||restored.mean.x()<0||restored.mean.x()>1||restored.mean.y()<0||restored.mean.y()>1){reset();return false;}
      repairable++;maxBurst=std::max(maxBurst,burst);if(apply){contacts.assign(1,restored);applied++;}
      last=restored;commitPrev(b);previousTime=time;return true;
    }
};
}
