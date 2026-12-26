"""Offline byte-budget analysis, not a transaction encoder or signer.
The existing Crust v2wire.ts format is the only basis of this estimate.
"""
import json
from pathlib import Path
from compiler.program import idl
from compiler.program_sbpf import compile_program

HERE = Path(__file__).resolve().parent
CAP = 8192  # reference-reported cap; not independently verified on EdgeNet
ML_DSA = 3734
ED = 65
REF = 8036

def total(addresses, data_lengths, account_counts, ml_signers, ed_signers, config_bytes):
    assert len(data_lengths) == len(account_counts)
    assert ml_signers + ed_signers <= addresses
    message = 42 + 32*addresses + config_bytes + 4*len(data_lengths) + sum(data_lengths) + sum(account_counts)
    wire = message + ML_DSA*ml_signers + ED*ed_signers
    return {"message_bytes":message, "estimated_wire_bytes":wire, "headroom":CAP-wire,
            "ml_dsa_signers":ml_signers,"extra_ed25519_signers":ed_signers,
            "fits_reported_cap":wire<=CAP}

def budget():
    b = compile_program((HERE/"quantum_swap.crust").read_text(), network="devnet")
    d = idl(b.program)
    ixs = [i for i in d["instructions"] if i["name"] in ("make","take")]
    assert [x["name"] for x in ixs] == ["make","take"]
    # For this subset all named accounts are distinct across roles, except
    # exact repeated names (maker, deal, vault and token_program). Add program address.
    addresses = set(i["name"] for x in ixs for i in x["accounts"])
    signers = set(i["name"] for x in ixs for i in x["accounts"] if i.get("signer"))
    assert signers == {"maker","taker","deal"}
    widths = {"u64":8,"pubkey":32}
    data = [len(x["discriminator"])+sum(widths[a["type"]] for a in x["args"]) for x in ixs]
    counts = [len(x["accounts"]) for x in ixs]
    actual = total(len(addresses)+1,data,counts,2,1,8)
    # This deliberately isolates only removing the third signature, not the
    # additional accounts/instructions or changed state layout needed for PDA creation.
    counterfactual = total(len(addresses)+1,data,counts,2,0,8)
    assert actual["estimated_wire_bytes"]-counterfactual["estimated_wire_bytes"] == ED
    return {"schema":"crust/quantum-escrow-wire-budget/v1","basis":"Crust sdk/web3-experimental/src/v2wire.ts",
            "reference_reported_wire_bytes":REF,"reference_reported_headroom":CAP-REF,
            "reference_two_ml_dsa_signature_bytes":2*ML_DSA,"reported_max_wire_bytes":CAP,
            "candidate_addresses":len(addresses)+1,"candidate_instruction_data_bytes":data,
            "candidate_instruction_account_counts":counts,"assumed_config_bytes":8,
            "current_three_signer_subset":actual,"counterfactual_remove_deal_signature_only":counterfactual,
            "eligible_for_matched_two_signer_comparison":False,
            "limits":"Size formula only; not serialization, verified signature, simulation, PDA implementation, or live capacity result. Fee configuration adds 8 bytes if included. Additional account creation or rent instructions change the estimate."}

if __name__ == "__main__":
    result=budget()
    print(json.dumps(result,indent=2))
    (HERE/"wire_budget.json").write_text(json.dumps(result,indent=2)+"\n")
