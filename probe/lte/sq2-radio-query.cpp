#include "sq2-radio-qmi.h"
#include <cassert>
#include <functional>
using namespace sq2;
static void rejects(const std::function<void()>& f) {
    bool rejected=false;try{f();}catch(const std::exception&){rejected=true;}assert(rejected);
}
int main(int argc,char** argv) {
    try {
        if(argc==2 && std::string(argv[1])=="selftest") {
            Bytes b{2,1,0,0x24,0,7,0,2,4,0,0,0,0,0};
            assert(decode(b,1,0x24).error==0);
            rejects([&]{decode(b,2,0x24);});
            for(size_t n=0;n<b.size();n++)rejects([&]{decode(Bytes(b.begin(),b.begin()+n),1,0x24);});
            auto dup=b;dup.insert(dup.end(),b.begin()+7,b.end());dup[5]=14;rejects([&]{decode(dup,1,0x24);});
            assert(hex(unhex("3f007fff"))=="3F007FFF");rejects([]{unhex("X0");});rejects([]{unhex("1");});
            assert(bcd({0x98,0x10,0x32,0xf4})=="8901234");
            assert(bcd({8,0x19,0x32,0x54,0x76,0x98,0x10,0x32,0x54},true)=="123456789012345");
            Bytes card{0,0,255,255,255,255,255,255,1,1,3,3,10,0,1,2,7,2,0,3,10,3,0xa0,0,0,0,3,3,10,1,3,10};
            auto cs=cards(card);assert(cs.size()==1 && cs[0].apps[0].state==7);
            for(size_t n=0;n<card.size();n++)rejects([&]{cards(Bytes(card.begin(),card.begin()+n));});
            Response r;r.fields[1]={1,2,1,2,1,8};r.fields[0x12]={0xcc,1,0,0,0};r.fields[0x27]={0xcc,1,0,0,0};r.fields[0x10]={1};
            auto s=serving(r);assert(s.mcc=="460" && s.mnc=="00" && s.lte && !s.roaming);
            r.fields[0x27][4]=1;assert(serving(r).mnc=="000");
            r.fields[0x14]={uint8_t(-65),uint8_t(-10),uint8_t(-95),255,120,0};
            auto sig=signal(r);assert(sig.rsrp==-95 && sig.rsrq==-10 && sig.snr==120);
            assert(hex(fileRequest(0x6f07,"3F007FFF",""))=="0102000000020700076F04003FFF7F");
            assert(operatorText(unhex("2D4EFD567F5E3575")).empty());
            assert(operatorText(unhex("E4B8ADE59BBDE5B9BFE794B5"))=="中国广电");
            for(auto bad:{"00","C080","EDA080","F4908080","E4B8","FF"})assert(operatorText(unhex(bad)).empty());
            // Real Surface Pro X SQ2 dual-slot QMI_UIM_GET_SLOTS_STATUS (0x0047) payload:
            // Physical Slot 1 (Nano-SIM, ABSENT, ACTIVE) + Physical Slot 2 (ST33J2M0 eUICC, PRESENT, INACTIVE)
            Response sr;
            sr.fields[0x10]=unhex("020100000001000000010002000000000000000100");
            sr.fields[0x11]=unhex("02000000000000000200000000183B9F97C00A3FC7828031E073FE211F65D00234145B810F1801");
            sr.fields[0x12]=unhex("02001089033023424310000000001516132641");
            auto ps=slotsStatus(sr);
            assert(ps.size()==2);
            assert(ps[0].cardStatus==1 && ps[0].slotStatus==1 && ps[0].logicalSlot==1 && !ps[0].isEuicc && ps[0].eid.empty());
            assert(ps[1].cardStatus==2 && ps[1].slotStatus==0 && ps[1].cardProtocol==2 && ps[1].isEuicc);
            assert(ps[1].atr=="3B9F97C00A3FC7828031E073FE211F65D00234145B810F18");
            assert(ps[1].eid=="89033023424310000000001516132641");
            for(size_t n=0;n<sr.fields[0x10].size();n++) {
                Response bad=sr; bad.fields[0x10].resize(n);
                rejects([&]{slotsStatus(bad);});
            }
            assert(hex(switchSlotRequest(1,2))=="0101000102040002000000");
            rejects([]{switchSlotRequest(0,1);}); rejects([]{switchSlotRequest(1,0);});
            auto olcReq=openLogicalChannelRequest(1,"A0000005591010FFFFFFFF8900000100",0x00);
            assert(hex(olcReq)=="0101000110110010A0000005591010FFFFFFFF890000010011010002");
            assert(hex(openLogicalChannelRequest(1,"",4))=="0101000111010001");
            assert(hex(openLogicalChannelRequest(1,"",8))=="0101000111010004");
            assert(hex(openLogicalChannelRequest(1,"",12))=="0101000111010000");
            assert(hex(openLogicalChannelRequest(1,"",-1))=="01010001");
            Response olcResp;
            olcResp.fields[0x10]={1};
            olcResp.fields[0x11]={0x90,0x00};
            olcResp.fields[0x12]={2,0x6f,0x00};
            auto olc=openLogicalChannelResponse(olcResp);
            assert(olc.channelId==1 && olc.selectResponse==Bytes({0x6f,0x00,0x90,0x00}));
            assert(hex(closeLogicalChannelRequest(1,1))=="0101000111010001");
            rejects([]{closeLogicalChannelRequest(1,0);});
            assert(hex(encodeApdu(0x80,0xE2,0x91,0x00,0x03,"BF2000",1))=="81E2910003BF2000");
            assert(hex(encodeApdu(0x00,0xC0,0x00,0x00,0x15,"",1))=="01C0000015");
            assert(hex(encodeApdu(0x80,0xE2,0x91,0x00,0x00,"BF2000",1))=="81E2910003BF200000");
            auto saReq=sendApduRequest(1,1,unhex("01C0000015"));
            assert(hex(saReq)=="01010001020700050001C000001510010001");
            Response saResp;
            saResp.fields[0x10]=unhex("0400ABCD9000");
            auto sa=sendApduResponse(saResp);
            assert(sa.success && sa.sw1==0x90 && sa.sw2==0x00 && hex(sa.data)=="ABCD");
            puts("PASS QMI bounds, duplicate TLVs, SIM arrays/BCD, PLMN width, LTE signal, file request, dual-slot and APDU");return 0;
        }
        if(argc!=2 || std::string(argv[1])!="probe")return 2;
        auto ports=discover();Client uim(ports.at(11)),nas(ports.at(3)),dms(ports.at(2));
        auto r=uim.call(0x2f);if(r.error)throw std::runtime_error("UIM status failed");
        auto cs=cards(r.get(0x10));printf("physical_cards=%zu\n",cs.size());
        if(cs.empty())return 1;
        printf("card_state=%u apps=%zu\n",cs[0].state,cs[0].apps.size());
        std::string aid;
        for(auto& a:cs[0].apps){printf("app_type=%u app_state=%u aid_bytes=%zu pin1=%u\n",a.type,a.state,a.aid.size(),a.pin1);if(a.type==2)aid=hex(a.aid);}
        for(auto file:{0x2fe2,0x6f07,0x6fad,0x6f46,0x6f38}) {
            auto path=file==0x2fe2?"3F00":"3F007FFF";
            auto attr=fileIo(uim,0xc0,file,path,aid);
            auto io=fileIo(uim,0xb0,file,path,aid);
            printf("EF_%04X attr=%d read=%d sw=%02X%02X bytes=%zu",file,attr.success,io.success,io.sw1,io.sw2,io.data.size());
            if(io.success && file==0x2fe2)printf(" iccid_digits=%zu",bcd(io.data).size());
            if(io.success && file==0x6f07)printf(" imsi_digits=%zu",bcd(io.data,true).size());
            puts("");
        }
        auto net=serving(nas.call(0x24));auto sig=signal(nas.call(0x4f));
        printf("registered=%u ps=%u lte=%d roaming=%d plmn_digits=%zu rsrp=%d rsrq=%d snr_tenth_db=%d\n",net.registration,net.ps,net.lte,net.roaming,net.mcc.size()+net.mnc.size(),sig.rsrp,sig.rsrq,sig.snr);
        auto mode=dms.call(0x2d);if(mode.error||mode.get(1).size()!=1)throw std::runtime_error("DMS mode");
        printf("mode=%u\n",mode.get(1)[0]);return 0;
    }catch(const std::exception& e){fprintf(stderr,"query: %s\n",e.what());return 1;}
}
