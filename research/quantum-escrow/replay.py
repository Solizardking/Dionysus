"""Offline synthetic SPL swap fixture for a pre-created-account Crust candidate.
No PQ signature authentication, transaction broadcast, real tokens or live RPC.
"""
import hashlib
import json
import struct
from pathlib import Path
from compiler.program import TOKEN_PROGRAM_BYTES, idl
from compiler.program_sbpf import compile_program
from tests.test_program import RealVm
from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.message import Message
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import TransactionMetadata
from verify.program import find_address

HERE = Path(__file__).resolve().parent
source = (HERE / 'quantum_swap.crust').read_text()
build = compile_program(source, network="devnet")
tags = {i.name: struct.pack("<Q", i.tag) for i in build.program.instructions}
deal, maker, taker, other, ma, mb = (bytes([n])*32 for n in (61,62,63,64,65,66))
authority = find_address(deal, RealVm.ID)[0]
typ = build.program.accounts["Quote"]
token_program = {"fixed":True,"signer":False,"writable":False,"key":TOKEN_PROGRAM_BYTES}

def acc(key,data=b"",owner=bytes(32),signer=False,writable=True,lamports=10**9):
    return dict(key=key,data=data,owner=owner,signer=signer,writable=writable,lamports=lamports,fixed=False)

def tok(key,who,mint,amount):
    return acc(key,mint+who+struct.pack("<Q",amount)+bytes(36)+b"\x01"+bytes(56),TOKEN_PROGRAM_BYTES)

def amount(state,i):
    return struct.unpack_from("<Q",state[i][0],64)[0]

class MeteredVm(RealVm):
    def send(self, accounts, ix):
        for a in accounts:
            if not a["fixed"]:
                self.vm.set_account(Pubkey(a["key"]), Account(a["lamports"], a["data"], Pubkey(a["owner"]), False, 0))
        metas = [AccountMeta(Pubkey(a["key"]), a["signer"], a["writable"]) for a in accounts]
        self.vm.expire_blockhash()
        msg = Message.new_with_blockhash([Instruction(Pubkey(self.ID), ix, metas)], self.payer.pubkey(), self.vm.latest_blockhash())
        result = self.vm.send_transaction(Transaction.populate(msg, [self.payer.sign_message(bytes(msg))] * msg.header.num_required_signatures))
        meta = result if isinstance(result, TransactionMetadata) else result.meta()
        self.last_cu = meta.compute_units_consumed()
        code = 0 if isinstance(result, TransactionMetadata) else result.err().err.code
        found = [self.vm.get_account(Pubkey(a["key"])) for a in accounts]
        return code, [(f.data, f.lamports) if f else (b"", 0) for f in found]

def fixture():
    vm=MeteredVm(build.elf)
    maker_a=tok(b"a"*32,maker,ma,1000)
    vault=tok(b"b"*32,authority,ma,0)
    taker_a=tok(b"c"*32,taker,ma,7)
    taker_b=tok(b"d"*32,taker,mb,500)
    maker_b=tok(b"e"*32,maker,mb,3)
    new=acc(deal,bytes(typ.size),RealVm.ID,signer=True)
    make_args=tags["make"]+taker+struct.pack("<2Q",250,125)+ma+mb
    code,state=vm.send([new,acc(maker,signer=True),maker_a,vault,token_program],make_args)
    assert code==0 and (amount(state,2),amount(state,3))==(750,250),(code,state)
    opened=acc(deal,state[0][0],RealVm.ID)
    vault={**vault,"data":state[3][0]}
    maker_a={**maker_a,"data":state[2][0]}
    vm.make_cu = vm.last_cu
    return vm,opened,vault,maker_a,taker_a,taker_b,maker_b

def take(who=taker, signed=True, wrong_mint=False, short=False):
    vm,opened,vault,_,ta,tb,mbal=fixture()
    if wrong_mint: tb=tok(tb["key"],taker,ma,500)
    if short: tb=tok(tb["key"],taker,mb,124)
    a=[opened,acc(who,signer=signed),acc(maker),vault,ta,tb,mbal,acc(authority,writable=False,lamports=0),token_program]
    result,state=vm.send(a,tags["take"])
    if who==taker and signed and not wrong_mint and not short:
        assert result==0 and tuple(amount(state,i) for i in (3,4,5,6))==(0,257,375,128) and state[0][1]==0,(result,state)
    else:
        assert result!=0 and tuple(amount(state,i) for i in (3,4,5,6))==(250,7,124 if short else 500,3),(result,state)
    return {"code":result,"compute_units":vm.last_cu,"setup_make_compute_units":vm.make_cu}

def refund(who=maker, signed=True):
    vm,opened,vault,ma_account,*_=fixture()
    result,state=vm.send([opened,acc(who,signer=signed),vault,ma_account,acc(authority,writable=False,lamports=0),token_program],tags["refund"])
    if who==maker and signed:
        assert result==0 and amount(state,2)==0 and amount(state,3)==1000 and state[0][1]==0,(result,state)
    else:
        assert result!=0 and amount(state,2)==250 and amount(state,3)==750,(result,state)
    return {"code":result,"compute_units":vm.last_cu,"setup_make_compute_units":vm.make_cu}

if __name__=="__main__":
    cases={"take":take(),"unsigned_taker":take(signed=False),"wrong_taker":take(other),"wrong_mint":take(wrong_mint=True),"insufficient_taker_balance":take(short=True),"refund":refund(),"wrong_refunder":refund(other),"unsigned_refunder":refund(signed=False)}
    out={"schema":"crust/quantum-swap-subset/v1","elf_bytes":len(build.elf),"elf_sha256":hashlib.sha256(build.elf).hexdigest(),"source_sha256":hashlib.sha256(source.encode()).hexdigest(),"cases":cases,"passed":len(cases),"runtime":"LiteSVM via solders 0.29.0; signature verification disabled; synthetic account setup","edge_net":"not run","anchor_matched":"not run","limits":"Pre-created account subset; no ATA initialization, vault close, v2 PQ signature verification or equal signer count."}
    print(json.dumps(out,indent=2))
    (HERE/"replay.json").write_text(json.dumps(out,indent=2)+"\n")
